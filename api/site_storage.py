"""
SiteStoragePort — atomic versioned storage for compiled sites (docs/SPEC.md §3 Module 4).

Layout in s3://9host-sites:
  {tenant}/{site_id}/published/v{N}/...        immutable version (+ manifest.json)
  {tenant}/{site_id}/published/current/...     live copy served at /
  {tenant}/{site_id}/published/current.json    pointer {"version", "published_at", "manifest"}
  {tenant}/{site_id}/draft/...                 draft preview (no versioning)
  {tenant}/default/... + {tenant}/default.json first published site of a tenant (legacy)

HostMappingKVS (CloudFront KeyValueStore 9host-site-hosts-kvs, read by cf-site-content.js):
  "<lowercase hostname>" -> '{"tenant":"<tenant_slug>","site_id":"<site_id>"}'
  "__preview_jwt_secret__" -> sha256-derived draft-preview HS256 key (written by OpenTofu)

S3SiteStorageAdapter and InMemorySiteStorage share all logic and differ only in their
storage primitives, so tests of the in-memory adapter exercise the real flow.

Pruning current/ (JIN-468 / JIN-507): publish() and rollback() make current/ hold exactly the new
version's files. Order: write v{N}/ and copy to current/, write v{N}/manifest.json (publish), write
current.json, and only then delete the current/ keys that are not in the new version
(``_prune_current``). Any failure before that propagates and deletes nothing. The prune is
best-effort: a list or delete error is logged at ERROR and reported as ``prune_status`` in the
result; the publish still succeeds. It refuses (``refused``) when the new version has no
index.html or the IDs fail the edge's tenant/site regexes, and skips (``superseded``) when
current.json no longer holds this call's version or the caller's publish lease (``lease_check``)
was lost. Every prune writes one structured ``site_prune`` log line listing the keys it deleted:
that line is the restore record. Restore a pruned file by copying it back from an older v{M}/
(kept forever), or, within 7 days, by removing its S3 delete marker (admin action). Pruning never
touches v*/, draft/, current.json or the storage counter (which covers 9host-media only).
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import AbstractSet, Callable, Iterable, Protocol

import boto3
from botocore.exceptions import ClientError

from fonts.catalog import FONT_CATALOG_VERSION, font_file_path
from site_compiler import CompiledSiteBundle

S3_SITES_BUCKET = "9host-sites"
S3_MEDIA_BUCKET = "9host-media"
HTML_CACHE_CONTROL = "max-age=60, s-maxage=300"
ASSET_CACHE_CONTROL = "max-age=31536000, immutable"
DRAFT_CACHE_CONTROL = "no-cache, no-store, must-revalidate"
FONT_CONTENT_TYPE = "font/woff2"
FONT_CACHE_CONTROL = "public, max-age=31536000, immutable"

KVS_ARN_ENV = "SITE_HOSTS_KVS_ARN"
_KVS_CONFLICT_CODES = ("ConflictException", "PreconditionFailed")

logger = logging.getLogger(__name__)

# Same rules as infra/cf-site-content.js TENANT_RE / SITE_RE: the edge serves nothing else.
# Always fullmatch: a `$` anchor with .match would accept a trailing newline ("acme\n").
TENANT_ID_RE = re.compile(r"[a-z0-9_-]+")
SITE_ID_RE = re.compile(r"[a-zA-Z0-9_-]+")
DELETE_BATCH = 1000  # S3 delete_objects maximum
# Each site_prune log line stays under this many bytes (CloudWatch's event limit is 256 KB).
PRUNE_LOG_LINE_MAX = 200_000

PRUNE_OK, PRUNE_FAILED, PRUNE_REFUSED, PRUNE_SUPERSEDED = "ok", "failed", "refused", "superseded"

# ---------------------------------------------------------------------------
# HostMappingKVS — CloudFront KeyValueStore writes (ETag optimistic concurrency).
# All public functions are best-effort: they log and swallow failures so a KVS
# outage never fails a publish/domain operation that already succeeded, and they
# are a logged no-op when SITE_HOSTS_KVS_ARN is unset (local dev / tests).
# ---------------------------------------------------------------------------

_kvs_client = None


def _get_kvs_client():
    """Module-cached client. Tests replace this via monkeypatch.
    NOTE: the KVS data-plane API is SigV4A-signed -> needs awscrt (botocore[crt]) at runtime."""
    global _kvs_client
    if _kvs_client is None:
        _kvs_client = boto3.client("cloudfront-keyvaluestore", region_name="us-east-1")
    return _kvs_client


def normalize_hostname(hostname: str) -> str:
    """Lowercase, strip whitespace / port / trailing dot — matches cf-site-content.js lookup keys."""
    return (hostname or "").strip().lower().split(":")[0].rstrip(".")


def _kvs_write(key: str, value: str | None) -> bool:
    """PutKey (value given) or DeleteKey (value None) with the store's current ETag.
    Retries once on an ETag conflict. Returns False when KVS is not configured."""
    arn = (os.environ.get(KVS_ARN_ENV) or "").strip()
    if not arn:
        logger.info("%s unset; skipping KVS %s of %r", KVS_ARN_ENV, "put" if value is not None else "delete", key)
        return False
    client = _get_kvs_client()
    for attempt in range(2):
        etag = client.describe_key_value_store(KvsARN=arn)["ETag"]
        try:
            if value is not None:
                client.put_key(KvsARN=arn, Key=key, Value=value, IfMatch=etag)
            else:
                client.delete_key(KvsARN=arn, Key=key, IfMatch=etag)
            return True
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if value is None and code == "ResourceNotFoundException":
                return True  # key already absent — delete is idempotent
            if code in _KVS_CONFLICT_CODES and attempt == 0:
                continue  # another writer bumped the ETag; re-describe and retry once
            raise
    return False  # pragma: no cover


def put_host_mapping(hostname: str, tenant_slug: str, site_id: str) -> bool:
    """HostMappingKVS: lowercase hostname -> {"tenant", "site_id"} (SPEC §1B). Never raises.

    Returns True when the key was written (or KVS is not configured, so there is nothing to
    sync), False on incomplete input or a failed write so callers can retry later."""
    key = normalize_hostname(hostname)
    if not key or not tenant_slug or not site_id:
        logger.warning("put_host_mapping: missing hostname/tenant/site_id (%r, %r, %r)", hostname, tenant_slug, site_id)
        return False
    value = json.dumps({"tenant": tenant_slug, "site_id": site_id}, separators=(",", ":"))
    try:
        _kvs_write(key, value)
    except Exception:
        logger.exception("KVS put_host_mapping failed for %s -> %s/%s", key, tenant_slug, site_id)
        return False
    return True


def delete_host_mapping(hostname: str) -> bool:
    """Remove a hostname from HostMappingKVS. Idempotent; never raises.
    Returns False only when the delete failed (SEC-21: callers keep their row to retry)."""
    key = normalize_hostname(hostname)
    if not key:
        return True
    try:
        _kvs_write(key, None)
    except Exception:
        logger.exception("KVS delete_host_mapping failed for %s", key)
        return False
    return True


def list_host_mappings() -> list[dict]:
    """All HostMappingKVS routing entries as {"hostname", "tenant", "site_id"} (paginated ListKeys).
    Internal keys starting with "__" (e.g. the preview JWT secret) are never returned.
    Returns [] when SITE_HOSTS_KVS_ARN is unset."""
    arn = (os.environ.get(KVS_ARN_ENV) or "").strip()
    if not arn:
        return []
    client = _get_kvs_client()
    entries: list[dict] = []
    kwargs = {"KvsARN": arn}
    while True:
        resp = client.list_keys(**kwargs)
        for item in resp.get("Items", []):
            key = item.get("Key") or ""
            if not key or key.startswith("__"):
                continue
            try:
                value = json.loads(item.get("Value") or "")
            except ValueError:
                value = None
            value = value if isinstance(value, dict) else {}
            entries.append({"hostname": key, "tenant": value.get("tenant", ""), "site_id": value.get("site_id", "")})
        if not resp.get("NextToken"):
            return entries
        kwargs["NextToken"] = resp["NextToken"]


def _cache_control(path: str) -> str:
    # style.css changes in place on republish (fonts, site style), so it revalidates like HTML.
    if path.endswith((".html", ".xml", ".txt")) or path == "style.css":
        return HTML_CACHE_CONTROL
    return ASSET_CACHE_CONTROL


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def valid_site_ids(tenant_slug: str, site_id: str) -> bool:
    """True when both IDs match the edge's TENANT_RE / SITE_RE (so neither holds '/' or '..')."""
    return bool(TENANT_ID_RE.fullmatch(tenant_slug or "")) and bool(SITE_ID_RE.fullmatch(site_id or ""))


