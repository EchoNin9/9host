"""
JIN-315: the DELETED_USER# marker (it holds a snapshot with email and name) carries ``purge_at``, the
9host-main TTL attribute, so DynamoDB removes it within 30 days.

* The marker gets ``purge_at`` = write time + 21 days. TTL has no hard bound ("typically within a few
  days" of expiry), so 21 leaves 9 days before the policy's 30.
* It still outlives the 1 h access token that is_deleted_user guards against.
* Only DELETED_USER# rows carry ``purge_at``; upload reservations keep their own ``expires_at``.
* The JIN-269 Undo is client-side (nothing is sent for 60 s), and the Cognito-failure rollback
  (drop_deleted_user) still removes the marker.
* scripts/backfill_deleted_user_purge_at.py: dry run writes nothing; --apply sets deleted_at + 21 days.
"""

import importlib.util
import pathlib
import time
from datetime import datetime, timezone

from botocore.exceptions import ClientError

import tenant_store
from request_context import is_deleted_user
from tenant_store import DELETED_USER_PURGE_AFTER_S, TTL_ATTR, DynamoDBTenantStore, InMemoryTenantStore
from tests.test_admin_user_delete import cog, delete, store  # noqa: F401
from tests.test_handlers_integration import api, call, cognito, rsa_key, superadmin  # noqa: F401

_spec = importlib.util.spec_from_file_location(
    "backfill_deleted_user_purge_at",
    pathlib.Path(__file__).resolve().parents[2] / "scripts" / "backfill_deleted_user_purge_at.py")
backfill_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backfill_mod)

DAY = 86400
MARKER = {"pk": "TENANT#_platform", "sk": "DELETED_USER#two-1"}


def _marker(api):
    return api.table.get_item(Key=MARKER).get("Item")


def test_purge_window_fits_the_policy():
    assert TTL_ATTR == "purge_at"
    assert DELETED_USER_PURGE_AFTER_S == 21 * DAY
    assert 30 * DAY - DELETED_USER_PURGE_AFTER_S >= 9 * DAY  # slack for TTL's unbounded delete lag
    assert DELETED_USER_PURGE_AFTER_S > 3600  # outlives the Cognito access token (1 h)


def test_delete_writes_marker_with_purge_at(api, cog, store):
    cog()
    store.put_member("beta", {"sub": "two-1", "role": "member"})
    before = int(time.time())
    assert delete(api, "two-1")[0] == 200
    after = int(time.time())
    purge_at = int(_marker(api)[TTL_ATTR])
    assert before + 21 * DAY <= purge_at <= after + 21 * DAY
    assert is_deleted_user(api.table, "two-1")  # the guard still sees the marker


def test_only_deleted_user_rows_carry_the_ttl_attribute(api, cog, store):
    cog()
    store.put_member("beta", {"sub": "two-1", "role": "member"})
    store.put_site("acme", {"id": "s1", "name": "S1", "slug": "acme-s1"})
    now = int(time.time())
    assert store.reserve_upload("acme", "s1", "acme/s1/a.jpg", 10, 10**9, expires_at=now + 600,
                                created_at="2027-01-15T08:00:00+00:00", now_epoch=now) == tenant_store.RESERVED
    assert delete(api, "two-1")[0] == 200
    items = api.table.scan()["Items"]
    assert any("UPLOADRES#" in i["sk"] and "expires_at" in i for i in items)  # reservation written
    assert [i["sk"] for i in items if TTL_ATTR in i] == ["DELETED_USER#two-1"]


def test_stale_token_still_refused_after_delete(api, cog, store):
    cog(users=("admin-2",))
    assert delete(api, "admin-2", {"confirm_superadmin": "1"})[0] == 200
    code, body = call("GET", "/api/admin/users", cognito(api.key, "admin-2", ["superadmin"]), tenant=None)
    assert code == 401 and "deleted" in body["error"]


def test_undo_window_sends_nothing_then_delete_still_works(api, cog, store):
    """The 60 s Undo lives in the SPA (pending-deletes): an undone delete never reaches the API, so
    no marker exists and the user is untouched. A later delete works as before."""
    fake = cog()
    store.put_member("beta", {"sub": "two-1", "role": "member"})
    assert call("GET", "/api/admin/users/two-1/delete-check", superadmin(api), tenant=None)[0] == 200
    assert _marker(api) is None and fake.deleted == [] and store.get_member("beta", "two-1") is not None
    assert delete(api, "two-1")[0] == 200
    assert TTL_ATTR in _marker(api) and fake.deleted == ["two-1"]


