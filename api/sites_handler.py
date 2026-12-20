"""
Sites API — GET/POST/PUT/DELETE /api/tenant/sites (also serves /api/admin/tenants/{slug}/sites).

GET /api/tenant/sites/{id}/preview — merge site + template for live preview (Task 1.79).
Query param template={slug} overrides site.template_id.
POST /api/tenant/sites/{id}/chrome-preview — chrome v2 header/footer HTML and the resolved menu for
unsaved settings (T-43, T-48).

Site ``header`` / ``footer`` (ADR-0004 §3.1) are sparse overrides of the pinned template version:
a PUT with an object replaces the stored object, ``null`` removes it (the site inherits again).
Site ``nav`` (ADR-0004 §4) is the menu: a PUT with an object replaces it, ``null`` removes it (back to
the auto-nav).
Site ``page_order`` / ``home_page`` (T-56, page_manager): a PUT with a list / page path replaces it,
``null`` removes it. Making another page home on a blocks site gives its ``_home`` page a
``public_path`` (once), in the same request.

Site metadata goes exclusively through TenantStore (Bug #3: list_sites never reads content
rows). Host-mapping hygiene: a slug change or delete removes the old {slug}.{domain} KVS key;
delete also tears down the site's custom domains (Cloudflare + KVS + row).
"""

import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone

import site_storage
from cloudflare_saas import CloudflareAPIError
from cloudns_helpers import add_site_cname, delete_site_cname
from custom_domain_handler import remove_domain
from blocks import DocValidationError, RenderContext, normalize_own_links, render_doc
from content_handler import _own_hosts
from page_manager import public_page_paths, public_slug, validate_home_page, validate_page_order
from reserved_slugs import HOME_PAGE_PATH
from publish_handler import (
    MANAGE_ROLES as PUBLISH_ROLES, _base_domain, _build_snapshot, _compile_inputs, _resolve_features, load_site,
)
from request_context import RequestContext, respond
from site_chrome import MAX_SITE_SETTINGS_BYTES, settings_size, validate_site_footer, validate_site_header
from site_nav import reject_save_controls, validate_nav
from site_compiler import chrome_preview, renderer_slug
from reserved_slugs import is_reserved_slug, reserved_slug_error
from site_style import validate_style
from template_schema import presets_from_store
import upload_reservations
from tenant_store import LEASE_HELD, SITE_MISSING, DynamoDBTenantStore
from tier_config import max_sites, tier_rank

SITE_SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$")
BASE_PATH = "/api/tenant/sites"
MANAGE_ROLES = ("admin", "manager")
logger = logging.getLogger(__name__)
EDITORS = ("blocks", "richtext")  # site.editor (ADR-0003 §4); absent = "richtext"
# Legacy branding colour/font keys: ignored at render once a site has `style`, removed on a style write
# (ADR-0004 §1.4). logo_s3_key stays in branding (identity, not style).
LEGACY_STYLE_KEYS = ("primary_color", "secondary_color", "background_color", "text_color", "font_family")
SITE_STYLE_ERROR = "This site uses Site style; edit colours and fonts there."


def pinned_template_version(site: dict) -> int | None:
    """The template version a site renders with. Sites applied before T-32a have no pin and stay
    on V0001 (the seed's migration of the pre-versioning template)."""
    if not site.get("template_id"):
        return None
    return int(site.get("template_version") or 1)


def _site_to_response(site: dict, head: dict | None = None, detail: bool = False) -> dict:
    """Site JSON. ``detail`` (single-site GET/PUT/POST) adds the raw site settings (style,
    header, footer, nav); the list endpoint leaves them out (ADR-0004 §1.1)."""
    pinned = pinned_template_version(site)
    published = (head or {}).get("published_version") or 0
    out = {
        "id": site.get("id", ""),
        "name": site.get("name", ""),
        "slug": site.get("slug", ""),
        "status": site.get("status", "draft"),
        "template_id": site.get("template_id"),
        "template_version": pinned,
        "template_update_available": bool(pinned and published > pinned),
        "published_at": site.get("published_at"),
        "published_version": int(site["published_version"]) if site.get("published_version") is not None else None,
        # JIN-193: the version a rollback serves; null after any publish.
        "rolled_back_to": int(site["rolled_back_to"]) if site.get("rolled_back_to") is not None else None,
        "created_at": site.get("created_at", ""),
        "updated_at": site.get("updated_at", ""),
        "editor": site.get("editor") or "richtext",
    }
    if isinstance(site.get("branding"), dict):
        out["branding"] = site["branding"]
    if detail:
        for key in ("style", *CHROME_FIELDS):
            if isinstance(site.get(key), dict):
                out[key] = site[key]
        if isinstance(site.get("page_order"), list):
            out["page_order"] = site["page_order"]
        if site.get("home_page"):
            out["home_page"] = site["home_page"]
    return out


