"""
JIN-330 (plan revision 2), store level: ``TenantStore.settle_upload_reservation`` changes a reservation
row's ``charged_bytes`` (or deletes the row, pass 2) and ``storage_used_bytes`` in one
``TransactWriteItems``.

- T1: the transaction shapes (A charge-back, B subtract, C clamp), B -> C -> B, a missing counter,
  ``mark_pass1``, ``delete_row``; parity with the InMemoryTenantStore.
- T2: the pure classifier over every two-item reason combination; LOST; the tenant-gone plain write;
  one retry budget of 6 (never more transaction calls), StorageBusyError with nothing written.
- T3: tokens: a fresh ``ClientRequestToken`` per logical attempt, the same one for a
  ``TransactionInProgressException`` retry; in progress at the end of the budget is ambiguous.

Everything runs against moto DynamoDB (conditions and transactions). moto ignores the token and never
produces a TransactionConflict or TransactionInProgress: those are injected above botocore's retry loop.
"""

import itertools
from types import SimpleNamespace

import botocore.client
import pytest
from botocore.exceptions import ClientError

import tenant_store as ts
from tenant_store import (
    CLAIMED, LOST, SETTLE_ATTEMPTS, SETTLE_CONFLICT, SETTLE_SWITCH_SHAPE, TENANT_GONE_CLAIMED, AmbiguousWriteError,
    DynamoDBTenantStore, InMemoryTenantStore, StorageBusyError, classify_settle_cancellation,
)

T0 = 1_800_000_000
KEY = "acme/s1/aaaa-a.jpg"


def _setup(s, counter=100):
    tenant = {"name": "Acme", "tier": "PRO"}
    if counter is not None:
        tenant["storage_used_bytes"] = counter
    s.put_tenant("acme", tenant)
    s.put_site("acme", {"id": "s1", "name": "S1", "slug": "acme-s1"})
    return s


@pytest.fixture(params=["memory", "dynamodb"])
def store(request):
    if request.param == "memory":
        return _setup(InMemoryTenantStore())
    return _setup(DynamoDBTenantStore(request.getfixturevalue("dynamodb_table")))


@pytest.fixture
def ddb(dynamodb_table):
    return _setup(DynamoDBTenantStore(dynamodb_table))


def counter(s, slug="acme"):
    t = s.get_tenant(slug, consistent=True)
    return None if t is None else t.get("storage_used_bytes")


def reserve(s, key=KEY, n=1000):
    assert s.reserve_upload("acme", "s1", key, n, 10**9, expires_at=T0 + 600, created_at="c", now_epoch=T0) == ts.RESERVED
    return key


def charged(s, key=KEY):
    row = s.get_upload_reservation("acme", key)
    return None if row is None else row["charged_bytes"]


def set_counter(s, value):
    item = s._get("TENANT#acme", "TENANT")
    if value is None:
        item.pop("storage_used_bytes", None)
    else:
        item["storage_used_bytes"] = value
    s._put(item)


def cancelled(*codes):
    return ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                        "CancellationReasons": [{"Code": c} for c in codes]}, "TransactWriteItems")


def client_error(code, op="TransactWriteItems"):
    return ClientError({"Error": {"Code": code, "Message": "x"}}, op)


@pytest.fixture
def ops(monkeypatch):
    """Spy on every boto call (op, params). ``plan[op]``: the next calls raise these errors (or run these
    callables before the real call) instead of reaching moto. Sleeps are recorded, not slept."""
    plan: dict[str, list] = {}
    calls: list[tuple[str, dict]] = []
    sleeps: list[float] = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        calls.append((op, params))
        if plan.get(op):
            step = plan[op].pop(0)
            if isinstance(step, BaseException):
                raise step
            step()
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    monkeypatch.setattr(ts, "_sleep", sleeps.append)
    return SimpleNamespace(plan=plan, calls=calls, sleeps=sleeps,
                           txns=lambda: [p for o, p in calls if o == "TransactWriteItems"])


def counter_exprs(txn_params):
    return [i["Update"]["UpdateExpression"] for i in txn_params["TransactItems"] if i.get("Update", {}).get("Key", {}).get("sk") == "TENANT"]


