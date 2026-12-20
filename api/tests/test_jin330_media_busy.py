"""
JIN-330 D4c / D4d: media delete and media create never answer 5xx for a busy or ambiguous settle after
their user-visible effect has happened.

- T7 (D4c): media delete, busy at the final settle: 204; ``expires_at`` unchanged; a row with
  ``pass1_done`` true is made due (``pass1_done`` false, no ``sweep_retry_at``); the next sweep charges 0;
  the fallback write raising busy still answers 204; an ambiguous settle answers 204 and logs ERROR.
  JIN-352 (Aurelius on PR #149, finding 2): the fallback re-reads the row and uses its *current* charge,
  so a claim lost to a sweep's pass 1 before the busy settle still makes the row due. Finding 3: any other
  error at the final settle (e.g. throttling) also answers 204 / 201, logs ERROR and runs the fallback.
- T8 (D4d): media create, busy at the settle: 201; the MEDIA row exists; the next sweep settles the row. A
  late lander (pass 1 already ran, charged 0, then the object landed) is made due for pass 1 again, best
  effort (JIN-350 decision): not left for pass 2 a day later.

Through ``handler.lambda_handler`` against moto DynamoDB and the moto 9host-media bucket. Busy and
ambiguous outcomes are injected above botocore's retry loop.
"""

from types import SimpleNamespace

import botocore.client
import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

import tenant_store
import upload_reservations as ur
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tests.test_upload_reservations_flow import (  # noqa: F401
    BASE, P1, counter, create_media, delete_media, env, exists, land, res, sweep, upload,
)

CONFLICT = ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                        "CancellationReasons": [{"Code": "None"}, {"Code": "TransactionConflict"}]}, "TransactWriteItems")
THROTTLED = ClientError({"Error": {"Code": "ThrottlingException", "Message": "x"}}, "TransactWriteItems")
ITEM_CONFLICT = ClientError({"Error": {"Code": "TransactionConflictException", "Message": "x"}}, "UpdateItem")


def _is_settle(op, params):
    return op == "TransactWriteItems" and any(
        next(iter(i.values())).get("ConditionExpression") == "charged_bytes = :old" for i in params["TransactItems"])


def _is_reset(op, params):
    return op == "UpdateItem" and "pass1_done = :false" in (params.get("UpdateExpression") or "")


@pytest.fixture
def inject(monkeypatch):
    """``state["settle"]`` / ``state["reset"]``: an exception every settle transaction / every D4c fallback
    write raises instead of reaching moto (None: pass through)."""
    state = SimpleNamespace(settle=None, reset=None, settles=0, resets=0)
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        if _is_settle(op, params):
            state.settles += 1
            if state.settle is not None:
                raise state.settle
        if _is_reset(op, params):
            state.resets += 1
            if state.reset is not None:
                raise state.reset
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    return state


def uploaded_and_passed(env, n=1000):
    """A full upload whose pass 1 has run (charged == size, ``pass1_done`` true), with a MEDIA row."""
    key = upload(env, n)
    land(key, n)
    mid = create_media(env, key)
    env.clock["now"] = P1
    sweep(env, P1)
    row = res(env, key)
    assert row["pass1_done"] is True and row["charged_bytes"] == n and counter(env) == BASE + n
    return key, mid, row


# ---------------------------------------------------------------------------
# T7: media delete, busy or ambiguous at the final settle (D4c)
# ---------------------------------------------------------------------------


def test_media_delete_busy_at_the_settle_answers_204_and_makes_the_row_due(env, inject, caplog):
    key, mid, before = uploaded_and_passed(env)
    env.store.defer_upload_reservation("acme", key, P1 + 999)       # a pending deferral is cleared too
    inject.settle = CONFLICT
    with caplog.at_level("WARNING", logger="content_handler"):
        delete_media(env, mid)                                       # 204
    assert inject.settles == tenant_store.SETTLE_ATTEMPTS and inject.resets == 1
    assert not exists(key) and env.store.list_content("acme", env.site, "MEDIA") == []
    row = res(env, key)
    assert row["charged_bytes"] == 1000 and counter(env) == BASE + 1000   # nothing released yet: no drift
    assert row["pass1_done"] is False and row.get("sweep_retry_at") is None
    assert row["expires_at"] == before["expires_at"]                  # lifetime and pass-2 backstop unchanged
    msgs = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any("busy" in m and "tenant=acme" in m and key in m and "charged=1000" in m for m in msgs)
    inject.settle = None
    assert ur.due_pass(row, P1) == 1
    sweep(env, P1)                                                    # pass 1: HEAD 404 -> 0
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


