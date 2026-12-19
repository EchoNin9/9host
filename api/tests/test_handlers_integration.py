"""
Handler integration tests (T-09): full ``handler.lambda_handler`` round-trips against the moto
9host-main table, with real RequestContext auth (RS256 Cognito tokens via a patched JWKS fetch,
HS256 TUSER site tokens via a patched secret fetch).

Covers Bug #3 (site listing never reads content rows), Bug #4 (media delete storage floor),
Bug #5 (impersonating superadmin edits content), Bug #1 (/api/tenant/default-site removed),
the admin/tenant CRUD unification, host-mapping hygiene, /api/admin/edge-kvs and the
sanitized 500 boundary (Bug #8).
"""

import base64
import json
import time

import boto3
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

import handler
import request_context as rc
import secrets_cache
import site_storage
from tenant_store import DynamoDBTenantStore, entity_keys_domain

ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_dummy"  # conftest USER_POOL_ID
KID = "kid-1"
JWT_SECRET = "integration-test-tuser-secret-0123456789"


@pytest.fixture(scope="module")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def api(dynamodb_table, rsa_key, monkeypatch):
    """Seeded tenant 'acme' (PRO) with an admin member; S3 media bucket; auth seams patched."""
    rc.clear_jwks_cache()
    secrets_cache.clear_cache()
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(rsa_key.public_key()))
    jwk.update({"kid": KID, "alg": "RS256", "use": "sig"})
    monkeypatch.setattr(rc, "_fetch_jwks", lambda url: {"keys": [jwk]})
    monkeypatch.setattr(secrets_cache, "_fetch_secret_string", lambda sid: JWT_SECRET)
    monkeypatch.delenv("SITE_HOSTS_KVS_ARN", raising=False)

    removed: list[str] = []
    monkeypatch.setattr(site_storage, "delete_host_mapping", lambda h: removed.append(h) or True)
    storage = site_storage.InMemorySiteStorage()
    monkeypatch.setattr(site_storage, "default_storage", lambda: storage)

    dynamodb_table.put_item(Item={"pk": "TENANT#acme", "sk": "TENANT", "tier": "PRO", "name": "Acme"})
    DynamoDBTenantStore(dynamodb_table).put_member("acme", {"sub": "owner-1", "role": "admin", "name": "Owner"})
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="9host-media")
    yield type("Api", (), {"table": dynamodb_table, "key": rsa_key, "removed_mappings": removed, "storage": storage})
    rc.clear_jwks_cache()
    secrets_cache.clear_cache()


def cognito(key, sub, groups=None):
    now = int(time.time())
    claims = {"sub": sub, "iss": ISSUER, "token_use": "access", "iat": now, "exp": now + 3600}
    if groups:
        claims["cognito:groups"] = groups
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": KID})


def tuser(username="ed", role="member", tenant="acme"):
    """Mint a site token; also create the TUSER row (if absent) since tokens are re-checked (SEC-04)."""
    now = int(time.time())
    try:
        boto3.resource("dynamodb", region_name="us-east-1").Table("9host-main").put_item(
            Item={"pk": f"TENANT#{tenant}", "sk": f"TUSER#{username}", "username": username, "role": role},
            ConditionExpression="attribute_not_exists(pk)",
        )
    except boto3.client("dynamodb", region_name="us-east-1").exceptions.ConditionalCheckFailedException:
        pass
    return jwt.encode(
        {"username": username, "tenant_slug": tenant, "role": role, "user_type": "tenant_user",
         "iat": now, "exp": now + 3600},
        JWT_SECRET, algorithm="HS256",
    )


def call(method, path, token=None, tenant="acme", body=None, headers=None, query=None):
    h = {"x-tenant-slug": tenant} if tenant else {}
    if token:
        h["authorization"] = f"Bearer {token}"
    h.update(headers or {})
    event = {"rawPath": path, "requestContext": {"http": {"method": method}, "requestId": "req-9"}, "headers": h}
    if body is not None:
        event["body"] = json.dumps(body)
    if query:
        event["queryStringParameters"] = query
    resp = handler.lambda_handler(event, None)
    assert resp["headers"]["Access-Control-Allow-Origin"] == "*"
    return resp["statusCode"], (json.loads(resp["body"]) if resp.get("body") else None)


def owner(api):
    return cognito(api.key, "owner-1")


def superadmin(api):
    return cognito(api.key, "super-1", ["superadmin"])


def create_site(api, token=None, slug="band", headers=None):
    code, body = call("POST", "/api/tenant/sites", token or owner(api), body={"name": "Band", "slug": slug}, headers=headers)
    assert code == 201, body
    return body["site"]["id"]


# ---------------------------------------------------------------------------
# Auth: 401 / 403 / Bug #5 impersonation
# ---------------------------------------------------------------------------


def test_unauthenticated_gets_401(api):
    assert call("GET", "/api/tenant/sites")[0] == 401
    assert call("GET", "/api/tenant/users")[0] == 401


def test_non_member_gets_403(api):
    stranger = cognito(api.key, "stranger-1")
    code, body = call("GET", "/api/tenant/sites", stranger)
    assert code == 403 and "Not a member" in body["error"]
    assert call("POST", "/api/tenant/sites", stranger, body={"name": "x"})[0] == 403


def test_superadmin_impersonating_tenant_crud_all_content(api):
    """Bug #5: X-Impersonate-Tenant superadmin (not a member) creates/edits/deletes everything."""
    sa = superadmin(api)
    imp = {"x-impersonate-tenant": "acme"}
    site_id = create_site(api, sa, headers=imp)
    base = f"/api/tenant/sites/{site_id}"

    for entity, key, create, update, item_id_field in [
        ("pages", "page", {"path": "about", "title": "About", "status": "PUBLISHED"}, {"title": "About us"}, "path"),
        ("posts", "post", {"slug": "hello", "title": "Hello"}, {"title": "Hello again", "slug": "hello-2"}, "id"),
        ("events", "event", {"title": "Gig", "event_date": "2026-12-01"}, {"venue": "Hall"}, "id"),
    ]:
        code, body = call("POST", f"{base}/{entity}", sa, body=create, headers=imp)
        assert code == 201, (entity, body)
        item_id = body[key][item_id_field]
        code, body = call("PUT", f"{base}/{entity}/{item_id}", sa, body=update, headers=imp)
        assert code == 200, (entity, body)
        assert all(body[key][k] == v for k, v in update.items())
        code, body = call("GET", f"{base}/{entity}", sa, headers=imp)
        assert code == 200 and len(body[entity]) == 1
        assert call("DELETE", f"{base}/{entity}/{item_id}", sa, headers=imp) == (204, None)
        assert call("GET", f"{base}/{entity}/{item_id}", sa, headers=imp)[0] == 404

    s3 = boto3.client("s3", region_name="us-east-1")
    s3.put_object(Bucket="9host-media", Key=f"acme/{site_id}/a.png", Body=b"x" * 100)
    code, body = call("POST", f"{base}/media", sa, body={"s3_key": f"acme/{site_id}/a.png", "caption": "A"}, headers=imp)
    assert code == 201, body
    media_id = body["media"]["id"]
    code, body = call("PUT", f"{base}/media/{media_id}", sa, body={"caption": "B", "sort_order": "3"}, headers=imp)
    assert code == 200 and body["media"]["caption"] == "B" and body["media"]["sort_order"] == 3
    assert call("DELETE", f"{base}/media/{media_id}", sa, headers=imp) == (204, None)


def test_superadmin_on_admin_path_edits_content(api):
    site_id = create_site(api)
    code, body = call("POST", f"/api/admin/tenants/acme/sites/{site_id}/pages", superadmin(api), tenant=None,
                      body={"path": "home", "title": "Home"})
    assert code == 201 and body["page"]["path"] == "home"
    code, body = call("GET", f"/api/tenant/sites/{site_id}/pages/home", owner(api))
    assert code == 200 and body["page"]["title"] == "Home"


