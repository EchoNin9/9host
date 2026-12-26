"""
Site publish API (Task 1.96, 1.109, 1.115; T-04).

POST /api/tenant/sites/{id}/publish — atomic versioned publish (admin/manager).
POST /api/tenant/sites/{id}/draft-publish — draft render to draft/ (admin/manager).

Flow: load site content -> SiteSnapshot -> pure compile_site(snapshot, mode)
(site_compiler.py: root-relative links in live mode, /preview in draft, sanitized
rich text) -> SiteStoragePort (site_storage.py: v{N}/ + current/ + current.json).
Site metadata is read and written only through TenantStore (Bug #3).

JIN-507 / JIN-520: publish and rollback hold a per-site publish lease (``publishing_until`` /
``publish_token`` on its own item ``SITELEASE#{id}#publish``, ``tenant_store.acquire_site_publish_lease``)
for the storage writes, the site row and the KVS update; a second publish or rollback of the same site
gets 409 meanwhile. The storage port prunes current/ only while the lease is still ours (``lease_check``).
A site settings save (``put_site``) never touches the lease item, so it can neither drop nor restore it.
"""

import logging
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from request_context import HttpError, RequestContext, respond
from site_chrome import pinned_chrome  # noqa: F401 (re-exported for callers and tests)
from templates.tokens_v2 import pinned_tokens
from site_compiler import CompiledSiteBundle, SiteSnapshot, compile_site
from site_storage import S3_MEDIA_BUCKET, FontStoragePort, S3SiteStorageAdapter, SiteStoragePort
from tenant_store import LEASE_HELD, SITE_MISSING, DynamoDBTenantStore
from tier_config import CONTENT_MODULE_KEYS, FEATURE_KEYS, tier_has_feature, tier_has_module

logger = logging.getLogger(__name__)

MANAGE_ROLES = ("admin", "manager")
CONTENT_ROLES = ("admin", "manager")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _base_domain() -> str:
    domains = (os.environ.get("DOMAINS") or "echo9.net").split(",")
    return domains[0].strip() or "echo9.net"


def _collect_content(table, tenant_slug: str, site_id: str, published_only: bool = True) -> dict:
    """Fetch site content rows (TENANT#{slug} partition) via TenantStore.

    published_only: True -> only status=PUBLISHED pages/posts/events (media has no lifecycle).
    """
    store = DynamoDBTenantStore(table)
    status = "PUBLISHED" if published_only else None
    pages = [
        {"path": i.get("path", ""), "title": i.get("title", ""), "body": i.get("body", ""),
         **({"doc": i["doc"]} if i.get("doc") else {}),  # block doc (ADR-0003); used when site.editor == "blocks"
         # T-56 (page_manager): per-page SEO, and a demoted _home's public path. Only when set.
         **{k: i[k] for k in ("seo", "public_path") if i.get(k)}}
        for i in store.list_content(tenant_slug, site_id, "PAGE", status)
    ]
    posts = [
        {
            "slug": i.get("slug", ""),
            "title": i.get("title", ""),
            "body": i.get("body", ""),
            "excerpt": i.get("excerpt", ""),
            "featured_image_s3_key": i.get("featured_image_s3_key", ""),
            # Shown only by PostList show_date (T-53). A separate key, so post order is unchanged.
            "date": i.get("published_at") or i.get("created_at") or "",
        }
        for i in store.list_content(tenant_slug, site_id, "POST", status)
    ]
    events = [
        {"title": i.get("title", ""), "event_date": i.get("event_date", ""), "venue": i.get("venue", "")}
        for i in store.list_content(tenant_slug, site_id, "EVENT", status)
    ]
    media = [
        {"id": i.get("id", ""), "s3_key": i.get("s3_key", ""), "caption": i.get("caption", ""),
         # JIN-550: only when false, so an unflagged row's snapshot is unchanged (ADR-0004 §0)
         **({"in_gallery": False} if i.get("in_gallery") is False else {})}
        for i in store.list_content(tenant_slug, site_id, "MEDIA")
    ]
    return {"pages": pages, "posts": posts, "events": events, "media": media}


