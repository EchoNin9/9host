"""
Upload pre-signed POST (Task 1.89).

POST /api/tenant/sites/{site_id}/upload-url — S3 presigned POST with a content-length-range
condition (per-tier per-file limit). SEC-09: the claimed size is reserved against the tenant's
storage quota here (the POST can't exceed it), so uploads never recorded as media still count. Admin/manager or a custom
role with the 'sites' permission (T-15).

JIN-297: the URL lives ``UPLOAD_URL_TTL_SECONDS`` (600 s; every frontend caller POSTs at once and
uploads are capped at 10 MB). The reservation writes an ``UPLOADRES#{key}`` row in the same transaction
as the counter (``TenantStore.reserve_upload``), so the sweep (upload_reservations.py) can later charge
what actually landed. ``content_length`` must be positive; the stored filename is capped at
``MAX_FILENAME_CHARS``. 409 while the site's delete lease is held. On a quota failure the tenant's due
reservations are swept (best effort) and the reserve is retried once before answering 413.
"""

import os
import re
import uuid
from datetime import datetime, timezone

import boto3

import upload_reservations
from request_context import RequestContext, respond
from tenant_store import (
    KEY_TAKEN, QUOTA_EXCEEDED, RESERVED, SITE_UNAVAILABLE, DynamoDBTenantStore, StorageBusyError, site_delete_leased,
)
from tier_config import storage_quota_bytes, upload_limit_bytes

S3_MEDIA_BUCKET = "9host-media"
UPLOAD_ROLES = ("admin", "manager")
UPLOAD_URL_TTL_SECONDS = 600  # presigned POST lifetime; storage_reconcile.MIN_REPORT_AGE derives from it
MAX_FILENAME_CHARS = 200  # keeps sk=UPLOADRES#{tenant}/{site_id}/{8}-{name} far below DynamoDB's 1024 bytes
KEY_ATTEMPTS = 3
# Sanitize: replace unsafe chars with underscore. Block path traversal.
FILENAME_UNSAFE = re.compile(r"[^a-zA-Z0-9._-]|[.]{2,}|[/\\]")
SITE_DELETING = "Site delete in progress."


def _safe_filename(filename: str) -> str:
    """"My Photo.png" -> "My_Photo.png"; blocks path traversal; keeps a short alnum extension; at most
    MAX_FILENAME_CHARS characters (the extension is kept when the name is cut)."""
    safe = re.sub(r"_+", "_", FILENAME_UNSAFE.sub("_", filename)).strip("_") or "upload"
    ext = ""
    if "." in safe and not safe.startswith("."):
        base, ext = safe.rsplit(".", 1)
        if ext and len(ext) <= 6 and ext.isalnum():
            ext = ext.lower()
            safe = f"{base or 'upload'}.{ext}"
        else:
            ext = ""
    if len(safe) > MAX_FILENAME_CHARS:
        if ext:
            base = safe[: MAX_FILENAME_CHARS - len(ext) - 1].rstrip("._-") or "upload"
            safe = f"{base}.{ext}"
        else:
            safe = safe[:MAX_FILENAME_CHARS].rstrip("._-") or "upload"
    return safe


def _new_key(tenant_slug: str, site_id: str, filename: str) -> str:
    return f"{tenant_slug}/{site_id}/{str(uuid.uuid4())[:8]}-{_safe_filename(filename)}"


def _reserve(store, tenant_slug: str, site_id: str, filename: str, n: int, quota: int, now: int) -> tuple[str, str]:
    """Reserve ``n`` bytes with a fresh key; a key collision regenerates the key. (outcome, key)."""
    created_at = datetime.fromtimestamp(now, timezone.utc).isoformat()
    for _ in range(KEY_ATTEMPTS):
        key = _new_key(tenant_slug, site_id, filename)
        outcome = store.reserve_upload(tenant_slug, site_id, key, n, quota, expires_at=now + UPLOAD_URL_TTL_SECONDS,
                                       created_at=created_at, now_epoch=now)
        if outcome != KEY_TAKEN:
            return outcome, key
    raise RuntimeError("could not allocate an unused upload key")


def upload_url_handler(ctx: RequestContext) -> dict:
    """Body: {"content_length": number, "filename": string} -> {"url", "method", "fields", "key"}."""
    tenant_slug, _ = ctx.require_tenant_member()
    parts = [p for p in ctx.path[len("/api/tenant/sites/"):].split("/") if p]
    if len(parts) != 2 or parts[1] != "upload-url":
        return respond(404, {"error": "Not found."})
    site_id = parts[0]
    ctx.require_permission("sites", UPLOAD_ROLES)

    store = DynamoDBTenantStore()
    site = store.get_site(tenant_slug, site_id)
    if not site:
        return respond(404, {"error": "Site not found."})
    if site_delete_leased(site, upload_reservations.now_epoch()):
        return respond(409, {"error": SITE_DELETING})
    tier = ((store.get_tenant(tenant_slug) or {}).get("tier") or "FREE").upper()
    limit = upload_limit_bytes(tier)

    body = ctx.json_body()
    if not body:
        return respond(400, {"error": "JSON body required."})
    content_length = body.get("content_length")
    if content_length is None:
        return respond(400, {"error": "content_length required."})
    try:
        content_length = int(content_length)
    except (TypeError, ValueError):
        return respond(400, {"error": "content_length must be a number."})
    if content_length <= 0:
        return respond(400, {"error": "content_length must be positive."})
    if content_length > limit:
        return respond(400, {"error": f"File too large. Max {limit} bytes ({limit // (1024*1024)} MB) per upload."})
    filename = (body.get("filename") or "").strip()
    if not filename:
        return respond(400, {"error": "filename required."})

    quota = storage_quota_bytes(tier)
    now = upload_reservations.now_epoch()
    try:
        outcome, key = _reserve(store, tenant_slug, site_id, filename, content_length, quota, now)
        if outcome == QUOTA_EXCEEDED:
            # Settle abandoned/short uploads first (best effort, bounded), then try once more.
            upload_reservations.sweep_best_effort(store, tenant_slug, limit=upload_reservations.SWEEP_LIMIT)
            now = upload_reservations.now_epoch()
            outcome, key = _reserve(store, tenant_slug, site_id, filename, content_length, quota, now)
    except StorageBusyError:
        return respond(503, {"error": "Storage is busy. Try again."})
    if outcome == QUOTA_EXCEEDED:
        return respond(413, {"error": f"Storage quota reached ({quota // (1024*1024)} MB). Delete media to free space."})
    if outcome == SITE_UNAVAILABLE:
        if store.peek_site(tenant_slug, site_id) is None:
            return respond(404, {"error": "Site not found."})
        return respond(409, {"error": SITE_DELETING})
    assert outcome == RESERVED, outcome

    s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1"))
    presigned = s3.generate_presigned_post(
        Bucket=S3_MEDIA_BUCKET, Key=key, Conditions=[["content-length-range", 0, content_length]],
        ExpiresIn=UPLOAD_URL_TTL_SECONDS,
    )
    return respond(200, {"url": presigned["url"], "method": "POST", "fields": presigned["fields"], "key": key})