def _site_detail(store, tenant_slug: str, site: dict, head: dict | None) -> dict:
    """Single-site JSON (GET/PUT/POST): _site_to_response(detail=True) plus the read-only
    ``base_renderer`` (T-46b): the Python renderer the site compiles with, which supplies the Site
    style preview's default colours and palette_css. Resolved like publish (_compile_inputs ->
    site_compiler.renderer_slug), so deprecated, data-only and above-tier templates resolve too.
    Never stored on the site; left out when the site has no template.

    ``allowed_blocks`` (T-52b): the block types the page editor offers, ``{block_type: true | TIER}``
    as stored on the template version the site is pinned to (template_schema.validate_allowed_blocks).
    Resolved like publish (_compile_inputs): the head tenant fork row first, then the platform
    template; the version row is the platform version pinned_template_version() names. Rule, the
    same as the admin template API (admin_templates_handler._version_out) and the seed: a version's
    allowlist is explicit, so a stored empty or missing one is ``{}`` (no blocks), never the whole
    catalog. ``null`` when the site has no template, its head is missing (publish 404s) or the pinned
    version doesn't exist (e.g. a legacy fork slug with no versions); the editor then offers the v1
    blocks. Read-only: a client-sent value is ignored and it is never stored on the site."""
    out = _site_to_response(site, head, detail=True)
    out["allowed_blocks"] = None
    tid = site.get("template_id")
    if tid:
        # Tenant fork row first, as publish does (get_template's tenant_slug); base_renderer lives on
        # the head only (versions don't carry it), so the pinned version doesn't change it.
        resolved = store.get_template(tid, tenant_slug)
        out["base_renderer"] = renderer_slug(resolved or {"slug": tid})
        version = store.get_template_version(tid, pinned_template_version(site)) if resolved else None
        if version is not None:
            out["allowed_blocks"] = version.get("allowed_blocks") or {}
    return out


_CHROME_VALIDATORS = {"header": validate_site_header, "footer": validate_site_footer, "nav": validate_nav}
CHROME_FIELDS = tuple(_CHROME_VALIDATORS)


def _validated_chrome(store, tenant_slug: str, site_id: str, key: str, value) -> dict:
    """Sparse header/footer or the menu from a request (DocValidationError on bad input). Footer and
    menu links to the site's own host become internal links, as for page docs (ADR-0004 §3.1, §4)."""
    out = _CHROME_VALIDATORS[key](value, key)
    if key == "nav":  # save-only (T-59a F-6); validate_nav itself runs again at render
        reject_save_controls(value, key)
    if (key == "footer" and (out.get("links") or out.get("columns"))) or (key == "nav" and out["items"]):
        page_paths = public_page_paths(store.list_content(tenant_slug, site_id, "PAGE"))
        out = normalize_own_links(out, _own_hosts(store, tenant_slug, site_id), page_paths)
    return out


def _apply_chrome(store, tenant_slug: str, site_id: str, site: dict, body: dict,
                  check_size: bool = True) -> dict | None:
    """Apply header/footer/nav from a PUT body to ``site`` in place. Returns a 400 response or None.
    ``check_size=False`` leaves the §7 32 KB check to the caller, which runs it once every field of
    the request (e.g. ``style``) is applied, never on a mixed old/new state."""
    try:
        for key in CHROME_FIELDS:
            if key not in body:
                continue
            if body[key] is None:
                site.pop(key, None)
            else:
                site[key] = _validated_chrome(store, tenant_slug, site_id, key, body[key])
    except DocValidationError as e:
        return respond(400, {"error": e.message, "path": e.path})
    if check_size and settings_size(site) > MAX_SITE_SETTINGS_BYTES:
        return respond(400, {"error": "Site settings larger than 32 KB", "path": ""})
    return None


