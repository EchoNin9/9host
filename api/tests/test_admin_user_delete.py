"""
JIN-269 follow-up: superadmin deletes any user.

* GET /api/admin/users/{sub}/delete-check is a read-only preview (guards, tenants, owner).
* DELETE /api/admin/users/{sub}: marker -> Cognito AdminDeleteUser -> rows -> owner_sub cleared.
* A deleted superadmin's still-valid token is refused; a deleted user cannot create tenants.
* Site logins are deleted through the existing tenant route, and their permissions go with them.
"""

import pytest
from botocore.exceptions import ClientError

import admin_users_handler
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, cognito, owner, rsa_key, superadmin  # noqa: F401


def _not_found():
    return ClientError({"Error": {"Code": "UserNotFoundException", "Message": "gone"}}, "op")


class FakeCognito:
    def __init__(self, users, admins=(), delete_error=None):
        self.users, self.admins, self.delete_error, self.deleted = set(users), set(admins), delete_error, []

    def admin_list_groups_for_user(self, UserPoolId, Username):
        if Username not in self.users:
            raise _not_found()
        return {"Groups": [{"GroupName": "superadmin"}] if Username in self.admins else []}

    def admin_delete_user(self, UserPoolId, Username):
        if self.delete_error:
            raise self.delete_error
        if Username not in self.users:
            raise _not_found()
        self.users.discard(Username)
        self.deleted.append(Username)


@pytest.fixture
def cog(monkeypatch):
    holder = {}

    def install(users=("orphan-1", "two-1", "admin-2", "owner-1"), admins=("admin-2",), delete_error=None):
        fake = FakeCognito(users, admins, delete_error)
        monkeypatch.setattr(admin_users_handler, "_cognito_client", lambda: fake)
        holder["fake"] = fake
        return fake

    return install


@pytest.fixture
def store(api):
    for slug in ("beta", "gamma"):
        api.table.put_item(Item={"pk": f"TENANT#{slug}", "sk": "TENANT", "tier": "FREE", "name": slug.title(),
                                 "gsi3pk": "ENTITY#TENANT", "gsi3sk": f"TENANT#{slug}"})
    s = DynamoDBTenantStore(api.table)
    s.put_member("beta", {"sub": "beta-admin", "role": "admin"})
    s.put_member("gamma", {"sub": "gamma-admin", "role": "admin"})
    return s


def delete(api, sub, query=None, token=None):
    return call("DELETE", f"/api/admin/users/{sub}", token or superadmin(api), tenant=None, query=query)


def check(api, sub):
    return call("GET", f"/api/admin/users/{sub}/delete-check", superadmin(api), tenant=None)


def test_delete_orphan(api, cog, store):
    fake = cog()
    code, body = delete(api, "orphan-1")
    assert code == 200, body
    assert fake.deleted == ["orphan-1"]


def test_delete_member_of_two_tenants_removes_all_rows(api, cog, store):
    fake = cog()
    store.put_member("beta", {"sub": "two-1", "role": "member", "name": "Two"})
    store.put_member("gamma", {"sub": "two-1", "role": "manager"})
    store.put_permissions("gamma", "two-1", {"sites": False}, "now")

    code, body = check(api, "two-1")
    assert code == 200 and body["violations"] == [] and len(body["memberships"]) == 2
    assert fake.deleted == []  # the check is read-only

    code, body = delete(api, "two-1")
    assert code == 200 and body["removed_from"] == ["beta", "gamma"]
    assert fake.deleted == ["two-1"]
    assert store.list_user_memberships("two-1") == []
    assert store.get_permissions("gamma", "two-1") == {}
    marker = api.table.get_item(Key={"pk": "TENANT#_platform", "sk": "DELETED_USER#two-1"})["Item"]
    assert {m["tenant_slug"] for m in marker["memberships"]} == {"beta", "gamma"}
    assert [m for m in marker["memberships"] if m["tenant_slug"] == "gamma"][0]["permissions"] == {"sites": False}


def test_cannot_delete_self(api, cog, store):
    cog(users=("super-1",))
    assert delete(api, "super-1")[0] == 403


def test_platform_admin_needs_confirmation(api, cog, store):
    fake = cog()
    code, body = delete(api, "admin-2")
    assert code == 409 and body["code"] == "superadmin_target" and fake.deleted == []
    assert check(api, "admin-2")[1]["is_superadmin"] is True
    assert delete(api, "admin-2", {"confirm_superadmin": "1"})[0] == 200