def current_prefix(tenant_slug: str, site_id: str) -> str:
    """The live copy's prefix. The trailing slash keeps site s1 from matching s10."""
    return f"{tenant_slug}/{site_id}/published/current/"


def classify_current_keys(cur: str, keys: Iterable[str], keep_paths: AbstractSet[str]) -> tuple[list[str], list[str]]:
    """Split keys listed under ``cur`` into (orphans, odd). An orphan's suffix after ``cur`` is not
    in ``keep_paths``. An odd key (not under ``cur``, containing '..', or with an empty suffix) is
    never an orphan: callers skip and report it."""
    orphans, odd = [], []
    for key in keys:
        suffix = key[len(cur):] if key.startswith(cur) else ""
        if not suffix or ".." in key:
            odd.append(key)
        elif suffix not in keep_paths:
            orphans.append(key)
    return orphans, odd


_PRUNE_KEY_FIELDS = ("keys", "failed_keys", "skipped_keys")


def _compact_json(data) -> str:
    return json.dumps(data, separators=(",", ":"))  # ensure_ascii (default): len() is the byte size


def prune_log_lines(record: dict, limit: int | None = None) -> list[str]:
    """Serialize a ``site_prune`` record as JSON lines of at most ``limit`` (default PRUNE_LOG_LINE_MAX)
    bytes. A record that fits is one line. Otherwise its key lists are split, in order, over numbered
    lines (``part`` / ``parts``); every line repeats the other fields, with only its own share of keys."""
    limit = limit or PRUNE_LOG_LINE_MAX
    whole = _compact_json(record)
    if len(whole) <= limit:
        return [whole]
    empty = {f: [] for f in _PRUNE_KEY_FIELDS}
    base = len(_compact_json({**record, **empty, "part": 10**6, "parts": 10**6}))
    parts, part, size = [], {f: [] for f in _PRUNE_KEY_FIELDS}, base
    for field in _PRUNE_KEY_FIELDS:
        for key in record.get(field) or []:
            add = len(_compact_json(key)) + 1  # the quoted key plus its comma
            if size + add > limit and any(part.values()):
                parts.append(part)
                part, size = {f: [] for f in _PRUNE_KEY_FIELDS}, base
            part[field].append(key)
            size += add
    parts.append(part)
    return [_compact_json({**record, **p, "part": n, "parts": len(parts)}) for n, p in enumerate(parts, 1)]