def _apply_pages(store, tenant_slug: str, site_id: str, site: dict, body: dict):
    """Apply ``page_order`` / ``home_page`` from a PUT body to ``site`` in place (T-56).

    Returns ``(error response, None)`` or ``(None, page rows by path)`` (``None`` rows when the body sets
    neither). Nothing is written here."""
    if "page_order" not in body and "home_page" not in body:
        return None, None
    rows = {p.get("path"): p for p in store.list_content(tenant_slug, site_id, "PAGE")}
    try:
        if "page_order" in body:
            order = None if body["page_order"] is None else validate_page_order(body["page_order"], rows)
            if order is None:
                site.pop("page_order", None)
            else:
                site["page_order"] = order
        if "home_page" in body:
            home = validate_home_page(body["home_page"], rows)
            if home is None:
                site.pop("home_page", None)
            else:
                site["home_page"] = home
    except DocValidationError as e:
        return respond(400, {"error": e.message, "path": e.path}), None
    return None, rows


def _demoted_home(rows: dict | None, site: dict) -> dict | None:
    """The ``_home`` page row to write with a new ``public_path`` (lead decision, T-56), or None: when
    another page is now home on a blocks site and ``_home`` has no public path yet. The slug comes from
    its title, unique against the other page paths, and is never recomputed afterwards."""
    stored_home = (rows or {}).get(HOME_PAGE_PATH)
    if not (stored_home and site.get("home_page") and site.get("editor") == "blocks") or stored_home.get("public_path"):
        return None
    slug = public_slug(stored_home.get("title") or "", set(rows) - {HOME_PAGE_PATH})
    return {**stored_home, "public_path": slug, "updated_at": datetime.now(timezone.utc).isoformat()}


def _slug_taken(store, slug: str, site_id: str | None = None) -> bool:
    """Tenant and site slugs share one global namespace (Tasks 1.76, 1.77)."""
    if store.get_tenant(slug):
        return True
    hit = store.resolve_site_slug(slug)
    return bool(hit) and hit["site_id"] != site_id


def _head_lookup(store):
    """Memoized template-head lookup for site responses (one GetItem per template per request)."""
    cache: dict = {}

    def head(site: dict) -> dict | None:
        tid = site.get("template_id")
        if tid and tid not in cache:
            cache[tid] = store.get_template(tid)
        return cache.get(tid) if tid else None
    return head


def _template_or_error(store, tenant_slug: str, template_id: str, missing_status: int = 400,
                       allow_deprecated: bool = True):
    """(template, None) or (None, error response). Enforces tenant tier >= template.tier_required;
    deprecated templates can't be newly selected (sites already on them keep working)."""
    template = store.get_template(template_id)
    if not template:
        return None, respond(missing_status, {"error": f"Template not found: {template_id}"})
    if not allow_deprecated and (template.get("deprecated") or template.get("published_version") == 0):
        return None, respond(400, {"error": f"Template {template_id} is not available for new sites."})
    tier = ((store.get_tenant(tenant_slug) or {}).get("tier") or "FREE").upper()
    required = template.get("tier_required", "FREE")
    if tier_rank(tier) < tier_rank(required):
        return None, respond(403, {
            "error": f"Template {template_id} requires {required} tier or higher.",
            "tier_required": required,
            "tenant_tier": tier,
        })
    return template, None


