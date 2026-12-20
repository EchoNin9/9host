"""
JIN-330 (plan revision 2), ``upload_reservations.settle_charge`` over the settle transaction:

- T3 (settle_charge half): a TransactionInProgress the store cannot resolve is ambiguous: settle_charge
  re-reads and decides again, never re-applies.
- T4 (closes R1): the transaction commits and its response is lost (``ReadTimeoutError``): the counter is
  exactly right, neither doubled nor missing, for a release, a charge-back and a pass-2 delete; the
  JIN-313 c1 cases (errors that wrote nothing, a read timeout, commit-then-timeout) ported to the
  transaction.
- T9 (acceptance criterion 2): a spy on every boto call over every settle path with ``delta != 0``: no
  ``UpdateItem`` / ``DeleteItem`` changes an ``UPLOADRES#`` row's charge, deletes such a row, or changes the
  tenant counter; only ``TransactWriteItems`` does. The exceptions are pinned too: ``delta == 0`` and a
  gone tenant (plain row write, no counter created). (``_adopt_row`` writes through a transaction with no
  counter item, by design.)

moto 5.2.7 ignores ``ClientRequestToken``: a replay of a committed transaction is a row condition
failure there, which settle_charge reads as a lost claim. That is also why the tokens are not
load-bearing.
"""

from types import SimpleNamespace

import botocore.client
import pytest
from botocore.exceptions import ClientError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError

import tenant_store
import upload_reservations as ur
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tests.test_upload_reservations_flow import (  # noqa: F401
    BASE, EXP, P1, P2, T0, counter, create_media, delete_media, env, exists, land, res, sweep, upload,
)


def _items(params):
    return [(kind, body) for i in params.get("TransactItems", []) for kind, body in i.items()]


def is_settle_txn(op, params):
    return op == "TransactWriteItems" and any(b.get("ConditionExpression") == "charged_bytes = :old"
                                              for _, b in _items(params))


@pytest.fixture
def boto(monkeypatch):
    """Spy on every boto call. ``plan[op]``: callables run *instead of* the next calls of ``op``; each gets
    ``(real, client, params)`` and returns the response or raises."""
    plan: dict[str, list] = {}
    calls: list[tuple[str, dict]] = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        calls.append((op, params))
        if plan.get(op):
            return plan[op].pop(0)(lambda: real(self, op, params))
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    return SimpleNamespace(plan=plan, calls=calls,
                           settles=lambda: [p for o, p in calls if is_settle_txn(o, p)])


def commit_then_timeout(run):
    run()
    raise ReadTimeoutError(endpoint_url="https://dynamodb.us-east-1.amazonaws.com")


def raise_(exc):
    def step(run):
        raise exc
    return step


def in_progress(run):
    raise ClientError({"Error": {"Code": "TransactionInProgressException", "Message": "x"}}, "TransactWriteItems")


def abandoned(env, n=1000):
    key = upload(env, n)
    env.clock["now"] = P1
    return key


def agree(env, key):
    row = res(env, key)
    return counter(env) - BASE == (row["charged_bytes"] if row else 0)


# ---------------------------------------------------------------------------
# T4: the response of a committed transaction is lost
# ---------------------------------------------------------------------------


def test_lost_response_on_a_release_is_applied_exactly_once(env, boto):
    """Request path (media delete style, 4 attempts): commit, lost response, re-read: already 0."""
    key = abandoned(env)
    boto.plan["TransactWriteItems"] = [commit_then_timeout]
    assert ur.settle_charge(env.store, "acme", key, 0) == (ur.SETTLED, 0)   # "old" is the new charge: cosmetic
    assert len(boto.settles()) == 1                                           # never re-applied
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


def test_lost_response_on_a_charge_back_is_applied_exactly_once(env, boto):
    key = abandoned(env)
    sweep(env, P1)                                                            # nothing landed: charged 0
    land(key, 600)
    boto.plan["TransactWriteItems"] = [commit_then_timeout]
    assert ur.settle_charge(env.store, "acme", key, 600, sweep=True)[0] == ur.SETTLED
    assert res(env, key)["charged_bytes"] == 600 and counter(env) == BASE + 600