def test_legacy_editor_role_is_treated_as_member(api):
    """T-27: built-in 'editor' was dropped; a stored/issued 'editor' resolves to 'member'."""
    site_id = create_site(api)
    ed = tuser(role="editor")
    base = f"/api/tenant/sites/{site_id}/pages"
    assert call("POST", base, ed, body={"path": "news", "title": "News"})[0] == 403
    assert call("GET", base, ed)[0] == 200
    assert call("GET", "/api/tenant/sites", ed)[0] == 200

    assert call("GET", "/api/tenant/users", ed)[0] == 403
    assert call("GET", "/api/tenant/tusers", ed)[0] == 403
    assert call("POST", "/api/tenant/tusers", ed, body={"username": "x", "password": "password1"})[0] == 403
    assert call("GET", "/api/tenant/roles", ed)[0] == 403
    assert call("POST", "/api/tenant/sites", ed, body={"name": "Nope"})[0] == 403
    # A TUSER token is locked to its own tenant.
    assert call("GET", "/api/tenant/sites", tuser(tenant="other"))[0] == 403


def test_member_role_cannot_edit_content(api):
    site_id = create_site(api)
    member = tuser(role="member")
    assert call("GET", f"/api/tenant/sites/{site_id}/pages", member)[0] == 200
    assert call("POST", f"/api/tenant/sites/{site_id}/pages", member, body={"path": "x"})[0] == 403


# ---------------------------------------------------------------------------
# Bug #3: GET /api/tenant/sites returns only sites, never reads content rows
# ---------------------------------------------------------------------------


def test_list_sites_only_sites_and_consistent_after_crud(api, monkeypatch):
    tok = owner(api)
    a = create_site(api, slug="alpha")
    b = create_site(api, slug="beta")
    for site_id in (a, b):
        call("POST", f"/api/tenant/sites/{site_id}/pages", tok, body={"path": "home"})
        call("POST", f"/api/tenant/sites/{site_id}/posts", tok, body={"slug": "p1"})
        call("POST", f"/api/tenant/sites/{site_id}/events", tok, body={"title": "e"})

    # The first-ever list does TenantStore's one-time lazy SITE# -> SITE_META# backfill (T-03);
    # every later list reads only SITE_META#.
    call("GET", "/api/tenant/sites", tok)
    prefixes: list[str] = []
    real = DynamoDBTenantStore._query_prefix
    monkeypatch.setattr(
        DynamoDBTenantStore, "_query_prefix", lambda self, pk, p, **kw: prefixes.append(p) or real(self, pk, p, **kw)
    )
    code, body = call("GET", "/api/tenant/sites", tok)
    assert code == 200
    assert sorted(s["slug"] for s in body["sites"]) == ["alpha", "beta"]
    assert set(body["sites"][0]) >= {"id", "name", "slug", "status", "template_id", "published_version"}
    assert not any(p.startswith("SITE#") for p in prefixes), prefixes

    assert call("PUT", f"/api/tenant/sites/{a}", tok, body={"name": "Alpha 2", "slug": "alpha-2"})[0] == 200
    sites = {s["id"]: s for s in call("GET", "/api/tenant/sites", tok)[1]["sites"]}
    assert sites[a]["name"] == "Alpha 2" and sites[a]["slug"] == "alpha-2"

    assert call("DELETE", f"/api/tenant/sites/{b}", tok) == (204, None)
    prefixes.clear()
    assert [s["id"] for s in call("GET", "/api/tenant/sites", tok)[1]["sites"]] == [a]
    assert prefixes == ["SITE_META#"]
    assert call("GET", f"/api/tenant/sites/{b}/pages", tok)[0] == 404
    # Cascade removed the deleted site's content rows.
    assert DynamoDBTenantStore(api.table).list_content("acme", b, "PAGE") == []


def test_slug_conflicts(api):
    create_site(api, slug="taken")
    tok = owner(api)
    assert call("POST", "/api/tenant/sites", tok, body={"name": "X", "slug": "taken"})[0] == 409
    assert call("POST", "/api/tenant/sites", tok, body={"name": "X", "slug": "acme"})[0] == 409  # tenant slug


# ---------------------------------------------------------------------------
# Host-mapping hygiene
# ---------------------------------------------------------------------------


def test_slug_change_and_delete_remove_kvs_mappings(api):
    tok = owner(api)
    site_id = create_site(api, slug="old-slug")
    call("PUT", f"/api/tenant/sites/{site_id}", tok, body={"slug": "new-slug"})
    assert api.removed_mappings == ["old-slug.echo9.net"]

    api.table.put_item(Item={
        "pk": "TENANT#acme", "sk": "DOMAIN#myband.com", "gsi2pk": "DOMAIN#myband.com", "gsi2sk": "TENANT#acme",
        "site_id": site_id, "status": "ACTIVE",
    })
    assert call("DELETE", f"/api/tenant/sites/{site_id}", tok) == (204, None)
    assert set(api.removed_mappings[1:]) == {"myband.com", "new-slug.echo9.net"}
    assert api.table.get_item(Key={"pk": "TENANT#acme", "sk": "DOMAIN#myband.com"}).get("Item") is None


def test_site_delete_removes_apex_only_and_www_domains(api):
    """JIN-272: an apex-only row frees one KVS key; a www row frees both."""
    tok = owner(api)
    site_id = create_site(api, slug="both-kinds")
    for domain, www in (("apex.com", False), ("both.com", True)):
        api.table.put_item(Item={
            "pk": "TENANT#acme", "sk": f"DOMAIN#{domain}", "gsi2pk": f"DOMAIN#{domain}", "gsi2sk": "TENANT#acme",
            "site_id": site_id, "status": "ACTIVE", "www": www,
        })
    assert call("DELETE", f"/api/tenant/sites/{site_id}", tok) == (204, None)
    assert sorted(api.removed_mappings) == ["apex.com", "both-kinds.echo9.net", "both.com", "www.both.com"]
    for domain in ("apex.com", "both.com"):
        assert api.table.get_item(Key={"pk": "TENANT#acme", "sk": f"DOMAIN#{domain}"}).get("Item") is None


# ---------------------------------------------------------------------------
# T-14: S3 cleanup on site / tenant delete; migration marker on tenant create
# ---------------------------------------------------------------------------


def _seed_files(storage, *prefixes):
    for prefix in prefixes:
        for key in ("published/current/index.html", "draft/index.html"):
            storage._put(f"{prefix}{key}", b"x", "text/html")


def test_site_delete_empties_storage_prefix(api):
    tok = owner(api)
    gone, keep = create_site(api, slug="gone"), create_site(api, slug="keep")
    _seed_files(api.storage, f"acme/{gone}/", f"acme/{keep}/", f"acme2/{gone}/")
    assert call("DELETE", f"/api/tenant/sites/{gone}", tok) == (204, None)
    assert not any(k.startswith(f"acme/{gone}/") for k in api.storage.objects)
    assert any(k.startswith(f"acme/{keep}/") for k in api.storage.objects)
    assert any(k.startswith(f"acme2/{gone}/") for k in api.storage.objects)  # other tenant untouched


def test_tenant_delete_empties_storage_prefix(api):
    site_id = create_site(api)
    _seed_files(api.storage, f"acme/{site_id}/", "acme-other/s1/")
    api.storage._put("acme/default.json", b"{}", "application/json")
    assert call("DELETE", "/api/admin/tenants/acme", superadmin(api), tenant=None) == (204, None)
    assert sorted(api.storage.objects) == ["acme-other/s1/draft/index.html", "acme-other/s1/published/current/index.html"]