def _create_site(store, tenant_slug: str, body: dict) -> dict:
    name = (body.get("name") or "").strip()
    slug = (body.get("slug") or "").strip().lower()
    status = (body.get("status") or "draft").strip().lower()
    template_id = (body.get("template_id") or "").strip().lower() or None
    if not name:
        return respond(400, {"error": "name is required."})
    if status not in ("draft", "published"):
        status = "draft"
    if not slug:
        slug = re.sub(r"[^a-z0-9-]", "", name.lower().replace(" ", "-")) or str(uuid.uuid4())[:8]
    if not SITE_SLUG_PATTERN.match(slug):
        return respond(400, {"error": "slug must be lowercase alphanumeric + hyphen."})
    if is_reserved_slug(slug):
        return respond(400, reserved_slug_error(slug))
    if _slug_taken(store, slug):
        return respond(409, {"error": "Slug is already taken.", "slug": slug})
    tier = ((store.get_tenant(tenant_slug) or {}).get("tier") or "FREE").upper()
    cap = max_sites(tier)
    if cap is not None and len(store.list_sites(tenant_slug)) >= cap:  # SEC-11
        return respond(403, {"error": f"{tier.title()} tier allows {cap} sites.", "upgrade_required": True})
    template = None
    if template_id:
        template, err = _template_or_error(store, tenant_slug, template_id, allow_deprecated=False)
        if err:
            return err

    now = datetime.now(timezone.utc).isoformat()
    # New sites start on the block editor (T-31f); absent editor on older sites stays richtext.
    site = {"name": name, "slug": slug, "status": status, "editor": "blocks", "created_at": now, "updated_at": now}
    if template_id:
        site["template_id"] = template_id
        if template.get("published_version"):
            site["template_version"] = template["published_version"]
    site = store.put_site(tenant_slug, site)
    add_site_cname(slug)
    return respond(201, {"site": _site_detail(store, tenant_slug, site, template)})


def _seed_preset_pages(store, tenant_slug: str, site_id: str, template_id: str, n: int | None,
                       site: dict | None = None) -> list[str]:
    """Create DRAFT pages from the template version's page_presets for paths the site doesn't
    have yet. Tenant pages are never overwritten. Returns the seeded paths.

    T-56: a preset at a demoted ``_home``'s ``public_path`` is skipped (that path is taken, as for a
    page POST). A ``_home`` seeded while another page is home (``site.home_page``) is created demoted,
    with a ``public_path`` unique against every page, the presets seeded here included."""
    version = store.get_template_version(template_id, n) if n else None
    presets = presets_from_store((version or {}).get("page_presets"))
    existing = public_page_paths(store.list_content(tenant_slug, site_id, "PAGE"))
    demote = bool((site or {}).get("home_page")) and (site or {}).get("editor") == "blocks"
    rctx = RenderContext.build(tenant_slug=tenant_slug, site_id=site_id)
    now = datetime.now(timezone.utc).isoformat()
    seeded = []
    for path, doc in sorted(presets.items()):
        if path in existing:
            continue
        title = ((doc.get("root") or {}).get("props") or {}).get("title") or path.replace("-", " ").title()
        page = {
            "path": path, "title": title, "status": "DRAFT", "published_at": None,
            "doc": json.dumps(doc, separators=(",", ":"), ensure_ascii=False, sort_keys=True),
            "body": render_doc(doc, rctx),  # dual-write (ADR-0003 §4)
            "created_at": now, "updated_at": now,
        }
        if path == HOME_PAGE_PATH and demote:
            page["public_path"] = public_slug(title, (existing | set(presets)) - {HOME_PAGE_PATH})
        store.put_content(tenant_slug, site_id, "PAGE", page)
        seeded.append(path)
    return seeded