SHAPE_OF = {"ADD storage_used_bytes :d": "A", "SET storage_used_bytes = storage_used_bytes - :abs": "B",
            "SET storage_used_bytes = :zero": "C"}


def shapes(ops):
    return [SHAPE_OF[counter_exprs(p)[0]] for p in ops.txns()]


# ---------------------------------------------------------------------------
# T1: transaction shapes
# ---------------------------------------------------------------------------


def test_a_charge_back_adds_the_delta(store):
    reserve(store)                                        # counter 1100
    assert store.settle_upload_reservation("acme", KEY, 1000, 0) == CLAIMED
    assert store.settle_upload_reservation("acme", KEY, 0, 400) == CLAIMED   # A: charge back 400
    assert (charged(store), counter(store)) == (400, 500)


def test_b_subtracts(store):
    reserve(store)
    assert store.settle_upload_reservation("acme", KEY, 1000, 250) == CLAIMED
    assert (charged(store), counter(store)) == (250, 350)


def test_c_clamps_at_zero_when_the_counter_is_below_the_release(store):
    reserve(store)
    set_counter(store, 300)                               # drifted low: 300 < 1000
    assert store.settle_upload_reservation("acme", KEY, 1000, 0) == CLAIMED
    assert (charged(store), counter(store)) == (0, 0)


def test_b_c_b_when_the_counter_rises_in_between(ddb, ops):
    """B fails (counter 300 < 1000); the counter then rises to 5000 before C, so C fails too; the tenant
    check finds the tenant and B commits. Nothing is written by the failed attempts."""
    reserve(ddb)
    set_counter(ddb, 300)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [lambda: None, lambda: set_counter(ddb, 5000)]
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0) == CLAIMED
    assert shapes(ops) == ["B", "C", "B"]
    # B, C (logged, then the test raises the counter: GetItem + PutItem, then C runs), the consistent
    # tenant check, B
    assert [o for o, _ in ops.calls] == ["TransactWriteItems", "TransactWriteItems", "GetItem", "PutItem",
                                         "GetItem", "TransactWriteItems"]
    assert ops.calls[4][1].get("ConsistentRead") is True
    assert (charged(ddb), counter(ddb)) == (0, 4000)


def test_missing_counter_attribute(store):
    reserve(store)
    set_counter(store, None)
    assert store.settle_upload_reservation("acme", KEY, 1000, 0) == CLAIMED    # C sets 0
    assert counter(store) == 0
    set_counter(store, None)
    assert store.settle_upload_reservation("acme", KEY, 0, 70) == CLAIMED      # A creates it
    assert counter(store) == 70


def test_mark_pass1_sets_its_attributes_in_the_same_commit(store):
    reserve(store)
    store.defer_upload_reservation("acme", KEY, T0 + 900)
    assert store.settle_upload_reservation("acme", KEY, 1000, 10, mark_pass1=True) == CLAIMED
    row = store.get_upload_reservation("acme", KEY)
    assert (row["charged_bytes"], row["pass1_done"], row.get("sweep_retry_at")) == (10, True, None)
    assert counter(store) == 110


def test_delete_row_removes_the_row_and_adjusts_the_counter_in_one_commit(ddb, ops):
    reserve(ddb)
    ops.calls.clear()
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0, delete_row=True) == CLAIMED
    assert charged(ddb) is None and counter(ddb) == 100
    (txn,) = ops.txns()
    assert [list(i)[0] for i in txn["TransactItems"]] == ["Delete", "Update"]
    assert not [o for o, _ in ops.calls if o in ("UpdateItem", "DeleteItem")]


def test_delete_row_charge_back_for_a_late_lander(store):
    reserve(store)
    assert store.settle_upload_reservation("acme", KEY, 1000, 0, mark_pass1=True) == CLAIMED   # pass 1: nothing yet
    assert store.settle_upload_reservation("acme", KEY, 0, 600, delete_row=True) == CLAIMED    # pass 2: it landed
    assert charged(store) is None and counter(store) == 700


