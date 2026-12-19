"""
JIN-313: the storage-quota residuals from the JIN-312 re-review of PR #134 (plan revision 2).

``test_<probe>_*`` are Aurelius's JIN-312 probes (``jin312-deliverables/test_jin312_probe.py``: f1, c1,
a1, a2, d1, b1) ported to assert the fixed behaviour; each fails at develop 4226faa / 70916eb. e1 is kept
as a regression test. The other tests cover the orderings and edges the plan lists per item. Everything
runs against moto DynamoDB and the moto 9host-media bucket (conditions, transactions and filters).
"""

import pytest

import content_handler
import tenant_store
import upload_reservations as ur
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tests.test_upload_reservations_flow import (  # noqa: F401
    BASE, MEDIA, P1, P2, T0, _conflict, counter, create_media, delete_media, env, exists, fail_ops, land, res,
    sweep, upload,
)


def add_counter(env, n):
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="ADD storage_used_bytes :v",
                              ExpressionAttributeValues={":v": n})


def legacy_media(env, name="legacy.jpg", size=300):
    """A stored, counted media object with no reservation row (an upload older than about a day)."""
    key = f"acme/{env.site}/{name}"
    land(key, size)
    add_counter(env, size)
    return key, create_media(env, key)


def media_rows(env):
    return env.store.list_content("acme", env.site, "MEDIA")


def head_hook(monkeypatch, key, hook):
    """Run ``hook`` once, right after the media delete's HEAD of ``key`` returned."""
    real, fired = content_handler.head_size, []

    def head(s3, k, *a, **kw):
        size = real(s3, k, *a, **kw)
        if k == key and not fired:
            fired.append(1)
            hook()
        return size

    monkeypatch.setattr(content_handler, "head_size", head)
    return fired


# ---------------------------------------------------------------------------
# Item 1 (N1): transactional adoption with a site-lease check, before anything irreversible
# ---------------------------------------------------------------------------


def test_f1_no_row_media_delete_racing_a_site_delete_releases_once(env, monkeypatch):
    """Probe f1. The media delete has HEADed the object (200) when the whole site delete runs: lease,
    listing (no row for this key), object deleted, listed size released, cascade. The adoption's site
    check now fails: 409 and nothing more is released. At develop: 204 and a second release."""
    key, mid = legacy_media(env)
    fired = head_hook(monkeypatch, key, lambda: call("DELETE", f"/api/tenant/sites/{env.site}", env.tok))
    body = delete_media(env, mid, expect=409)
    assert fired and body["error"] == "Site delete in progress."
    assert counter(env) == BASE                  # 300 stored and charged once, released once
    assert res(env, key) is None and not exists(key)


def test_failed_site_delete_after_its_media_release_keeps_the_lease(env, monkeypatch):
    """Gap review finding 1. The site delete deletes the object and releases its listed size, then fails
    (here: the cascade). It keeps its lease, so the racing media delete cannot adopt the stale HEAD size
    and release it again. Once the lease expires, a retry finds the object gone (HEAD 404): no release."""
    key, mid = legacy_media(env)
    real_cascade = DynamoDBTenantStore.delete_site_cascade

    def failing_site_delete():
        def boom(self, *a, **k):
            raise RuntimeError("cascade failed")
        monkeypatch.setattr(DynamoDBTenantStore, "delete_site_cascade", boom)
        assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok)[0] == 500
        monkeypatch.setattr(DynamoDBTenantStore, "delete_site_cascade", real_cascade)

    head_hook(monkeypatch, key, failing_site_delete)
    delete_media(env, mid, expect=409)
    assert counter(env) == BASE and not exists(key) and res(env, key) is None
    assert len(media_rows(env)) == 1             # the MEDIA row is untouched
    assert env.store.peek_site("acme", env.site)["deleting_until"] == T0 + tenant_store.SITE_DELETE_LEASE_S
    env.clock["now"] = T0 + tenant_store.SITE_DELETE_LEASE_S
    delete_media(env, mid)                       # HEAD 404: nothing adopted, nothing released
    assert counter(env) == BASE and media_rows(env) == []
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE


def test_lease_taken_before_the_media_deletes_s3_delete_is_409_with_nothing_changed(env, monkeypatch):
    """Gap review finding 2(a). The site delete takes its lease after the media delete's HEAD. The media
    delete answers 409 with the object, the MEDIA row and the counter intact, and the site delete (which
    goes on to list, delete and release) releases the key once."""
    key, mid = legacy_media(env)
    lease = {}

    def take_lease():
        lease["status"], lease["token"] = env.store.acquire_site_delete_lease("acme", env.site, T0)

    head_hook(monkeypatch, key, take_lease)
    delete_media(env, mid, expect=409)
    assert lease["status"] == tenant_store.LEASED
    assert exists(key) and len(media_rows(env)) == 1 and res(env, key) is None
    assert counter(env) == BASE + 300            # nothing released, nothing adopted
    env.store.release_site_delete_lease("acme", env.site, lease["token"])   # the paused delete goes on
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE and not exists(key)