def _update_site(store, tenant_slug: str, site_id: str, body: dict) -> dict:
    site = store.get_site(tenant_slug, site_id)
    if not site:
        return respond(404, {"error": "Site not found."})
    old_slug = site.get("slug", "")
    if not isinstance(body, dict):
        return respond(400, {"error": "Body must be a JSON object."})
    style_written = "style" in body
    if style_written:
        try:
            style = validate_style(body["style"])
        except DocValidationError as e:
            return respond(400, {"error": e.message, "path": e.path})
    err = _apply_chrome(store, tenant_slug, site_id, site, body, check_size=False)  # size: after style
    if err:
        return err
    err, page_rows = _apply_pages(store, tenant_slug, site_id, site, body)
    if err:
        return err

    if body.get("name") is not None:
        site["name"] = str(body["name"]).strip()
    if body.get("slug") is not None:
        s = str(body["slug"]).strip().lower()
        if not SITE_SLUG_PATTERN.match(s):
            return respond(400, {"error": "slug must be lowercase alphanumeric + hyphen."})
        if s != old_slug and is_reserved_slug(s):  # a legacy site may keep its slug
            return respond(400, reserved_slug_error(s))
        if _slug_taken(store, s, site_id):
            return respond(409, {"error": "Slug is already taken.", "slug": s})
        site["slug"] = s
    if body.get("status") is not None:
        s = str(body["status"]).strip().lower()
        if s in ("draft", "published"):
            site["status"] = s
    applied = None  # newly applied template head
    if "template_id" in body and body["template_id"] is not None:
        tid = (body["template_id"] or "").strip().lower() or None
        if tid and tid != site.get("template_id"):
            applied, err = _template_or_error(store, tenant_slug, tid, allow_deprecated=False)
            if err:
                return err
            site["template_id"] = tid
            site.pop("template_version", None)
            if applied.get("published_version"):
                site["template_version"] = applied["published_version"]
        elif not tid:
            site.pop("template_id", None)
            site.pop("template_version", None)
    if body.get("editor") is not None:
        if body["editor"] not in EDITORS:
            return respond(400, {"error": "editor must be one of: blocks, richtext."})
        site["editor"] = body["editor"]
    if "branding" in body and body["branding"] is not None:  # Task 2.94
        branding = body["branding"]
        clean = {
            k: v for k, v in (branding.items() if isinstance(branding, dict) else [])
            if k in ("logo_s3_key", "primary_color", "font_family") and v is not None
        }
        if clean:
            site["branding"] = clean
        else:
            site.pop("branding", None)
    if style_written:
        if style is None:
            site.pop("style", None)  # back to legacy branding
        else:
            site["style"] = style
    if isinstance(site.get("style"), dict):
        # ADR-0004 §1.4: a legacy colour/font written to a styled site (in this request) is refused;
        # stale legacy values are removed, so they can never resurface.
        sent = body.get("branding") if isinstance(body.get("branding"), dict) else {}
        for key in ("primary_color", "font_family"):
            if sent.get(key) not in (None, ""):
                return respond(400, {"error": SITE_STYLE_ERROR, "path": f"branding.{key}"})
        old = site.get("branding") if isinstance(site.get("branding"), dict) else {}
        branding = {k: v for k, v in old.items() if k not in LEGACY_STYLE_KEYS}
        if branding:
            site["branding"] = branding
        else:
            site.pop("branding", None)
    if settings_size(site) > MAX_SITE_SETTINGS_BYTES:
        return respond(400, {"error": "Site settings larger than 32 KB", "path": ""})

    demoted_home = None
    if site.get("home_page") and site.get("editor") == "blocks":
        # Any request that leaves another page home on a blocks site (a pointer change, or an editor
        # switch with a stored pointer) demotes a _home that has no public path yet.
        if page_rows is None:
            page_rows = {p.get("path"): p for p in store.list_content(tenant_slug, site_id, "PAGE")}
        demoted_home = _demoted_home(page_rows, site)
    if demoted_home is not None:
        # Before the site row: if this write fails nothing changed; if the site write then fails, the
        # _home page is only also reachable at its new slug while it is still home.
        store.put_content(tenant_slug, site_id, "PAGE", demoted_home)
    site["updated_at"] = datetime.now(timezone.utc).isoformat()
    site = store.put_site(tenant_slug, site)
    seeded = []
    if applied and site.get("editor") == "blocks":
        seeded = _seed_preset_pages(store, tenant_slug, site_id, site["template_id"], site.get("template_version"), site)
    new_slug = site.get("slug", "")
    if old_slug and old_slug != new_slug:
        delete_site_cname(old_slug)
        site_storage.delete_host_mapping(f"{old_slug}.{_base_domain()}")
        if new_slug and site.get("published_version") is not None:
            site_storage.put_host_mapping(f"{new_slug}.{_base_domain()}", tenant_slug, site_id)
    if new_slug and new_slug != old_slug:  # SEC-11: ClouDNS only on an actual slug change
        add_site_cname(new_slug)
    head = applied or (store.get_template(site["template_id"]) if site.get("template_id") else None)
    out = {"site": _site_detail(store, tenant_slug, site, head)}
    if seeded:
        out["seeded_pages"] = seeded
    return respond(200, out)


def _release_storage(store, tenant_slug: str, freed: int) -> None:
    if freed > 0:
        store.adjust_storage_bytes(tenant_slug, -freed)