def _resolve_features(tenant_item: dict) -> dict:
    """Compute resolved_features from tenant tier + module_overrides (Task 1.122)."""
    tier = (tenant_item.get("tier") or "FREE").upper()
    mo = tenant_item.get("module_overrides") or {}
    out = {}
    for fk in FEATURE_KEYS:
        out[fk] = bool(mo[fk]) if fk in mo else tier_has_feature(tier, fk)
    for mk in CONTENT_MODULE_KEYS:
        out[mk] = bool(mo[mk]) if mk in mo else tier_has_module(tier, mk)
    return out


def _build_snapshot(
    table,
    tenant_slug: str,
    site_id: str,
    site_item: dict,
    template_item: dict,
    media_base: str,
    resolved_features: dict | None,
    published_only: bool,
    generated_at: str,
) -> SiteSnapshot:
    """Load content and apply tier gating; everything compile_site needs, frozen."""
    features = resolved_features or {}
    site = dict(site_item)
    if not features.get("branding", True) or not isinstance(site.get("branding"), dict):
        site["branding"] = {}
    if not features.get("branding", True):
        site.pop("style", None)  # ADR-0004 §1.1: site style is gated with the branding module
    content = _collect_content(table, tenant_slug, site_id, published_only=published_only)
    return SiteSnapshot(
        tenant_slug=tenant_slug,
        site_id=site_id,
        site=site,
        template=template_item,
        pages=content["pages"],
        posts=content["posts"] if features.get("updates_blog", True) else [],
        events=content["events"] if features.get("events_shows", True) else [],
        media=content["media"],
        gallery=features.get("media_gallery", True),  # SEC-08: gallery page is PRO; media stays for blocks/branding
        generated_at=generated_at,
        media_base=media_base,
        base_domain=_base_domain(),
    )


def _active_custom_domains(store, tenant_slug: str, site_id: str) -> list[str]:
    """ACTIVE custom domains (+ their www. twin once active) bound to this site, for HostMappingKVS."""
    out = []
    for row in store.list_domains(tenant_slug):
        if row.get("site_id") == site_id and (row.get("status") or "").upper() == "ACTIVE":
            out.append(row["sk"][len("DOMAIN#"):])
            if row.get("www_status") == "ACTIVE":
                out.append(f"www.{out[-1]}")
    return out


def _ensure_fonts(fonts: FontStoragePort | None, s3_client, tenant_slug: str, bundle: CompiledSiteBundle) -> None:
    """Copy the catalogue fonts the bundle references into the media bucket before the bundle is
    written (ADR-0004 §2.3). A site with no catalogue fonts makes no font calls at all."""
    if not bundle.font_files:
        return
    fonts = fonts or S3SiteStorageAdapter(s3_client, S3_MEDIA_BUCKET)
    try:
        fonts.ensure_fonts(tenant_slug, bundle.font_files)
    except Exception:
        logger.exception("ensure_fonts failed for tenant %s", tenant_slug)
        raise HttpError(502, "Font upload failed; try again.")


PUBLISH_BUSY = "Another publish or rollback of this site is in progress. Try again in a couple of minutes."


@contextmanager
def _publish_lease(store, tenant_slug: str, site_id: str):
    """Hold the site's publish lease (the ``SITELEASE#{id}#publish`` item, JIN-520) for the block; yields
    ``lease_check()`` (a strongly consistent read: True while the item still carries our token). 409 while
    another publish/rollback holds an unexpired lease (including, for one release, the previous release's
    lease on the site row), 404 if the site is gone. Released in ``finally`` by a delete conditional on
    the token; it expires on its own (120 s) if the release fails."""
    status, token = store.acquire_site_publish_lease(tenant_slug, site_id, int(time.time()))
    if status == LEASE_HELD:
        raise HttpError(409, PUBLISH_BUSY)
    if status == SITE_MISSING or token is None:
        raise HttpError(404, "Site not found.")
    try:
        yield lambda: store.holds_site_publish_lease(tenant_slug, site_id, token)
    finally:
        try:
            store.release_site_publish_lease(tenant_slug, site_id, token)
        except Exception:  # it expires on its own; never mask the publish result
            logger.exception("release_site_publish_lease failed for %s/%s", tenant_slug, site_id)