def test_new_tenant_first_list_sites_skips_legacy_query(api, monkeypatch):
    tok = cognito(api.key, "founder-1")
    code, body = call("POST", "/api/tenants", tok, tenant=None, body={"slug": "fresh"})
    assert code == 201, body
    prefixes: list[str] = []
    real = DynamoDBTenantStore._query_prefix
    monkeypatch.setattr(
        DynamoDBTenantStore, "_query_prefix", lambda self, pk, p: prefixes.append(p) or real(self, pk, p)
    )
    code, body = call("GET", "/api/tenant/sites", tok, tenant="fresh")
    assert code == 200 and body["sites"] == []
    assert not any(p.startswith("SITE#") for p in prefixes), prefixes


def test_admin_created_tenant_has_migration_marker(api, monkeypatch):
    code, body = call("POST", "/api/admin/tenants", superadmin(api), tenant=None, body={"slug": "fresh2"})
    assert code == 201, body
    assert api.table.get_item(Key={"pk": "TENANT#fresh2", "sk": "MIGRATION#SITE_META"}).get("Item")


# ---------------------------------------------------------------------------
# Bug #4: media delete decrements storage with a floor at 0
# ---------------------------------------------------------------------------


def _storage(api):
    return int(api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})["Item"].get("storage_used_bytes", 0))


def test_media_storage_accounting_floor_at_zero(api, monkeypatch):
    import upload_reservations

    tok = owner(api)
    site_id = create_site(api)
    s3 = boto3.client("s3", region_name="us-east-1")
    code, up = call("POST", f"/api/tenant/sites/{site_id}/upload-url", tok, body={"content_length": 500, "filename": "big.jpg"})
    assert code == 200 and _storage(api) == 500  # reserved at issuance (SEC-09)
    s3.put_object(Bucket="9host-media", Key=up["key"], Body=b"x" * 500)
    code, body = call("POST", f"/api/tenant/sites/{site_id}/media", tok, body={"s3_key": up["key"]})
    assert code == 201 and _storage(api) == 500  # not counted twice
    media_id = body["media"]["id"]

    api.table.update_item(
        Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :v",
        ExpressionAttributeValues={":v": 120},
    )
    later = int(time.time()) + 3600  # past the upload window (JIN-311): the delete releases at once
    monkeypatch.setattr(upload_reservations, "now_epoch", lambda: later)
    assert call("DELETE", f"/api/tenant/sites/{site_id}/media/{media_id}", tok) == (204, None)
    assert _storage(api) == 0
    assert "Contents" not in s3.list_objects_v2(Bucket="9host-media")


def test_upload_url_enforces_storage_quota(api):
    """SEC-09: claimed bytes are reserved against the tier quota; the POST is capped at the claim."""
    from tier_config import storage_quota_bytes

    tok = owner(api)
    site_id = create_site(api)
    tier = api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})["Item"].get("tier", "FREE")
    quota = storage_quota_bytes(tier)
    api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :v",
                          ExpressionAttributeValues={":v": quota - 1000})
    code, up = call("POST", f"/api/tenant/sites/{site_id}/upload-url", tok, body={"content_length": 1000, "filename": "a.png"})
    assert code == 200 and _storage(api) == quota
    policy = json.loads(base64.b64decode(up["fields"]["policy"]))
    assert ["content-length-range", 0, 1000] in policy["conditions"]
    code, body = call("POST", f"/api/tenant/sites/{site_id}/upload-url", tok, body={"content_length": 1, "filename": "b.png"})
    assert code == 413 and "quota" in body["error"]
    assert _storage(api) == quota


def test_media_rejects_foreign_s3_key(api):
    site_id = create_site(api)
    code, _ = call("POST", f"/api/tenant/sites/{site_id}/media", owner(api), body={"s3_key": "other/x/a.png"})
    assert code == 400


# ---------------------------------------------------------------------------
# Admin/tenant unification
# ---------------------------------------------------------------------------


def test_admin_sites_route_matches_tenant_route(api):
    create_site(api, slug="one")
    create_site(api, slug="two")
    tenant_view = call("GET", "/api/tenant/sites", owner(api))
    admin_view = call("GET", "/api/admin/tenants/acme/sites", superadmin(api), tenant=None)
    assert tenant_view[0] == admin_view[0] == 200
    assert admin_view[1] == tenant_view[1]


def test_admin_tenant_routes_require_superadmin(api):
    assert call("GET", "/api/admin/tenants/acme/sites", owner(api))[0] == 403
    assert call("GET", "/api/admin/tenants/acme/sites", tenant=None)[0] == 401
    code, body = call("GET", "/api/admin/tenants/ghost/sites", superadmin(api), tenant=None)
    assert code == 404 and "Tenant not found" in body["error"]


def test_admin_users_and_tusers_delegate(api):
    sa = superadmin(api)
    code, body = call("POST", "/api/admin/tenants/acme/users", sa, tenant=None,
                      body={"type": "tuser", "username": "jane", "password": "longpassword", "role": "member"})
    assert code == 201 and body["user"]["sub"] == "jane" and body["user"]["type"] == "tuser"
    code, body = call("GET", "/api/admin/tenants/acme/tusers", sa, tenant=None)
    assert code == 200 and [u["username"] for u in body["users"]] == ["jane"]
    assert "password_hash" not in json.dumps(body)
    code, body = call("GET", "/api/admin/tenants/acme/users", sa, tenant=None)
    assert code == 200 and [u["sub"] for u in body["users"]] == ["owner-1"]
    assert call("PUT", "/api/admin/tenants/acme/users/jane/permissions", sa, tenant=None,
                body={"permissions": {"domains": False}})[1]["permissions"]["domains"] is False
    assert call("DELETE", "/api/admin/tenants/acme/users/jane", sa, tenant=None) == (204, None)
    # Member management writes stay superadmin-only on the tenant route.
    assert call("POST", "/api/tenant/users", owner(api), body={"sub": "x"})[0] == 403


def test_admin_settings_put_updates_tier(api, monkeypatch):
    code, body = call("PUT", "/api/admin/tenants/acme/settings", superadmin(api), tenant=None, body={"tier": "BUSINESS"})
    assert code == 200 and body["tier"] == "BUSINESS"


# ---------------------------------------------------------------------------
# Bug #1: default-site route removed; unknown routes 404
# ---------------------------------------------------------------------------


def test_default_site_route_is_gone(api):
    assert call("GET", "/api/tenant/default-site", owner(api))[0] == 404
    assert call("GET", "/api/tenant/default-site")[0] == 404


# ---------------------------------------------------------------------------
# GET /api/admin/edge-kvs
# ---------------------------------------------------------------------------


class FakeKVS:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def list_keys(self, **kwargs):
        self.calls.append(kwargs)
        return self.pages[len(self.calls) - 1]