def test_media_delete_busy_on_an_adopted_row_is_made_due(env, inject):
    key = f"acme/{env.site}/legacy.jpg"
    land(key, 300)
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="ADD storage_used_bytes :v",
                              ExpressionAttributeValues={":v": 300})
    mid = env.store.put_content("acme", env.site, "MEDIA", {"s3_key": key, "size_bytes": 300})["id"]
    inject.settle = CONFLICT
    delete_media(env, mid)
    row = res(env, key)
    assert row["adopted"] is True and row["charged_bytes"] == 300 and row["pass1_done"] is False
    assert counter(env) == BASE + 300
    inject.settle = None
    sweep(env, ur.now_epoch())
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


@pytest.mark.parametrize("fallback", [ITEM_CONFLICT, RuntimeError("boom")], ids=["busy", "other"])
def test_media_delete_fallback_write_failing_still_answers_204(env, inject, fallback):
    key, mid, before = uploaded_and_passed(env)
    inject.settle, inject.reset = CONFLICT, fallback
    delete_media(env, mid)                                            # 204
    assert inject.resets >= 1 and not exists(key)
    row = res(env, key)
    assert row["charged_bytes"] == 1000 and row["pass1_done"] is True and counter(env) == BASE + 1000
    assert row["expires_at"] == before["expires_at"]                  # pass 2 still settles it


def test_media_delete_ambiguous_settle_answers_204_and_logs_error(env, inject, caplog):
    key, mid, _ = uploaded_and_passed(env)
    inject.settle = ReadTimeoutError(endpoint_url="https://dynamodb")
    with caplog.at_level("WARNING"):
        delete_media(env, mid)                                        # 204
    assert inject.settles == ur.CLAIM_ATTEMPTS                         # re-read each time, then re-raised
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR" and r.name == "content_handler"]
    assert errors and "outcome unknown" in errors[0] and key in errors[0]
    row = res(env, key)
    assert row["charged_bytes"] == 1000 and row["pass1_done"] is False and counter(env) == BASE + 1000
    inject.settle = None
    sweep(env, P1)
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


def test_media_delete_ambiguous_settle_that_committed_is_not_reset(env, inject, monkeypatch):
    """The settle committed and its response was lost on every look: the fallback's condition
    (``charged_bytes = 1000``) fails, so the settled row is left alone."""
    key, mid, _ = uploaded_and_passed(env)
    real = botocore.client.BaseClient._make_api_call
    committed = []

    def spy(self, op, params):
        if _is_settle(op, params) and not committed:
            committed.append(real(self, op, params))
            raise ReadTimeoutError(endpoint_url="https://dynamodb")
        if op == "GetItem" and params["Key"]["sk"].startswith("UPLOADRES#") and committed:
            raise ReadTimeoutError(endpoint_url="https://dynamodb")    # the re-read fails too
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    delete_media(env, mid)                       # 204: the re-read's timeout is a transport error too
    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", real)
    row = res(env, key)
    assert row["charged_bytes"] == 0 and row["pass1_done"] is True and counter(env) == BASE


def test_media_delete_busy_after_losing_its_claim_to_pass_1_makes_the_row_due_at_its_current_charge(
        env, inject, monkeypatch):
    """Aurelius's probe (JIN-352, finding 2): a sweep's pass 1 commits 1000 -> 400 with ``pass1_done``
    between the delete's read and its settle; the delete's claim (1000 -> 0) is lost, its re-read finds 400,
    and the 400 -> 0 settle is busy. 204, and the row is due again (conditional on 400, not the stale 1000),
    so the next sweep charges the deleted key 0 instead of pass 2 a day later."""
    key = upload(env, 1000)
    land(key, 400)
    mid = create_media(env, key)                                      # inside the window: no settle yet
    env.clock["now"] = P1
    real = botocore.client.BaseClient._make_api_call                  # the inject spy
    state = SimpleNamespace(raced=False)

    def spy(self, op, params):
        if _is_settle(op, params) and not state.raced:
            state.raced = True                                        # pass 1 wins, just before the delete's settle
            assert env.store.settle_upload_reservation("acme", key, 1000, 400, mark_pass1=True) == tenant_store.CLAIMED
            inject.settle = CONFLICT                                  # every later settle is busy
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    delete_media(env, mid)                                            # 204
    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", real)
    assert state.raced and inject.resets == 1 and not exists(key)
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"], row.get("sweep_retry_at")) == (400, False, None)
    assert counter(env) == BASE + 400 and ur.due_pass(row, P1) == 1
    inject.settle = None
    sweep(env, P1)                                                    # pass 1: HEAD 404 -> 0
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