def _update_site(store, tenant_slug: str, site_id: str, **fields) -> None:
    """Field-level, atomic site metadata update (SITE_META# + SITE# mirror; T-14).
    A site deleted concurrently is left deleted."""
    try:
        store.update_site(tenant_slug, site_id, fields)
    except KeyError:
        pass


def _compile_live(table, tenant_slug: str, site_id: str, site_item: dict, template_item: dict, media_base: str,
                  resolved_features: dict | None, generated_at: str) -> tuple[SiteSnapshot, CompiledSiteBundle]:
    """The live compile of a publish, with no writes: snapshot (published content, tier gating) and
    bundle. ``_publish_site`` and the republish script's dry run share it, so both see the pinned
    tokens, header/footer and site style that ``_compile_inputs`` / the site item carry."""
    snapshot = _build_snapshot(
        table, tenant_slug, site_id, site_item, template_item, media_base, resolved_features,
        published_only=True, generated_at=generated_at,
    )
    return snapshot, compile_site(snapshot, mode="live")


def _publish_site(
    table,
    s3_client,
    tenant_slug: str,
    site_id: str,
    site_item: dict,
    template_item: dict,
    media_base: str,
    resolved_features: dict | None = None,
    storage: SiteStoragePort | None = None,
    fonts: FontStoragePort | None = None,
) -> dict:
    """Compile (live) + versioned upload + Site record update."""
    now = _now()
    snapshot, bundle = _compile_live(
        table, tenant_slug, site_id, site_item, template_item, media_base, resolved_features, now,
    )
    _ensure_fonts(fonts, s3_client, tenant_slug, bundle)
    storage = storage or S3SiteStorageAdapter(s3_client)
    store = DynamoDBTenantStore(table)
    with _publish_lease(store, tenant_slug, site_id) as lease_check:
        # JIN-507: prune_status / pruned / prune_failed ride along; a failed prune still publishes.
        result = storage.publish(tenant_slug, site_id, bundle, published_at=now, lease_check=lease_check)

        site_slug = (site_item.get("slug") or "").strip()
        hostnames = [f"{site_slug}.{snapshot.base_domain}"] if site_slug else []
        if (resolved_features or {}).get("custom_domains", True):  # SEC-07: no custom domains after downgrade
            hostnames += _active_custom_domains(store, tenant_slug, site_id)
        if hostnames:
            storage.sync_host_mapping(tenant_slug, site_id, hostnames)  # best-effort: never fails a publish
        _update_site(
            store, tenant_slug, site_id,
            status="published", published_at=now, published_version=result["version"], updated_at=now,
            rolled_back_to=None,  # JIN-193: a publish serves the latest content again
        )
    return result


def _draft_publish_site(
    table,
    s3_client,
    tenant_slug: str,
    site_id: str,
    site_item: dict,
    template_item: dict,
    media_base: str,
    resolved_features: dict | None = None,
    storage: SiteStoragePort | None = None,
    fonts: FontStoragePort | None = None,
) -> dict:
    """Compile (draft, all statuses) and upload to draft/. No versioning."""
    snapshot = _build_snapshot(
        table, tenant_slug, site_id, site_item, template_item, media_base, resolved_features,
        published_only=False, generated_at=_now(),
    )
    bundle = compile_site(snapshot, mode="draft")
    _ensure_fonts(fonts, s3_client, tenant_slug, bundle)
    storage = storage or S3SiteStorageAdapter(s3_client)
    return storage.publish_draft(tenant_slug, site_id, bundle)