class SiteStoragePort(Protocol):
    def publish(self, tenant_slug: str, site_id: str, bundle: CompiledSiteBundle, published_at: str,
                lease_check: Callable[[], bool] | None = None) -> dict: ...
    def publish_draft(self, tenant_slug: str, site_id: str, bundle: CompiledSiteBundle) -> dict: ...
    def rollback(self, tenant_slug: str, site_id: str, version: int, now: str | None = None,
                 lease_check: Callable[[], bool] | None = None) -> dict | None: ...
    def sync_host_mapping(self, tenant_slug: str, site_id: str, hostnames: list[str]) -> None: ...
    def remove_host_mapping(self, hostnames: list[str]) -> None: ...
    def delete_files(self, tenant_slug: str, site_id: str | None = None,
                     release: Callable[[int], None] | None = None,
                     skip_release_keys: AbstractSet[str] = frozenset()) -> int: ...


class FontStoragePort(Protocol):
    """Writes catalogue font copies to the media bucket (ADR-0004 §2.3). Publish injects it as
    ``fonts=``; tests pass an ``InMemorySiteStorage``."""

    def ensure_fonts(self, tenant_slug: str, files) -> int: ...


def default_storage() -> SiteStoragePort:
    """S3-backed port for handlers. Tests replace this via monkeypatch."""
    return S3SiteStorageAdapter(boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1")))


def media_storage() -> SiteStoragePort:
    """The 9host-media bucket (same {tenant}/{site}/ layout), for delete_files on site/tenant delete (SEC-28)."""
    return S3SiteStorageAdapter(boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1")), S3_MEDIA_BUCKET)


class _SiteStorageBase:
    # --- primitives (per backend) ---
    def _put(self, key: str, body: bytes, content_type: str, cache_control: str | None = None) -> None:
        raise NotImplementedError

    def _copy(self, src_key: str, dst_key: str, cache_control: str) -> None:
        raise NotImplementedError

    def _get(self, key: str) -> bytes | None:
        raise NotImplementedError

    def _exists(self, key: str) -> bool:
        raise NotImplementedError

    def _list_versions(self, published_prefix: str) -> list[int]:
        raise NotImplementedError

    def _delete_prefix(self, prefix: str, release: Callable[[int], None] | None = None,
                       skip_release_keys: AbstractSet[str] = frozenset()) -> int:
        """Delete every object under ``prefix``; return the count. ``release(bytes)`` is called after
        each delete batch with the size of the objects that batch actually removed, leaving out keys
        in ``skip_release_keys``."""
        raise NotImplementedError

    def _list_keys(self, prefix: str) -> list[str]:
        """Every key under ``prefix`` (paginated)."""
        raise NotImplementedError

    def _delete_keys(self, keys: list[str]) -> list[str]:
        """Delete ``keys`` in batches of at most DELETE_BATCH; return the keys that were not deleted
        (reported in ``Errors``, or in a batch whose call raised, and every batch after it)."""
        raise NotImplementedError

    # --- shared flow ---
    def _get_json(self, key: str) -> dict | None:
        raw = self._get(key)
        return json.loads(raw.decode()) if raw is not None else None

    def _put_json(self, key: str, data: dict) -> None:
        self._put(key, json.dumps(data).encode("utf-8"), "application/json")

    def next_version(self, tenant_slug: str, site_id: str) -> int:
        """max(existing v* folders, current.json) + 1 — never reuses a version after a rollback."""
        prefix = f"{tenant_slug}/{site_id}/published/"
        versions = list(self._list_versions(prefix))
        current = self._get_json(f"{prefix}current.json") or {}
        versions.append(int(current.get("version", 0) or 0))
        return max(versions) + 1

    def plan_prune(self, tenant_slug: str, site_id: str, keep_paths: AbstractSet[str]) -> dict:
        """Read-only: the current/ keys a publish of ``keep_paths`` would prune (``orphans``) and the
        odd keys it would skip (``odd``). ``refused`` is the reason it would not prune at all, else None."""
        if not valid_site_ids(tenant_slug, site_id):
            return {"orphans": [], "odd": [], "refused": "invalid tenant or site id"}
        cur = current_prefix(tenant_slug, site_id)
        orphans, odd = classify_current_keys(cur, self._list_keys(cur), keep_paths)
        refused = None if "index.html" in keep_paths else "no index.html in the new version"
        return {"orphans": [] if refused else orphans, "odd": odd, "refused": refused}

    def _prune_current(self, tenant_slug: str, site_id: str, keep_paths: AbstractSet[str],
                       expected_version: int, expected_published_at: str,
                       lease_check: Callable[[], bool] | None = None) -> dict:
        """Delete the current/ keys not in ``keep_paths``, after current.json already points at the
        new version. Best-effort: never raises. Returns {"prune_status", "pruned", "prune_failed"}
        (counts only; the keys go to one structured ``site_prune`` log line, the restore record)."""
        record = {"event": "site_prune", "tenant": tenant_slug, "site": site_id, "version": expected_version,
                  "status": PRUNE_OK, "count": 0, "keys": [], "failed_keys": [], "skipped_keys": []}

        def done(status: str, reason: str | None = None, level: int = logging.INFO) -> dict:
            record["status"] = status
            if reason:
                record["reason"] = reason
            # The restore record must reach CloudWatch, where the API logs at WARNING: any prune that
            # deleted or failed to delete a key logs at WARNING or above (only a no-op may be INFO).
            if record["keys"] or record["failed_keys"]:
                level = max(level, logging.WARNING)
            for line in prune_log_lines(record):
                logger.log(level, "site_prune %s", line)
            return {"prune_status": status, "pruned": record["count"], "prune_failed": len(record["failed_keys"])}

        if not valid_site_ids(tenant_slug, site_id):
            return done(PRUNE_REFUSED, "invalid tenant or site id", logging.ERROR)
        if "index.html" not in keep_paths:
            return done(PRUNE_REFUSED, "no index.html in the new version", logging.ERROR)
        cur = current_prefix(tenant_slug, site_id)
        try:
            orphans, odd = classify_current_keys(cur, self._list_keys(cur), keep_paths)
            record["skipped_keys"] = odd
            if not orphans:
                return done(PRUNE_OK, level=logging.WARNING if odd else logging.INFO)
            if lease_check is not None and not lease_check():
                return done(PRUNE_SUPERSEDED, "publish lease lost", logging.WARNING)
            pointer = self._get_json(f"{tenant_slug}/{site_id}/published/current.json") or {}
            if (pointer.get("version") != expected_version
                    or pointer.get("published_at") != expected_published_at):
                return done(PRUNE_SUPERSEDED, "current.json changed", logging.WARNING)
            failed = self._delete_keys(orphans)
        except Exception as e:  # best-effort: the publish already succeeded
            logger.exception("site_prune failed for %s/%s v%s", tenant_slug, site_id, expected_version)
            return done(PRUNE_FAILED, f"{type(e).__name__}: {e}", logging.ERROR)
        failed_set = set(failed)
        record["keys"] = [k for k in orphans if k not in failed_set]
        record["count"] = len(record["keys"])
        record["failed_keys"] = [k for k in orphans if k in failed_set]
        if failed:
            return done(PRUNE_FAILED, "delete_objects errors", logging.ERROR)
        return done(PRUNE_OK, level=logging.WARNING if odd else logging.INFO)

    def publish(self, tenant_slug: str, site_id: str, bundle: CompiledSiteBundle, published_at: str,
                lease_check: Callable[[], bool] | None = None) -> dict:
        """Write v{N}/ (+ copy to current/), v{N}/manifest.json and current.json, then prune current/
        to the bundle's files. ``lease_check()`` (the caller's publish lease) is re-checked just before
        the prune deletes anything. A failure before the prune propagates with nothing deleted."""
        prefix = f"{tenant_slug}/{site_id}/published/"
        version = self.next_version(tenant_slug, site_id)
        v_prefix = f"{prefix}v{version}/"
        is_default = not self._exists(f"{tenant_slug}/default.json")

        for path, body in bundle.files.items():
            cache = _cache_control(path)
            self._put(f"{v_prefix}{path}", body, bundle.content_types[path], cache)
            self._copy(f"{v_prefix}{path}", f"{prefix}current/{path}", cache)
            if is_default:
                self._copy(f"{v_prefix}{path}", f"{tenant_slug}/default/{path}", cache)

        self._put_json(f"{v_prefix}manifest.json", {
            "version": version,
            "published_at": published_at,
            "files": bundle.manifest.get("files", []),
        })
        self._put_json(f"{prefix}current.json", {
            "version": version,
            "published_at": published_at,
            "manifest": f"v{version}/manifest.json",
        })
        if is_default:
            self._put_json(f"{tenant_slug}/default.json", {"site_id": site_id, "published_at": published_at})

        prune = self._prune_current(tenant_slug, site_id, set(bundle.files), version, published_at, lease_check)
        return {
            "version": version,
            "published_at": published_at,
            "files_count": len(bundle.files),
            "is_default": is_default,
            **prune,
        }

    def publish_draft(self, tenant_slug: str, site_id: str, bundle: CompiledSiteBundle) -> dict:
        draft_prefix = f"{tenant_slug}/{site_id}/draft/"
        for path, body in bundle.files.items():
            self._put(f"{draft_prefix}{path}", body, bundle.content_types[path], DRAFT_CACHE_CONTROL)
        return {"files_count": len(bundle.files)}

    def rollback(self, tenant_slug: str, site_id: str, version: int, now: str | None = None,
                 lease_check: Callable[[], bool] | None = None) -> dict | None:
        """Copy v{N}/ to current/, repoint current.json, then prune current/ to v{N}'s manifest paths.
        Returns None if v{N} doesn't exist."""
        prefix = f"{tenant_slug}/{site_id}/published/"
        v_prefix = f"{prefix}v{version}/"
        manifest = self._get_json(f"{v_prefix}manifest.json")
        if not manifest or not manifest.get("files"):
            return None
        keep_paths = set()
        for entry in manifest["files"]:
            path = entry.get("path", "")
            if path:
                self._copy(f"{v_prefix}{path}", f"{prefix}current/{path}", _cache_control(path))
                keep_paths.add(path)
        now = now or _now()
        published_at = manifest.get("published_at", now)
        self._put_json(f"{prefix}current.json", {
            "version": version,
            "published_at": published_at,
            "manifest": f"v{version}/manifest.json",
        })
        prune = self._prune_current(tenant_slug, site_id, keep_paths, version, published_at, lease_check)
        return {"version": version, "rolled_back_at": now, **prune}

    def sync_host_mapping(self, tenant_slug: str, site_id: str, hostnames: list[str]) -> None:
        """HostMappingKVS: map every hostname to {tenant, site_id}. Best-effort (never raises)."""
        for hostname in hostnames:
            put_host_mapping(hostname, tenant_slug, site_id)

    def remove_host_mapping(self, hostnames: list[str]) -> None:
        """Drop hostnames from HostMappingKVS (site deleted / slug changed / domain removed)."""
        for hostname in hostnames:
            delete_host_mapping(hostname)

    def delete_files(self, tenant_slug: str, site_id: str | None = None,
                     release: Callable[[int], None] | None = None,
                     skip_release_keys: AbstractSet[str] = frozenset()) -> int:
        """Delete every object under {tenant}/{site_id}/ (site delete) or {tenant}/ (tenant
        delete, incl. the legacy default/ copy). Returns the number of objects removed.

        JIN-288: ``release(bytes)`` is called once per delete batch (<= 1000 keys), right after that
        batch, with the total size of the keys it actually deleted (keys S3 reported in ``Errors``
        are excluded). Site delete passes a callback that lowers the tenant's storage counter, so a
        Lambda timeout or a partial failure leaves the counter matching what is gone, and a retry
        releases only what remains. Residual: two overlapping deletes of the same prefix can both
        list a key before either deletes it (a versioned bucket's delete_objects succeeds on a key
        that is already gone), so up to one batch can be released twice; the counter's clamp at 0
        stops it going negative and scripts/reconcile_storage_bytes.py corrects it.

        JIN-297: keys in ``skip_release_keys`` (keys with an upload reservation row, whose share of the
        counter is the row's ``charged_bytes`` and is settled through the row) are deleted but never
        released by size; every other key keeps the per-batch semantics above."""
        if not tenant_slug or "/" in tenant_slug or (site_id is not None and (not site_id or "/" in site_id)):
            raise ValueError("tenant_slug and site_id must be non-empty path segments")
        return self._delete_prefix(f"{tenant_slug}/{site_id}/" if site_id else f"{tenant_slug}/", release,
                                   skip_release_keys)

    def ensure_fonts(self, tenant_slug: str, files) -> int:
        """Copy catalogue woff2 files from the Lambda package to {tenant}/_fonts/{version}/{file}
        (media bucket; ADR-0004 §2.3), writing only files that are missing. Objects are immutable
        under a versioned path, so a spurious rewrite after a failed HeadObject is harmless.
        Never deleted on their own: tenant delete removes them with the {tenant}/ prefix.
        Returns the number of files written."""
        if not tenant_slug or "/" in tenant_slug:
            raise ValueError("tenant_slug must be a non-empty path segment")
        paths = [(name, font_file_path(name)) for name in files]  # ValueError on non-catalogue names
        written = 0
        for name, path in paths:
            key = f"{tenant_slug}/_fonts/{FONT_CATALOG_VERSION}/{name}"
            if self._exists(key):
                continue
            with open(path, "rb") as f:
                self._put(key, f.read(), FONT_CONTENT_TYPE, FONT_CACHE_CONTROL)
            written += 1
        return written


class S3SiteStorageAdapter(_SiteStorageBase):
    LIST_PAGE_SIZE = 1000  # list_objects_v2 page = one delete_objects batch (S3 max 1000 keys)

    def __init__(self, s3_client, bucket: str = S3_SITES_BUCKET):
        self.s3 = s3_client
        self.bucket = bucket

    def _put(self, key, body, content_type, cache_control=None):
        kwargs = {"Bucket": self.bucket, "Key": key, "Body": body, "ContentType": content_type}
        if cache_control:
            kwargs["CacheControl"] = cache_control
        self.s3.put_object(**kwargs)

    def _copy(self, src_key, dst_key, cache_control):
        self.s3.copy_object(
            Bucket=self.bucket,
            CopySource={"Bucket": self.bucket, "Key": src_key},
            Key=dst_key,
            CacheControl=cache_control,
        )

    def _get(self, key):
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                return None
            raise

    def _exists(self, key):
        # Legacy semantics: any HeadObject failure (404, or 403 without ListBucket) => absent.
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def _list_versions(self, published_prefix):
        versions = []
        paginator = self.s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=published_prefix, Delimiter="/"):
            for cp in page.get("CommonPrefixes", []):
                name = cp["Prefix"].rstrip("/").split("/")[-1]
                if name.startswith("v") and name[1:].isdigit():
                    versions.append(int(name[1:]))
        return versions

    def _list_keys(self, prefix):
        keys = []
        paginator = self.s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix,
                                       PaginationConfig={"PageSize": self.LIST_PAGE_SIZE}):
            keys.extend(obj["Key"] for obj in page.get("Contents", []))
        return keys

    def _delete_keys(self, keys):
        failed: list[str] = []
        batches = [keys[i:i + DELETE_BATCH] for i in range(0, len(keys), DELETE_BATCH)]
        for n, batch in enumerate(batches):
            try:
                resp = self.s3.delete_objects(
                    Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in batch], "Quiet": True},
                )
            except Exception:
                logger.exception("delete_objects raised; %d key(s) left undeleted", sum(map(len, batches[n:])))
                for rest in batches[n:]:
                    failed.extend(rest)
                return failed
            failed.extend(e.get("Key") for e in resp.get("Errors") or [] if e.get("Key"))
        return failed

    def _delete_prefix(self, prefix, release=None, skip_release_keys=frozenset()):
        deleted = 0
        paginator = self.s3.get_paginator("list_objects_v2")
        pages = paginator.paginate(Bucket=self.bucket, Prefix=prefix, PaginationConfig={"PageSize": self.LIST_PAGE_SIZE})
        for page in pages:  # <= 1000 keys per page
            sizes = {obj["Key"]: int(obj.get("Size") or 0) for obj in page.get("Contents", [])}
            if not sizes:
                continue
            resp = self.s3.delete_objects(
                Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in sizes], "Quiet": True},
            )
            errors = resp.get("Errors") or []
            failed = {e.get("Key") for e in errors}
            done = [k for k in sizes if k not in failed]
            deleted += len(done)
            freed = sum(sizes[k] for k in done if k not in skip_release_keys)
            if release is not None and freed > 0:
                release(freed)  # per batch, before raising: these bytes are gone either way
            if errors:
                raise RuntimeError(f"S3 delete_objects failed under {prefix}: {errors[:3]}")
        return deleted