def test_media_delete_fallback_skips_a_row_already_released(env, inject, monkeypatch):
    """The re-read finds the charge at 0 (released meanwhile): nothing to make due, no fallback write."""
    key, mid, _ = uploaded_and_passed(env)
    real = botocore.client.BaseClient._make_api_call
    released = []

    def spy(self, op, params):
        if _is_settle(op, params) and not released:
            released.append(real(self, op, params))                  # the release commits...
            raise THROTTLED                                           # ...and the call still fails
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    delete_media(env, mid)                                            # 204
    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", real)
    assert inject.resets == 0
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"]) == (0, True) and counter(env) == BASE


def test_media_delete_other_error_at_the_settle_answers_204_and_makes_the_row_due(env, inject, caplog):
    """JIN-352, finding 3: a settle failing with neither busy nor a transport error (here a
    ``ThrottlingException`` after botocore's retries) used to answer 500 with the object already gone."""
    key, mid, _ = uploaded_and_passed(env)
    inject.settle = THROTTLED
    with caplog.at_level("ERROR", logger="content_handler"):
        delete_media(env, mid)                                        # 204
    assert inject.settles == 1 and inject.resets == 1 and not exists(key)
    assert any("media delete release failed" in r.getMessage() and "ThrottlingException" in r.getMessage()
               for r in caplog.records if r.levelname == "ERROR")
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"]) == (1000, False) and counter(env) == BASE + 1000
    inject.settle = None
    sweep(env, P1)
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


def test_media_delete_inside_the_window_is_unchanged(env, inject):
    """No settle write inside the window (DEFERRED_TO_SWEEP), so no busy handling and no fallback write."""
    key = upload(env, 1000)
    land(key, 1000)
    mid = create_media(env, key)
    delete_media(env, mid)
    assert inject.settles == 0 and inject.resets == 0 and res(env, key)["pass1_done"] is False


# ---------------------------------------------------------------------------
# T8: media create, busy at the settle (D4d)
# ---------------------------------------------------------------------------


def test_media_create_busy_at_the_settle_answers_201_and_the_sweep_settles(env, inject, caplog):
    key = upload(env, 1000)
    land(key, 400)
    env.clock["now"] = P1                                             # outside the window: the create lowers
    inject.settle = CONFLICT
    with caplog.at_level("WARNING", logger="content_handler"):
        mid = create_media(env, key)                                  # 201
    assert inject.settles == tenant_store.SETTLE_ATTEMPTS
    assert inject.resets == 0                                         # pass 1 not run: already due, no write
    assert [m["id"] for m in env.store.list_content("acme", env.site, "MEDIA")] == [mid]
    assert res(env, key)["charged_bytes"] == 1000 and counter(env) == BASE + 1000
    assert any("media create settle busy" in r.getMessage() for r in caplog.records)
    inject.settle = None
    sweep(env, P1)                                                    # pass 1: the object's size
    assert res(env, key)["charged_bytes"] == 400 and counter(env) == BASE + 400


def test_media_create_ambiguous_settle_answers_201_and_logs_error(env, inject, caplog):
    key = upload(env, 1000)
    land(key, 400)
    env.clock["now"] = P1
    inject.settle = ReadTimeoutError(endpoint_url="https://dynamodb")
    with caplog.at_level("ERROR", logger="content_handler"):
        create_media(env, key)                                        # 201
    assert any("media create settle outcome unknown" in r.getMessage() for r in caplog.records)
    inject.settle = None
    sweep(env, P1)
    assert res(env, key)["charged_bytes"] == 400 and counter(env) == BASE + 400



def late_lander(env):
    """Pass 1 ran before the object landed (charged 0, ``pass1_done`` true); then 400 B landed."""
    key = upload(env, 1000)
    env.clock["now"] = P1
    sweep(env, P1)
    land(key, 400)
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"], counter(env)) == (0, True, BASE)
    assert ur.due_pass(row, P1 + 3600) is None                        # would otherwise wait for pass 2
    return key


@pytest.mark.parametrize("fail", [CONFLICT, ReadTimeoutError(endpoint_url="https://dynamodb")], ids=["busy", "ambiguous"])
def test_media_create_late_lander_busy_is_made_due_and_the_next_sweep_charges_it(env, inject, fail):
    """Codex finding on PR #149 / JIN-350 (a): without the requeue the 400 B stay uncounted until pass 2."""
    key = late_lander(env)
    inject.settle = fail
    create_media(env, key)                                            # 201
    assert inject.resets == 1
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"], row.get("sweep_retry_at")) == (0, False, None)
    assert counter(env) == BASE and ur.due_pass(row, P1 + 60) == 1
    inject.settle = None
    env.clock["now"] = P1 + 60
    sweep(env, P1 + 60)                                               # pass 1 again: the object's size
    assert res(env, key)["charged_bytes"] == 400 and counter(env) == BASE + 400