def _rollback_site(
    table,
    s3_client,
    tenant_slug: str,
    site_id: str,
    version: int,
    storage: SiteStoragePort | None = None,
) -> dict | None:
    """Rollback to v{N} via SiteStoragePort (prunes current/ to v{N}'s files, JIN-507), under the
    site's publish lease (409 while another publish/rollback runs). Returns None when v{N} doesn't exist."""
    storage = storage or S3SiteStorageAdapter(s3_client)
    store = DynamoDBTenantStore(table)
    with _publish_lease(store, tenant_slug, site_id) as lease_check:
        now = _now()
        result = storage.rollback(tenant_slug, site_id, version, now=now, lease_check=lease_check)
        if result is None:
            return None
        # JIN-193 (M2): the served content changed now, to an older version. The editor's live badge
        # reads rolled_back_to ("Site rolled back to vN") until the next publish clears it.
        _update_site(
            store, tenant_slug, site_id,
            published_version=version, published_at=now, rolled_back_to=version, updated_at=now,
        )
    return result


def load_site(ctx: RequestContext, action: str, roles: tuple[str, ...], module: str | None = None):
    """Shared prelude for /api/tenant/sites/{id}/{action}: role check + site lookup.
    With ``module``, a custom role holding that permission also passes (T-15).
    Returns (store, tenant_slug, site_id, site); raises HttpError (401/403/404)."""
    if module:
        tenant_slug, _ = ctx.require_permission(module, roles)
    else:
        tenant_slug, _ = ctx.require_tenant_member(roles)
    parts = [p for p in ctx.path[len("/api/tenant/sites/"):].split("/") if p]
    if len(parts) != 2 or parts[1] != action:
        raise HttpError(404, "Not found.")
    store = DynamoDBTenantStore()
    site = store.get_site(tenant_slug, parts[0])
    if not site:
        raise HttpError(404, "Site not found.")
    return store, tenant_slug, parts[0], site


def _compile_inputs(store, tenant_slug: str, site: dict) -> tuple[dict, dict, str]:
    """(template, resolved_features, media_base); template resolved tenant-first (Task 1.125)."""
    template_id = (site.get("template_id") or "").strip().lower()
    if not template_id:
        raise HttpError(400, "Site has no template_id. Set a template before publishing.")
    template = store.get_template(template_id, tenant_slug)
    if not template:
        raise HttpError(404, f"Template not found: {template_id}")
    if site.get("editor") == "blocks":
        # Tokens from the site's pinned version (T-32a); compile_site stays pure. Unpinned
        # (pre-T-32a) sites render with V0001, the seeded migration of the old template.
        version = store.get_template_version(template_id, int(site.get("template_version") or 1))
        if version:
            template = {**template, **pinned_tokens(version), **pinned_chrome(version)}
    features = _resolve_features(store.get_tenant(tenant_slug) or {})
    return template, features, os.environ.get("CLOUDFRONT_MEDIA_URL", "/media/")


def draft_publish_handler(ctx: RequestContext) -> dict:
    """POST /api/tenant/sites/{id}/draft-publish — render draft to S3 draft/ (Task 1.116)."""
    store, tenant_slug, site_id, site = load_site(ctx, "draft-publish", CONTENT_ROLES, "sites")
    template, features, media_base = _compile_inputs(store, tenant_slug, site)
    result = _draft_publish_site(store.table, _s3(), tenant_slug, site_id, site, template, media_base, features)
    return respond(200, {"draft": result})


def publish_handler(ctx: RequestContext) -> dict:
    """POST /api/tenant/sites/{id}/publish — publish site (Task 1.96)."""
    store, tenant_slug, site_id, site = load_site(ctx, "publish", MANAGE_ROLES)
    template, features, media_base = _compile_inputs(store, tenant_slug, site)
    result = _publish_site(store.table, _s3(), tenant_slug, site_id, site, template, media_base, features)
    return respond(200, {"publish": result})


def _s3():
    import boto3

    return boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1"))
