"""
JIN-297 TenantStore layer, against moto DynamoDB (condition expressions and transactions) and, for
parity, the InMemoryTenantStore: the reserve transaction and its per-item cancellation classification,
TransactionConflict retry, the plain (delta 0) claim / delete-if-charged primitives, the conditional positive ADD,
the site delete lease (incl. a legacy-only site), peek_site, and that UPLOADRES# rows collide with no
prefix query while delete_tenant_cascade removes them.
"""

import botocore.client
import pytest
from botocore.exceptions import ClientError

import tenant_store as ts
from tenant_store import (
    ADOPTED, KEY_TAKEN, LEASE_HELD, LEASED, QUOTA_EXCEEDED, RESERVED, SITE_MISSING, SITE_UNAVAILABLE,
    DynamoDBTenantStore, InMemoryTenantStore, StorageBusyError, classify_adopt_cancellation,
    classify_reserve_cancellation,
)

T0 = 1_800_000_000
QUOTA = 10_000


@pytest.fixture(params=["memory", "dynamodb"])
def store(request):
    if request.param == "memory":
        s = InMemoryTenantStore()
    else:
        s = DynamoDBTenantStore(request.getfixturevalue("dynamodb_table"))
    s.put_tenant("acme", {"name": "Acme", "tier": "PRO", "storage_used_bytes": 100})
    s.put_site("acme", {"id": "s1", "name": "S1", "slug": "acme-s1"})
    return s


@pytest.fixture
def ddb(dynamodb_table):
    s = DynamoDBTenantStore(dynamodb_table)
    s.put_tenant("acme", {"name": "Acme", "tier": "PRO", "storage_used_bytes": 100})
    s.put_site("acme", {"id": "s1", "name": "S1", "slug": "acme-s1"})
    return s


def counter(s, slug="acme"):
    t = s.get_tenant(slug, consistent=True)
    return None if t is None else int(t.get("storage_used_bytes") or 0)


def reserve(s, key="acme/s1/aaaa-a.jpg", n=1000, quota=QUOTA, site="s1", now=T0):
    return s.reserve_upload("acme", site, key, n, quota, expires_at=now + 600, created_at="2027-01-15T08:00:00+00:00",
                            now_epoch=now)


def uploadres_rows(s, slug="acme"):
    return s._query_prefix(f"TENANT#{slug}", "UPLOADRES#")


# --- reserve -------------------------------------------------------------------------


def test_reserve_writes_row_and_counter_together(store):
    assert reserve(store) == RESERVED
    assert counter(store) == 1100
    row = store.get_upload_reservation("acme", "acme/s1/aaaa-a.jpg")
    assert row == {"site_id": "s1", "s3_key": "acme/s1/aaaa-a.jpg", "reserved_bytes": 1000, "charged_bytes": 1000,
                   "expires_at": T0 + 600, "created_at": "2027-01-15T08:00:00+00:00", "pass1_done": False}
    raw = uploadres_rows(store)
    assert [r["sk"] for r in raw] == ["UPLOADRES#acme/s1/aaaa-a.jpg"]
    assert not any(k.startswith("gsi") for k in raw[0])  # no GSI attributes


def test_reserve_quota_failure_writes_neither(store):
    assert reserve(store, n=9_901) == QUOTA_EXCEEDED  # 100 + 9901 > 10000
    assert counter(store) == 100 and uploadres_rows(store) == []
    assert reserve(store, n=9_900) == RESERVED  # exactly at the quota is allowed
    assert counter(store) == 10_000


def test_reserve_for_missing_tenant_is_quota_and_creates_nothing(store):
    assert store.reserve_upload("ghost", "s1", "ghost/s1/x", 1, QUOTA, T0 + 600, "c", T0) == QUOTA_EXCEEDED
    assert store._get("TENANT#ghost", "TENANT") is None and uploadres_rows(store, "ghost") == []


def test_reserve_key_collision_is_key_taken_and_changes_nothing(store):
    assert reserve(store) == RESERVED
    assert reserve(store, n=5) == KEY_TAKEN
    assert counter(store) == 1100
    assert store.get_upload_reservation("acme", "acme/s1/aaaa-a.jpg")["charged_bytes"] == 1000


