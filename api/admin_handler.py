"""
Superadmin API — GET /api/admin/tenants, POST /api/admin/tenants (Task 1.34),
GET /api/admin/tenants/{slug} (Task 1.22), PATCH /api/admin/tenants/{slug} (Task 1.29; also
PUT /api/admin/tenants/{slug}/settings), DELETE /api/admin/tenants/{slug} (Task 1.36),
GET /api/admin/edge-kvs (HostMappingKVS routing table + cross-tenant domain health).

Tenant detail and PATCH responses carry ``tier_defaults_by_tier`` ({TIER: {key: bool}}, billing rule
applied, JIN-168) so the superadmin form shows the resolved value of each module for any tier.

Requires Cognito auth and superadmin group membership.
"""

import json
import os
import re
from datetime import datetime, timezone

import boto3

import site_storage
from cloudflare_saas import CloudflareAPIError
from custom_domain_handler import remove_domain
from reserved_slugs import is_reserved_slug, reserved_slug_error
from request_context import RequestContext, respond
from tenant_store import DynamoDBTenantStore, entity_keys_tenant, retry_on_conflict
from tier_config import VALID_TIERS, tier_defaults
from dynamodb_helpers import (
    get_tenant_item,
    gsi1pk_user,
    gsi1sk_tenant_profile,
    gsi3pk_entity_user,
    gsi3sk_user,
    is_site_slug_entry,
    pk_tenant,
    query_by_site_slug,
    sk_user_profile,
)


def _tier_defaults_by_tier() -> dict[str, dict[str, bool]]:
    """{TIER: {key: bool}} for every tier (billing rule applied, JIN-168)."""
    return {t: tier_defaults(t) for t in VALID_TIERS}


def _json_response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


# Slug: lowercase alphanumeric + hyphen, max 60 chars
TENANT_SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$")


def _get_email_from_cognito_sub(sub: str, region: str) -> str:
    """Resolve Cognito sub to email via AdminGetUser."""
    if not sub:
        return ""
    try:
        client = boto3.client("cognito-idp", region_name=region)
        resp = client.admin_get_user(
            UserPoolId=os.environ.get("USER_POOL_ID", ""),
            Username=sub,
        )
        for attr in resp.get("UserAttributes", []):
            if attr.get("Name") == "email":
                return attr.get("Value", "")
    except Exception:
        pass
    return ""


def _get_user_email_name(event: dict, region: str) -> tuple[str, str]:
    """Fetch email and name from Cognito GetUser. Returns (email, name)."""
    auth = (event.get("headers") or {}).get("authorization") or (event.get("headers") or {}).get("Authorization") or ""
    if not auth.startswith("Bearer "):
        return "", ""
    token = auth[7:].strip()
    if not token:
        return "", ""
    try:
        client = boto3.client("cognito-idp", region_name=region)
        resp = client.get_user(AccessToken=token)
        email, name = "", ""
        for attr in resp.get("UserAttributes", []):
            if attr.get("Name") == "email":
                email = attr.get("Value", "")
            elif attr.get("Name") in ("name", "preferred_username"):
                if not name:
                    name = attr.get("Value", "")
        return email, name
    except Exception:
        return "", ""