def test_zero_delta_is_the_plain_single_item_write(ddb, ops):
    reserve(ddb)
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 1000, mark_pass1=True) == CLAIMED
    assert ddb.settle_upload_reservation("acme", KEY, 999, 999) == LOST
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 1000, delete_row=True) == CLAIMED
    assert ops.txns()[1:] == []                           # only the reserve's transaction
    assert counter(ddb) == 1100 and charged(ddb) is None


def test_settle_transaction_items_and_conditions(ddb, ops):
    reserve(ddb)
    ddb.settle_upload_reservation("acme", KEY, 1000, 0)
    txn = ops.txns()[-1]
    row, cnt = txn["TransactItems"]
    assert row["Update"]["Key"] == {"pk": "TENANT#acme", "sk": "UPLOADRES#" + KEY}
    assert row["Update"]["ConditionExpression"] == "charged_bytes = :old"
    assert cnt["Update"]["Key"] == {"pk": "TENANT#acme", "sk": "TENANT"}
    assert cnt["Update"]["ConditionExpression"] == "storage_used_bytes >= :abs"
    assert txn["ClientRequestToken"]
    assert "ReturnValuesOnConditionCheckFailure" not in str(txn)


# ---------------------------------------------------------------------------
# T2: classification and the retry budget
# ---------------------------------------------------------------------------

REASONS = ["None", "ConditionalCheckFailed", "TransactionConflict", "ThrottlingError", "ValidationError"]


def _expected(row, cnt):
    if row == "ConditionalCheckFailed":
        return LOST
    if cnt == "ConditionalCheckFailed":
        return SETTLE_SWITCH_SHAPE
    if "TransactionConflict" in (row, cnt):
        return SETTLE_CONFLICT
    return None


@pytest.mark.parametrize("row,cnt", list(itertools.product(REASONS, REASONS)))
def test_classify_every_two_item_combination(row, cnt):
    assert classify_settle_cancellation([row, cnt]) == _expected(row, cnt)


@pytest.mark.parametrize("codes,want", [
    (["TransactionConflict", "ConditionalCheckFailed"], SETTLE_SWITCH_SHAPE),   # mixed: a shape switch
    (["ConditionalCheckFailed", "TransactionConflict"], LOST),                  # mixed: row first
    (["TransactionConflict", "None"], SETTLE_CONFLICT),
    (["None", "TransactionConflict"], SETTLE_CONFLICT),
    (["ConditionalCheckFailed"], LOST),                                         # short list padded
    ([], None),
])
def test_classify_named_cases(codes, want):
    assert classify_settle_cancellation(codes) == want


def test_row_condition_fails_is_lost_and_the_counter_is_unchanged(store):
    reserve(store)
    assert store.settle_upload_reservation("acme", KEY, 999, 0) == LOST
    assert store.settle_upload_reservation("acme", "acme/s1/none", 5, 0) == LOST
    assert store.settle_upload_reservation("acme", KEY, 999, 0, delete_row=True) == LOST
    assert (charged(store), counter(store)) == (1000, 1100)
    assert store.get_upload_reservation("acme", "acme/s1/none") is None


def test_row_ccf_beats_counter_ccf(ddb, ops):
    reserve(ddb)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [cancelled("ConditionalCheckFailed", "ConditionalCheckFailed")]
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0) == LOST
    assert len(ops.txns()) == 1 and counter(ddb) == 1100


def test_mixed_conflict_and_counter_ccf_is_a_shape_switch_not_a_raise(ddb, ops):
    reserve(ddb)
    ops.plan["TransactWriteItems"] = [cancelled("TransactionConflict", "ConditionalCheckFailed")]
    ops.calls.clear()
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0) == CLAIMED
    # The injected B reads as a counter failure: switch to C. C really fails (1100 is not < 1000), so
    # after B and C both failed comes the tenant check, then B again, which commits.
    assert shapes(ops) == ["B", "C", "B"]
    assert (charged(ddb), counter(ddb)) == (0, 100)


def test_other_cancellation_reason_raises(ddb, ops):
    reserve(ddb)
    ops.plan["TransactWriteItems"] = [cancelled("ThrottlingError", "None")]
    with pytest.raises(ClientError):
        ddb.settle_upload_reservation("acme", KEY, 1000, 0)
    assert (charged(ddb), counter(ddb)) == (1000, 1100)