def test_reserve_refused_for_missing_or_leased_site(store):
    assert reserve(store, key="acme/nope/k", site="nope") == SITE_UNAVAILABLE
    assert store.acquire_site_delete_lease("acme", "s1", T0)[0] == LEASED
    assert reserve(store, now=T0 + 10) == SITE_UNAVAILABLE
    assert counter(store) == 100 and uploadres_rows(store) == []
    assert reserve(store, now=T0 + 45) == RESERVED  # the lease expired (deleting_until <= now)


@pytest.mark.parametrize("codes,want", [
    (["ConditionalCheckFailed", "None", "None"], QUOTA_EXCEEDED),
    (["ConditionalCheckFailed", "ConditionalCheckFailed", "None"], QUOTA_EXCEEDED),
    (["None", "ConditionalCheckFailed", "None"], KEY_TAKEN),
    (["None", "None", "ConditionalCheckFailed"], SITE_UNAVAILABLE),
    (["TransactionConflict", "None", "None"], "conflict"),
    (["None", "TransactionConflict", "None"], "conflict"),
    (["ThrottlingError", "None", "None"], None),
    (["ValidationError", "None", "None"], None),
    ([], None),
])
def test_classify_reserve_cancellation(codes, want):
    assert classify_reserve_cancellation(codes) == want


def _cancelled(codes):
    return ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                        "CancellationReasons": [{"Code": c} for c in codes]}, "TransactWriteItems")


@pytest.fixture
def fail_ops(monkeypatch):
    """Make the next N calls of an operation fail with a given error before reaching moto."""
    plan: dict[str, list] = {}
    calls: list[str] = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        calls.append(op)
        if plan.get(op):
            raise plan[op].pop(0)
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    monkeypatch.setattr(ts, "_sleep", lambda s: None)
    return type("F", (), {"plan": plan, "calls": calls})


def test_reserve_retries_transaction_conflict_never_quota(ddb, fail_ops):
    fail_ops.plan["TransactWriteItems"] = [_cancelled(["TransactionConflict", "None", "None"]),
                                           _cancelled(["None", "TransactionConflict", "None"])]
    assert reserve(ddb) == RESERVED
    assert fail_ops.calls.count("TransactWriteItems") == 3
    assert counter(ddb) == 1100 and len(uploadres_rows(ddb)) == 1


def test_reserve_persistent_conflict_is_busy_and_writes_nothing(ddb, fail_ops):
    fail_ops.plan["TransactWriteItems"] = [_cancelled(["TransactionConflict", "None", "None"])] * 4
    with pytest.raises(StorageBusyError):
        reserve(ddb)
    assert counter(ddb) == 100 and uploadres_rows(ddb) == []


def test_reserve_other_cancellation_raises(ddb, fail_ops):
    fail_ops.plan["TransactWriteItems"] = [_cancelled(["ThrottlingError", "None", "None"])]
    with pytest.raises(ClientError):
        reserve(ddb)


def test_counter_update_item_retries_conflict(ddb, fail_ops):
    conflict = ClientError({"Error": {"Code": "TransactionConflictException", "Message": "x"}}, "UpdateItem")
    fail_ops.plan["UpdateItem"] = [conflict, conflict]
    assert ddb.adjust_storage_bytes("acme", 5) == 105
    fail_ops.plan["UpdateItem"] = [conflict]
    assert ddb.adjust_storage_bytes("acme", -5) == 100
    fail_ops.plan["UpdateItem"] = [conflict] * 4
    with pytest.raises(StorageBusyError):
        ddb.adjust_storage_bytes("acme", 1)
    assert counter(ddb) == 100


# --- claim / delete-if-charged ----------------------------------------------------------


def test_claim_is_conditional_on_charged(store):
    reserve(store)
    key = "acme/s1/aaaa-a.jpg"
    assert store._claim_upload_reservation("acme", key, 999, 0) is False
    assert store._claim_upload_reservation("acme", key, 1000, 400) is True
    assert store._claim_upload_reservation("acme", key, 1000, 0) is False  # lost: someone moved it
    row = store.get_upload_reservation("acme", key)
    assert (row["charged_bytes"], row["pass1_done"]) == (400, False)
    store.defer_upload_reservation("acme", key, T0 + 900)
    assert store.get_upload_reservation("acme", key)["sweep_retry_at"] == T0 + 900
    assert store._claim_upload_reservation("acme", key, 400, 0, mark_pass1=True) is True
    row = store.get_upload_reservation("acme", key)
    assert (row["charged_bytes"], row["pass1_done"], row.get("sweep_retry_at")) == (0, True, None)
    assert store._claim_upload_reservation("acme", "acme/s1/none", 0, 1) is False  # no upsert
    assert store.get_upload_reservation("acme", "acme/s1/none") is None
    assert counter(store) == 1100  # claims never touch the counter