class InMemorySiteStorage(_SiteStorageBase):
    """Dict-backed storage for tests: objects[key] = (body, content_type, cache_control)."""

    def __init__(self):
        self.objects: dict[str, tuple[bytes, str, str | None]] = {}
        self.host_mappings: list[tuple[str, str, list[str]]] = []
        self.removed_host_mappings: list[str] = []

    def _put(self, key, body, content_type, cache_control=None):
        self.objects[key] = (body, content_type, cache_control)

    def _copy(self, src_key, dst_key, cache_control):
        body, ctype, _ = self.objects[src_key]
        self.objects[dst_key] = (body, ctype, cache_control)

    def _get(self, key):
        obj = self.objects.get(key)
        return obj[0] if obj else None

    def _exists(self, key):
        return key in self.objects

    def _list_versions(self, published_prefix):
        versions = set()
        for key in self.objects:
            if key.startswith(published_prefix):
                name = key[len(published_prefix):].split("/", 1)[0]
                if "/" in key[len(published_prefix):] and name.startswith("v") and name[1:].isdigit():
                    versions.add(int(name[1:]))
        return sorted(versions)

    def _list_keys(self, prefix):
        return sorted(k for k in self.objects if k.startswith(prefix))

    def _delete_keys(self, keys):
        for key in keys:
            self.objects.pop(key, None)
        return []

    def _delete_prefix(self, prefix, release=None, skip_release_keys=frozenset()):
        keys = [k for k in self.objects if k.startswith(prefix)]
        freed = sum(len(self.objects[k][0]) for k in keys if k not in skip_release_keys)
        for key in keys:
            del self.objects[key]
        if release is not None and freed > 0:
            release(freed)  # one batch: every key is deleted at once
        return len(keys)

    def sync_host_mapping(self, tenant_slug, site_id, hostnames):
        self.host_mappings.append((tenant_slug, site_id, list(hostnames)))

    def remove_host_mapping(self, hostnames):
        self.removed_host_mappings.extend(hostnames)

    def read(self, key: str) -> str | None:
        body = self._get(key)
        return body.decode("utf-8") if body is not None else None
