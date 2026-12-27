"""
Content CRUD API (Task 1.95) — GET/POST/PUT/DELETE
/api/tenant/sites/{site_id}/{pages|posts|events|media}[/{id}] and GET .../media/{id}/url.

Reads require tenant membership; writes require admin/manager or a custom role with
the 'sites' permission (T-15; an impersonating
superadmin is "admin", Bug #5). All rows go through TenantStore. Bytes are reserved when the upload
URL is issued (SEC-09, upload_handler), not when the media row is created.

JIN-297 media storage accounting (upload_reservations.py has the invariant):
- POST media HEADs the object (404: "not found"; any other S3 error is a 500, never "absent"), refuses
  a second MEDIA row for an ``s3_key`` (409, a UX guard: the check is not atomic), and, if the key has a
  reservation row, settles its charge to the object's actual size (row and counter in one transaction,
  JIN-330). Inside the upload window (JIN-311) a lower size is left to the sweep (``DEFERRED_TO_SWEEP``):
  the URL may be replayed. With no row (legacy uploads) the counter is unchanged. A busy or ambiguous
  settle still answers 201 (JIN-330 D4d): the row stays as it is until the sweep; a late lander's row
  (pass 1 already ran) is made due for pass 1 again, best effort.
- DELETE media (JIN-313 order: every check before anything irreversible): with no reservation row it
  first HEADs the key and adopts it (``upload_reservations.adopt_key``, HEAD size, only on a 200), in one
  transaction with the site-lease check: a site delete in progress (or done) answers 409 and a busy store
  503, both with nothing changed. Then it claims the MEDIA row (conditional delete: a caller that loses
  releases nothing), then deletes the object. Only if the S3 delete succeeded is the key's charge released
  (otherwise the object stays and stays counted). With a reservation row it releases exactly
  ``charged_bytes``, never the HEAD size, and inside the upload window not at all (the sweep's pass 1
  does). Adopted keys release through their row, so concurrent deletes of duplicate MEDIA rows for one key
  release it once (JIN-311), and a delete racing a site delete never releases it twice (JIN-313 N1).
  JIN-330 D4c: a busy or ambiguous release at that last step still answers 204; the row stays charged
  and is made due for the next sweep's pass 1 (best effort), which charges the deleted key 0.
- Media POST/DELETE return 409 while the site's delete lease is held (advisory).

Page PUT takes an optional ``if_updated_at`` (T-55b): when set, the write is a conditional put on
the stored ``updated_at`` and a mismatch returns 409 ``code: "conflict"`` with the current page.

Pages (T-56, page_manager): POST/PUT take an optional ``seo`` (an object replaces it, ``null`` or an
empty object removes it); responses carry ``seo`` and a demoted ``_home``'s ``public_path`` when set. A
new page can't take a demoted ``_home``'s public path. Deleting a page drops it from the site's
``page_order`` and clears ``home_page`` when it named it.

A successful POST or PUT also bumps the site's ``updated_at`` (JIN-264), at most once per 60s per site
(``TenantStore.touch_site``). A successful DELETE always bumps it (JIN-485, ``TenantStore.bump_site``): a
deleted row leaves no ``updated_at`` of its own, so without the bump a delete within 60s of a publish would
not show as an unpublished change. Both are best-effort: a failed bump is logged and never changes the response.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

from blocks import DocValidationError, RenderContext, legacy_doc, normalize_own_links, render_doc, validate_doc
from html_sanitizer import sanitize_html
from media_urls import strip_presigned_in_item, strip_presigned_in_value
from middleware import validate_content_status, validate_slug_format
from page_manager import public_page_paths, public_slug, validate_seo
from publish_handler import _collect_content
from request_context import RequestContext, respond
from reserved_slugs import HOME_PAGE_PATH, RESERVED_PAGE_PATHS
import upload_reservations
from tenant_store import (
    AMBIGUOUS_WRITE_ERRORS, SITE_UNAVAILABLE, DynamoDBTenantStore, StaleWriteError, StorageBusyError, site_delete_leased,
)
from upload_reservations import DEFERRED_TO_SWEEP, GAVE_UP, NO_ROW, adopt_key, head_size, settle_charge

S3_MEDIA_BUCKET = "9host-media"
CONTENT_ROLES = ("admin", "manager")

RESERVED_POST_SLUGS = RESERVED_PAGE_PATHS

_STAMPS = ("status", "published_at", "created_at", "updated_at")
# url segment -> (content type, singular key, label, response fields, updatable fields)
ENTITIES = {
    "pages": ("PAGE", "page", "Page", ("path", "title", "body") + _STAMPS, ("title", "body", "status")),
    "posts": ("POST", "post", "Post", ("id", "slug", "title", "body") + _STAMPS, ("title", "body", "status")),
    "events": (
        "EVENT", "event", "Event", ("id", "title", "event_date", "venue", "location") + _STAMPS,
        ("title", "event_date", "venue", "location", "status"),
    ),
    "media": (
        "MEDIA", "media", "Media", ("id", "s3_key", "caption", "sort_order", "in_gallery") + _STAMPS,
        ("caption", "sort_order", "status", "in_gallery"),
    ),
}
_DEFAULTS = {"status": "DRAFT", "published_at": None, "sort_order": None, "in_gallery": True}
PAGE_EXTRAS = ("seo", "public_path")  # T-56: only in page responses when set

# Free-text fields (T-59a F-4) -> cap in characters (None: no cap). One check for POST and PUT: a
# non-string is a 400 with a ``path``, ``null`` stores "".
TEXT_CAPS = {"title": 200, "body": None, "caption": 500, "venue": 200, "location": 200, "event_date": 40}
_CREATE_TEXT = {
    "pages": ("title", "body"), "posts": ("title", "body"),
    "events": ("title", "event_date", "venue", "location"), "media": ("caption",),
}
_CREATE_KEYS = {"pages": ("path",), "posts": ("slug",), "events": (), "media": ("s3_key",)}
SITE_TOUCH_INTERVAL_S = 60  # JIN-264: at most one site updated_at bump per site per minute
# JIN-561: presigned media URLs are stored as the stable /media/{s3_key} URL (never the CDN base from
# the env: stored content must not depend on it; the render path maps /media/ to the live base).
STORED_MEDIA_BASE = "/media/"

logger = logging.getLogger(__name__)


def _out(item: dict, fields: tuple[str, ...]) -> dict:
    return {f: item.get(f, _DEFAULTS.get(f, "")) for f in fields}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text_field(field: str, value) -> str:
    """A ``TEXT_CAPS`` field from a request body: "" for ``null``; DocValidationError (path = field)
    for a non-string or a value over its cap."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DocValidationError(field, "must be a string")
    cap = TEXT_CAPS[field]
    if cap is not None and len(value) > cap:
        raise DocValidationError(field, f"longer than {cap} characters")
    return value