def test_edge_kvs_superadmin_only_and_hides_internal_keys(api, monkeypatch):
    assert call("GET", "/api/admin/edge-kvs", tenant=None)[0] == 401
    assert call("GET", "/api/admin/edge-kvs", owner(api), tenant=None)[0] == 403

    # KVS not configured -> empty entries, still 200.
    code, body = call("GET", "/api/admin/edge-kvs", superadmin(api), tenant=None)
    assert code == 200 and body == {"entries": [], "domains": []}

    # Rows written after the byEntity backfill marker carry their GSI keys, as register_domain does (T-17).
    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "DOMAIN#myband.com", "site_id": "s1", "status": "ACTIVE",
                             "cf_status": "active", "ssl_status": "active",
                             **entity_keys_domain("acme", "myband.com")})
    api.table.put_item(Item={"pk": "TENANT#zeta", "sk": "DOMAIN#zeta.org", "site_id": "z1",
                             "status": "PENDING_VALIDATION", **entity_keys_domain("zeta", "zeta.org")})
    fake = FakeKVS([
        {"Items": [
            {"Key": "__preview_jwt_secret__", "Value": "super-secret-key"},
            {"Key": "jinks1.echo9.net", "Value": '{"tenant":"acme","site_id":"s1"}'},
        ], "NextToken": "page2"},
        {"Items": [{"Key": "myband.com", "Value": '{"tenant":"acme","site_id":"s1"}'}, {"Key": "__other__", "Value": "x"}]},
    ])
    monkeypatch.setenv("SITE_HOSTS_KVS_ARN", "arn:aws:cloudfront::1:key-value-store/kvs")
    monkeypatch.setattr(site_storage, "_get_kvs_client", lambda: fake)

    code, body = call("GET", "/api/admin/edge-kvs", superadmin(api), tenant=None)
    assert code == 200
    assert body["entries"] == [
        {"hostname": "jinks1.echo9.net", "tenant": "acme", "site_id": "s1"},
        {"hostname": "myband.com", "tenant": "acme", "site_id": "s1"},
    ]
    assert fake.calls[1]["NextToken"] == "page2"
    assert "super-secret-key" not in json.dumps(body) and "__" not in json.dumps(body["entries"])
    assert body["domains"] == [
        {"domain": "myband.com", "tenant_slug": "acme", "site_id": "s1", "status": "ACTIVE",
         "cf_status": "active", "ssl_status": "active"},
        {"domain": "zeta.org", "tenant_slug": "zeta", "site_id": "z1", "status": "PENDING_VALIDATION",
         "cf_status": None, "ssl_status": None},
    ]


# ---------------------------------------------------------------------------
# Bug #8: handler exceptions become a sanitized 500
# ---------------------------------------------------------------------------


def test_handler_exception_returns_sanitized_500(api, monkeypatch, capsys):
    def boom(ctx):
        raise RuntimeError("kaboom secret detail")

    monkeypatch.setattr(handler, "sites_handler", boom)
    code, body = call("GET", "/api/tenant/sites", owner(api))
    assert code == 500
    assert body == {"error": "Internal server error", "request_id": "req-9"}
    assert "kaboom" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# T-32a: tenant template forks were dropped (ADR-0003 owner answer 6)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/tenant/templates"), ("POST", "/api/tenant/templates/fork"),
    ("PUT", "/api/tenant/templates/mine"), ("DELETE", "/api/tenant/templates/mine"),
])
def test_tenant_fork_endpoints_gone(api, method, path):
    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "TEMPLATE#mine", "name": "Mine"})
    assert call(method, path, owner(api), body={"template_slug": "basic"} if method != "GET" else None)[0] == 404
    assert api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TEMPLATE#mine"}).get("Item")  # data kept


# ---------------------------------------------------------------------------
# T-12: draft-preview tokens use a derived key, never the raw TUSER secret
# ---------------------------------------------------------------------------


def test_draft_token_signed_with_derived_key_not_raw_secret(api):
    import hashlib

    site_id = create_site(api)
    code, body = call("GET", f"/api/tenant/sites/{site_id}/draft-token", owner(api))
    assert code == 200, body
    derived = hashlib.sha256(f"{JWT_SECRET}:9host-preview-v1".encode()).hexdigest()
    claims = jwt.decode(body["token"], derived, algorithms=["HS256"])
    assert claims["type"] == "draft" and claims["tenant_slug"] == "acme" and claims["site_id"] == site_id
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(body["token"], JWT_SECRET, algorithms=["HS256"])


def test_users_module_permission_round_trips(api):
    DynamoDBTenantStore(api.table).put_member("acme", {"sub": "jane", "role": "member", "name": "Jane"})
    path = "/api/tenant/users/jane/permissions"
    code, body = call("PUT", path, owner(api), body={"permissions": {"users": False}})
    assert code == 200 and body["permissions"]["users"] is False
    assert call("GET", path, owner(api))[1]["permissions"]["users"] is False


def test_tenant_owner_email_cached_five_minutes(api, monkeypatch):
    import tenant_handler

    tenant_handler._owner_email_cache.clear()
    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "TENANT", "tier": "PRO", "name": "Acme", "owner_sub": "owner-1"})
    calls = []

    class FakeCognito:
        def admin_get_user(self, **kw):
            calls.append(kw["Username"])
            return {"UserAttributes": [{"Name": "email", "Value": "o@acme.test"}]}

    real = tenant_handler.boto3.client
    monkeypatch.setattr(
        tenant_handler.boto3, "client", lambda name, **kw: FakeCognito() if name == "cognito-idp" else real(name, **kw)
    )
    now = [1000.0]
    monkeypatch.setattr(tenant_handler, "_clock", lambda: now[0])
    for _ in range(2):
        code, body = call("GET", "/api/tenant", owner(api))
        assert code == 200 and body["owner_email"] == "o@acme.test"
    assert calls == ["owner-1"]
    now[0] += 301
    call("GET", "/api/tenant", owner(api))
    assert calls == ["owner-1", "owner-1"]
    tenant_handler._owner_email_cache.clear()


# ---------------------------------------------------------------------------
# T-13: legacy-auth handlers migrated to RequestContext
# ---------------------------------------------------------------------------

MANAGER_ONLY_ROUTES = [
    ("POST", "/api/tenant/billing/checkout", {"tier": "pro", "success_url": "https://x/s", "cancel_url": "https://x/c"}),
    ("POST", "/api/tenant/billing/portal", {"return_url": "https://x/r"}),
    ("PATCH", "/api/tenant", {"module_overrides": {"branding": True}}),
    ("PUT", "/api/tenant", {"owner_sub": "owner-1"}),
]


@pytest.mark.parametrize("method,path,body", MANAGER_ONLY_ROUTES)
def test_tuser_member_forbidden_on_manager_routes(api, monkeypatch, method, path, body):
    import billing_handler

    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setattr(billing_handler, "stripe_configured", lambda: True)
    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "TEMPLATE#mine", "name": "Mine"})
    before = api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})["Item"]

    code, resp = call(method, path, tuser(role="member"), body=body)
    assert code == 403, resp
    assert set(resp) == {"error"}
    # Nothing was written.
    assert api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})["Item"] == before
    assert api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TEMPLATE#mine"}).get("Item")
    # Same for a Cognito member, and for a TUSER token issued for another tenant.
    DynamoDBTenantStore(api.table).put_member("acme", {"sub": "m-1", "role": "member", "name": "M"})
    assert call(method, path, cognito(api.key, "m-1"), body=body)[0] == 403
    assert call(method, path, tuser(role="manager", tenant="other"), body=body)[0] == 403


def test_tuser_manager_passes_role_gate(api):
    code, body = call("PATCH", "/api/tenant", tuser(role="manager"), body={"module_overrides": {"branding": True}})
    assert code == 200 and body["resolved_features"]["branding"] is True  # tier default; nothing stored (SEC-07)
    code, body = call("PUT", "/api/tenant", tuser(role="manager"), body={"owner_sub": "owner-1"})
    assert code == 403 and "Cognito" in body["error"]  # ownership transfer stays Cognito-owner only


def test_analytics_respects_module_overrides(api):
    code, body = call("GET", "/api/tenant/analytics", tuser(role="member"))
    assert code == 200 and body["placeholder"] is True  # PRO tier, no override

    api.table.update_item(
        Key={"pk": "TENANT#acme", "sk": "TENANT"},
        UpdateExpression="SET module_overrides = :mo",
        ExpressionAttributeValues={":mo": {"advanced_analytics": False}},
    )
    code, body = call("GET", "/api/tenant/analytics", owner(api))
    assert code == 403
    assert body == {
        "error": "Advanced Analytics requires Pro, Business, or VIP tier.",
        "tier": "PRO",
        "upgrade_required": True,
    }

    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "TENANT", "tier": "FREE",
                             "module_overrides": {"advanced_analytics": True}})
    assert call("GET", "/api/tenant/analytics", owner(api))[0] == 200
    assert call("GET", "/api/tenant/analytics")[0] == 401
    assert call("GET", "/api/tenant/analytics", cognito(api.key, "stranger"))[0] == 403