def _zero_site_reservations(store, tenant_slug: str, rows: list[dict]) -> None:
    """JIN-297: charge each upload reservation row of the deleted site 0 (the row and the counter in one
    transaction, JIN-330). JIN-311: only after its objects are deleted, and a row still inside its upload
    window is left charged (DEFERRED_TO_SWEEP): the sweep's site-gone branch deletes any late lander and
    releases it. Rows are kept: the sweep removes them. JIN-330: a busy store (StorageBusyError, nothing
    written for that row) propagates after the media deletion, so the site delete keeps its lease (503, a
    retry after 45 s); rows not yet settled stay charged until the sweep, never drift."""
    for row in rows:
        upload_reservations.settle_charge(store, tenant_slug, row["s3_key"], 0, row=row)


def _delete_site(store, tenant_slug: str, site_id: str) -> dict:
    site = store.get_site(tenant_slug, site_id)
    if not site:
        return respond(404, {"error": "Site not found."})
    # JIN-297: a lease (45 s, released in finally) makes a second delete, and upload-url / media
    # POST/DELETE, answer 409 meanwhile. Advisory: put_site and other writers ignore it.
    # JIN-313: once media deletion has started, a failure keeps the lease until it expires (45 s, longer
    # than the 30 s Lambda timeout), so a media delete that HEADed an object this delete has already
    # released can never adopt and release it again. Cost: a retry answers 409 for up to 45 s.
    status, token = store.acquire_site_delete_lease(tenant_slug, site_id, upload_reservations.now_epoch())
    if status == LEASE_HELD:
        return respond(409, {"error": "Site delete already in progress."})
    if status == SITE_MISSING:
        return respond(404, {"error": "Site not found."})
    keep_lease = False
    try:
        for row in store.list_domains(tenant_slug):
            if row.get("site_id") != site_id:
                continue
            try:
                remove_domain(store.table, row)  # Cloudflare hostname + KVS key + row
            except CloudflareAPIError as e:  # SEC-21: stop; nothing orphaned, the delete is retryable
                return respond(e.http_status, e.to_response_body())
        site_storage.default_storage().delete_files(tenant_slug, site_id)  # before rows: a failure stays retryable
        # SEC-28: uploads go with the site. JIN-297: keys with a reservation row are settled through
        # the row; JIN-288: each delete batch releases the listed bytes of the keys with no row. JIN-311:
        # objects first, rows after, so a failure in between over-counts (the safe direction); rows
        # inside their upload window stay charged until the sweep (it deletes late landers, then
        # releases). The listing is strongly consistent; the lease keeps new rows out.
        rows = store.list_upload_reservations(tenant_slug, site_id, consistent=True)
        keep_lease = True  # from here on a failure keeps the lease (see above)
        site_storage.media_storage().delete_files(
            tenant_slug, site_id, release=lambda b: _release_storage(store, tenant_slug, b),
            skip_release_keys={row["s3_key"] for row in rows})
        _zero_site_reservations(store, tenant_slug, rows)
        store.delete_site_cascade(tenant_slug, site_id)
        keep_lease = False  # the site rows are gone: nothing left to protect
        slug = site.get("slug", "")
        if slug:
            site_storage.delete_host_mapping(f"{slug}.{_base_domain()}")
            delete_site_cname(slug)
        return respond(204)
    finally:
        if keep_lease:
            logger.warning("site delete failed after media deletion started tenant=%s site=%s; keeping the lease "
                           "until it expires", tenant_slug, site_id)
        else:
            try:
                store.release_site_delete_lease(tenant_slug, site_id, token)
            except Exception:  # never mask the outcome; the lease expires on its own after 45 s
                logger.warning("site delete lease release failed tenant=%s site=%s", tenant_slug, site_id)


def _preview_site(store, tenant_slug: str, site_id: str, template_override: str) -> dict:
    """GET /api/tenant/sites/{id}/preview — site metadata + template components (Task 1.79)."""
    site = store.get_site(tenant_slug, site_id)
    if not site:
        return respond(404, {"error": "Site not found."})
    template_id = template_override.lower() or site.get("template_id")
    if not template_id:
        return respond(400, {"error": "No template for preview. Set template_id on site or use ?template={slug}."})
    if template_override:
        template, err = _template_or_error(store, tenant_slug, template_id, missing_status=404)
        if err:
            return err
    else:
        template = store.get_template(template_id)
        if not template:
            return respond(404, {"error": f"Template not found: {template_id}"})
    return respond(200, {"preview": {
        **_site_to_response(site, template),
        "template_slug": template.get("slug", template_id),
        "template_name": template.get("name", ""),
        "components": template.get("components") or {},
    }})