def test_two_adopters_racing_a_site_delete_release_once_when_both_adopt_after_the_lease(env, monkeypatch):
    key, a = legacy_media(env)
    b = env.store.put_content("acme", env.site, "MEDIA", {"s3_key": key, "size_bytes": 300})["id"]  # duplicate
    items = {m["id"]: m for m in media_rows(env)}
    out = {}
    real = content_handler.head_size
    seen = []

    def head(s3, k, *x, **kw):                   # A HEADs, then B HEADs, then the site delete runs
        size = real(s3, k, *x, **kw)
        seen.append(k)
        if len(seen) == 1:
            out["b"] = content_handler._delete_media(env.store, env.s3, "acme", env.site, b, items[b])
        elif len(seen) == 2:
            assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
        return size

    monkeypatch.setattr(content_handler, "head_size", head)
    out["a"] = content_handler._delete_media(env.store, env.s3, "acme", env.site, a, items[a])
    assert out["a"]["statusCode"] == out["b"]["statusCode"] == 409
    assert counter(env) == BASE and res(env, key) is None


def test_two_adopters_racing_a_site_delete_release_once_when_one_adopts_before_the_lease(env, monkeypatch):
    """A adopts before the lease; the site delete's consistent listing sees A's row, skips the listed-size
    release and settles the row once; B (row present) and A (MEDIA row gone) release nothing."""
    key, a = legacy_media(env)
    b = env.store.put_content("acme", env.site, "MEDIA", {"s3_key": key, "size_bytes": 300})["id"]
    items = {m["id"]: m for m in media_rows(env)}
    real_adopt = DynamoDBTenantStore.adopt_upload_reservation

    def adopt_then_site_delete(self, *x, **kw):
        won = real_adopt(self, *x, **kw)
        assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
        assert content_handler._delete_media(env.store, env.s3, "acme", env.site, b, items[b]) is None
        return won

    monkeypatch.setattr(DynamoDBTenantStore, "adopt_upload_reservation", adopt_then_site_delete)
    assert content_handler._delete_media(env.store, env.s3, "acme", env.site, a, items[a]) is None
    assert counter(env) == BASE                  # one release of 300, through the adopted row
    assert res(env, key)["charged_bytes"] == 0 and not exists(key)


def test_lost_media_claim_after_an_adoption_releases_once(env, monkeypatch):
    """Two DELETEs of one MEDIA row: A adopts, then B wins the MEDIA claim and releases through A's row;
    A loses the claim and releases nothing."""
    key, mid = legacy_media(env)
    item = env.store.get_content("acme", env.site, "MEDIA", mid)
    real_claim = DynamoDBTenantStore.claim_content_delete
    order = []

    def b_claims_first(self, *x, **kw):
        if not order:
            order.append("B")
            assert res(env, key)["adopted"] is True   # A's adoption is already in
            content_handler._delete_media(env.store, env.s3, "acme", env.site, mid, item)
        won = real_claim(self, *x, **kw)
        order.append(won is not None)
        return won

    monkeypatch.setattr(DynamoDBTenantStore, "claim_content_delete", b_claims_first)
    assert content_handler._delete_media(env.store, env.s3, "acme", env.site, mid, item) is None
    assert order == ["B", True, False]
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0 and media_rows(env) == []


def test_media_delete_adoption_kept_busy_raises_with_nothing_changed(env, fail_ops):
    """A persistent conflict on the adopt transaction raises StorageBusyError before the MEDIA claim and
    the S3 delete, so nothing has changed (item 7 maps it to 503)."""
    key, mid = legacy_media(env)
    item = env.store.get_content("acme", env.site, "MEDIA", mid)
    fail_ops.plan["TransactWriteItems"] = [_conflict()] * tenant_store.CONFLICT_ATTEMPTS
    try:
        content_handler._delete_media(env.store, env.s3, "acme", env.site, mid, item)
        raise AssertionError("expected StorageBusyError")
    except tenant_store.StorageBusyError:
        pass
    assert fail_ops.calls.count("TransactWriteItems") == tenant_store.CONFLICT_ATTEMPTS
    assert "DeleteObject" not in fail_ops.calls
    assert exists(key) and len(media_rows(env)) == 1 and res(env, key) is None and counter(env) == BASE + 300
    delete_media(env, mid)                       # the retry goes through
    assert counter(env) == BASE and not exists(key)