SUPERADMIN_ROUTES = [
    ("GET", "/api/admin/users", None),
    ("GET", "/api/admin/stats", None),
    ("GET", "/api/admin/tenants", None),
    ("POST", "/api/admin/tenants", {"slug": "newco"}),
    ("GET", "/api/admin/tenants/acme", None),
    ("PATCH", "/api/admin/tenants/acme", {"tier": "VIP"}),
    ("GET", "/api/admin/tenants/acme/settings", None),
    ("PUT", "/api/admin/tenants/acme/settings", {"tier": "VIP"}),
    ("DELETE", "/api/admin/tenants/acme", None),
    ("GET", "/api/admin/templates", None),
    ("POST", "/api/admin/templates", {"slug": "tpl"}),
    ("GET", "/api/admin/templates/basic", None),
    ("PUT", "/api/admin/templates/basic", {"name": "X"}),
    ("DELETE", "/api/admin/templates/basic", None),
    ("GET", "/api/admin/templates/basic/versions/1", None),
    ("POST", "/api/admin/templates/basic/versions", {"tokens": {"primary": "#ff0000"}}),
    ("POST", "/api/admin/templates/basic/publish", {"version": 1}),
    ("POST", "/api/admin/templates/basic/preview", {}),
    ("POST", "/api/admin/templates/basic/upgrade-sites", {"version": 1}),
]


@pytest.mark.parametrize("method,path,body", SUPERADMIN_ROUTES)
def test_superadmin_routes_reject_non_superadmins(api, method, path, body):
    api.table.put_item(Item={"pk": "TENANT#_platform", "sk": "TEMPLATE#basic", "name": "Basic"})
    assert call(method, path, tenant=None, body=body)[0] == 401
    for token in (owner(api), tuser(role="admin")):
        code, resp = call(method, path, token, body=body)
        assert code == 403 and "Superadmin" in resp["error"], (code, resp)
    assert api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})["Item"]["tier"] == "PRO"
    assert api.table.get_item(Key={"pk": "TENANT#_platform", "sk": "TEMPLATE#basic"}).get("Item")
    assert not api.table.get_item(Key={"pk": "TENANT#newco", "sk": "TENANT"}).get("Item")


def test_superadmin_routes_use_verified_group_claim(api, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("no Cognito group lookup for a locally verified token")

    monkeypatch.setattr(rc, "_in_superadmin_group", boom)
    code, body = call("GET", "/api/admin/stats", superadmin(api), tenant=None)
    assert code == 200 and body["total_tenants"] == 1
    code, body = call("GET", "/api/admin/tenants", superadmin(api), tenant=None)
    assert code == 200 and [t["slug"] for t in body["tenants"]] == ["acme"]
    code, body = call("GET", "/api/admin/tenants/acme", superadmin(api), tenant=None)
    assert code == 200 and body["tier"] == "PRO"


def test_member_read_routes(api):
    api.table.put_item(Item={"pk": "TENANT#_platform", "sk": "TEMPLATE#basic", "name": "Basic"})
    stranger = cognito(api.key, "stranger")
    for path, query in [("/api/validate-slug", {"slug": "free-slug"}), ("/api/templates", None),
                        ("/api/tenant", None)]:
        assert call("GET", path, query=query)[0] == 401
        assert call("GET", path, stranger, query=query)[0] == 403
        assert call("GET", path, tuser(role="member"), query=query)[0] == 200
    assert call("GET", "/api/validate-slug", owner(api), query={"slug": "acme"})[1] == {"available": False, "slug": "acme"}
    assert [t["slug"] for t in call("GET", "/api/templates", owner(api))[1]["templates"]] == ["basic"]
    code, body = call("GET", "/api/tenants", owner(api), tenant=None)
    assert code == 200 and body["tenants"] == [{"slug": "acme", "name": "Acme", "role": "admin"}]
    assert call("GET", "/api/tenants", tuser(), tenant=None)[0] == 401


# ---------------------------------------------------------------------------
# T-18: platform hostnames are reserved as tenant / site slugs
# ---------------------------------------------------------------------------

RESERVED = ["app", "stage", "prod", "www", "tools", "sites-origin", "proxy", "preview", "api", "admin"]


def test_reserved_slug_constant_matches_spec():
    from reserved_slugs import RESERVED_SLUGS

    assert RESERVED_SLUGS == frozenset(RESERVED)


@pytest.mark.parametrize("slug", RESERVED)
def test_validate_slug_reports_reserved_unavailable(api, slug):
    code, body = call("GET", "/api/validate-slug", owner(api), query={"slug": slug.upper()})
    assert code == 200 and body == {"available": False, "slug": slug, "reason": "reserved"}


@pytest.mark.parametrize("slug", RESERVED)
def test_site_create_rejects_reserved_slug(api, slug):
    code, body = call("POST", "/api/tenant/sites", owner(api), body={"name": "X", "slug": slug})
    assert code == 400 and body["code"] == "slug_reserved", body
    assert DynamoDBTenantStore(api.table).list_sites("acme") == []


def test_site_create_rejects_reserved_slug_derived_from_name(api):
    code, body = call("POST", "/api/tenant/sites", owner(api), body={"name": "Admin"})
    assert code == 400 and body["code"] == "slug_reserved"


def test_site_update_rejects_reserved_slug_but_legacy_site_keeps_its_own(api):
    tok = owner(api)
    site_id = create_site(api, slug="band")
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", tok, body={"slug": "app"})
    assert code == 400 and body["code"] == "slug_reserved"
    assert DynamoDBTenantStore(api.table).get_site("acme", site_id)["slug"] == "band"

    # A site created before T-18 with a now-reserved slug can still be edited.
    store = DynamoDBTenantStore(api.table)
    store.put_site("acme", {**store.get_site("acme", site_id), "slug": "tools"})
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", tok, body={"name": "Renamed", "slug": "tools"})
    assert code == 200, body
    code, body = call("GET", "/api/validate-slug", tok, query={"slug": "tools", "exclude_site_id": site_id})
    assert body == {"available": True, "slug": "tools"}
    code, body = call("GET", "/api/validate-slug", tok, query={"slug": "tools"})
    assert body["available"] is False


@pytest.mark.parametrize("slug", ["app", "preview", "sites-origin"])
def test_tenant_create_rejects_reserved_slug(api, slug):
    code, body = call("POST", "/api/tenants", cognito(api.key, "founder-1"), tenant=None, body={"slug": slug})
    assert code == 400 and body["code"] == "slug_reserved", body
    code, body = call("POST", "/api/admin/tenants", superadmin(api), tenant=None, body={"slug": slug})
    assert code == 400 and body["code"] == "slug_reserved", body
    assert api.table.get_item(Key={"pk": f"TENANT#{slug}", "sk": "TENANT"}).get("Item") is None


# ---------------------------------------------------------------------------
# SEC-04: TUSER site tokens are revoked by delete / demote / reset / tenant re-create
# ---------------------------------------------------------------------------


def _site_login(username, password, site="acme"):
    return call("POST", "/api/auth/site-login", body={"username": username, "password": password, "site": site},
                tenant=None)


def test_sec04_old_tuser_token_revoked_by_demote_reset_and_delete(api):
    assert call("POST", "/api/tenant/tusers", owner(api),
                body={"username": "mgr", "password": "password1", "role": "manager"})[0] == 201
    tok = _site_login("mgr", "password1")[1]["token"]
    assert call("GET", "/api/tenant/tusers", tok)[0] == 200
    # demote only: old token now carries the row's role (member), not the token's
    assert call("PUT", "/api/tenant/tusers/mgr", owner(api), body={"role": "member"})[0] == 200
    assert call("GET", "/api/tenant/tusers", tok)[0] == 403
    # password reset: every session minted before it dies
    assert call("PUT", "/api/tenant/tusers/mgr", owner(api), body={"role": "manager", "password": "newpassword9"})[0] == 200
    assert call("GET", "/api/tenant/sites", tok)[0] == 403
    fresh = _site_login("mgr", "newpassword9")[1]["token"]
    assert call("GET", "/api/tenant/tusers", fresh)[0] == 200
    # delete: no backdoor via the old token
    assert call("DELETE", "/api/tenant/tusers/mgr", owner(api))[0] == 204
    assert call("POST", "/api/tenant/tusers", fresh,
                body={"username": "backdoor", "password": "backdoor1", "role": "manager"})[0] == 403


def test_sec04_old_tuser_token_dead_in_recreated_tenant(api):
    assert call("POST", "/api/tenant/tusers", owner(api),
                body={"username": "oldmgr", "password": "password1", "role": "manager"})[0] == 201
    tok = _site_login("oldmgr", "password1")[1]["token"]
    assert call("DELETE", "/api/admin/tenants/acme", superadmin(api), tenant=None)[0] == 204
    newowner = cognito(api.key, "new-owner")
    assert call("POST", "/api/tenants", newowner, tenant=None, body={"slug": "acme"})[0] == 201
    assert call("GET", "/api/tenant/sites", tok)[0] == 403
    # even if the new owner happens to create a TUSER with the same name, the old token stays dead
    assert call("POST", "/api/tenant/tusers", newowner,
                body={"username": "oldmgr", "password": "different1", "role": "manager"})[0] == 201
    assert call("GET", "/api/tenant/sites", tok)[0] == 403


# ---------------------------------------------------------------------------
# SEC-07 / SEC-08: tier gating survives downgrades; media gallery page is PRO-only
# ---------------------------------------------------------------------------


def _tenant_row(api):
    return api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})["Item"]