def test_cognito_failure_rollback_drops_marker(api, cog, store):
    cog(delete_error=ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "op"))
    store.put_member("beta", {"sub": "two-1", "role": "member"})
    assert delete(api, "two-1")[0] == 502
    assert _marker(api) is None
    assert not is_deleted_user(api.table, "two-1")


def test_store_put_and_drop_round_trip(api):
    s = DynamoDBTenantStore(api.table)
    s.put_deleted_user("two-1", {"deleted_at": "x", "purge_at": 1}, now_epoch=1_000_000)
    assert int(_marker(api)[TTL_ATTR]) == 1_000_000 + 21 * DAY  # the store's value wins over the record's
    s.drop_deleted_user("two-1")
    assert _marker(api) is None
    mem = InMemoryTenantStore()
    mem.put_deleted_user("two-1", {}, now_epoch=5)
    assert mem.items[("TENANT#_platform", "DELETED_USER#two-1")][TTL_ATTR] == 5 + 21 * DAY


def test_put_deleted_user_defaults_to_now(api, monkeypatch):
    monkeypatch.setattr(tenant_store.time, "time", lambda: 2_000_000.7)
    DynamoDBTenantStore(api.table).put_deleted_user("two-1", {})
    assert int(_marker(api)[TTL_ATTR]) == 2_000_000 + 21 * DAY


# --- backfill script -------------------------------------------------------------------------------

def _legacy(api, sub, deleted_at):
    api.table.put_item(Item={"pk": "TENANT#_platform", "sk": f"DELETED_USER#{sub}", "sub": sub,
                             "deleted_at": deleted_at})


def test_backfill_dry_run_writes_nothing(api):
    _legacy(api, "old-1", "2026-12-16T23:41:03.061848+00:00")
    assert backfill_mod.backfill("9host-main", apply=False, table=api.table) == 1
    item = api.table.get_item(Key={"pk": "TENANT#_platform", "sk": "DELETED_USER#old-1"})["Item"]
    assert TTL_ATTR not in item


def test_backfill_apply_sets_deleted_at_plus_21_days_and_is_idempotent(api):
    deleted_at = "2026-12-16T23:41:03.061848+00:00"
    _legacy(api, "old-1", deleted_at)
    _legacy(api, "bad-1", "not a date")
    DynamoDBTenantStore(api.table).put_deleted_user("new-1", {}, now_epoch=3_000_000)  # already has it
    api.table.put_item(Item={"pk": "TENANT#_platform", "sk": "TEMPLATE#x", "name": "x"})  # not a marker
    now = 4_000_000
    assert backfill_mod.backfill("9host-main", apply=True, table=api.table, now=now) == 2

    def get(sk):
        return api.table.get_item(Key={"pk": "TENANT#_platform", "sk": sk})["Item"]

    expected = int(datetime(2026, 12, 16, 23, 41, 3, 61848, tzinfo=timezone.utc).timestamp()) + 21 * DAY
    assert int(get("DELETED_USER#old-1")[TTL_ATTR]) == expected
    assert int(get("DELETED_USER#bad-1")[TTL_ATTR]) == now + 21 * DAY  # unreadable deleted_at: from now
    assert int(get("DELETED_USER#new-1")[TTL_ATTR]) == 3_000_000 + 21 * DAY  # untouched
    assert TTL_ATTR not in get("TEMPLATE#x")
    assert backfill_mod.backfill("9host-main", apply=True, table=api.table, now=now) == 0


def test_backfill_skips_a_row_dropped_after_the_plan(api, monkeypatch):
    _legacy(api, "old-1", "2026-12-16T23:41:03+00:00")
    real_plan = backfill_mod.plan

    def plan_then_drop(table, now):
        todo = real_plan(table, now)
        DynamoDBTenantStore(api.table).drop_deleted_user("old-1")
        return todo

    monkeypatch.setattr(backfill_mod, "plan", plan_then_drop)
    assert backfill_mod.backfill("9host-main", apply=True, table=api.table) == 0
    assert "Item" not in api.table.get_item(Key={"pk": "TENANT#_platform", "sk": "DELETED_USER#old-1"})