def test_delete_if_charged(store):
    reserve(store)
    key = "acme/s1/aaaa-a.jpg"
    assert store._delete_upload_reservation_if("acme", key, 5) is False
    assert store._delete_upload_reservation_if("acme", key, 1000) is True
    assert store._delete_upload_reservation_if("acme", key, 1000) is False
    assert store.get_upload_reservation("acme", key) is None
    store.defer_upload_reservation("acme", key, T0)  # best effort: no row, no upsert
    assert store.get_upload_reservation("acme", key) is None


def test_list_upload_reservations_by_site_prefix(store):
    store.put_site("acme", {"id": "s10", "name": "S10", "slug": "acme-s10"})
    reserve(store, key="acme/s1/a")
    reserve(store, key="acme/s10/b", site="s10")
    assert [r["s3_key"] for r in store.list_upload_reservations("acme")] == ["acme/s1/a", "acme/s10/b"]
    assert [r["s3_key"] for r in store.list_upload_reservations("acme", "s1")] == ["acme/s1/a"]  # not s10
    with pytest.raises(ValueError):
        store.list_upload_reservations("acme", "s1/x")


def adopt(s, key, size, expires_at=T0 - 901, site="s1", now=T0):
    return s.adopt_upload_reservation("acme", site, key, size, expires_at, "2027-01-15T08:00:00+00:00", now)


def test_adopt_upload_reservation_is_conditional(store):
    """JIN-311 M2: the adopt Put writes only where no row exists; the counter is untouched."""
    key = "acme/s1/legacy.jpg"
    assert adopt(store, key, 300) == ADOPTED
    row = store.get_upload_reservation("acme", key)
    assert (row["charged_bytes"], row["reserved_bytes"], row["expires_at"], row["pass1_done"], row["adopted"]) == (
        300, 300, T0 - 901, True, True)
    assert adopt(store, key, 999, T0) == KEY_TAKEN  # the first one won
    assert store.get_upload_reservation("acme", key)["charged_bytes"] == 300
    reserve(store, key="acme/s1/b")
    assert adopt(store, "acme/s1/b", 5, T0) == KEY_TAKEN  # a live reservation
    assert store.get_upload_reservation("acme", "acme/s1/b")["charged_bytes"] == 1000
    assert counter(store) == 100 + 1000


def test_adopt_refused_while_the_site_is_leased_then_allowed_after_expiry(store):
    """JIN-313 N1: the adopt Put and the SITE_META# lease check are one transaction."""
    key = "acme/s1/legacy.jpg"
    status, _ = store.acquire_site_delete_lease("acme", "s1", T0, ttl_s=45)
    assert status == LEASED
    assert adopt(store, key, 300, now=T0 + 44) == SITE_UNAVAILABLE
    assert store.get_upload_reservation("acme", key) is None and uploadres_rows(store) == []
    assert adopt(store, key, 300, now=T0 + 45) == ADOPTED   # deleting_until <= now: expired
    assert counter(store) == 100


def test_adopt_refused_when_the_site_is_gone(store):
    assert adopt(store, "acme/s2/x.jpg", 300, site="s2") == SITE_UNAVAILABLE   # never existed
    store.delete_site_cascade("acme", "s1")
    assert adopt(store, "acme/s1/x.jpg", 300) == SITE_UNAVAILABLE
    assert uploadres_rows(store) == [] and counter(store) == 100


def test_adopt_with_a_row_and_a_lease_is_site_unavailable(store):
    key = "acme/s1/legacy.jpg"
    assert adopt(store, key, 300) == ADOPTED
    store.acquire_site_delete_lease("acme", "s1", T0)
    assert adopt(store, key, 999) == SITE_UNAVAILABLE   # both conditions fail: the site check wins
    assert store.get_upload_reservation("acme", key)["charged_bytes"] == 300