def test_lost_response_on_a_pass_2_delete_is_applied_exactly_once(env, boto):
    key = abandoned(env)
    sweep(env, P1)
    land(key, 600)                                                            # a late lander
    boto.plan["TransactWriteItems"] = [commit_then_timeout]
    assert ur.settle_charge(env.store, "acme", key, 600, delete_row=True, sweep=True) == (ur.NO_ROW, None)
    assert res(env, key) is None and counter(env) == BASE + 600


@pytest.mark.parametrize("attempts", [1, 4])
def test_lost_response_in_the_sweep_leaves_no_drift(env, boto, attempts):
    """The sweep (attempts=1) re-raises, the row is deferred; row and counter agree either way."""
    key = abandoned(env)
    boto.plan["TransactWriteItems"] = [commit_then_timeout]
    if attempts == 1:
        out = sweep(env, P1)
        assert out["results"][0]["status"] == "error"
    else:
        ur.settle_charge(env.store, "acme", key, 0, mark_pass1=True, sweep=True, attempts=attempts)
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE and agree(env, key)


def test_c1_read_timeout_without_a_commit_rereads_and_settles(env, boto, caplog):
    """Ported from JIN-313 c1: a read timeout no longer drifts. Nothing committed; the re-read finds the
    row unchanged and the second transaction settles it (request path, 4 attempts)."""
    key = abandoned(env)
    boto.plan["TransactWriteItems"] = [raise_(ReadTimeoutError(endpoint_url="https://dynamodb"))]
    with caplog.at_level("WARNING", logger="upload_reservations"):
        assert ur.settle_charge(env.store, "acme", key, 0) == (ur.SETTLED, 1000)
    assert len(boto.settles()) == 2 and res(env, key)["charged_bytes"] == 0 and counter(env) == BASE
    assert any("outcome unknown" in r.getMessage() and key in r.getMessage() for r in caplog.records)


def test_c1_read_timeout_in_the_sweep_defers_with_row_and_counter_agreeing(env, boto):
    """Ported from JIN-313 c1 (where it left the row settled and the counter not): the sweep's one attempt
    re-raises, the row is deferred and still charged, the counter unchanged; the next sweep settles it."""
    key = abandoned(env)
    boto.plan["TransactWriteItems"] = [raise_(ReadTimeoutError(endpoint_url="https://dynamodb"))]
    assert sweep(env, P1)["results"][0]["status"] == "error"
    assert res(env, key)["charged_bytes"] == 1000 and counter(env) == BASE + 1000
    assert res(env, key)["sweep_retry_at"] == P1 + ur.RETRY_DELAY_S
    env.clock["now"] = P1 + ur.RETRY_DELAY_S
    sweep(env, P1 + ur.RETRY_DELAY_S)
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


@pytest.mark.parametrize("exc", [EndpointConnectionError(endpoint_url="https://dynamodb"),
                                 ConnectTimeoutError(endpoint_url="https://dynamodb")], ids=["connect", "connect_timeout"])
def test_c1_connect_errors_are_ambiguous_and_reread(env, boto, exc):
    """Ported from JIN-313 c1 (the proven-no-write retry): a connect failure is handled like any ambiguous
    error now (re-read, then a new transaction)."""
    key = abandoned(env)
    boto.plan["TransactWriteItems"] = [raise_(exc)]
    assert ur.settle_charge(env.store, "acme", key, 0)[0] == ur.SETTLED
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