def test_sec07_self_enabled_features_do_not_survive_downgrade(api, billing_on):  # JIN-168: billing-on rule
    tok = owner(api)  # acme is PRO
    code, _ = call("PATCH", "/api/tenant", tok, body={"module_overrides": {
        "custom_domains": True, "advanced_analytics": True, "media_gallery": True}})
    assert code == 200
    assert not any(_tenant_row(api).get("module_overrides", {}).values())  # no stored self-grants
    assert call("PATCH", "/api/admin/tenants/acme", superadmin(api), body={"tier": "FREE"})[0] == 200
    assert call("GET", "/api/tenant/analytics", tok)[0] == 403
    assert call("GET", "/api/tenant/domains", tok)[0] == 403
    feats = call("GET", "/api/tenant", tok)[1]["resolved_features"]
    assert (feats["custom_domains"], feats["advanced_analytics"], feats["media_gallery"]) == (False, False, False)


def test_sec07_tenant_can_disable_and_keeps_superadmin_grant(api, billing_on):  # JIN-168: billing-on rule
    api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"},
                          UpdateExpression="SET tier = :t, module_overrides = :mo",
                          ExpressionAttributeValues={":t": "FREE", ":mo": {"advanced_analytics": True}})
    tok = owner(api)
    # unrelated toggles keep the superadmin grant; re-sending True for it is fine
    assert call("PATCH", "/api/tenant", tok, body={"module_overrides": {
        "branding": False, "advanced_analytics": True}})[0] == 200
    assert _tenant_row(api)["module_overrides"] == {"advanced_analytics": True, "branding": False}
    assert call("GET", "/api/tenant/analytics", tok)[0] == 200
    assert call("PATCH", "/api/tenant", tok, body={"module_overrides": {"custom_domains": True}})[0] == 403


def test_sec08_free_tier_publishes_no_gallery_page(api, billing_on):  # JIN-168: billing-on rule
    import publish_handler as ph
    from site_compiler import compile_site
    from tenant_store import DynamoDBTenantStore as Store

    api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"},
                          UpdateExpression="SET tier = :t", ExpressionAttributeValues={":t": "FREE"})
    site_id = create_site(api, owner(api))
    store = Store(api.table)
    store.put_content("acme", site_id, "MEDIA", {"s3_key": f"acme/{site_id}/a.png", "caption": "c"})
    feats = ph._resolve_features(_tenant_row(api))
    snap = ph._build_snapshot(api.table, "acme", site_id, store.get_site("acme", site_id), {"slug": "basic"},
                              "/media/", feats, published_only=True, generated_at="2026-11-15T00:00:00Z")
    files = compile_site(snap, mode="live").files
    assert len(snap.media) == 1 and "gallery/index.html" not in files
    feats["media_gallery"] = True
    snap = ph._build_snapshot(api.table, "acme", site_id, store.get_site("acme", site_id), {"slug": "basic"},
                              "/media/", feats, published_only=True, generated_at="2026-11-15T00:00:00Z")
    assert "gallery/index.html" in compile_site(snap, mode="live").files


# ---------------------------------------------------------------------------
# JIN-168: billing-off grant of custom_domains + media_gallery to every tier
# ---------------------------------------------------------------------------


def _set_free(api, overrides=None):
    expr, vals = "SET tier = :t", {":t": "FREE"}
    if overrides is not None:
        expr, vals = expr + ", module_overrides = :mo", {**vals, ":mo": overrides}
    api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression=expr,
                          ExpressionAttributeValues=vals)


@pytest.mark.parametrize("billing, gallery", [(None, True), ("true", False)])
def test_jin168_free_tenant_gallery_follows_billing(api, monkeypatch, billing, gallery):
    import publish_handler as ph
    from site_compiler import compile_site
    from tenant_store import DynamoDBTenantStore as Store

    if billing:
        monkeypatch.setenv("BILLING_ENABLED", billing)
    _set_free(api)
    site_id = create_site(api, owner(api))
    store = Store(api.table)
    store.put_content("acme", site_id, "MEDIA", {"s3_key": f"acme/{site_id}/a.png", "caption": "c"})
    feats = ph._resolve_features(_tenant_row(api))
    assert feats["media_gallery"] is gallery and feats["custom_domains"] is gallery
    assert feats["advanced_analytics"] is False  # never part of the grant
    snap = ph._build_snapshot(api.table, "acme", site_id, store.get_site("acme", site_id), {"slug": "basic"},
                              "/media/", feats, published_only=True, generated_at="2026-11-15T00:00:00Z")
    assert snap.gallery is gallery
    assert ("gallery/index.html" in compile_site(snap, mode="live").files) is gallery


def test_jin168_explicit_false_override_beats_grant_and_tenant_can_switch_back_on(api):
    import publish_handler as ph

    _set_free(api, {"media_gallery": False})
    assert ph._resolve_features(_tenant_row(api))["media_gallery"] is False
    tok = owner(api)
    code, body = call("GET", "/api/tenant", tok)
    assert code == 200
    assert body["resolved_features"]["media_gallery"] is False
    assert body["tier_defaults"]["media_gallery"] is True and body["required_tier"]["media_gallery"] == "FREE"
    # Switch it back on: "on" means "use the tier default", so the override is dropped.
    code, body = call("PATCH", "/api/tenant", tok, body={"module_overrides": {"media_gallery": True}})
    assert code == 200, body
    assert body["resolved_features"]["media_gallery"] is True
    assert "media_gallery" not in _tenant_row(api).get("module_overrides", {})
    assert body["tier_defaults"]["media_gallery"] is True and body["required_tier"]["media_gallery"] == "FREE"
    # ... and off again.
    code, body = call("PATCH", "/api/tenant", tok, body={"module_overrides": {"media_gallery": False}})
    assert code == 200 and body["resolved_features"]["media_gallery"] is False