def _key_field(body: dict, field: str) -> str:
    """``path`` / ``slug`` / ``s3_key``, stripped; "" when missing or ``null``; DocValidationError for a
    non-string (``.strip()`` on it used to raise, a 500)."""
    value = body.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DocValidationError(field, "must be a string")
    return value.strip()


def _gallery_flag(value) -> bool:
    """MEDIA ``in_gallery`` (JIN-550): a strict bool, ``null`` meaning true. DocValidationError (path
    ``in_gallery``) for anything else, ``"false"`` and ``0`` included."""
    if value is None:
        return True
    if not isinstance(value, bool):
        raise DocValidationError("in_gallery", "must be a boolean")
    return value


def _set_gallery_flag(item: dict, shown: bool) -> None:
    """Stored only when false: true removes the key, so a reset row equals a never-touched one."""
    if shown:
        item.pop("in_gallery", None)
    else:
        item["in_gallery"] = False


def _apply_fields(item: dict, body: dict, fields: tuple[str, ...]) -> None:
    """Apply body fields with status normalization (Task 1.145). Text fields go through
    ``_text_field`` (DocValidationError on a bad value)."""
    for field in fields:
        if field not in body:
            continue
        val = body[field]
        if field == "status":
            item["status"] = validate_content_status(val)
            if item["status"] == "PUBLISHED" and not item.get("published_at"):
                item["published_at"] = _now()
        elif field == "sort_order":
            try:
                item["sort_order"] = int(val) if val is not None else None
            except (TypeError, ValueError):
                pass
        elif field == "in_gallery":
            _set_gallery_flag(item, _gallery_flag(val))
        else:
            item[field] = _text_field(field, val)


