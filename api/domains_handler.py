"""
Domains API — GET/POST/DELETE /api/tenant/domains[/{domain}[/activate]]
(also serves /api/admin/tenants/{slug}/domains).

Custom domains require the ``custom_domains`` feature: Pro+ tier with billing on, every tier while
billing is off (JIN-168, ``tier_config.BILLING_OFF_GRANTS``), or a module override; an
impersonating superadmin bypasses the tier gate. A tenant may hold at most
``tier_config.max_domains(tier)`` domain rows, pending and active (JIN-168, billing on or off).
A superadmin ``false`` override is not a durable kill switch (the tenant can switch the module back
on while its tier grants it); for abuse, remove the tenant's domains. Domains are Cloudflare for SaaS custom
hostnames (``CNAME -> proxy.echonin9.com``, apex + www, SEC-05 TXT proof first) managed through ``custom_domain_handler``, which keeps
Cloudflare, HostMappingKVS and the DOMAIN# row in sync.
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

from cloudflare_saas import CloudflareAPIError, InvalidDomainError, validate_domain
from custom_domain_handler import (
    CNAME_TARGET, STATUS_ACTIVE, VERIFY_PREFIX, domain_to_response, needs_refresh, refresh_domain_status,
    register_domain, remove_domain,
)
from request_context import HttpError, RequestContext, respond
from tenant_store import DynamoDBTenantStore
from tier_config import max_domains, tier_has_feature

BASE_PATH = "/api/tenant/domains"
MANAGE_ROLES = ("admin", "manager")
REFRESH_MIN_INTERVAL = timedelta(seconds=30)  # per-row Cloudflare status-poll throttle (T-18)


def _cf_error(err: CloudflareAPIError) -> dict:
    return respond(err.http_status, err.to_response_body())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _checked_recently(item: dict, now: datetime) -> bool:
    """True if Cloudflare was polled for this row less than REFRESH_MIN_INTERVAL ago."""
    raw = item.get("last_checked_at")
    if not raw:
        return False
    try:
        last = datetime.fromisoformat(str(raw))
    except ValueError:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return timedelta(0) <= now - last < REFRESH_MIN_INTERVAL


def _refresh_pending(table, items: list[dict]) -> list[dict]:
    """Poll Cloudflare for non-ACTIVE domains (best-effort; errors keep stored status).

    The UI polls every 10 s, so a row checked within REFRESH_MIN_INTERVAL is served from
    DynamoDB as-is (T-18). ``POST .../activate`` always re-checks.
    """
    now = _utcnow()
    for item in items:
        if not needs_refresh(item):
            continue
        if _checked_recently(item, now):
            continue
        refresh_domain_status(table, item)
    return items


def _create_domain(store, tenant_slug: str, body: dict) -> dict:
    site_id = (body.get("site_id") or "").strip()
    if not (body.get("domain") or "").strip():
        return respond(400, {"error": "domain is required."})
    if not site_id:
        return respond(400, {"error": "site_id is required."})
    try:
        domain = validate_domain(body.get("domain"))
        if domain.startswith("www."):  # the apex is what's entered; www.<apex> comes with it
            domain = validate_domain(domain[len("www."):])
    except InvalidDomainError as e:
        return respond(400, {"error": str(e)})
    if store.get_site(tenant_slug, site_id) is None:
        return respond(404, {"error": "Site not found."})
    if store.get_domain(tenant_slug, domain):
        return respond(409, {"error": "Domain already exists for this tenant."})
    tier = ((store.get_tenant(tenant_slug) or {}).get("tier") or "FREE").upper()
    cap = max_domains(tier)
    if cap is not None and len(store.list_domains(tenant_slug)) >= cap:  # JIN-168: pending + active rows
        return respond(403, {"error": f"{tier.title()} tier allows {cap} custom domains.", "upgrade_required": True})
    if store.domain_owner(domain) or store.domain_owner(f"www.{domain}"):
        return respond(409, {"error": "Domain is already in use by another site."})
    out = domain_to_response(register_domain(store.table, tenant_slug, domain, site_id))
    return respond(201, {"domain": out, "message": (
        f"Add TXT {VERIFY_PREFIX}.{domain} = {out['validation_records'][0]['value']}, then point {domain} "
        f"and www.{domain} at {CNAME_TARGET} (ALIAS/ANAME for the apex, CNAME for www)."
    )})


def _activate_domain(store, item: dict, domain: str) -> dict:
    """Re-check Cloudflare status now (registers legacy rows lacking cf_hostname_id)."""
    if not needs_refresh(item):
        return respond(400, {"error": "Domain already ACTIVE. No activation needed."})
    try:
        refresh_domain_status(store.table, item, raise_errors=True)
    except CloudflareAPIError as e:
        return _cf_error(e)
    out = domain_to_response(item)
    if out["status"] == STATUS_ACTIVE:
        message = "Domain is active."
    else:
        message = (
            f"Add the {VERIFY_PREFIX} TXT record, then point {domain} and www.{domain} at {out['cname_target']} "
            "(ALIAS/ANAME for the apex, CNAME for www). SSL is issued automatically once verified."
        )
    return respond(200, {
        "domain": out,
        "validation_records": out["validation_records"],
        "acm_validation_records": out["validation_records"],
        "message": message,
    })


def domains_handler(ctx: RequestContext) -> dict:
    tenant_slug, _ = ctx.require_tenant_member()
    if not ctx.is_impersonating:
        try:
            ctx.require_feature("custom_domains")
        except HttpError:
            tier = ((ctx.tenant_item or {}).get("tier") or "FREE").upper()
            if tier_has_feature(tier, "custom_domains"):
                # The tier grants it, so the module was switched off (tenant or superadmin override).
                return respond(403, {
                    "error": "Custom Domains is switched off for this tenant. Turn it on in Modules.",
                    "tier": tier, "upgrade_required": False,
                })
            return respond(403, {
                "error": "Custom Domains requires Pro, Business, or VIP tier.", "tier": tier, "upgrade_required": True,
            })
    store = DynamoDBTenantStore()
    method = ctx.method
    parts = [p for p in ctx.path[len(BASE_PATH):].split("/") if p]
    domain = unquote(parts[0]).lower() if parts else None
    suffix = "/".join(parts[1:])

    if method == "GET" and not domain:
        items = _refresh_pending(store.table, store.list_domains(tenant_slug))
        return respond(200, {"domains": [domain_to_response(i) for i in items]})
    if method == "GET" and not suffix:
        item = store.get_domain(tenant_slug, domain)
        if not item:
            return respond(404, {"error": "Domain not found."})
        return respond(200, {"domain": domain_to_response(_refresh_pending(store.table, [item])[0])})

    if method not in ("POST", "DELETE"):
        return respond(405, {"error": "Method not allowed."})
    ctx.require_permission("domains", MANAGE_ROLES)
    if method == "POST" and not domain:
        return _create_domain(store, tenant_slug, ctx.json_body())
    item = store.get_domain(tenant_slug, domain) if domain else None
    if method == "DELETE" and domain and not suffix:
        if not item:
            return respond(404, {"error": "Domain not found."})
        try:
            remove_domain(store.table, item)
        except CloudflareAPIError as e:
            return _cf_error(e)
        return respond(204)
    if method == "POST" and suffix == "activate":
        if not item:
            return respond(404, {"error": "Domain not found."})
        return _activate_domain(store, item, domain)
    return respond(405, {"error": "Method not allowed."})