@pytest.mark.parametrize("billing", [None, "true"])
def test_jin168_get_tenant_exposes_tier_defaults_and_required_tier(api, monkeypatch, billing):
    if billing:
        monkeypatch.setenv("BILLING_ENABLED", billing)
    _set_free(api)
    code, body = call("GET", "/api/tenant", owner(api))
    assert code == 200
    granted = billing is None
    assert body["tier_defaults"] == {
        "custom_domains": granted, "advanced_analytics": False, "updates_blog": True,
        "events_shows": True, "media_gallery": granted, "branding": True,
    }
    assert body["required_tier"] == {
        "custom_domains": "FREE" if granted else "PRO", "advanced_analytics": "PRO", "updates_blog": "FREE",
        "events_shows": "FREE", "media_gallery": "FREE" if granted else "PRO", "branding": "FREE",
    }
    assert body["resolved_features"] == body["tier_defaults"]  # no overrides stored
    # The superadmin detail carries the defaults for every tier (resolved value in the admin form).
    code, detail = call("GET", "/api/admin/tenants/acme", superadmin(api))
    assert code == 200
    assert detail["tier_defaults_by_tier"]["FREE"] == body["tier_defaults"]
    assert detail["tier_defaults_by_tier"]["PRO"]["advanced_analytics"] is True


# ---------------------------------------------------------------------------
# JIN-265: plan limits + usage on GET /api/tenant
# ---------------------------------------------------------------------------

_GiB = 1024 * 1024 * 1024
_EXISTING_TENANT_FIELDS = (
    "tenant_slug", "name", "tier", "owner_sub", "owner_email", "module_overrides", "resolved_features",
    "tier_defaults", "required_tier", "storage_used_bytes", "created_at", "updated_at",
)


def _set_tier(api, tier):
    api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET tier = :t",
                          ExpressionAttributeValues={":t": tier})


def _billing(monkeypatch, billing):
    if billing:
        monkeypatch.setenv("BILLING_ENABLED", billing)
    else:
        monkeypatch.delenv("BILLING_ENABLED", raising=False)


@pytest.mark.parametrize("billing", [None, "true"])
@pytest.mark.parametrize("tier, limits", [
    ("FREE", {"max_sites": 3, "max_domains": 3, "storage_quota_bytes": 104857600}),
    ("PRO", {"max_sites": 10, "max_domains": 10, "storage_quota_bytes": _GiB}),
    ("BUSINESS", {"max_sites": 50, "max_domains": 50, "storage_quota_bytes": 5 * _GiB}),
    ("VIP", {"max_sites": None, "max_domains": None, "storage_quota_bytes": 20 * _GiB}),
    ("GOLD", {"max_sites": 3, "max_domains": 3, "storage_quota_bytes": 104857600}),  # unknown -> FREE
])
def test_jin265_get_tenant_limits_by_tier_same_with_billing_on_or_off(api, monkeypatch, billing, tier, limits):
    _billing(monkeypatch, billing)
    _set_tier(api, tier)
    code, body = call("GET", "/api/tenant", owner(api))
    assert code == 200
    assert body["limits"] == limits
    assert body["usage"] == {"sites": 0, "domains": 0, "storage_bytes": 0}
    for field in _EXISTING_TENANT_FIELDS:
        assert field in body, field


def test_jin265_missing_tier_falls_back_to_free_limits(api):
    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "TENANT", "name": "Acme"})  # no tier attribute
    code, body = call("GET", "/api/tenant", owner(api))
    assert code == 200 and body["tier"] == "FREE"
    assert body["limits"] == {"max_sites": 3, "max_domains": 3, "storage_quota_bytes": 104857600}


@pytest.mark.parametrize("billing", [None, "true"])
def test_jin265_get_tenant_usage_counts_sites_domains_and_storage(api, monkeypatch, billing):
    _billing(monkeypatch, billing)
    tok = owner(api)  # acme is PRO
    site_a = create_site(api, tok, slug="band")
    create_site(api, tok, slug="band-two")
    api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :b",
                          ExpressionAttributeValues={":b": 120 * 1024 * 1024})
    for tenant, domain, site, status in [("acme", "myband.com", site_a, "ACTIVE"),
                                         ("acme", "pending.com", site_a, "PENDING_VALIDATION"),
                                         ("zeta", "zeta.org", "z1", "ACTIVE")]:  # zeta's row is not counted
        api.table.put_item(Item={"pk": f"TENANT#{tenant}", "sk": f"DOMAIN#{domain}", "site_id": site,
                                 "status": status, **entity_keys_domain(tenant, domain)})
    code, body = call("GET", "/api/tenant", tok)
    assert code == 200
    assert body["usage"] == {"sites": 2, "domains": 2, "storage_bytes": 120 * 1024 * 1024}
    assert body["usage"]["storage_bytes"] == body["storage_used_bytes"]
    assert body["limits"] == {"max_sites": 10, "max_domains": 10, "storage_quota_bytes": _GiB}
    # Counts match what the caps enforce on (same store calls as sites_handler / domains_handler).
    store = DynamoDBTenantStore(api.table)
    assert body["usage"]["sites"] == len(store.list_sites("acme"))
    assert body["usage"]["domains"] == len(store.list_domains("acme"))


def test_jin265_over_limit_after_downgrade_reports_numbers_as_is(api):
    tok = owner(api)
    for slug in ("s-one", "s-two", "s-three", "s-four"):
        create_site(api, tok, slug=slug)
    _set_tier(api, "FREE")
    body = call("GET", "/api/tenant", tok)[1]
    assert body["usage"]["sites"] == 4 and body["limits"]["max_sites"] == 3


def test_jin168_free_tenant_can_enable_granted_module_but_not_analytics(api):
    _set_free(api)
    tok = owner(api)
    assert call("PATCH", "/api/tenant", tok, body={"module_overrides": {"custom_domains": True}})[0] == 200
    code, body = call("PATCH", "/api/tenant", tok, body={"module_overrides": {"advanced_analytics": True}})
    assert code == 403 and body["upgrade_required"] is True
    assert call("GET", "/api/tenant/domains", tok)[0] == 200
    assert call("GET", "/api/tenant/analytics", tok)[0] == 403


# ---------------------------------------------------------------------------
# SEC-06 / SEC-16 / SEC-31: site-login lockout, miss-path timing, bcrypt length cap
# ---------------------------------------------------------------------------


def test_sec06_site_login_locks_after_repeated_failures_and_reset_unlocks(api):
    assert call("POST", "/api/tenant/tusers", owner(api),
                body={"username": "victim", "password": "aaaaaaaa", "role": "member"})[0] == 201
    codes = [_site_login("victim", f"wrong{i:04d}")[0] for i in range(5)]
    assert codes == [401] * 5
    assert _site_login("victim", "aaaaaaaa")[0] == 429  # locked even with the right password
    assert call("PUT", "/api/tenant/tusers/victim", owner(api), body={"password": "bbbbbbbb"})[0] == 200
    assert _site_login("victim", "bbbbbbbb")[0] == 200


def test_sec06_success_resets_failure_count(api):
    assert call("POST", "/api/tenant/tusers", owner(api),
                body={"username": "u1", "password": "aaaaaaaa", "role": "member"})[0] == 201
    for _ in range(4):
        assert _site_login("u1", "nope-nope")[0] == 401
    assert _site_login("u1", "aaaaaaaa")[0] == 200
    for _ in range(4):
        assert _site_login("u1", "nope-nope")[0] == 401
    assert _site_login("u1", "aaaaaaaa")[0] == 200


def test_sec16_unknown_user_still_runs_bcrypt(api, monkeypatch):
    import bcrypt as _bcrypt
    import site_auth_handler

    seen = []
    real = _bcrypt.checkpw
    monkeypatch.setattr(site_auth_handler.bcrypt, "checkpw", lambda p, h: seen.append(h) or real(p, h))
    assert _site_login("ghost", "whatever1")[0] == 401
    assert _site_login("ghost", "whatever1", site="no-such-tenant")[0] == 401
    assert seen == [site_auth_handler._DUMMY_HASH.encode()] * 2