@pytest.mark.parametrize("codes,want", [
    (["None", "ConditionalCheckFailed"], SITE_UNAVAILABLE),
    (["ConditionalCheckFailed", "ConditionalCheckFailed"], SITE_UNAVAILABLE),
    (["ConditionalCheckFailed", "None"], KEY_TAKEN),
    (["ConditionalCheckFailed"], KEY_TAKEN),
    (["TransactionConflict", "None"], "conflict"),
    (["None", "TransactionConflict"], "conflict"),
    (["ConditionalCheckFailed", "TransactionConflict"], KEY_TAKEN),
    (["ThrottlingError", "None"], None),
    ([], None),
])
def test_classify_adopt_cancellation(codes, want):
    """Two items (row Put, site check): not the reserve's three-item order, where a failed second item
    would read as KEY_TAKEN but a failed first one as QUOTA_EXCEEDED."""
    assert classify_adopt_cancellation(codes) == want


def test_adopt_retries_a_conflict_and_a_persistent_conflict_is_busy(ddb, fail_ops):
    key = "acme/s1/legacy.jpg"
    fail_ops.plan["TransactWriteItems"] = [_cancelled(["TransactionConflict", "None"]),
                                           _cancelled(["None", "TransactionConflict"])]
    assert adopt(ddb, key, 300) == ADOPTED
    assert fail_ops.calls.count("TransactWriteItems") == 3
    fail_ops.plan["TransactWriteItems"] = [_cancelled(["None", "TransactionConflict"])] * 4
    with pytest.raises(StorageBusyError):
        adopt(ddb, "acme/s1/other.jpg", 300)
    assert [r["sk"] for r in uploadres_rows(ddb)] == [f"UPLOADRES#{key}"] and counter(ddb) == 100
    fail_ops.plan["TransactWriteItems"] = [_cancelled(["ThrottlingError", "None"])]
    with pytest.raises(ClientError):
        adopt(ddb, "acme/s1/other.jpg", 300)


def test_adopt_sends_a_fresh_client_request_token_per_attempt(ddb, monkeypatch):
    """moto ignores ClientRequestToken, so only its presence and freshness are shown here."""
    tokens, pending = [], [_cancelled(["TransactionConflict", "None"])]
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        if op == "TransactWriteItems":
            tokens.append(params.get("ClientRequestToken"))
            if pending:
                raise pending.pop()
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    monkeypatch.setattr(ts, "_sleep", lambda s: None)
    assert adopt(ddb, "acme/s1/legacy.jpg", 300) == ADOPTED
    assert len(tokens) == 2 and all(tokens) and len(set(tokens)) == 2


def test_list_upload_reservations_consistent(store):
    reserve(store, key="acme/s1/a")
    assert [r["s3_key"] for r in store.list_upload_reservations("acme", "s1", consistent=True)] == ["acme/s1/a"]


def test_claim_content_delete_once(store):
    item = store.put_content("acme", "s1", "MEDIA", {"s3_key": "acme/s1/a", "size_bytes": 3})
    assert store.claim_content_delete("acme", "s1", "MEDIA", item["id"])["s3_key"] == "acme/s1/a"
    assert store.claim_content_delete("acme", "s1", "MEDIA", item["id"]) is None


def test_positive_adjust_is_conditional(store):
    assert store.adjust_storage_bytes("ghost", 50) == 0
    assert store._get("TENANT#ghost", "TENANT") is None
    assert store.adjust_storage_bytes("acme", 50) == 150


# --- site delete lease ---------------------------------------------------------------------