def test_media_delete_adopts_with_a_conflict_retried(env, fail_ops):
    key, mid = legacy_media(env)
    fail_ops.plan["TransactWriteItems"] = [_conflict()]
    delete_media(env, mid)
    assert fail_ops.calls.count("TransactWriteItems") == 2
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0


def test_e1_clamp_loop_gives_up_after_four_rounds_and_applies_nothing(env, fail_ops):
    """Probe e1, kept as a regression test: every conditional write loses (decrement and clamp alike)
    while the tenant exists; the loop makes 4 x (decrement, clamp) attempts, then returns 0 with the
    counter untouched (an over-count)."""
    from botocore.exceptions import ClientError
    ccf = ClientError({"Error": {"Code": "ConditionalCheckFailedException", "Message": "x"}}, "UpdateItem")
    fail_ops.plan["UpdateItem"] = [ccf for _ in range(50)]
    assert env.store.adjust_storage_bytes("acme", -100) == 0
    assert fail_ops.calls.count("UpdateItem") == 8 and len(fail_ops.plan["UpdateItem"]) == 42
    fail_ops.plan["UpdateItem"] = []
    assert counter(env) == BASE


# ---------------------------------------------------------------------------
# Item 2 (N2): 2 attempts for the idempotent sweep calls, one for the adjust plus a proven-no-write retry
# ---------------------------------------------------------------------------


class AdjustFails:
    """Delegates to the real table. The counter adjusts (``storage_used_bytes`` updates) take the next
    planned outcome: an exception raised before DynamoDB, or ``("after", exc)``: write, then raise."""

    def __init__(self, table, plan):
        self._t, self.plan, self.adjusts = table, list(plan), 0

    def __getattr__(self, name):
        return getattr(self._t, name)

    def update_item(self, **kw):
        if "storage_used_bytes" not in kw.get("UpdateExpression", ""):
            return self._t.update_item(**kw)
        self.adjusts += 1
        step = self.plan.pop(0) if self.plan else None
        if isinstance(step, tuple):
            self._t.update_item(**kw)            # committed; the response is lost
            raise step[1]
        if step is not None:
            raise step
        return self._t.update_item(**kw)


def _abandoned_due_row(env):
    key = upload(env, 1000)                      # abandoned: pass 1 releases 1000
    env.clock["now"] = P1
    return key


def _client_error(code):
    from botocore.exceptions import ClientError
    return ClientError({"Error": {"Code": code, "Message": "x"}}, "UpdateItem")


@pytest.mark.parametrize("error", ["ThrottlingException", "ProvisionedThroughputExceededException",
                                   "RequestLimitExceeded", "connect", "connect_timeout"])
def test_c1_adjust_that_provably_wrote_nothing_is_retried(env, monkeypatch, error):
    """Probe c1, store level (fail_ops patches above botocore's retry loop, so the retry under test is the
    code-level one). The claim wins, the adjust fails once without writing: retried, counter correct.
    At develop the failure is never retried and 1000 B stay counted after the row is settled."""
    from botocore.exceptions import ConnectTimeoutError, EndpointConnectionError
    monkeypatch.setattr(ur, "_sleep", lambda s: None, raising=False)
    exc = {"connect": EndpointConnectionError(endpoint_url="https://dynamodb"),
           "connect_timeout": ConnectTimeoutError(endpoint_url="https://dynamodb")}.get(error) or _client_error(error)
    key = _abandoned_due_row(env)
    table = AdjustFails(env.api.table, [exc])
    out = ur.settle_reservations(DynamoDBTenantStore(table), env.s3, "acme", P1)
    assert out["results"][0]["status"] == ur.SETTLED and table.adjusts == 2
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE


def test_c1_adjust_read_timeout_is_not_retried_and_logged_at_error(env, caplog):
    """A read timeout may hide a committed write, so it is never retried: the drift (an over-count on a
    release) stays until a reconcile, and an ERROR names the tenant, the key and the delta."""
    from botocore.exceptions import ReadTimeoutError
    key = _abandoned_due_row(env)
    table = AdjustFails(env.api.table, [ReadTimeoutError(endpoint_url="https://dynamodb")])
    with caplog.at_level("ERROR", logger="upload_reservations"):
        out = ur.settle_reservations(DynamoDBTenantStore(table), env.s3, "acme", P1)
    assert out["results"][0]["status"] == "error" and table.adjusts == 1
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE + 1000
    errors = [r for r in caplog.records if r.levelname == "ERROR" and r.name == "upload_reservations"]
    assert errors and "tenant=acme" in errors[0].getMessage() and key in errors[0].getMessage()
    assert "delta=-1000" in errors[0].getMessage()