def test_sec31_password_over_72_bytes_rejected(api):
    code, _ = call("POST", "/api/tenant/tusers", owner(api),
                   body={"username": "long", "password": "x" * 73, "role": "member"})
    assert code == 400


# ---------------------------------------------------------------------------
# SEC-11 / SEC-15: creation caps, conditional tenant create, ClouDNS only on slug change
# ---------------------------------------------------------------------------


def test_site_cap_per_tier(api):
    from tier_config import max_sites

    api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET tier = :t",
                          ExpressionAttributeValues={":t": "FREE"})
    for i in range(max_sites("FREE")):
        create_site(api, slug=f"cap{i}")
    code, body = call("POST", "/api/tenant/sites", owner(api), body={"name": "One more", "slug": "capx"})
    assert code == 403 and body["upgrade_required"] is True


def test_tenant_cap_per_user(api):
    from tenants_handler import MAX_TENANTS_PER_USER

    tok = cognito(api.key, "serial-founder")
    for i in range(MAX_TENANTS_PER_USER):
        assert call("POST", "/api/tenants", tok, tenant=None, body={"slug": f"serial{i}"})[0] == 201
    code, body = call("POST", "/api/tenants", tok, tenant=None, body={"slug": "serialx"})
    assert code == 403 and "at most" in body["error"]


def test_tenant_create_race_loses_cleanly(api, monkeypatch):
    """SEC-15: a racer that passed the existence check can't overwrite the winner's tenant row."""
    import tenants_handler

    assert call("POST", "/api/tenants", cognito(api.key, "winner"), tenant=None, body={"slug": "raced"})[0] == 201
    # Simulate the race: the pre-check looks at a row that doesn't exist.
    monkeypatch.setattr(tenants_handler, "get_tenant_item", lambda slug: {"pk": "TENANT#nobody-zz", "sk": "TENANT"})
    code, _ = call("POST", "/api/tenants", cognito(api.key, "loser"), tenant=None, body={"slug": "raced"})
    assert code == 409
    assert api.table.get_item(Key={"pk": "TENANT#raced", "sk": "TENANT"})["Item"]["owner_sub"] == "winner"
    assert "Item" not in api.table.get_item(Key={"pk": "TENANT#raced", "sk": "USER#loser#PROFILE"})


def test_site_update_calls_cloudns_only_on_slug_change(api, monkeypatch):
    import sites_handler

    calls = []
    monkeypatch.setattr(sites_handler, "add_site_cname", lambda slug: calls.append(slug))
    site_id = create_site(api, slug="dnsy")
    calls.clear()
    assert call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"name": "Renamed"})[0] == 200
    assert calls == []
    assert call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"slug": "dnsy2"})[0] == 200
    assert calls == ["dnsy2"]


def test_site_delete_removes_its_media_only(api):
    """SEC-28: uploads under {tenant}/{site}/ in 9host-media go with the site."""
    s3 = boto3.client("s3", region_name="us-east-1")
    gone, kept = create_site(api, slug="gone"), create_site(api, slug="kept")
    s3.put_object(Bucket="9host-media", Key=f"acme/{gone}/a.png", Body=b"x")
    s3.put_object(Bucket="9host-media", Key=f"acme/{kept}/b.png", Body=b"x")
    assert call("DELETE", f"/api/tenant/sites/{gone}", owner(api))[0] == 204
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket="9host-media").get("Contents", [])]
    assert keys == [f"acme/{kept}/b.png"]


# ---------------------------------------------------------------------------
# T-41: site style (ADR-0004 §1.1, §1.4, §7)
# ---------------------------------------------------------------------------


def test_site_style_put_get_normalizes_and_lists_omit_it(api):
    site_id = create_site(api, slug="styled")
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": {
        "primary": "#ABC", "bg": "#FFFFFF", "body_font": "inter", "radius": "default", "button": "pill", "accent": ""}})
    assert code == 200, body
    assert body["site"]["style"] == {"primary": "#aabbcc", "bg": "#ffffff", "body_font": "inter", "button": "pill"}
    code, body = call("GET", f"/api/tenant/sites/{site_id}", owner(api))
    assert body["site"]["style"]["primary"] == "#aabbcc"
    code, body = call("GET", "/api/tenant/sites", owner(api))
    assert all("style" not in s for s in body["sites"])
    # PUT replaces the whole object; {} is valid; null removes the attribute.
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": {"radius": "lg"}})
    assert body["site"]["style"] == {"radius": "lg"}
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": {}})
    assert body["site"]["style"] == {}
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": None})
    assert code == 200 and "style" not in body["site"]
    assert "style" not in api.table.get_item(Key={"pk": "TENANT#acme", "sk": f"SITE_META#{site_id}"})["Item"]
    # A PUT without `style` leaves it alone.
    call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": {"spacing": "compact"}})
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"name": "Renamed"})
    assert body["site"]["style"] == {"spacing": "compact"}


@pytest.mark.parametrize("style,path", [
    ({"primary": "#12"}, "style.primary"),
    ({"primary": "url(x)"}, "style.primary"),
    ({"bg": "#fff;}"}, "style.bg"),
    ({"text": "</style>"}, "style.text"),
    ({"accent": "expression(1)"}, "style.accent"),
    ({"body_font": "x" * 100}, "style.body_font"),
    ({"body_font": "caveat"}, "style.body_font"),
    ({"radius": "huge"}, "style.radius"),
    ({"colour": "#fff"}, "style.colour"),
    ("blue", "style"),
])
def test_site_style_rejects_invalid_with_path(api, style, path):
    site_id = create_site(api, slug="bad-style")
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": style, "name": "Nope"})
    assert code == 400 and body["path"] == path, body
    row = api.table.get_item(Key={"pk": "TENANT#acme", "sk": f"SITE_META#{site_id}"})["Item"]
    assert "style" not in row and row["name"] == "Band"  # nothing written


def test_site_style_write_strips_legacy_branding_and_refuses_legacy_colours(api):
    site_id = create_site(api, slug="brandy")
    call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"branding": {
        "logo_s3_key": "acme/x/logo.png", "primary_color": "#ff0000", "font_family": "Arial"}})
    api.table.update_item(Key={"pk": "TENANT#acme", "sk": f"SITE_META#{site_id}"},  # older data
                          UpdateExpression="SET branding.text_color = :t", ExpressionAttributeValues={":t": "#000"})
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": {"primary": "#123456"}})
    assert code == 200 and body["site"]["branding"] == {"logo_s3_key": "acme/x/logo.png"}
    # Legacy colour/font on a styled site: 400 with the field path.
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"branding": {"primary_color": "#ff0000"}})
    assert code == 400 and body == {"error": "This site uses Site style; edit colours and fonts there.",
                                    "path": "branding.primary_color"}
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"branding": {"font_family": "Lato"}})
    assert code == 400 and body["path"] == "branding.font_family"
    # A logo-only save (the card omits empty values) keeps working.
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api),
                      body={"branding": {"logo_s3_key": "acme/x/new.png", "primary_color": ""}})
    assert code == 200 and body["site"]["branding"] == {"logo_s3_key": "acme/x/new.png"}


def test_site_style_and_legacy_colour_in_one_put_fails(api):
    site_id = create_site(api, slug="both")
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api),
                      body={"style": {"primary": "#123456"}, "branding": {"primary_color": "#ff0000"}})
    assert code == 400 and body["path"] == "branding.primary_color"
    assert "style" not in api.table.get_item(Key={"pk": "TENANT#acme", "sk": f"SITE_META#{site_id}"})["Item"]
    # Removing style returns the site to legacy branding: the legacy writer works again.
    call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": {}})
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api),
                      body={"style": None, "branding": {"primary_color": "#ff0000"}})
    assert code == 200 and body["site"]["branding"] == {"primary_color": "#ff0000"}