def test_lease_acquire_held_expire_release(store):
    status, tok = store.acquire_site_delete_lease("acme", "s1", T0)
    assert status == LEASED and tok
    assert store.acquire_site_delete_lease("acme", "s1", T0 + 44) == (LEASE_HELD, None)
    assert store.peek_site("acme", "s1")["deleting_until"] == T0 + 45
    store.release_site_delete_lease("acme", "s1", "not-mine")
    assert store.acquire_site_delete_lease("acme", "s1", T0 + 1) == (LEASE_HELD, None)
    store.release_site_delete_lease("acme", "s1", tok)
    assert "deleting_until" not in store.peek_site("acme", "s1")
    status2, tok2 = store.acquire_site_delete_lease("acme", "s1", T0 + 2)
    assert status2 == LEASED and tok2 != tok
    status3, _ = store.acquire_site_delete_lease("acme", "s1", T0 + 2 + 45)  # expired: taken over
    assert status3 == LEASED
    assert store.acquire_site_delete_lease("acme", "nope", T0) == (SITE_MISSING, None)
    assert store._get("TENANT#acme", "SITE_META#nope") is None  # no upsert


def test_legacy_only_site_can_be_leased_and_peeked(store):
    store._put({"pk": "TENANT#acme", "sk": "SITE#old1", "name": "Old", "slug": "old"})
    assert store.peek_site("acme", "old1")["id"] == "old1"
    assert store._get("TENANT#acme", "SITE_META#old1") is None  # peek never backfills
    status, tok = store.acquire_site_delete_lease("acme", "old1", T0)
    assert status == LEASED
    assert store._get("TENANT#acme", "SITE#old1")["delete_token"] == tok
    assert store._get("TENANT#acme", "SITE_META#old1") is None
    assert store.acquire_site_delete_lease("acme", "old1", T0 + 1) == (LEASE_HELD, None)
    assert store.peek_site("acme", "old1")["deleting_until"] == T0 + 45
    store.release_site_delete_lease("acme", "old1", tok)
    assert "delete_token" not in store._get("TENANT#acme", "SITE#old1")
    assert store.peek_site("acme", "gone") is None


def test_site_response_hides_lease_fields(store):
    from sites_handler import _site_to_response

    _, tok = store.acquire_site_delete_lease("acme", "s1", T0)
    site = store.get_site("acme", "s1")
    assert site["delete_token"] == tok
    out = _site_to_response(site, detail=True)
    assert "deleting_until" not in out and "delete_token" not in out


def test_publish_output_never_carries_lease_fields():
    from site_compiler import SiteSnapshot, compile_site

    snap = SiteSnapshot(tenant_slug="acme", site_id="s1",
                        site={"id": "s1", "name": "S", "slug": "s", "deleting_until": 1_800_000_045,
                              "delete_token": "tok-7f3a9c"},
                        template={}, pages=[{"path": "home", "title": "Home", "body": "<p>x</p>", "status": "PUBLISHED"}],
                        posts=[], events=[], media=[], generated_at="2027-01-15T08:00:00Z")
    bundle = compile_site(snap)
    blob = b"".join(bundle.files.values()) + repr(bundle.manifest).encode()
    assert b"tok-7f3a9c" not in blob and b"1800000045" not in blob


# --- prefix isolation / tenant delete -------------------------------------------------------


def test_reservation_rows_collide_with_no_prefix_query(store):
    reserve(store)
    store.put_member("acme", {"sub": "u1", "role": "admin"})
    assert [s["id"] for s in store.list_sites("acme")] == ["s1"]
    for ct in ("PAGE", "POST", "EVENT", "MEDIA"):
        assert store.list_content("acme", "s1", ct) == []
    assert [m["sub"] for m in store.list_cognito_members("acme")] == ["u1"]
    assert store.list_tusers("acme") == [] and store.list_roles("acme") == [] and store.list_domains("acme") == []


def test_tenant_delete_cascade_removes_reservation_rows(store):
    reserve(store)
    store.delete_tenant_cascade("acme")
    assert uploadres_rows(store) == [] and store.get_tenant("acme") is None


def test_site_delete_cascade_keeps_reservation_rows(store):
    reserve(store)
    store.delete_site_cascade("acme", "s1")
    assert len(uploadres_rows(store)) == 1  # the sweep settles them (late landers)


def test_new_primitives_refuse_non_tenant_partitions(store):
    for call in (lambda: store._claim_charge("SITE#x", "UPLOADRES#k", 0, 1, False),
                 lambda: store._delete_charge_if("USER#x", "UPLOADRES#k", 0),
                 lambda: store._set_lease("x", "SITE_META#s", 0, 1, "t"),
                 lambda: store._delete_if_exists("x", "y")):
        with pytest.raises(AssertionError):
            call()
