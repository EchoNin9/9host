"""
JIN-269: platform Users console.

* GET /api/admin/users adds ``accounts`` (one per Cognito user, with all tenant memberships) and
  ``site_logins``.
* PUT /api/admin/users/{sub}/memberships sets/removes memberships atomically, guarded so a change
  cannot silently leave a tenant without an admin or remove its owner.
* The per-tenant users API shares the guard.
"""

import pytest

import admin_users_handler
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, cognito, owner, rsa_key, superadmin  # noqa: F401


def _attrs(sub, email, name=""):
    out = [{"Name": "sub", "Value": sub}, {"Name": "email", "Value": email}]
    return out + ([{"Name": "name", "Value": name}] if name else [])


POOL = [
    {"Username": "adam", "Attributes": _attrs("sub-adam", "adam@echo9.net")},
    {"Username": "orphan", "Attributes": _attrs("orphan-1", "orphan@example.com", "Orphan Person")},
    {"Username": "owner-1", "Attributes": _attrs("owner-1", "o@acme.test")},
]
SUPERADMINS = {"sub-adam"}


class FakeCognito:
    def get_paginator(self, op):
        class P:
            def paginate(self, **kw):
                if op == "list_users_in_group":
                    return [{"Users": [u for u in POOL if u["Attributes"][0]["Value"] in SUPERADMINS]}]
                return [{"Users": POOL}]

        return P()

    def list_users(self, UserPoolId, Filter, Limit):
        sub = Filter.split('"')[1]
        return {"Users": [u for u in POOL if u["Attributes"][0]["Value"] == sub]}


@pytest.fixture
def fake(monkeypatch):
    real = admin_users_handler.boto3.client
    monkeypatch.setattr(admin_users_handler.boto3, "client",
                        lambda name, **kw: FakeCognito() if name == "cognito-idp" else real(name, **kw))


@pytest.fixture
def tenants(api):
    for slug, name in (("beta", "Beta Co"), ("gamma", "Gamma")):
        api.table.put_item(Item={"pk": f"TENANT#{slug}", "sk": "TENANT", "tier": "FREE", "name": name,
                                 "gsi3pk": "ENTITY#TENANT", "gsi3sk": f"TENANT#{slug}"})
    store = DynamoDBTenantStore(api.table)
    store.put_member("beta", {"sub": "beta-admin", "role": "admin", "name": "B"})
    return store


def put(api, sub, body, token=None):
    return call("PUT", f"/api/admin/users/{sub}/memberships", token or superadmin(api), tenant=None, body=body)


def _accounts(api):
    code, body = call("GET", "/api/admin/users", superadmin(api), tenant=None)
    assert code == 200, body
    return {a["sub"]: a for a in body["accounts"]}, body


# --- GET accounts -------------------------------------------------------------------------


def test_accounts_one_entry_per_user_with_all_memberships(api, fake, tenants):
    tenants.put_member("beta", {"sub": "owner-1", "role": "member", "name": "Old", "updated_at": "2026-01-01"})
    tenants.put_member("acme", {"sub": "owner-1", "role": "admin", "name": "Owner New", "updated_at": "2026-06-01"})
    accounts, body = _accounts(api)

    o = accounts["owner-1"]
    assert [(m["tenant_slug"], m["role"]) for m in o["memberships"]] == [("acme", "admin"), ("beta", "member")]
    assert o["memberships"][1]["tenant_name"] == "Beta Co"
    assert o["name"] == "Owner New"  # most recently updated membership name wins
    assert o["orphaned"] is False and o["is_superadmin"] is False

    assert accounts["orphan-1"]["orphaned"] is True and accounts["orphan-1"]["memberships"] == []
    assert accounts["orphan-1"]["name"] == "Orphan Person"
    adam = accounts["sub-adam"]
    assert adam["is_superadmin"] is True and adam["orphaned"] is False
    # Legacy shape is preserved.
    assert [u["email"] for u in body["orphaned"]] == ["orphan@example.com"]
    assert "acme" in body["users_by_tenant"]


def test_site_logins_listed(api, fake, tenants):
    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "TUSER#jane", "username": "jane", "role": "member",
                             "display_name": "Jane", "gsi3pk": "ENTITY#USER", "gsi3sk": "TENANT#acme#TUSER#jane"})
    _, body = _accounts(api)
    assert body["site_logins"] == [{"tenant_slug": "acme", "username": "jane", "display_name": "Jane", "role": "member"}]


# --- PUT memberships ----------------------------------------------------------------------


def test_assign_orphan_to_two_tenants(api, fake, tenants):
    code, body = put(api, "orphan-1", {"set": [{"tenant_slug": "beta", "role": "manager"},
                                                {"tenant_slug": "gamma", "role": "admin"}]})
    assert code == 200, body
    assert body["memberships"] == [{"tenant_slug": "beta", "role": "manager"}, {"tenant_slug": "gamma", "role": "admin"}]
    m = tenants.get_member("beta", "orphan-1")
    assert m["email"] == "orphan@example.com" and m["name"] == "Orphan Person"

    accounts, body = _accounts(api)
    assert accounts["orphan-1"]["orphaned"] is False
    assert "orphan@example.com" not in [u["email"] for u in body["orphaned"]]

    # The user sees both tenants in their switcher (GET /api/tenants via byUser).
    code, mine = call("GET", "/api/tenants", cognito(api.key, "orphan-1"), tenant=None)
    assert code == 200 and sorted(t["slug"] for t in mine["tenants"]) == ["beta", "gamma"]