def create_tenant_handler(ctx: RequestContext) -> dict:
    """
    POST /api/admin/tenants — create a new tenant (superadmin only).
    Body: { "slug": string (max 60), "name": string, "tier": "FREE"|"PRO"|"BUSINESS" }.
    Creates Tenant, User profile (creator as admin), and membership (GSI byUser).
    """
    sub = ctx.require_superadmin().identifier
    event = ctx.event

    body = _parse_body(event) or {}
    slug = (body.get("slug") or "").strip().lower().replace(" ", "-")
    name = (body.get("name") or "").strip()
    tier = (body.get("tier") or "FREE").upper()

    if not slug:
        return _json_response(400, {"error": "slug is required"})
    if len(slug) > 60:
        return _json_response(400, {"error": "slug must be at most 60 characters"})
    if not TENANT_SLUG_PATTERN.match(slug):
        return _json_response(
            400,
            {"error": "slug must be lowercase alphanumeric and hyphen (e.g. acme-corp, my-band)"},
        )
    if is_reserved_slug(slug):  # tenant slugs are {slug}.{domain} hosts too (T-18)
        return _json_response(400, reserved_slug_error(slug))
    if tier not in VALID_TIERS:
        return _json_response(400, {"error": "tier must be FREE, PRO, BUSINESS, or VIP"})

    if not name:
        name = slug.replace("-", " ").title()

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    # Validate slug uniqueness: tenant and site slugs share global namespace (Task 1.76)
    resp = table.get_item(Key=get_tenant_item(slug))
    if resp.get("Item"):
        return _json_response(409, {"error": f"Tenant already exists: {slug}"})

    # Reserve tenant slugs from site slugs: reject if slug is taken by a site
    slug_resp = table.query(**query_by_site_slug(slug))
    if any(is_site_slug_entry(i) for i in slug_resp.get("Items", [])):
        return _json_response(409, {"error": f"Slug '{slug}' is already in use by a site."})

    now = datetime.now(timezone.utc).isoformat()
    region = os.environ.get("AWS_REGION", "us-east-1")
    email, user_name = _get_user_email_name(event, region)

    # Create tenant (Task 1.88: storage_used_bytes default 0)
    store = DynamoDBTenantStore(table)
    if not store.create_tenant(slug, {  # byEntity GSI keys included (T-17); conditional (SEC-15)
        "name": name,
        "tier": tier,
        "owner_sub": sub,
        "storage_used_bytes": 0,
        "created_at": now,
        "updated_at": now,
    }):
        return _json_response(409, {"error": f"Tenant already exists: {slug}"})
    store.mark_site_meta_migrated(slug)  # no legacy SITE# rows to backfill

    # Create user profile (creator as admin) and membership
    profile_item = {
        "pk": pk_tenant(slug),
        "sk": sk_user_profile(sub),
        "gsi1pk": gsi1pk_user(sub),
        "gsi1sk": gsi1sk_tenant_profile(slug),
        "gsi3pk": gsi3pk_entity_user(),
        "gsi3sk": gsi3sk_user(slug, sub),
        "sub": sub,
        "email": email,
        "name": user_name or name,
        "role": "admin",
        "created_at": now,
        "updated_at": now,
    }
    table.put_item(Item=profile_item)

    return _json_response(
        201,
        {
            "slug": slug,
            "name": name,
            "tier": tier,
            "owner_sub": sub,
            "created_at": now,
            "updated_at": now,
        },
    )


def list_all_tenants_handler(ctx: RequestContext) -> dict:
    """
    GET /api/admin/tenants — list all tenants (superadmin only).
    """
    ctx.require_superadmin()

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    # Superadmin cross-tenant bypass via the byEntity GSI (ENTITY#TENANT), no Scan (T-17).
    tenants = [
        {
            "slug": t["slug"],
            "name": t.get("name", t["slug"]),
            "tier": t.get("tier", "FREE"),
            "owner_sub": t.get("owner_sub"),
        }
        for t in DynamoDBTenantStore(table).list_all_tenants()
        if t["slug"]
    ]

    # Sort by slug
    tenants.sort(key=lambda t: t["slug"])

    return _json_response(200, {"tenants": tenants})


def _parse_body(event: dict) -> dict | None:
    """Parse JSON body from event."""
    body = event.get("body")
    if not body:
        return None
    if isinstance(body, str):
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return None
    return body


def get_tenant_by_slug_handler(ctx: RequestContext, tenant_slug: str) -> dict:
    """
    GET /api/admin/tenants/{slug} — get any tenant by slug (superadmin only).
    """
    ctx.require_superadmin()

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    resp = table.get_item(Key=get_tenant_item(tenant_slug))
    item = resp.get("Item")

    if not item:
        return _json_response(404, {"error": f"Tenant not found: {tenant_slug}"})

    region = os.environ.get("AWS_REGION", "us-east-1")
    owner_sub = item.get("owner_sub")
    owner_email = _get_email_from_cognito_sub(owner_sub or "", region) if owner_sub else ""

    return _json_response(
        200,
        {
            "slug": tenant_slug,
            "name": item.get("name", tenant_slug),
            "tier": item.get("tier", "FREE"),
            "owner_sub": owner_sub,
            "owner_email": owner_email,
            "module_overrides": item.get("module_overrides") or {},
            "tier_defaults_by_tier": _tier_defaults_by_tier(),
            "storage_used_bytes": int(item.get("storage_used_bytes") or 0),
            "created_at": item.get("created_at"),
            "updated_at": item.get("updated_at"),
        },
    )