def test_c1_adjust_committed_then_timed_out_is_never_applied_twice(env):
    """The under-count a second botocore attempt would cause (gap review finding 3): the adjust commits,
    the response is lost. With one attempt and no code retry, the release is applied exactly once."""
    from botocore.exceptions import ReadTimeoutError
    key = _abandoned_due_row(env)
    table = AdjustFails(env.api.table, [("after", ReadTimeoutError(endpoint_url="https://dynamodb"))])
    ur.settle_reservations(DynamoDBTenantStore(table), env.s3, "acme", P1)
    assert table.adjusts == 1 and counter(env) == BASE and res(env, key)["charged_bytes"] == 0


def test_sweep_store_uses_two_attempts_for_idempotent_calls_and_one_for_the_adjust(env, monkeypatch):
    """Through GET /api/tenant: the row Query and the claim go through the 2-attempt client, the counter
    adjust through the one-attempt handle; S3 stays at one attempt."""
    import botocore.client
    _abandoned_due_row(env)
    seen = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        attempts = self.meta.config.retries.get("total_max_attempts")
        if op == "UpdateItem":
            kind = "adjust" if "storage_used_bytes" in str(params.get("UpdateExpression")) else "claim"
            seen.append((kind, attempts))
        elif op in ("Query", "HeadObject"):
            seen.append((op, attempts))
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    assert call("GET", "/api/tenant", env.tok)[0] == 200
    sweep_calls = [s for s in seen if s[1] is not None]
    assert ("claim", 2) in sweep_calls and ("adjust", 1) in sweep_calls and ("HeadObject", 1) in sweep_calls
    assert ("Query", 2) in sweep_calls
    assert counter(env) == BASE
    store = ur.sweep_store()
    assert store.table.meta.client.meta.config.retries["total_max_attempts"] == 2
    assert store.counter_table.meta.client.meta.config.retries["total_max_attempts"] == 1
    assert ur.sweep_s3().meta.config.retries["total_max_attempts"] == 1


# ---------------------------------------------------------------------------
# Item 3 (Minor 7 remainder): the direct tenant-row writers retry a TransactionConflict
# ---------------------------------------------------------------------------


def _item_conflict(op="UpdateItem"):
    from botocore.exceptions import ClientError
    return ClientError({"Error": {"Code": "TransactionConflictException", "Message": "x"}}, op)


def _tenant(env):
    return env.api.table.get_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, ConsistentRead=True)["Item"]


def test_a1_patch_tenant_retries_one_transaction_conflict(env, fail_ops):
    """Probe a1 (tenant_handler.py:293). At develop: 500 after one attempt."""
    fail_ops.plan["UpdateItem"] = [_item_conflict()]
    code, body = call("PATCH", "/api/tenant", env.tok, body={"module_overrides": {"media_gallery": False}})
    assert code == 200, body
    assert fail_ops.calls.count("UpdateItem") == 2
    assert _tenant(env)["module_overrides"] == {"media_gallery": False}


def test_a2_stripe_webhook_tenant_write_retries_one_transaction_conflict(env, fail_ops):
    """Probe a2 (stripe_webhook_handler.py:66). At develop: the ClientError propagates."""
    import stripe_webhook_handler
    fail_ops.plan["UpdateItem"] = [_item_conflict()]
    stripe_webhook_handler._update_tenant(env.api.table, "acme", "SET tier = :t", {":t": "BUSINESS"})
    assert fail_ops.calls.count("UpdateItem") == 2 and _tenant(env)["tier"] == "BUSINESS"


def test_stripe_webhook_still_skips_a_missing_tenant_after_the_wrapper(env):
    """The ConditionalCheckFailed handling stays outside retry_on_conflict: no phantom row, no raise."""
    import stripe_webhook_handler
    stripe_webhook_handler._update_tenant(env.api.table, "ghost", "SET tier = :t", {":t": "PRO"})
    assert env.api.table.get_item(Key={"pk": "TENANT#ghost", "sk": "TENANT"}).get("Item") is None


def test_owner_transfer_retries_one_transaction_conflict(env, fail_ops):
    """tenant_handler.py:229 (unconditional, as before: out of scope)."""
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET owner_sub = :o",
                              ExpressionAttributeValues={":o": "owner-1"})
    env.store.put_member("acme", {"sub": "m-1", "role": "admin", "name": "M"})
    fail_ops.calls.clear()
    fail_ops.plan["UpdateItem"] = [_item_conflict()]
    code, body = call("PUT", "/api/tenant", env.tok, body={"owner_sub": "m-1"})
    assert code == 200, body
    assert fail_ops.calls.count("UpdateItem") == 2 and _tenant(env)["owner_sub"] == "m-1"