def test_idempotent_parameter_mismatch_raises(ddb, ops):
    reserve(ddb)
    ops.plan["TransactWriteItems"] = [client_error("IdempotentParameterMismatchException")]
    with pytest.raises(ClientError):
        ddb.settle_upload_reservation("acme", KEY, 1000, 0)


def _drop_tenant(s):
    s._delete("TENANT#acme", "TENANT")


def test_tenant_gone_release_is_a_plain_claim_and_creates_no_tenant_row(store):
    reserve(store)
    _drop_tenant(store)
    assert store.settle_upload_reservation("acme", KEY, 1000, 0, mark_pass1=True) == TENANT_GONE_CLAIMED
    row = store.get_upload_reservation("acme", KEY)
    assert (row["charged_bytes"], row["pass1_done"]) == (0, True)
    assert store._get("TENANT#acme", "TENANT") is None


def test_tenant_gone_charge_back_is_a_plain_claim(store):
    reserve(store)
    store.settle_upload_reservation("acme", KEY, 1000, 0)
    _drop_tenant(store)
    assert store.settle_upload_reservation("acme", KEY, 0, 300) == TENANT_GONE_CLAIMED
    assert charged(store) == 300 and store._get("TENANT#acme", "TENANT") is None


def test_tenant_gone_with_delete_row_is_a_plain_delete(store):
    reserve(store)
    _drop_tenant(store)
    assert store.settle_upload_reservation("acme", KEY, 1000, 0, delete_row=True) == TENANT_GONE_CLAIMED
    assert charged(store) is None and store._get("TENANT#acme", "TENANT") is None


def test_tenant_gone_path_order_on_dynamodb(ddb, ops):
    """Release: B fails, C fails, one consistent tenant read, then the plain conditional delete."""
    reserve(ddb)
    _drop_tenant(ddb)
    ops.calls.clear()
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0, delete_row=True) == TENANT_GONE_CLAIMED
    assert [o for o, _ in ops.calls] == ["TransactWriteItems", "TransactWriteItems", "GetItem", "DeleteItem"]
    assert ops.calls[2][1]["ConsistentRead"] is True
    assert ops.calls[3][1]["ConditionExpression"] == "charged_bytes = :old"


def test_tenant_gone_where_the_plain_claim_loses_is_lost(ddb, ops):
    reserve(ddb)
    _drop_tenant(ddb)

    def someone_else_settles():   # between the tenant check and the plain write
        item = ddb._get("TENANT#acme", "UPLOADRES#" + KEY)
        ddb._put({**item, "charged_bytes": 7})

    ops.plan["UpdateItem"] = [someone_else_settles]
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0) == LOST
    assert charged(ddb) == 7 and ddb._get("TENANT#acme", "TENANT") is None


def test_one_conflict_is_retried_with_a_different_token(ddb, ops):
    reserve(ddb)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [cancelled("None", "TransactionConflict")]
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0) == CLAIMED
    first, second = ops.txns()
    assert first["ClientRequestToken"] != second["ClientRequestToken"]
    assert shapes(ops) == ["B", "B"] and len(ops.sleeps) == 1 and 0.02 <= ops.sleeps[0] <= 0.08
    assert (charged(ddb), counter(ddb)) == (0, 100)


@pytest.mark.parametrize("error", [cancelled("None", "TransactionConflict"), cancelled("TransactionConflict", "None"),
                                   client_error("TransactionConflictException")], ids=["counter", "row", "plain"])
def test_persistent_conflict_spends_the_budget_of_six_and_writes_nothing(ddb, ops, error):
    reserve(ddb)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [error] * 50
    with pytest.raises(StorageBusyError):
        ddb.settle_upload_reservation("acme", KEY, 1000, 0)
    assert len(ops.txns()) == SETTLE_ATTEMPTS == 6
    assert len({t["ClientRequestToken"] for t in ops.txns()}) == 6
    # Aurelius finding 1 (JIN-352): no backoff after the last attempt, so 5 sleeps (at most 0.08 * 31 = 2.48 s)
    assert len(ops.sleeps) == 5
    assert all(0.02 * 2 ** i <= s <= 0.08 * 2 ** i for i, s in enumerate(ops.sleeps))
    assert (charged(ddb), counter(ddb)) == (1000, 1100)