def _page_summary(item: dict) -> dict:
    """Page list entry: the standard fields plus ``seo`` / ``public_path`` when set (T-56)."""
    out = _out(item, ENTITIES["pages"][3])
    out.update({k: item[k] for k in PAGE_EXTRAS if item.get(k)})
    return out


def _page_out(item: dict) -> dict:
    """Page response: the list entry plus the parsed block ``doc`` when present."""
    out = _page_summary(item)
    if item.get("doc"):
        try:
            out["doc"] = json.loads(item["doc"])
        except (TypeError, ValueError):
            pass
    return out


def _page_conflict(current: dict) -> dict:
    """409 for a stale ``if_updated_at``, carrying the page as stored now (T-55b)."""
    return respond(409, {"error": "Page was changed elsewhere.", "code": "conflict", "page": _page_out(current)})


def _own_hosts(store, tenant_slug: str, site_id: str) -> set[str]:
    """The site's own hostnames: {site_slug}.{each DOMAINS entry} + its custom domains."""
    site = store.get_site(tenant_slug, site_id) or {}
    slug = (site.get("slug") or "").strip().lower()
    domains = [d.strip().lower() for d in (os.environ.get("DOMAINS") or "echo9.net").split(",") if d.strip()]
    hosts = {f"{slug}.{d}" for d in domains} if slug else set()
    from custom_domain_handler import domain_hosts

    hosts.update(h.lower() for r in store.list_domains(tenant_slug)
                 if r.get("site_id") == site_id and r.get("sk", "").startswith("DOMAIN#") for h in domain_hosts(r))
    return hosts