def test_billing_stripe_customer_write_retries_one_transaction_conflict(env, fail_ops):
    """billing_handler.py:56."""
    import billing_handler
    fail_ops.plan["UpdateItem"] = [_item_conflict()]
    billing_handler._update_tenant_stripe_customer(env.api.table, "acme", "cus_123")
    assert fail_ops.calls.count("UpdateItem") == 2 and _tenant(env)["stripe_customer_id"] == "cus_123"


def test_admin_tenant_patch_retries_one_transaction_conflict(env, fail_ops):
    """admin_handler.py:358."""
    from tests.test_handlers_integration import superadmin
    fail_ops.plan["UpdateItem"] = [_item_conflict()]
    code, body = call("PATCH", "/api/admin/tenants/acme", superadmin(env.api), tenant=None, body={"tier": "BUSINESS"})
    assert code == 200, body
    assert fail_ops.calls.count("UpdateItem") == 2 and _tenant(env)["tier"] == "BUSINESS"


def test_tenant_row_writers_give_up_after_persistent_conflicts(env, fail_ops):
    import billing_handler
    fail_ops.plan["UpdateItem"] = [_item_conflict()] * tenant_store.CONFLICT_ATTEMPTS
    with pytest.raises(tenant_store.StorageBusyError):
        billing_handler._update_tenant_stripe_customer(env.api.table, "acme", "cus_123")
    assert fail_ops.calls.count("UpdateItem") == tenant_store.CONFLICT_ATTEMPTS


# ---------------------------------------------------------------------------
# Item 4: the adopted row lives 900 s; eligible_after in the reconcile reports
# ---------------------------------------------------------------------------

ACCOUNT = "123456789012"


def _dt(epoch):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, timezone.utc)


def _reconcile_run(env, epoch):
    """--sweep --apply, a dry run, then --apply --from-report 16 min later (the report's minimum age)."""
    from datetime import timedelta
    import storage_reconcile as sr
    kw = dict(account_id=ACCOUNT, table_name=env.api.table.name, bucket=MEDIA)
    sr.sweep_tenants(env.store, env.s3, dry_run=False, now=_dt(epoch), tenants=["acme"], **kw)
    rep = sr.build_report(env.store, env.s3, now=_dt(epoch), tenants=["acme"], **kw)
    out = sr.apply_report(rep, env.store, env.s3, report_sha256="x", now=_dt(epoch) + timedelta(minutes=16), **kw)
    return rep, out


def test_d1_adopted_row_lets_apply_act_after_about_16_minutes(env):
    """Probe d1. A media delete of a legacy key leaves an adopted row; --apply skips the tenant only
    until pass 2 (900 s) plus a sweep. At develop the row lives about 23 h 45 min, so it is still skipped
    at 16 min."""
    import storage_reconcile as sr
    env.store.update_tenant("acme", {"name": "Acme"})   # fixture row has no byEntity keys; this adds them
    legacy, mid = legacy_media(env)
    delete_media(env, mid)                       # no row -> adopted, settled to 0
    row = res(env, legacy)
    assert row["adopted"] is True and row["charged_bytes"] == 0 and counter(env) == BASE
    # BASE (5000) is pure drift here: nothing is stored.
    rep1, out1 = _reconcile_run(env, T0 + 60)
    assert [(r["status"], r["reason"]) for r in out1["results"]] == [(sr.SKIPPED, sr.OPEN_RESERVATIONS)]
    assert counter(env) == BASE
    rep, out = _reconcile_run(env, T0 + 16 * 60)  # the sweep's pass 2 removes the row first
    assert [(r["status"], r["reason"]) for r in out["results"]] == [(sr.APPLIED, None)] and counter(env) == 0
    assert res(env, legacy) is None and rep["rows"][0]["eligible_after"] is None
    assert "eligible_after" not in out["results"][0]
    eligible = _dt(T0 + 901).isoformat()          # eligible_after in both reports of the 1-minute run
    assert rep1["rows"][0]["eligible_after"] == eligible and out1["results"][0]["eligible_after"] == eligible
    assert any(f"eligible_after={eligible}" in w for w in rep1["warnings"])
    assert row["expires_at"] == T0 - 86_400 + 900 == T0 - ur.PASS2_AFTER_S + ur.ADOPTED_ROW_LIFE_S
    assert not ur.in_upload_window(row, T0) and ur.due_pass(row, T0 + 900) is None
    assert ur.due_pass(row, T0 + 901) == 2