@pytest.mark.parametrize("code", ["ThrottlingException", "ProvisionedThroughputExceededException", "RequestLimitExceeded"])
def test_c1_throttling_after_botocore_retries_raises_with_nothing_written(env, boto, code):
    """Ported from JIN-313 c1: throttling that outlasts botocore's own retries is not ambiguous (the
    transaction was refused) and not a cancellation: it raises, nothing written, no drift."""
    key = abandoned(env)
    boto.plan["TransactWriteItems"] = [raise_(ClientError({"Error": {"Code": code, "Message": "x"}}, "TransactWriteItems"))]
    with pytest.raises(ClientError):
        ur.settle_charge(env.store, "acme", key, 0)
    assert res(env, key)["charged_bytes"] == 1000 and counter(env) == BASE + 1000


def test_ambiguous_on_every_attempt_reraises(env, boto):
    key = abandoned(env)
    boto.plan["TransactWriteItems"] = [raise_(ReadTimeoutError(endpoint_url="x"))] * 4
    with pytest.raises(ReadTimeoutError):
        ur.settle_charge(env.store, "acme", key, 0)
    assert len(boto.settles()) == 4 and agree(env, key) and res(env, key)["charged_bytes"] == 1000


def test_busy_propagates_with_nothing_written(env, boto):
    key = abandoned(env)
    conflict = ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                            "CancellationReasons": [{"Code": "None"}, {"Code": "TransactionConflict"}]}, "TransactWriteItems")
    boto.plan["TransactWriteItems"] = [raise_(conflict)] * tenant_store.SETTLE_ATTEMPTS
    with pytest.raises(tenant_store.StorageBusyError):
        ur.settle_charge(env.store, "acme", key, 0)
    assert len(boto.settles()) == tenant_store.SETTLE_ATTEMPTS
    assert res(env, key)["charged_bytes"] == 1000 and counter(env) == BASE + 1000


# ---------------------------------------------------------------------------
# T3: TransactionInProgress exhausted is ambiguous; settle_charge re-reads
# ---------------------------------------------------------------------------


def test_in_progress_exhausted_rereads_then_settles(env, boto):
    key = abandoned(env)
    boto.plan["TransactWriteItems"] = [in_progress] * tenant_store.SETTLE_ATTEMPTS
    assert ur.settle_charge(env.store, "acme", key, 0) == (ur.SETTLED, 1000)
    tokens = [p["ClientRequestToken"] for p in boto.settles()]
    assert len(tokens) == 7 and len(set(tokens[:6])) == 1 and tokens[6] != tokens[0]   # same token, then a new call
    get_rows = [p for o, p in boto.calls if o == "GetItem" and p["Key"]["sk"].startswith("UPLOADRES#")]
    assert get_rows and get_rows[-1]["ConsistentRead"] is True                            # the re-read
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


def test_in_progress_that_had_committed_is_not_reapplied(env, boto):
    """The in-progress transaction did commit (the store never learned): the re-read sees it."""
    key = abandoned(env)
    steps = [in_progress] * (tenant_store.SETTLE_ATTEMPTS - 1)
    boto.plan["TransactWriteItems"] = [lambda run: (run(), in_progress(run))[1]] + steps
    assert ur.settle_charge(env.store, "acme", key, 0)[0] == ur.SETTLED
    assert len(boto.settles()) == tenant_store.SETTLE_ATTEMPTS
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


# ---------------------------------------------------------------------------
# T9: acceptance criterion 2 (a spy over every settle path)
# ---------------------------------------------------------------------------


def plain_reservation_or_counter_writes(calls):
    """Plain (non-transaction) writes that change a reservation row's charge, delete such a row, or change
    the tenant counter."""
    out = []
    for op, p in calls:
        key = p.get("Key")
        sk = key.get("sk", "") if isinstance(key, dict) else ""          # S3 calls have a string Key
        expr = p.get("UpdateExpression") or ""
        if op == "UpdateItem" and sk.startswith("UPLOADRES#") and "charged_bytes" in expr:
            out.append((op, sk))
        elif op == "DeleteItem" and sk.startswith("UPLOADRES#"):
            out.append((op, sk))
        elif op in ("UpdateItem", "PutItem") and sk == "TENANT" and "storage_used_bytes" in (expr + str(p.get("Item", {}))):
            out.append((op, sk))
    return out


