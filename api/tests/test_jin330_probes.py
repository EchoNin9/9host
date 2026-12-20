"""
JIN-330 T5 probes (closing R1): a settle whose counter change fails after the row change was decided.
Written against public entry points only (``settle_charge``, ``settle_reservations``), with the failure
injected at the boto call level, so the same file runs at develop 9c6debc and on this branch:

- at 9c6debc the row claim is one ``UpdateItem`` and the counter adjust another; the injected failure
  hits the adjust after the claim committed, so the row is settled and the counter is not: drift;
- on this branch both are one ``TransactWriteItems``; the injected failure hits the transaction, so
  either both changes are applied or neither is.

The invariant asserted: the tenant's counter minus its base equals the row's ``charged_bytes``.
"""

import botocore.client
import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

import upload_reservations as ur
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tests.test_upload_reservations_flow import BASE, P1, counter, env, land, res, upload  # noqa: F401


def _items(params):
    return [next(iter(i.values())) for i in params.get("TransactItems", [])]


def counter_write(op, params) -> bool:
    """A write that changes ``storage_used_bytes`` for a reservation settle: the separate adjust
    (``UpdateItem`` on the tenant row) or a transaction holding both a ``charged_bytes = :old`` row item and
    the tenant row. The upload-url reserve (a Put of a new row) is not one."""
    if op == "UpdateItem":
        return params.get("Key", {}).get("sk") == "TENANT" and "storage_used_bytes" in params.get("UpdateExpression", "")
    if op == "TransactWriteItems":
        items = _items(params)
        return (any(i.get("ConditionExpression") == "charged_bytes = :old" for i in items)
                and any(i.get("Key", {}).get("sk") == "TENANT" for i in items))
    return False


@pytest.fixture
def counter_fails(monkeypatch):
    """``state["error"](op)``: the exception every settle counter write raises before reaching DynamoDB."""
    state = {"error": None, "hits": 0}
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        if state["error"] is not None and counter_write(op, params):
            state["hits"] += 1
            raise state["error"](op)
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    return state


def read_timeout(op):
    return ReadTimeoutError(endpoint_url="https://dynamodb.us-east-1.amazonaws.com")


def busy(op):
    if op == "UpdateItem":
        return ClientError({"Error": {"Code": "TransactionConflictException", "Message": "x"}}, op)
    return ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                        "CancellationReasons": [{"Code": "None"}, {"Code": "TransactionConflict"}]}, op)


def assert_row_and_counter_agree(env, key):
    row = res(env, key)
    assert counter(env) - BASE == (row["charged_bytes"] if row else 0), (
        f"drift: counter={counter(env)} base={BASE} row={row}")


@pytest.mark.parametrize("error", [read_timeout, busy], ids=["read_timeout", "storage_busy"])
def test_t5_sweep_release_whose_counter_write_fails_leaves_no_drift(env, counter_fails, error):
    """An abandoned upload of 1000 B: pass 1 releases it. The counter write fails."""
    key = upload(env, 1000)
    env.clock["now"] = P1
    counter_fails["error"] = error
    ur.settle_reservations(env.store, env.s3, "acme", P1)     # never raises: a failed row is reported
    counter_fails["error"] = None
    assert counter_fails["hits"] >= 1
    assert_row_and_counter_agree(env, key)


@pytest.mark.parametrize("error", [read_timeout, busy], ids=["read_timeout", "storage_busy"])
def test_t5_charge_back_whose_counter_write_fails_leaves_no_drift(env, counter_fails, error):
    """Pass 1 found nothing (charged 0); 600 B land; a settle charges them back. The counter write fails."""
    key = upload(env, 1000)
    env.clock["now"] = P1
    ur.settle_reservations(env.store, env.s3, "acme", P1)
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE
    land(key, 600)
    counter_fails["error"] = error
    with pytest.raises(Exception):
        ur.settle_charge(env.store, "acme", key, 600, sweep=True)
    counter_fails["error"] = None
    assert_row_and_counter_agree(env, key)