def test_the_budget_covers_shape_switches_and_conflicts_together(ddb, ops):
    """Counter CCF and conflicts alternate forever: still at most 6 transaction calls, nothing written."""
    reserve(ddb)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [cancelled("None", "ConditionalCheckFailed"),
                                      cancelled("TransactionConflict", "None")] * 20
    with pytest.raises(StorageBusyError):
        ddb.settle_upload_reservation("acme", KEY, 1000, 0)
    assert len(ops.txns()) == 6
    assert [o for o, _ in ops.calls if o in ("UpdateItem", "DeleteItem")] == []
    assert (charged(ddb), counter(ddb)) == (1000, 1100)


def test_the_budget_includes_the_tenant_gone_plain_write(ddb, ops):
    reserve(ddb)
    _drop_tenant(ddb)
    ops.calls.clear()
    ops.plan["UpdateItem"] = [client_error("TransactionConflictException", "UpdateItem")] * 50
    with pytest.raises(StorageBusyError):
        ddb.settle_upload_reservation("acme", KEY, 1000, 0)
    writes = [o for o, _ in ops.calls if o in ("TransactWriteItems", "UpdateItem")]
    assert writes == ["TransactWriteItems"] * 2 + ["UpdateItem"] * 4
    assert len(ops.sleeps) == 3   # the plain path: no backoff after its last (4th) conflict
    assert charged(ddb) == 1000


def test_the_budget_is_configurable(dynamodb_table, ops):
    s = _setup(DynamoDBTenantStore(dynamodb_table, settle_attempts=2))
    reserve(s)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [cancelled("TransactionConflict", "None")] * 5
    with pytest.raises(StorageBusyError):
        s.settle_upload_reservation("acme", KEY, 1000, 0)
    assert len(ops.txns()) == 2


# ---------------------------------------------------------------------------
# T3: tokens and TransactionInProgress
# ---------------------------------------------------------------------------


def test_transaction_in_progress_is_retried_with_the_same_token(ddb, ops):
    reserve(ddb)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [client_error("TransactionInProgressException")] * 2
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0) == CLAIMED
    tokens = [t["ClientRequestToken"] for t in ops.txns()]
    assert len(tokens) == 3 and len(set(tokens)) == 1
    assert (charged(ddb), counter(ddb)) == (0, 100)


def test_a_conflict_after_in_progress_gets_a_fresh_token(ddb, ops):
    reserve(ddb)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [client_error("TransactionInProgressException"), cancelled("TransactionConflict", "None")]
    assert ddb.settle_upload_reservation("acme", KEY, 1000, 0) == CLAIMED
    a, b, c = [t["ClientRequestToken"] for t in ops.txns()]
    assert a == b != c


def test_in_progress_at_the_end_of_the_budget_is_ambiguous_not_busy(ddb, ops):
    reserve(ddb)
    ops.calls.clear()
    ops.plan["TransactWriteItems"] = [client_error("TransactionInProgressException")] * 6
    with pytest.raises(AmbiguousWriteError):
        ddb.settle_upload_reservation("acme", KEY, 1000, 0)
    assert len(ops.txns()) == 6
    assert len(ops.sleeps) == 5   # in progress on the last attempt raises at once, no backoff first
    assert ts.AmbiguousWriteError in ts.AMBIGUOUS_WRITE_ERRORS


def test_transport_errors_are_ambiguous():
    from botocore.exceptions import ConnectionClosedError, EndpointConnectionError, ReadTimeoutError
    for e in (ReadTimeoutError(endpoint_url="x"), ConnectionClosedError(endpoint_url="x"),
              EndpointConnectionError(endpoint_url="x")):
        assert isinstance(e, ts.AMBIGUOUS_WRITE_ERRORS)
    assert not isinstance(client_error("ValidationException"), ts.AMBIGUOUS_WRITE_ERRORS)
