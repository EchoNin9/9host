"""
JIN-330 T6 (closes R2): pass 2 deletes the row and changes the counter in one transaction, so the
reconcile's "no UPLOADRES# rows" means no reservation adjust is in flight; ``--apply``'s skip logic is
unchanged; ``read_reservation_rows`` is a strongly consistent Query. moto DynamoDB and the moto
9host-media bucket.
"""

import botocore.client
import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

import storage_reconcile as sr
import tenant_store
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tests.test_jin313_quota_residuals import _reconcile_run
from tests.test_upload_reservations_flow import BASE, P1, P2, counter, env, land, res, sweep, upload  # noqa: F401


@pytest.fixture
def pass2_txn(monkeypatch):
    """``state["fail"]``: an exception the next pass-2 transaction (a Delete of an UPLOADRES# row plus the
    tenant counter) raises instead of reaching moto. Records every pass-2 transaction."""
    state = {"fail": None, "txns": [], "queries": []}
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        if op == "Query":
            state["queries"].append(params)
        if op == "TransactWriteItems" and any("Delete" in i for i in params["TransactItems"]):
            state["txns"].append(params)
            if state["fail"] is not None:
                exc, state["fail"] = state["fail"], None
                raise exc
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    return state


def late_lander_due_for_pass_2(env):
    """1000 B reserved, nothing landed by pass 1 (charged 0), then 600 B landed: pass 2 charges them back."""
    env.store.update_tenant("acme", {"name": "Acme"})   # byEntity keys, so the reconcile lists the tenant
    key = upload(env, 1000)
    env.clock["now"] = P1
    sweep(env, P1)
    land(key, 600)
    env.clock["now"] = P2
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE
    return key


def test_pass_2_delete_and_counter_change_commit_together(env, pass2_txn):
    key = late_lander_due_for_pass_2(env)
    out = sweep(env, P2)
    assert out["results"][0]["status"] == "settled"
    (txn,) = pass2_txn["txns"]
    row, cnt = txn["TransactItems"]
    assert row["Delete"]["Key"]["sk"] == "UPLOADRES#" + key and row["Delete"]["ConditionExpression"] == "charged_bytes = :old"
    assert cnt["Update"]["Key"]["sk"] == "TENANT" and cnt["Update"]["UpdateExpression"] == "ADD storage_used_bytes :d"
    assert res(env, key) is None and counter(env) == BASE + 600


@pytest.mark.parametrize("fail", [
    ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                 "CancellationReasons": [{"Code": "None"}, {"Code": "ThrottlingError"}]}, "TransactWriteItems"),
    ReadTimeoutError(endpoint_url="https://dynamodb"),
], ids=["cancelled", "read_timeout_before_commit"])
def test_pass_2_that_fails_deletes_nothing_and_changes_nothing(env, pass2_txn, fail):
    key = late_lander_due_for_pass_2(env)
    pass2_txn["fail"] = fail
    assert sweep(env, P2)["results"][0]["status"] == "error"
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE     # neither half applied
    env.clock["now"] = P2 + 301                                             # deferred 5 min, then retried
    sweep(env, P2 + 301)
    assert res(env, key) is None and counter(env) == BASE + 600


def test_apply_skips_while_a_failed_pass_2_leaves_the_row_then_acts(env, pass2_txn):
    """``--apply`` skip logic unchanged: a row left by a failed pass 2 keeps the tenant skipped (and its
    counter agrees with the row); once a sweep's pass 2 commits, the next run applies."""
    key = late_lander_due_for_pass_2(env)
    pass2_txn["fail"] = ReadTimeoutError(endpoint_url="https://dynamodb")
    _, out = _reconcile_run(env, P2)                     # its --sweep --apply fails on the row
    assert [(r["status"], r["reason"]) for r in out["results"]] == [(sr.SKIPPED, sr.OPEN_RESERVATIONS)]
    assert res(env, key) is not None and counter(env) == BASE
    _, out = _reconcile_run(env, P2 + 301)               # the sweep removes the row; apply acts
    assert res(env, key) is None
    assert [(r["status"], r["reason"]) for r in out["results"]] == [(sr.APPLIED, None)]
    assert counter(env) == 600                           # BASE was drift; the 600 B object is what is stored


def test_read_reservation_rows_is_strongly_consistent(env, pass2_txn):
    upload(env, 100)
    pass2_txn["queries"].clear()
    rows = sr.read_reservation_rows(env.store, "acme")
    assert len(rows) == 1
    (q,) = pass2_txn["queries"]
    assert q["ConsistentRead"] is True


def test_apply_reads_rows_strongly_consistent(env, pass2_txn):
    """The apply-time row check (the one that decides the skip) is the consistent Query."""
    from datetime import timedelta
    from tests.test_jin313_quota_residuals import ACCOUNT, MEDIA, _dt
    env.store.update_tenant("acme", {"name": "Acme"})
    upload(env, 100)
    kw = dict(account_id=ACCOUNT, table_name=env.api.table.name, bucket=MEDIA)
    rep = sr.build_report(env.store, env.s3, now=_dt(P1), tenants=["acme"], **kw)
    pass2_txn["queries"].clear()
    out = sr.apply_report(rep, env.store, env.s3, report_sha256="x", now=_dt(P1) + timedelta(minutes=16), **kw)
    assert out["results"][0]["reason"] == sr.OPEN_RESERVATIONS
    res_queries = [q for q in pass2_txn["queries"] if "UPLOADRES#" in key_values(q)]
    assert res_queries and all(q.get("ConsistentRead") is True for q in res_queries)


def key_values(query_params) -> str:
    """The values of a resource-level Query's KeyConditionExpression (a boto3 condition object)."""
    from boto3.dynamodb.conditions import ConditionExpressionBuilder
    cond = query_params.get("KeyConditionExpression")
    if cond is None or isinstance(cond, str):
        return str(query_params.get("ExpressionAttributeValues", ""))
    built = ConditionExpressionBuilder().build_expression(cond, is_key_condition=True)
    return str(built.attribute_value_placeholders)