def _media_create_lowering(env):
    key = upload(env, 1000)
    land(key, 400)
    env.clock["now"] = P1                                         # outside the window
    create_media(env, key)
    assert res(env, key)["charged_bytes"] == 400 and counter(env) == BASE + 400


def _media_delete_release(env):
    key = upload(env, 1000)
    land(key, 1000)
    mid = create_media(env, key)
    env.clock["now"] = P1
    delete_media(env, mid)
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


def _media_delete_adopted(env):
    key = f"acme/{env.site}/legacy.jpg"
    land(key, 300)
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="ADD storage_used_bytes :v",
                              ExpressionAttributeValues={":v": 300})
    mid = env.store.put_content("acme", env.site, "MEDIA", {"s3_key": key, "size_bytes": 300})["id"]
    return lambda: (delete_media(env, mid), None)[1]


def _site_delete(env):
    keys = [upload(env, 1000, name=f"{i}.jpg") for i in range(3)]
    land(keys[0], 400)
    env.clock["now"] = P1
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE and [res(env, k)["charged_bytes"] for k in keys] == [0, 0, 0]


def _sweep_pass1(env):
    short = upload(env, 1000, name="short.jpg")
    upload(env, 2000, name="abandoned.jpg")
    land(short, 250)
    env.clock["now"] = P1
    sweep(env, P1)
    assert counter(env) == BASE + 250


def _get_tenant_sweep(env):
    upload(env, 1000)
    env.clock["now"] = P1
    assert call("GET", "/api/tenant", env.tok)[0] == 200
    assert counter(env) == BASE


def _sweep_pass2_late_lander(env):
    key = upload(env, 1000)
    env.clock["now"] = P1
    sweep(env, P1)
    land(key, 600)
    env.clock["now"] = P2
    sweep(env, P2)
    assert res(env, key) is None and counter(env) == BASE + 600


def _site_gone_pass1(env):
    key = upload(env, 1000)
    land(key, 1000)
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)   # inside the window: deferred
    env.clock["now"] = P1
    sweep(env, P1)
    assert not exists(key) and res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


PATHS = {"media_create": _media_create_lowering, "media_delete": _media_delete_release,
         "site_delete": _site_delete, "sweep_pass1": _sweep_pass1, "get_tenant_sweep": _get_tenant_sweep,
         "sweep_pass2_late_lander": _sweep_pass2_late_lander, "site_gone_pass1": _site_gone_pass1}


@pytest.mark.parametrize("path", sorted(PATHS))
def test_ac2_every_nonzero_settle_is_a_transaction(env, boto, path):
    PATHS[path](env)
    assert plain_reservation_or_counter_writes(boto.calls) == []
    assert boto.settles(), "the path did not settle through a transaction"
    for txn in boto.settles():   # each one carries the row item and the counter item
        assert [b["Key"]["sk"] == "TENANT" for _, b in _items(txn)] == [False, True]


def test_ac2_adopted_key_media_delete(env, boto):
    run = _media_delete_adopted(env)
    boto.calls.clear()
    run()
    assert plain_reservation_or_counter_writes(boto.calls) == []
    adopt = [p for o, p in boto.calls if o == "TransactWriteItems" and not is_settle_txn(o, p)]
    assert [k for k, _ in _items(adopt[0])] == ["Put", "ConditionCheck"]   # _adopt_row: no counter item, by design
    assert len(boto.settles()) == 1 and counter(env) == BASE


def test_ac2_exception_delta_zero_is_a_plain_write(env, boto):
    key = upload(env, 1000)
    land(key, 1000)
    env.clock["now"] = P1
    sweep(env, P1)                                              # pass 1: exact size, delta 0
    writes = plain_reservation_or_counter_writes(boto.calls)
    assert writes == [("UpdateItem", "UPLOADRES#" + key)] and boto.settles() == []
    upd = [p for o, p in boto.calls if o == "UpdateItem" and p["Key"]["sk"].startswith("UPLOADRES#")][0]
    assert upd["ExpressionAttributeValues"][":new"] == upd["ExpressionAttributeValues"][":old"]
    assert counter(env) == BASE + 1000