def test_last_admin_guard_and_override(api, cog, store):
    fake = cog(users=("beta-admin",))
    code, body = delete(api, "beta-admin")
    assert code == 409 and body["code"] == "admin_guard" and fake.deleted == []
    assert store.get_member("beta", "beta-admin") is not None
    assert delete(api, "beta-admin", {"allow_no_admin": "1"})[0] == 200
    assert store.get_member("beta", "beta-admin") is None


def test_owner_without_membership_is_guarded_and_cleared(api, cog, store):
    fake = cog()
    api.table.update_item(Key={"pk": "TENANT#gamma", "sk": "TENANT"}, UpdateExpression="SET owner_sub = :s",
                          ExpressionAttributeValues={":s": "orphan-1"})
    assert check(api, "orphan-1")[1]["owned_tenants"] == ["gamma"]
    code, body = delete(api, "orphan-1")
    assert code == 409 and body["tenants"] == [{"tenant_slug": "gamma", "reason": "owner"}]
    assert delete(api, "orphan-1", {"allow_no_admin": "1"})[0] == 200
    assert "owner_sub" not in store.get_tenant("gamma")
    assert fake.deleted == ["orphan-1"]


def test_rows_of_already_deleted_cognito_user(api, cog, store):
    cog(users=())
    store.put_member("beta", {"sub": "ghost-1", "role": "member"})
    assert delete(api, "ghost-1")[0] == 200
    assert store.get_member("beta", "ghost-1") is None


def test_unknown_user_404(api, cog, store):
    cog(users=())
    assert delete(api, "nobody-1")[0] == 404
    assert check(api, "nobody-1")[0] == 404


def test_cognito_error_changes_nothing(api, cog, store):
    cog(delete_error=ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "op"))
    store.put_member("beta", {"sub": "two-1", "role": "member"})
    code, _ = delete(api, "two-1")
    assert code == 502
    assert store.get_member("beta", "two-1") is not None
    assert "Item" not in api.table.get_item(Key={"pk": "TENANT#_platform", "sk": "DELETED_USER#two-1"})


def test_cognito_lookup_error_is_not_treated_as_gone(api, cog, store, monkeypatch):
    class Broken:
        def admin_list_groups_for_user(self, **kw):
            raise ClientError({"Error": {"Code": "TooManyRequestsException", "Message": "slow"}}, "op")

    monkeypatch.setattr(admin_users_handler, "_cognito_client", lambda: Broken())
    store.put_member("beta", {"sub": "two-1", "role": "member"})
    assert delete(api, "two-1")[0] == 502
    assert store.get_member("beta", "two-1") is not None


def test_unknown_query_parameter_rejected(api, cog, store):
    fake = cog()
    assert delete(api, "orphan-1", {"dry_run": "1"})[0] == 400
    assert fake.deleted == []


def test_requires_superadmin(api, cog, store):
    fake = cog()
    assert delete(api, "orphan-1", token=owner(api))[0] == 403
    assert fake.deleted == []


def test_deleted_superadmin_token_refused_and_cannot_create_tenant(api, cog, store):
    cog(users=("admin-2", "two-1"))
    assert delete(api, "admin-2", {"confirm_superadmin": "1"})[0] == 200
    stale_admin = cognito(api.key, "admin-2", ["superadmin"])
    code, body = call("GET", "/api/admin/users", stale_admin, tenant=None)
    assert code == 401 and "deleted" in body["error"]
    # A deleted plain user's still-valid token cannot create a tenant.
    assert delete(api, "two-1")[0] == 200
    code, _ = call("POST", "/api/tenants", cognito(api.key, "two-1"), tenant=None, body={"slug": "zombie"})
    assert code == 401
    assert store.get_tenant("zombie") is None


def test_site_login_delete_removes_permissions(api, store):
    api.table.put_item(Item={"pk": "TENANT#beta", "sk": "TUSER#jane", "username": "jane", "role": "member"})
    store.put_permissions("beta", "jane", {"sites": False}, "now")
    code, _ = call("DELETE", "/api/admin/tenants/beta/tusers/jane", superadmin(api), tenant=None)
    assert code in (200, 204)
    assert store.get_tuser("beta", "jane") is None
    assert store.get_permissions("beta", "jane") == {}