def _apply_doc(store, tenant_slug: str, site_id: str, item: dict, raw_doc, explicit_title: bool) -> dict | None:
    """Validate/sanitize/normalize a page ``doc``, store it compactly and dual-write ``body``
    (ADR-0003 §3-4). Returns an error response or None."""
    try:
        doc = validate_doc(raw_doc)
    except DocValidationError as e:
        return respond(400, {"error": e.message, "path": e.path})
    page_paths = public_page_paths(store.list_content(tenant_slug, site_id, "PAGE")) | {item["path"]}
    doc = normalize_own_links(doc, _own_hosts(store, tenant_slug, site_id), page_paths)
    doc = strip_presigned_in_value(doc, tenant_slug, site_id, STORED_MEDIA_BASE)  # JIN-561, before the dual-write
    item["doc"] = json.dumps(doc, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
    content = _collect_content(store.table, tenant_slug, site_id, published_only=True)
    rctx = RenderContext.build(tenant_slug=tenant_slug, site_id=site_id, **content)
    item["body"] = render_doc(doc, rctx)
    if not explicit_title and doc["root"]["props"]["title"]:
        item["title"] = doc["root"]["props"]["title"]
    return None


def _strip_presigned(tenant_slug: str, site_id: str, item: dict) -> None:
    """JIN-561: a POST / PAGE row's ``body`` and a PAGE ``doc`` never store a presigned S3 URL. Own-site
    media becomes the stable ``/media/{s3_key}`` URL; any other signed URL loses its query. The doc
    is parsed, walked and re-serialized (media_urls.strip_presigned_in_doc_json), never regex-edited.
    Runs on every page / post write, so saving any field also cleans content stored before JIN-561."""
    strip_presigned_in_item(item, tenant_slug, site_id, STORED_MEDIA_BASE)


def _apply_seo(store, tenant_slug: str, site_id: str, item: dict, body: dict) -> dict | None:
    """Apply a page POST/PUT body's ``seo`` to ``item`` (T-56): validated, or removed when ``null`` or
    empty. Returns a 400 response or None. The media list is read only when an image is sent."""
    if "seo" not in body:
        return None
    raw = body["seo"]
    wants_media = isinstance(raw, dict) and raw.get("image") is not None
    media_ids = {m.get("id") for m in store.list_content(tenant_slug, site_id, "MEDIA")} if wants_media else set()
    try:
        seo = validate_seo(raw, media_ids)
    except DocValidationError as e:
        return respond(400, {"error": e.message, "path": e.path})
    if seo:
        item["seo"] = seo
    else:
        item.pop("seo", None)
    return None


def _touch_site(store, tenant_slug: str, site: dict, now: str, force: bool = False) -> None:
    """Bump the site's ``updated_at`` after a successful content write (JIN-264), throttled to once per
    ``SITE_TOUCH_INTERVAL_S`` per site. ``force`` (a DELETE, JIN-485) skips the throttle and always writes
    a stamp newer than the stored one. Best-effort: any error is logged and swallowed."""
    try:
        if force:
            store.bump_site(tenant_slug, site["id"], now)  # False (site gone) is expected
            return
        threshold = (datetime.fromisoformat(now) - timedelta(seconds=SITE_TOUCH_INTERVAL_S)).isoformat()
        if (site.get("updated_at") or "") >= threshold:
            return  # bumped recently: skip the store call
        store.touch_site(tenant_slug, site["id"], now, SITE_TOUCH_INTERVAL_S)  # False (throttled/gone) is expected
    except Exception:
        logger.warning("site updated_at bump failed tenant=%s site=%s", tenant_slug, site.get("id"))


def _forget_page(store, tenant_slug: str, site_id: str, path: str) -> None:
    """After a page delete (T-56): drop it from the site's ``page_order`` and clear ``home_page`` if it
    named it, so the page manager never shows a deleted page. Render ignores both anyway. Leaves
    ``updated_at`` as read (``put_site`` writes it back unchanged): the handler's ``bump_site`` after it
    stamps the delete (JIN-485)."""
    site = store.get_site(tenant_slug, site_id) or {}
    order = site.get("page_order")
    in_order = isinstance(order, list) and path in order
    if not in_order and site.get("home_page") != path:
        return
    site = dict(site)
    if in_order:
        site["page_order"] = [p for p in order if p != path]
    if site.get("home_page") == path:
        site.pop("home_page")
    store.put_site(tenant_slug, site)


def _validate_slug(value: str, field: str, reserved: frozenset) -> str | None:
    err = validate_slug_format(value, field)
    if err:
        return err
    return f"Reserved {field}: {value}" if value in reserved else None


def _new_item(store, tenant_slug: str, site_id: str, entity: str, body: dict, s3,
              site: dict | None = None) -> tuple[dict | None, dict | None]:
    """Build a new content row for POST. Returns (item, None) or (None, error response)."""
    try:
        texts = {f: _text_field(f, body.get(f)) for f in _CREATE_TEXT[entity]}
        keys = {f: _key_field(body, f) for f in _CREATE_KEYS[entity]}
        shown = _gallery_flag(body.get("in_gallery")) if entity == "media" else True  # before the S3 HEAD
    except DocValidationError as e:
        return None, respond(400, {"error": e.message, "path": e.path})
    now = _now()
    item = {"status": validate_content_status(body.get("status")), "created_at": now, "updated_at": now}
    if item["status"] == "PUBLISHED":
        item["published_at"] = now

    if entity == "pages":
        path = keys["path"].lower()
        has_doc = body.get("doc") is not None
        err = None if (path == HOME_PAGE_PATH and has_doc) else _validate_slug(path, "path", RESERVED_PAGE_PATHS)
        if err:
            return None, respond(400, {"error": err})
        if store.get_content(tenant_slug, site_id, "PAGE", path):
            return None, respond(409, {"error": "Page path already exists."})
        stored_home = store.get_content(tenant_slug, site_id, "PAGE", HOME_PAGE_PATH) if path != HOME_PAGE_PATH else None
        if stored_home and stored_home.get("public_path") == path:  # a demoted _home is served there (T-56)
            return None, respond(409, {"error": "Page path already exists."})
        item.update(path=path, title=texts["title"], body=texts["body"])
        if has_doc:
            err = _apply_doc(store, tenant_slug, site_id, item, body["doc"], "title" in body)
            if err:
                return None, err
        err = _apply_seo(store, tenant_slug, site_id, item, body)
        if err:
            return None, err
        site = site or {}
        if path == HOME_PAGE_PATH and site.get("editor") == "blocks" and site.get("home_page"):
            # Another page is already home, so this _home is created demoted: give it its slug now.
            taken = {p.get("path") for p in store.list_content(tenant_slug, site_id, "PAGE")}
            item["public_path"] = public_slug(item.get("title") or "", taken)
    elif entity == "posts":
        slug = keys["slug"].lower() or str(uuid.uuid4())[:8]
        err = _validate_slug(slug, "slug", RESERVED_POST_SLUGS)
        if err:
            return None, respond(400, {"error": err})
        item.update(id=str(uuid.uuid4()), slug=slug, title=texts["title"],
                    body=sanitize_html(texts["body"]))  # sanitize-on-save (ADR-0003 §3)
    elif entity == "events":
        item.update(id=str(uuid.uuid4()), **texts)
    else:  # media
        s3_key = keys["s3_key"]
        if not s3_key:
            return None, respond(400, {"error": "s3_key is required. Upload via POST /upload-url first."})
        if not s3_key.startswith(f"{tenant_slug}/{site_id}/"):
            return None, respond(400, {"error": "s3_key must start with {tenant}/{site_id}/."})
        size = head_size(s3, s3_key)  # a non-404 error raises (500), never "not found"
        if size is None:
            return None, respond(404, {"error": "S3 object not found. Upload via POST /upload-url first."})
        if any(m.get("s3_key") == s3_key for m in store.list_content(tenant_slug, site_id, "MEDIA")):
            return None, respond(409, {"error": "Media for this s3_key already exists."})
        item.update(id=str(uuid.uuid4()), s3_key=s3_key, caption=texts["caption"], size_bytes=int(size))
        _apply_fields(item, body, ("sort_order",))
        _set_gallery_flag(item, shown)
    return item, None


def _settle_created_media(store, tenant_slug: str, item: dict) -> None:
    """JIN-297: a new MEDIA row's key with a reservation row is charged its actual size (the row and the
    counter in one transaction, JIN-330); no row: no counter change. A crash here leaves the reservation
    charged; the sweep settles it. JIN-311: inside the upload window a lower size is DEFERRED_TO_SWEEP (a
    replay may still land).

    JIN-330 D4d: the MEDIA row already exists, so a busy store (StorageBusyError: nothing written), an
    ambiguous settle (row and counter agree either way) or any other error (JIN-352, e.g. throttling; the
    transaction is atomic) is logged, not answered as 5xx (a retry would get 409). If pass 1 has not run the row is already due. If it has (a late lander: pass 1 saw no object and
    charged 0, then the object landed), the row would wait for pass 2, about a day; so, best effort, it is
    made due for pass 1 again (``_requeue_created_media``), which then charges the object's size. Residual:
    if that fallback also fails, the late lander stays uncounted until pass 2 (``expires_at + 24 h``),
    bounded and with no permanent drift."""
    s3_key, size = item.get("s3_key") or "", int(item.get("size_bytes") or 0)
    if not s3_key:
        return
    try:
        settle_charge(store, tenant_slug, s3_key, size)  # NO_ROW (legacy) / GAVE_UP / DEFERRED: nothing to do
    except StorageBusyError:
        logger.warning("media create settle busy tenant=%s key=%s size=%s; left to the sweep", tenant_slug, s3_key, size)
        _requeue_created_media(store, tenant_slug, s3_key, size)
    except AMBIGUOUS_WRITE_ERRORS as e:
        logger.error("media create settle outcome unknown tenant=%s key=%s size=%s (%s); left to the sweep",
                     tenant_slug, s3_key, size, type(e).__name__)
        _requeue_created_media(store, tenant_slug, s3_key, size)
    except Exception as e:  # JIN-352: e.g. throttling; the MEDIA row exists, so still 201 (the transaction is atomic)
        logger.error("media create settle failed tenant=%s key=%s size=%s (%s); left to the sweep",
                     tenant_slug, s3_key, size, _error_label(e))
        _requeue_created_media(store, tenant_slug, s3_key, size)


def _error_label(e: Exception) -> str:
    """For a log line: the exception type, plus the AWS error code of a ClientError (no message text)."""
    code = (getattr(e, "response", None) or {}).get("Error", {}).get("Code") if isinstance(e, ClientError) else None
    return f"{type(e).__name__} {code}" if code else type(e).__name__


def _requeue_created_media(store, tenant_slug: str, s3_key: str, size: int) -> None:
    """JIN-330 D4d, best effort: after a busy or ambiguous media-create settle, read the row and, only when
    pass 1 already ran and the charge still differs from the object's size (a late lander), make it due for
    pass 1 again (``_make_row_due``, conditional on that charge). A row with ``pass1_done`` false is already
    due (and its sweep backoff is left alone); a settle that did commit reads ``charged == size`` and is
    skipped, and one that commits between the read and the write fails the condition. Any failure is logged
    and ignored: the create still answers 201."""
    try:
        row = store.get_upload_reservation(tenant_slug, s3_key)
    except Exception as e:
        logger.warning("media create fallback read failed tenant=%s key=%s (%s); left to pass 2",
                       tenant_slug, s3_key, type(e).__name__)
        return
    if row is None or not row.get("pass1_done") or int(row["charged_bytes"]) == int(size):
        return
    _make_row_due(store, tenant_slug, s3_key, int(row["charged_bytes"]), "media create")


def _requeue_deleted_media(store, tenant_slug: str, s3_key: str) -> None:
    """JIN-330 D4c (JIN-352), best effort: after a media-delete release that was busy, ambiguous or failed,
    re-read the row (strongly consistent) and, when it still exists with a charge above 0, make it due for
    pass 1 (``_make_row_due``, conditional on that *current* charge). The charge from the delete's first read
    is not used: ``settle_charge`` may have lost a claim to a sweep (e.g. pass 1 committed 1000 -> 400 with
    ``pass1_done``) before going busy, and a condition on the old charge would then fail. A settle that did
    commit leaves no row or a charge of 0 and is skipped. Any failure is logged and ignored: still 204."""
    try:
        row = store.get_upload_reservation(tenant_slug, s3_key)
    except Exception as e:
        logger.warning("media delete fallback read failed tenant=%s key=%s (%s); left to pass 2",
                       tenant_slug, s3_key, type(e).__name__)
        return
    if row is None or int(row["charged_bytes"]) <= 0:
        return
    _make_row_due(store, tenant_slug, s3_key, int(row["charged_bytes"]), "media delete")


def _make_row_due(store, tenant_slug: str, s3_key: str, charged: int, context: str) -> None:
    """JIN-330 D4c / D4d, best effort: make the row due for pass 1 on the next sweep (``pass1_done = false``,
    no ``sweep_retry_at``, conditional on ``charged_bytes = charged``). Pass 1 then charges the key's current
    size (a deleted key: 0). ``expires_at``, the row's lifetime and the pass-2 backstop are unchanged. Any
    failure (the row changed, a busy store, anything else) is logged and ignored. ``context``: the caller,
    for the log line ("media delete", "media create")."""
    try:
        if not store.make_upload_reservation_due(tenant_slug, s3_key, charged):
            logger.info("%s fallback: reservation changed meanwhile tenant=%s key=%s", context, tenant_slug, s3_key)
    except Exception as e:  # best effort: the row stays charged until pass 1 or pass 2 settles it
        logger.warning("%s fallback write failed tenant=%s key=%s charged=%s (%s)",
                       context, tenant_slug, s3_key, charged, type(e).__name__)


def _delete_media(store, s3, tenant_slug: str, site_id: str, item_id: str, item: dict | None = None) -> dict | None:
    """JIN-297/JIN-311/JIN-313. Every check comes before anything irreversible:

    1. ``item``: the MEDIA row as read by the caller (read here if not given; gone: nothing to do).
    2. The key's reservation row. With none, HEAD the key and, on a 200 with a size, adopt it
       (``adopt_key``, one transaction with the site-lease check): SITE_UNAVAILABLE answers 409 and a
       persistent conflict raises StorageBusyError (503), both with nothing changed; KEY_TAKEN uses the
       existing row. A HEAD error or 404 adopts nothing (the delete then releases nothing: over-count).
    3. Claim the MEDIA row. Lost: another delete won and releases; a row we adopted stays charged at its
       HEAD size until the winner (or pass 2) settles it.
    4. Delete the object. Failed: release nothing (the row and the object both stay).
    5. Release the key's charge through its row (``settle_charge`` to 0). JIN-330 D4c: the MEDIA row and
       the object are gone by now, so a busy store (WARNING), an ambiguous settle (ERROR) or any other
       error (ERROR, JIN-352) answers 204 anyway: the row is left charged and, re-read, made due for the
       next sweep at its current charge (``_requeue_deleted_media``).

    Returns an error response (409) or None (the caller answers 204)."""
    if item is None:
        item = store.get_content(tenant_slug, site_id, "MEDIA", item_id)
        if item is None:
            return None
    s3_key = item.get("s3_key") or ""
    row = None
    if s3_key:
        row = store.get_upload_reservation(tenant_slug, s3_key)
        if row is None:
            size = None
            try:
                size = head_size(s3, s3_key)  # None on 404: nothing to adopt or release
            except Exception:
                logger.warning("media delete HEAD failed tenant=%s key=%s; releasing nothing", tenant_slug, s3_key)
            if size:  # 404, HEAD error or an empty object: nothing to adopt
                outcome, row = adopt_key(store, tenant_slug, site_id, s3_key, size)  # one claim however many race
                if outcome == SITE_UNAVAILABLE:  # a site delete holds the lease (or finished): it owns the key
                    return respond(409, {"error": "Site delete in progress."})
    if store.claim_content_delete(tenant_slug, site_id, "MEDIA", item_id) is None:
        return None  # another delete won the claim: it releases, we release nothing
    if not s3_key:
        return None
    try:
        s3.delete_object(Bucket=S3_MEDIA_BUCKET, Key=s3_key)
    except Exception:  # the object stays, so it stays counted: release nothing
        logger.warning("media delete S3 delete failed tenant=%s key=%s; releasing nothing", tenant_slug, s3_key)
        return None
    if row is None:
        return None  # nothing adopted, or adopted and already removed by pass 2: nothing to release
    charged = int(row["charged_bytes"])
    try:
        status, _ = settle_charge(store, tenant_slug, s3_key, 0, row=row)
    except StorageBusyError:
        logger.warning("media delete release busy tenant=%s key=%s charged=%s; left to the next sweep",
                       tenant_slug, s3_key, charged)
        _requeue_deleted_media(store, tenant_slug, s3_key)
        return None
    except AMBIGUOUS_WRITE_ERRORS as e:
        logger.error("media delete release outcome unknown tenant=%s key=%s charged=%s (%s); left to the next sweep",
                     tenant_slug, s3_key, charged, type(e).__name__)
        _requeue_deleted_media(store, tenant_slug, s3_key)
        return None
    except Exception as e:  # JIN-352: e.g. throttling; the MEDIA row and the object are gone, so still 204
        logger.error("media delete release failed tenant=%s key=%s charged=%s (%s); left to the next sweep",
                     tenant_slug, s3_key, charged, _error_label(e))
        _requeue_deleted_media(store, tenant_slug, s3_key)
        return None
    if status == DEFERRED_TO_SWEEP:  # the upload URL may still be replayed: pass 1 settles the key
        logger.info("media delete inside the upload window tenant=%s key=%s; release deferred to the sweep",
                    tenant_slug, s3_key)
    elif status in (NO_ROW, GAVE_UP):  # the sweep settled and removed the row meanwhile: over-count, safe
        logger.info("media delete lost the reservation claim tenant=%s key=%s", tenant_slug, s3_key)
    return None


def _site_deleting(site: dict) -> dict | None:
    if site_delete_leased(site, upload_reservations.now_epoch()):
        return respond(409, {"error": "Site delete in progress."})
    return None


def content_handler(ctx: RequestContext) -> dict:
    tenant_slug, _ = ctx.require_tenant_member()
    method = ctx.method
    parts = [p for p in ctx.path[len("/api/tenant/sites/"):].split("/") if p]
    site_id = parts[0] if parts else None
    entity = parts[1].lower() if len(parts) > 1 else None
    item_id = parts[2] if len(parts) > 2 else None
    if not site_id:
        return respond(400, {"error": "Missing site_id."})

    store = DynamoDBTenantStore()
    site = store.get_site(tenant_slug, site_id)
    if not site:
        return respond(404, {"error": "Site not found."})
    if method in ("POST", "PUT", "DELETE"):
        ctx.require_permission("sites", CONTENT_ROLES)
    if entity not in ENTITIES:
        return respond(405, {"error": "Method not allowed."})

    ctype, key, label, fields, updatable = ENTITIES[entity]
    s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1")) if entity == "media" else None
    is_url = entity == "media" and len(parts) == 4 and parts[3] == "url"
    if len(parts) > 3 and not is_url:
        return respond(405, {"error": "Method not allowed."})

    out = _page_out if entity == "pages" else (lambda i: _out(i, fields))
    summary = _page_summary if entity == "pages" else (lambda i: _out(i, fields))
    if method == "GET" and not item_id:
        return respond(200, {entity: [summary(i) for i in store.list_content(tenant_slug, site_id, ctype)]})
    if entity == "media" and method in ("POST", "DELETE") and not is_url:
        err = _site_deleting(site)
        if err:
            return err
    if method == "POST" and not item_id:
        item, err = _new_item(store, tenant_slug, site_id, entity, ctx.json_body(), s3, site)
        if err:
            return err
        if entity in ("pages", "posts"):
            _strip_presigned(tenant_slug, site_id, item)
        item = store.put_content(tenant_slug, site_id, ctype, item)  # media bytes were reserved at upload-url (SEC-09)
        if entity == "media":
            _settle_created_media(store, tenant_slug, item)
        _touch_site(store, tenant_slug, site, item.get("updated_at") or _now())
        return respond(201, {key: out(item)})
    if not item_id or method not in ("GET", "PUT", "DELETE"):
        return respond(405, {"error": "Method not allowed."})

    item = store.get_content(tenant_slug, site_id, ctype, item_id)
    if not item:
        return respond(404, {"error": f"{label} not found."})
    item.setdefault("path" if ctype == "PAGE" else "id", item_id)

    if method == "GET" and is_url:
        if not item.get("s3_key"):
            return respond(404, {"error": "Media has no S3 object."})
        url = s3.generate_presigned_url(
            "get_object", Params={"Bucket": S3_MEDIA_BUCKET, "Key": item["s3_key"]}, ExpiresIn=3600
        )
        return respond(200, {"url": url})
    if method == "GET":
        return respond(200, {key: out(item)})
    if method == "DELETE":
        if entity == "media":
            err = _delete_media(store, s3, tenant_slug, site_id, item_id, item)
            if err:
                return err
        else:
            store.delete_content(tenant_slug, site_id, ctype, item_id)
            if entity == "pages":
                _forget_page(store, tenant_slug, site_id, item_id)
        # JIN-485: every delete, no throttle; after _forget_page's put_site, so the bump lands past it
        _touch_site(store, tenant_slug, site, _now(), force=True)
        return respond(204)

    body = ctx.json_body()  # PUT
    expected = body.get("if_updated_at") if entity == "pages" else None
    if expected is not None and not isinstance(expected, str):
        return respond(400, {"error": "if_updated_at must be a string."})
    expected = expected or None  # "" means "no precondition", like absent
    if expected is not None and expected != item.get("updated_at"):
        # Fast path; the conditional write below is what makes this safe under a race.
        return _page_conflict(item)
    try:
        if entity == "posts" and "slug" in body:
            slug = _key_field(body, "slug").lower()
            err = _validate_slug(slug, "slug", RESERVED_POST_SLUGS)
            if err:
                return respond(400, {"error": err})
            item["slug"] = slug
        _apply_fields(item, body, updatable)
    except DocValidationError as e:  # T-59a F-4
        return respond(400, {"error": e.message, "path": e.path})
    if entity == "pages":
        err = _apply_seo(store, tenant_slug, site_id, item, body)
        if err:
            return err
    if entity == "posts" and "body" in body:
        item["body"] = sanitize_html(item["body"])  # sanitize-on-save (ADR-0003 §3)
    if entity == "pages" and body.get("doc") is not None:
        err = _apply_doc(store, tenant_slug, site_id, item, body["doc"], "title" in body)
        if err:
            return err
    elif entity == "pages" and "body" in body and "doc" in item:
        # Rich-text save on a page with a doc: re-wrap the new body, or a blocks site would
        # keep publishing the stale doc (T-31f).
        item["doc"] = json.dumps(legacy_doc(sanitize_html(item.get("body") or "")), separators=(",", ":"),  # SEC-19
                                 ensure_ascii=False, sort_keys=True)
    if entity in ("pages", "posts"):
        _strip_presigned(tenant_slug, site_id, item)
    item["updated_at"] = _now()
    try:
        store.put_content(tenant_slug, site_id, ctype, item, expected_updated_at=expected)
    except StaleWriteError:  # lost the race after our read: answer with the winner's page
        current = store.get_content(tenant_slug, site_id, ctype, item_id)
        if not current:
            return respond(404, {"error": f"{label} not found."})
        current.setdefault("path", item_id)
        return _page_conflict(current)
    _touch_site(store, tenant_slug, site, item["updated_at"])
    return respond(200, {key: out(item)})