def test_eligible_after_is_the_latest_pass_2_due_time_of_the_tenants_rows(env):
    import storage_reconcile as sr
    env.store.update_tenant("acme", {"name": "Acme"})
    upload(env, 100, "a.jpg")                    # expires T0 + 600
    env.clock["now"] = T0 + 1000
    upload(env, 100, "b.jpg")                    # expires T0 + 1600: the later one wins
    rows = sr.read_reservation_rows(env.store, "acme")
    assert sr.eligible_after(rows) == _dt(T0 + 1600 + ur.PASS2_AFTER_S + 1).isoformat()
    assert sr.eligible_after([]) is None
    rep, _ = _reconcile_run(env, T0 + 1000)
    assert rep["rows"][0]["open_reservations"] == 2
    assert rep["rows"][0]["eligible_after"] == _dt(T0 + 1600 + ur.PASS2_AFTER_S + 1).isoformat()
    assert "eligible_after" not in sr.ROW_FIELDS   # the CLI's column table is unchanged (scripts/ untouched)


# ---------------------------------------------------------------------------
# Item 5 (N3): an errored row is deferred, so it no longer blocks the request-path sweep
# ---------------------------------------------------------------------------


def test_b1_a_row_that_keeps_erroring_no_longer_blocks_the_request_path_sweep(env, monkeypatch):
    """Probe b1. The first due row's settle keeps raising: it is deferred 5 min, so the next GET settles
    the row behind it. At develop it stays first in the due list and nothing behind it is ever settled
    on the request path."""
    first = upload(env, 1000, "a.jpg")
    env.clock["now"] = T0 + 5
    second = upload(env, 2000, "b.jpg")          # abandoned: pass 1 should release both
    env.clock["now"] = P1 + 10
    real = DynamoDBTenantStore.claim_upload_reservation

    def claim(self, tenant, key, *a, **kw):
        if key == first:
            raise RuntimeError("boom")
        return real(self, tenant, key, *a, **kw)

    monkeypatch.setattr(DynamoDBTenantStore, "claim_upload_reservation", claim)
    for _ in range(3):
        assert call("GET", "/api/tenant", env.tok)[0] == 200
    assert res(env, second)["pass1_done"] is True and counter(env) == BASE + 1000   # settled behind it
    assert res(env, first)["sweep_retry_at"] == P1 + 10 + ur.RETRY_DELAY_S        # deferred
    assert res(env, first)["charged_bytes"] == 1000 and res(env, first)["pass1_done"] is False
    monkeypatch.setattr(DynamoDBTenantStore, "claim_upload_reservation", real)
    env.clock["now"] = P1 + 10 + ur.RETRY_DELAY_S
    assert call("GET", "/api/tenant", env.tok)[0] == 200                           # retried once due again
    assert res(env, first)["pass1_done"] is True and counter(env) == BASE