def patch_tenant_handler(ctx: RequestContext, tenant_slug: str) -> dict:
    """
    PATCH /api/admin/tenants/{slug} — update tier, name, module_overrides (superadmin only).
    Body: { "tier"?: "FREE"|"PRO"|"BUSINESS", "name"?: string, "module_overrides"?: map }.
    """
    ctx.require_superadmin()

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    resp = table.get_item(Key=get_tenant_item(tenant_slug))
    item = resp.get("Item")
    if not item:
        return _json_response(404, {"error": f"Tenant not found: {tenant_slug}"})

    body = _parse_body(ctx.event) or {}
    updates = []
    expr_vals = {}
    expr_names = {}

    if "tier" in body:
        tier = (body.get("tier") or "FREE").upper()
        if tier not in VALID_TIERS:
            return _json_response(400, {"error": "tier must be FREE, PRO, BUSINESS, or VIP"})
        updates.append("tier = :tier")
        expr_vals[":tier"] = tier

    if "name" in body:
        name = (body.get("name") or "").strip()
        updates.append("#n = :name")
        expr_names["#n"] = "name"
        expr_vals[":name"] = name if name else tenant_slug

    if "module_overrides" in body:
        mo = body.get("module_overrides")
        if not isinstance(mo, dict):
            return _json_response(400, {"error": "module_overrides must be a map"})
        # Validate keys: only known feature keys
        valid_keys = {
            "custom_domains",
            "advanced_analytics",
            "updates_blog",
            "events_shows",
            "media_gallery",
            "branding",
        }
        clean_mo = {k: bool(v) for k, v in mo.items() if k in valid_keys}
        updates.append("module_overrides = :mo")
        expr_vals[":mo"] = clean_mo

    owner = (body.get("owner_sub") or "").strip() if isinstance(body.get("owner_sub"), str) else ""
    if owner:
        updates.append("owner_sub = :owner")
        expr_vals[":owner"] = owner

    if not updates:
        return _json_response(400, {"error": "Provide at least one of: tier, name, module_overrides, owner_sub"})

    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    updates.append("updated_at = :u")
    expr_vals[":u"] = now
    # Self-heal the byEntity index entry (T-17).
    for attr, value in entity_keys_tenant(tenant_slug).items():
        updates.append(f"{attr} = :{attr}")
        expr_vals[f":{attr}"] = value

    update_expr = "SET " + ", ".join(updates)
    kwargs = {
        "Key": get_tenant_item(tenant_slug),
        "UpdateExpression": update_expr,
        "ExpressionAttributeValues": expr_vals,
    }
    if expr_names:
        kwargs["ExpressionAttributeNames"] = expr_names

    retry_on_conflict(lambda: table.update_item(**kwargs))  # JIN-313: upload-url reserves hold the tenant row

    # Fetch updated item
    resp = table.get_item(Key=get_tenant_item(tenant_slug))
    updated = resp.get("Item", {})
    owner_sub = updated.get("owner_sub")
    return _json_response(
        200,
        {
            "slug": tenant_slug,
            "name": updated.get("name", tenant_slug),
            "tier": updated.get("tier", "FREE"),
            "owner_sub": owner_sub,
            "owner_email": _get_email_from_cognito_sub(owner_sub, os.environ.get("AWS_REGION", "us-east-1")) if owner_sub else "",
            "module_overrides": updated.get("module_overrides") or {},
            "tier_defaults_by_tier": _tier_defaults_by_tier(),
            "updated_at": updated.get("updated_at"),
        },
    )


def delete_tenant_handler(ctx: RequestContext, tenant_slug: str) -> dict:
    """DELETE /api/admin/tenants/{slug} — cascade delete the tenant partition. Also removes the
    tenant's custom domains (Cloudflare + KVS) and its sites' {slug}.{domain} KVS mappings."""
    ctx.require_superadmin()
    store = DynamoDBTenantStore()
    if not store.get_tenant(tenant_slug):
        return respond(404, {"error": f"Tenant not found: {tenant_slug}"})
    from publish_handler import _base_domain

    for row in store.list_domains(tenant_slug):
        try:
            remove_domain(store.table, row)
        except CloudflareAPIError as e:  # SEC-21: stop; nothing orphaned, the delete is retryable
            return _json_response(e.http_status, e.to_response_body())
    for site in store.list_sites(tenant_slug):
        if site.get("slug"):
            site_storage.delete_host_mapping(f"{site['slug']}.{_base_domain()}")
    site_storage.default_storage().delete_files(tenant_slug)  # before rows: a failure stays retryable
    site_storage.media_storage().delete_files(tenant_slug)  # SEC-28: uploads go with the tenant
    store.delete_tenant_cascade(tenant_slug)
    return respond(204)


def edge_kvs_handler(ctx: RequestContext) -> dict:
    """GET /api/admin/edge-kvs (superadmin only).

    entries: HostMappingKVS routing keys (internal "__" keys such as the preview JWT secret are
    never returned; [] when SITE_HOSTS_KVS_ARN is unset). domains: every custom domain across
    tenants (explicit superadmin cross-tenant bypass)."""
    ctx.require_superadmin()
    entries = sorted(site_storage.list_host_mappings(), key=lambda e: e["hostname"])
    domains = [
        {
            "domain": row["sk"][len("DOMAIN#"):],
            "tenant_slug": row["pk"][len("TENANT#"):],
            "site_id": row.get("site_id", ""),
            "status": row.get("status", ""),
            "cf_status": row.get("cf_status"),
            "ssl_status": row.get("ssl_status"),
        }
        for row in DynamoDBTenantStore().list_all_domains()
    ]
    domains.sort(key=lambda d: (d["tenant_slug"], d["domain"]))
    return respond(200, {"entries": entries, "domains": domains})