def sites_handler(ctx: RequestContext) -> dict:
    """GET/POST/PUT/DELETE /api/tenant/sites[/{id}[/preview]]. Writes need admin/manager."""
    tenant_slug, _ = ctx.require_tenant_member()
    store = DynamoDBTenantStore()
    method, path = ctx.method, ctx.path
    parts = path[len(BASE_PATH):].strip("/").split("/") if path.startswith(BASE_PATH) else []
    parts = [p for p in parts if p]
    site_id = parts[0] if parts else None

    if method == "GET":
        head = _head_lookup(store)
        if not parts:
            return respond(200, {"sites": [_site_to_response(s, head(s)) for s in store.list_sites(tenant_slug)]})
        if len(parts) == 2 and parts[1] == "preview":
            return _preview_site(store, tenant_slug, site_id, ctx.query("template") or ctx.query("template_id"))
        site = store.get_site(tenant_slug, site_id) if len(parts) == 1 else None
        return (respond(200, {"site": _site_detail(store, tenant_slug, site, head(site))}) if site
                else respond(404, {"error": "Site not found."}))

    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return respond(405, {"error": "Method not allowed."})
    ctx.require_tenant_member(MANAGE_ROLES)
    if method == "POST" and not parts:
        return _create_site(store, tenant_slug, ctx.json_body())
    if method in ("PUT", "PATCH") and len(parts) == 1:
        return _update_site(store, tenant_slug, site_id, ctx.json_body())
    if method == "DELETE" and len(parts) == 1:
        return _delete_site(store, tenant_slug, site_id)
    return respond(405, {"error": "Method not allowed."})


def site_template_update_handler(ctx: RequestContext) -> dict:
    """POST /api/tenant/sites/{id}/template-update — "Update to vN": pin the site to its template's
    published version (takes effect on the next publish). Admin/manager."""
    store, tenant_slug, site_id, site = load_site(ctx, "template-update", PUBLISH_ROLES)
    template = store.get_template(site["template_id"]) if site.get("template_id") else None
    if not template or not template.get("published_version"):
        return respond(400, {"error": "Site has no template with a published version."})
    site = store.update_site(tenant_slug, site_id, {
        "template_version": template["published_version"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    return respond(200, {"site": _site_detail(store, tenant_slug, site, template)})


def site_chrome_preview_handler(ctx: RequestContext) -> dict:
    """POST /api/tenant/sites/{id}/chrome-preview — {header, footer, nav} (unsaved) ->
    {header_html, footer_html, nav[]} (ADR-0004 §3.2). Same validators, limits and roles as the
    site PUT. A key left out of the body uses the saved value; ``null`` means "inherit" (for ``nav``:
    the auto-nav). The HTML is platform output for the editor canvas only and is never stored.
    ``nav[]`` lists the listed items index-aligned with ``nav.items`` (hidden and unresolved
    included), then the ``auto_add`` entries."""
    store, tenant_slug, site_id, site = load_site(ctx, "chrome-preview", MANAGE_ROLES)
    body = ctx.json_body()
    if not isinstance(body, dict):
        return respond(400, {"error": "must be an object", "path": ""})
    unknown = sorted(set(body) - {"header", "footer", "nav"})
    if unknown:
        return respond(400, {"error": "unknown field", "path": unknown[0]})
    site = dict(site)
    err = _apply_chrome(store, tenant_slug, site_id, site, body)
    if err:
        return err
    if site.get("template_id"):
        template, features, media_base = _compile_inputs(store, tenant_slug, site)
    else:
        template, media_base = {}, os.environ.get("CLOUDFRONT_MEDIA_URL", "/media/")
        features = _resolve_features(store.get_tenant(tenant_slug) or {})
    now = datetime.now(timezone.utc).isoformat()
    snapshot = _build_snapshot(store.table, tenant_slug, site_id, site, template, media_base, features,
                               published_only=False, generated_at=now)
    return respond(200, chrome_preview(snapshot))