def test_errored_row_is_not_deferred_on_a_dry_run(env, monkeypatch):
    upload(env, 1000)
    monkeypatch.setattr(ur, "settle_row", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    out = sweep(env, P1, dry_run=True)
    assert out["results"][0]["status"] == "error"
    assert all(r.get("sweep_retry_at") is None for r in env.store.list_upload_reservations("acme"))


# ---------------------------------------------------------------------------
# Item 6 (N4): the sweep clients are built once and reused
# ---------------------------------------------------------------------------


def test_sweep_clients_are_built_once_across_sweeps(env, monkeypatch):
    import boto3
    built = []
    real_resource, real_client = boto3.resource, boto3.client
    monkeypatch.setattr(boto3, "resource", lambda *a, **k: built.append(("resource", a[0])) or real_resource(*a, **k))
    monkeypatch.setattr(boto3, "client", lambda *a, **k: built.append(("client", a[0])) or real_client(*a, **k))
    upload(env, 10, "a.jpg")
    upload(env, 10, "b.jpg")
    env.clock["now"] = P1
    built.clear()
    first = ur.sweep_best_effort("acme", limit=1)
    second = ur.sweep_best_effort("acme", limit=1)
    assert first["settled"] == second["settled"] == 1
    assert sorted(built) == [("client", "s3"), ("resource", "dynamodb"), ("resource", "dynamodb")]
    assert ur.sweep_store() is ur.sweep_store() and ur.sweep_s3() is ur.sweep_s3()
    ur._reset_sweep_clients()
    assert ur._sweep_clients == {}


# ---------------------------------------------------------------------------
# Item 7: StorageBusyError is a 503 with Retry-After in run_with_context
# ---------------------------------------------------------------------------


def _event(method, path, token=None, body=None):
    import json
    h = {"x-tenant-slug": "acme"}
    if token:
        h["authorization"] = f"Bearer {token}"
    event = {"rawPath": path, "requestContext": {"http": {"method": method}, "requestId": "req-9"}, "headers": h}
    if body is not None:
        event["body"] = json.dumps(body)
    return event


def _raw_call(method, path, token, body=None):
    """Like call(), but returns the whole Lambda response (headers included)."""
    import json
    import handler
    resp = handler.lambda_handler(_event(method, path, token, body=body), None)
    return resp["statusCode"], resp["headers"], (json.loads(resp["body"]) if resp.get("body") else None)


def _assert_busy(resp):
    code, headers, body = resp
    assert code == 503 and body == {"error": "Storage is busy. Try again."}
    assert headers["Retry-After"] == "1" and headers["Access-Control-Allow-Origin"] == "*"


def test_busy_site_route_is_503(env, fail_ops):
    fail_ops.plan["PutItem"] = [_item_conflict("PutItem")] * tenant_store.CONFLICT_ATTEMPTS
    _assert_busy(_raw_call("PUT", f"/api/tenant/sites/{env.site}", env.tok, body={"name": "Renamed"}))
    assert env.store.get_site("acme", env.site)["name"] != "Renamed"


def test_busy_tenant_route_is_503(env, fail_ops):
    fail_ops.plan["UpdateItem"] = [_item_conflict()] * tenant_store.CONFLICT_ATTEMPTS
    _assert_busy(_raw_call("PATCH", "/api/tenant", env.tok, body={"module_overrides": {"media_gallery": False}}))


def test_busy_media_delete_is_503_and_leaves_everything_in_place(env, fail_ops):
    """With the item 1 order the adopt transaction runs before the MEDIA claim, so the 503 leaves the
    MEDIA row, the object and the counter as they were, and a retry works."""
    key, mid = legacy_media(env)
    fail_ops.plan["TransactWriteItems"] = [_conflict()] * tenant_store.CONFLICT_ATTEMPTS
    _assert_busy(_raw_call("DELETE", f"/api/tenant/sites/{env.site}/media/{mid}", env.tok))
    assert exists(key) and len(media_rows(env)) == 1 and res(env, key) is None and counter(env) == BASE + 300
    delete_media(env, mid)
    assert counter(env) == BASE and media_rows(env) == []


def test_stripe_webhook_route_is_not_mapped_to_503(env, monkeypatch):
    """handler.py's own boundary is unchanged: the webhook route does not go through run_with_context, so
    a busy store there stays a 500 and Stripe redelivers."""
    import handler

    def busy(event, *a, **k):
        raise tenant_store.StorageBusyError("busy")

    monkeypatch.setitem(handler._EXACT_LOOKUP, ("POST", "/api/webhooks/stripe"), busy)
    resp = handler.lambda_handler(_event("POST", "/api/webhooks/stripe", None, body={}), None)
    assert resp["statusCode"] == 500 and "Retry-After" not in resp["headers"]


# ---------------------------------------------------------------------------
# Item 8: the request path reads only due UPLOADRES# rows (filter, projection, page cap)
# ---------------------------------------------------------------------------

NOW = T0 + 200_000


@pytest.fixture(params=["memory", "dynamodb"])
def mixed(request):
    """Rows written with reserve_upload and adopt_key, one of each kind, at NOW."""
    if request.param == "memory":
        s = tenant_store.InMemoryTenantStore()
    else:
        s = DynamoDBTenantStore(request.getfixturevalue("dynamodb_table"))
    s.put_tenant("acme", {"name": "Acme", "tier": "PRO", "storage_used_bytes": 0})
    s.put_site("acme", {"id": "s1", "name": "S1", "slug": "acme-s1"})

    def reserve(name, issued):
        key = f"acme/s1/{name}"
        assert s.reserve_upload("acme", "s1", key, 10, 10**9, expires_at=issued + ur.UPLOAD_URL_TTL_SECONDS,
                                created_at="2027-01-15T08:00:00+00:00", now_epoch=issued) == tenant_store.RESERVED
        return key

    keys = {
        "fresh": reserve("a-fresh", NOW - 100),               # inside its window
        "p1_due": reserve("b-p1due", NOW - 1000),             # expires NOW - 400 < NOW - 300
        "p1_edge": reserve("c-p1edge", NOW - 900),            # expires NOW - 300: not yet (strict <)
        "p1_done": reserve("d-p1done", NOW - 2000),
        "p2_due": reserve("e-p2due", NOW - 90_000),           # pass 1 done, pass 2 due
        "p2_due_p1_open": reserve("f-p2open", NOW - 90_000),  # pass 1 never ran, pass 2 due
        "deferred": reserve("g-deferred", NOW - 1000),        # due, but deferred past NOW
        "deferred_over": reserve("h-deferred-over", NOW - 1000),  # deferred until NOW: due again
    }
    for k in ("p1_done", "p2_due"):
        assert s.claim_upload_reservation("acme", keys[k], 10, 10, mark_pass1=True)
    s.defer_upload_reservation("acme", keys["deferred"], NOW + 1)
    s.defer_upload_reservation("acme", keys["deferred_over"], NOW)
    for name, at in (("i-adopted-due", NOW - 1000), ("j-adopted-fresh", NOW - 10)):
        key = f"acme/s1/{name}"
        assert ur.adopt_key(s, "acme", "s1", key, 5, now=at)[0] == tenant_store.ADOPTED
        keys[name] = key
    return s, keys


def _keys(rows):
    return sorted(r["s3_key"] for r in rows)


def test_due_listing_matches_due_reservations(mixed):
    s, keys = mixed
    due = s.list_due_upload_reservations("acme", NOW, 100)
    assert _keys(due) == _keys(ur.due_reservations(s, "acme", NOW))
    assert _keys(due) == sorted(keys[k] for k in ("p1_due", "p2_due", "p2_due_p1_open", "deferred_over",
                                                  "i-adopted-due"))
    for later in (NOW + 1, NOW + 400, NOW + 86_400):    # the parity holds as rows become due
        assert _keys(s.list_due_upload_reservations("acme", later, 100)) == _keys(ur.due_reservations(s, "acme", later))
    assert _keys(ur.request_path_due(s, "acme", NOW, 100)) == _keys(due)


def test_due_listing_projects_only_what_the_sweep_reads(mixed):
    s, keys = mixed
    row = next(r for r in s.list_due_upload_reservations("acme", NOW, 100) if r["s3_key"] == keys["p1_due"])
    assert set(row) <= {"pk", "sk", "s3_key", "site_id", "charged_bytes", "expires_at", "pass1_done", "sweep_retry_at"}
    assert (row["charged_bytes"], row["pass1_done"], row["site_id"]) == (10, False, "s1")


def test_due_listing_respects_the_limit_and_the_page_cap(mixed):
    s, keys = mixed
    assert _keys(s.list_due_upload_reservations("acme", NOW, 2)) == sorted([keys["p1_due"], keys["p2_due"]])
    # 10 rows in key order, pages of 3: [a b c] [d e f] [g h i] [j]. One page: only b is due in it.
    assert _keys(s.list_due_upload_reservations("acme", NOW, 100, max_pages=1, page_size=3)) == [keys["p1_due"]]
    two = s.list_due_upload_reservations("acme", NOW, 100, max_pages=2, page_size=3)
    assert _keys(two) == sorted([keys["p1_due"], keys["p2_due"], keys["p2_due_p1_open"]])
    three = s.list_due_upload_reservations("acme", NOW, 100, max_pages=3, page_size=3)
    assert _keys(three) == sorted([keys["p1_due"], keys["p2_due"], keys["p2_due_p1_open"], keys["deferred_over"],
                                   keys["i-adopted-due"]])


def test_due_listing_defaults_match_the_sweep_constants():
    import inspect
    params = inspect.signature(tenant_store._StoreBase.list_due_upload_reservations).parameters
    assert params["pass1_grace_s"].default == ur.PASS1_GRACE_S
    assert params["pass2_after_s"].default == ur.PASS2_AFTER_S
    assert params["max_pages"].default == 3


def test_get_tenant_sweeps_through_the_filtered_query(env, monkeypatch):
    """The request path no longer lists every row: one filtered, projected Query, then the sweep."""
    import botocore.client
    upload(env, 10, "a.jpg")
    env.clock["now"] = T0 + 100
    upload(env, 10, "b.jpg")                     # not due at P1: expires T0 + 700, pass 1 at T0 + 1000
    env.clock["now"] = P1
    queries = []
    real = botocore.client.BaseClient._make_api_call

    from tests.test_upload_reservations_review_fixes import is_uploadres_query

    def spy(self, op, params):
        if is_uploadres_query(op, params):
            queries.append(params)
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    assert call("GET", "/api/tenant", env.tok)[0] == 200
    assert len(queries) == 1 and queries[0]["FilterExpression"] == tenant_store.DUE_RESERVATION_FILTER
    assert "ProjectionExpression" in queries[0]
    assert counter(env) == BASE + 10             # only a.jpg was due and released