def test_ac2_exception_tenant_gone_is_a_plain_write_and_no_tenant_row(env, boto):
    key = abandoned(env)
    env.api.table.delete_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})
    boto.calls.clear()
    assert ur.settle_charge(env.store, "acme", key, 0, mark_pass1=True, sweep=True) == (ur.SETTLED, 1000)
    assert plain_reservation_or_counter_writes(boto.calls) == [("UpdateItem", "UPLOADRES#" + key)]
    assert counter(env) is None and res(env, key)["charged_bytes"] == 0


def test_dead_code_is_gone():
    for name in ("adjust_after_claim", "nothing_written", "NOTHING_WRITTEN_CODES", "ADJUST_ATTEMPTS",
                 "SWEEP_COUNTER_CONFIG"):
        assert not hasattr(ur, name), name
    for name in ("claim_upload_reservation", "delete_upload_reservation_if"):
        assert not hasattr(tenant_store.DynamoDBTenantStore, name), name
    import inspect
    assert "counter_table" not in inspect.signature(tenant_store.DynamoDBTenantStore.__init__).parameters
    assert hasattr(tenant_store.DynamoDBTenantStore, "adjust_storage_bytes")   # kept: site delete's row-less release


def test_request_path_sweep_spends_a_budget_of_three_then_defers(env, boto, monkeypatch):
    """D4: GET /api/tenant's sweep settles with ``SWEEP_SETTLE_ATTEMPTS`` (3), so one contended row adds at
    most 3 transaction calls and 2 backoff sleeps (each at most 0.08 s * 2**i). The busy row is deferred
    5 min with nothing written; GET still answers 200."""
    key = abandoned(env)
    conflict = ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                            "CancellationReasons": [{"Code": "None"}, {"Code": "TransactionConflict"}]}, "TransactWriteItems")
    boto.plan["TransactWriteItems"] = [raise_(conflict)] * 10
    sleeps: list[float] = []
    monkeypatch.setattr(tenant_store, "_sleep", sleeps.append)
    assert call("GET", "/api/tenant", env.tok)[0] == 200
    assert len(boto.settles()) == ur.SWEEP_SETTLE_ATTEMPTS == 3
    assert len(sleeps) == 2 and sum(sleeps) <= 0.08 + 0.16   # JIN-352: no backoff after the last attempt
    assert res(env, key)["charged_bytes"] == 1000 and counter(env) == BASE + 1000
    assert res(env, key)["sweep_retry_at"] == P1 + ur.RETRY_DELAY_S


def test_docs_describe_the_transaction_not_claim_then_adjust():
    """D6: the old claim-then-adjust wording is gone from the docs and docstrings that described it."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    files = ["api/upload_reservations.py", "api/tenant_store.py", "api/content_handler.py", "api/sites_handler.py",
             "docs/SCHEMA.md", "docs/BATCH_JOBS.md"]
    stale = ["claim-then-adjust (a", "Crash between claim and adjust", "between claim and adjust over-counts",
             "This *narrows* N2", "This narrows N2", "deletes a row before its counter adjust",
             "deletes the row before its\nadjust", "SWEEP_COUNTER_CONFIG", "counter_table", "adjust_after_claim"]
    for f in files:
        text = (root / f).read_text()
        for phrase in stale:
            assert phrase not in text, (f, phrase)
    batch = (root / "docs" / "BATCH_JOBS.md").read_text()
    assert "Settle transactions and conflicts (JIN-330)" in batch and "jin330_settle_conflict_sim.py" in batch
    assert (root / "docs" / "analysis" / "jin330_settle_conflict_sim.py").exists()
    for f in ("api/upload_reservations.py", "api/tenant_store.py"):
        assert "liveness only" in (root / f).read_text() and "not load-bearing" in (root / f).read_text()