def test_media_create_late_lander_ambiguous_settle_that_committed_is_left_alone(env, inject, monkeypatch):
    """The charge-back committed and its response was lost every time: the fallback reads charged == size
    and writes nothing."""
    key = late_lander(env)
    real = botocore.client.BaseClient._make_api_call
    committed = []

    def spy(self, op, params):
        if _is_settle(op, params):
            if not committed:
                committed.append(real(self, op, params))
            raise ReadTimeoutError(endpoint_url="https://dynamodb")
        if _is_reset(op, params):
            raise AssertionError("no fallback write expected")
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    create_media(env, key)                                            # 201
    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", real)
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"]) == (400, True) and counter(env) == BASE + 400


def test_media_create_fallback_read_failing_still_answers_201(env, inject, monkeypatch, caplog):
    key = late_lander(env)
    inject.settle = CONFLICT
    before = inject.settles                              # the late_lander sweep's own settle
    real = botocore.client.BaseClient._make_api_call     # the inject spy (it counts settles)

    def spy(self, op, params):
        if op == "GetItem" and params["Key"]["sk"].startswith("UPLOADRES#") and inject.settles > before:
            raise ReadTimeoutError(endpoint_url="https://dynamodb")   # the fallback's read
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    with caplog.at_level("WARNING", logger="content_handler"):
        create_media(env, key)                                        # 201
    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", real)
    assert inject.settles - before == tenant_store.SETTLE_ATTEMPTS    # busy, not an early ambiguous read
    assert inject.resets == 0
    assert any("media create fallback read failed" in r.getMessage() for r in caplog.records)
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"]) == (0, True)    # left for pass 2: the stated residual


def test_media_create_other_error_at_the_settle_answers_201_and_requeues_a_late_lander(env, inject, caplog):
    """JIN-352, finding 3: a ``ThrottlingException`` at the settle used to answer 500 (and its retry 409)."""
    key = late_lander(env)
    inject.settle = THROTTLED
    with caplog.at_level("ERROR", logger="content_handler"):
        mid = create_media(env, key)                                  # 201
    assert [m["id"] for m in env.store.list_content("acme", env.site, "MEDIA")] == [mid]
    assert any("media create settle failed" in r.getMessage() and "ThrottlingException" in r.getMessage()
               for r in caplog.records if r.levelname == "ERROR")
    assert inject.resets == 1
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"]) == (0, False) and counter(env) == BASE
    inject.settle = None
    env.clock["now"] = P1 + 60
    sweep(env, P1 + 60)
    assert res(env, key)["charged_bytes"] == 400 and counter(env) == BASE + 400


@pytest.mark.parametrize("fallback", [ITEM_CONFLICT, RuntimeError("boom")], ids=["busy", "other"])
def test_media_create_fallback_write_failing_still_answers_201(env, inject, fallback):
    key = late_lander(env)
    inject.settle, inject.reset = CONFLICT, fallback
    create_media(env, key)                                            # 201
    assert inject.resets >= 1 and res(env, key)["pass1_done"] is True

@pytest.mark.parametrize("kind", ["memory", "dynamodb"])
def test_make_upload_reservation_due_is_conditional_and_row_only(request, kind):
    s = (tenant_store.InMemoryTenantStore() if kind == "memory"
         else tenant_store.DynamoDBTenantStore(request.getfixturevalue("dynamodb_table")))
    s.put_tenant("acme", {"name": "Acme", "storage_used_bytes": 100})
    s.put_site("acme", {"id": "s1", "name": "S1", "slug": "acme-s1"})
    key = "acme/s1/k.jpg"
    assert s.reserve_upload("acme", "s1", key, 500, 10**9, 1000, "c", 0) == tenant_store.RESERVED
    assert s.settle_upload_reservation("acme", key, 500, 500, mark_pass1=True) == tenant_store.CLAIMED
    s.defer_upload_reservation("acme", key, 5000)
    assert s.make_upload_reservation_due("acme", key, 499) is False                  # charge moved: no write
    assert s.get_upload_reservation("acme", key)["pass1_done"] is True
    assert s.make_upload_reservation_due("acme", key, 500) is True
    row = s.get_upload_reservation("acme", key)
    assert (row["pass1_done"], row.get("sweep_retry_at"), row["charged_bytes"], row["expires_at"]) == (False, None, 500, 1000)
    assert int(s.get_tenant("acme")["storage_used_bytes"]) == 600                    # counter untouched
    assert s.make_upload_reservation_due("acme", "acme/s1/none", 0) is False
    assert s.get_upload_reservation("acme", "acme/s1/none") is None                  # no upsert