def test_change_role_remove_and_rename(api, fake, tenants):
    put(api, "orphan-1", {"set": [{"tenant_slug": "beta", "role": "member"}, {"tenant_slug": "gamma", "role": "member"}]})
    tenants.put_permissions("gamma", "orphan-1", {"sites": False}, "now")
    code, body = put(api, "orphan-1", {"set": [{"tenant_slug": "beta", "role": "manager"}], "remove": ["gamma"],
                                       "name": "Renamed"})
    assert code == 200, body
    assert body["memberships"] == [{"tenant_slug": "beta", "role": "manager"}]
    assert tenants.get_member("beta", "orphan-1")["name"] == "Renamed"
    assert tenants.get_member("gamma", "orphan-1") is None
    assert tenants.get_permissions("gamma", "orphan-1") == {}


def test_unmentioned_memberships_untouched_and_name_only(api, fake, tenants):
    put(api, "orphan-1", {"set": [{"tenant_slug": "beta", "role": "member"}, {"tenant_slug": "gamma", "role": "member"}]})
    code, body = put(api, "orphan-1", {"name": "Only Name"})
    assert code == 200 and len(body["memberships"]) == 2
    assert tenants.get_member("gamma", "orphan-1")["name"] == "Only Name"


def test_legacy_role_kept_when_not_changed(api, fake, tenants):
    tenants.put_member("beta", {"sub": "orphan-1", "role": "editor", "name": "x"})
    code, body = put(api, "orphan-1", {"set": [{"tenant_slug": "beta", "role": "editor"},
                                                {"tenant_slug": "gamma", "role": "member"}]})
    assert code == 200, body
    assert tenants.get_member("beta", "orphan-1")["role"] == "editor"
    assert put(api, "orphan-1", {"set": [{"tenant_slug": "gamma", "role": "editor"}]})[0] == 400


@pytest.mark.parametrize("body,status", [
    ({}, 400),
    ({"set": "beta"}, 400),
    ({"set": [{"tenant_slug": "beta", "role": "owner"}]}, 400),
    ({"set": [{"tenant_slug": "nope", "role": "member"}]}, 404),
    ({"set": [{"tenant_slug": "beta", "role": "member"}], "remove": ["beta"]}, 400),
    ({"remove": ["gamma"]}, 404),
    ({"name": "No tenants"}, 400),
])
def test_validation(api, fake, tenants, body, status):
    assert put(api, "orphan-1", body)[0] == status


def test_unknown_cognito_user_cannot_be_added(api, fake, tenants):
    assert put(api, "ghost-1", {"set": [{"tenant_slug": "beta", "role": "member"}]})[0] == 404
    assert tenants.get_member("beta", "ghost-1") is None


def test_rows_of_deleted_cognito_user_can_be_removed(api, fake, tenants):
    tenants.put_member("gamma", {"sub": "ghost-1", "role": "member"})
    assert put(api, "ghost-1", {"remove": ["gamma"]})[0] == 200
    assert tenants.get_member("gamma", "ghost-1") is None


def test_invalid_sub_rejected(api, fake):
    assert put(api, "bad%20sub", {"name": "x"})[0] == 400


def test_requires_superadmin(api, fake, tenants):
    assert put(api, "orphan-1", {"set": [{"tenant_slug": "acme", "role": "admin"}]}, token=owner(api))[0] == 403
    assert tenants.get_member("acme", "orphan-1") is None


# --- guard ---------------------------------------------------------------------------------


def test_last_admin_guard_and_override(api, fake, tenants):
    code, body = put(api, "beta-admin", {"remove": ["beta"]})
    assert code == 409 and body["code"] == "admin_guard"
    assert body["tenants"] == [{"tenant_slug": "beta", "reason": "last_admin"}]
    assert put(api, "beta-admin", {"set": [{"tenant_slug": "beta", "role": "member"}]})[0] == 409
    assert tenants.get_member("beta", "beta-admin")["role"] == "admin"

    # With a second admin the demotion is fine.
    tenants.put_member("beta", {"sub": "orphan-1", "role": "admin"})
    assert put(api, "beta-admin", {"set": [{"tenant_slug": "beta", "role": "member"}]})[0] == 200

    # Explicit override.
    assert put(api, "orphan-1", {"remove": ["beta"], "allow_no_admin": True})[0] == 200


def test_guard_is_a_transition_tenant_without_admin_stays_editable(api, fake, tenants):
    tenants.put_member("gamma", {"sub": "orphan-1", "role": "member"})
    assert put(api, "orphan-1", {"set": [{"tenant_slug": "gamma", "role": "manager"}]})[0] == 200
    assert put(api, "orphan-1", {"remove": ["gamma"]})[0] == 200


def test_owner_removal_guarded(api, fake, tenants):
    api.table.update_item(Key={"pk": "TENANT#beta", "sk": "TENANT"}, UpdateExpression="SET owner_sub = :s",
                          ExpressionAttributeValues={":s": "orphan-1"})
    tenants.put_member("beta", {"sub": "orphan-1", "role": "member"})
    code, body = put(api, "orphan-1", {"remove": ["beta"]})
    assert code == 409 and body["tenants"] == [{"tenant_slug": "beta", "reason": "owner"}]


def test_tenant_users_api_shares_guard(api, tenants):
    path = "/api/admin/tenants/beta/users/beta-admin"
    code, body = call("DELETE", path, superadmin(api), tenant=None)
    assert code == 409 and body["code"] == "admin_guard"
    assert call("PUT", path, superadmin(api), tenant=None, body={"role": "member"})[0] == 409
    assert call("PUT", path, superadmin(api), tenant=None, body={"name": "Renamed"})[0] == 200
    assert call("DELETE", path, superadmin(api), tenant=None, query={"allow_no_admin": "1"})[0] == 204
