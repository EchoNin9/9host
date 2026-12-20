"""
JIN-311: the fixes for the JIN-309 review of PR #134 (JIN-297 upload reservations).

``test_r*`` are Aurelius's repros (JIN-309, ``jin309-deliverables/test_jin309_repro.py``) ported to
assert the fixed behaviour; each fails at f4284b4. The other tests cover M1-M3 and Minors 1-10.
"""

import pathlib
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

import botocore.client
import pytest
from boto3.dynamodb.conditions import ConditionBase, ConditionExpressionBuilder
from botocore.exceptions import ClientError, ReadTimeoutError

import content_handler
import site_storage
import storage_reconcile
import tenant_store
import upload_reservations as ur
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tests.test_upload_reservations_flow import (  # noqa: F401
    BASE, EXP, MB, MEDIA, P1, P2, T0, StubS3, _conflict, all_reservations, client_error, counter, create_media,
    delete_media, env, exists, fail_ops, land, res, sweep, upload,
)
from tier_config import storage_quota_bytes

ROOT = pathlib.Path(__file__).resolve().parents[2]


def is_uploadres_query(op, params):
    """A base-table Query on the UPLOADRES# prefix (the key condition is still an object here)."""
    cond = params.get("KeyConditionExpression")
    if op != "Query" or not isinstance(cond, ConditionBase):
        return False
    values = ConditionExpressionBuilder().build_expression(cond, is_key_condition=True).attribute_value_placeholders
    return any(str(v).startswith("UPLOADRES#") for v in values.values())


def add_counter(env, n):
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="ADD storage_used_bytes :v",
                              ExpressionAttributeValues={":v": n})


def set_counter(env, n):
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :v",
                              ExpressionAttributeValues={":v": n})


# ---------------------------------------------------------------------------
# M1: never lower a charge while the upload URL can still be used
# ---------------------------------------------------------------------------


def test_r1a_media_create_short_then_replay_is_charged_10mb_after_the_sweep(env):
    key = upload(env, 10 * MB)
    land(key, 1024)
    create_media(env, key)                       # inside the window: the 10 MB charge is not lowered
    assert counter(env) == BASE + 10 * MB and res(env, key)["charged_bytes"] == 10 * MB
    land(key, 10 * MB)                           # replay the same presigned POST
    env.clock["now"] = T0 + 599                  # still inside the URL lifetime
    assert call("GET", "/api/tenant", env.tok)[0] == 200   # nothing due yet
    assert counter(env) == BASE + 10 * MB and exists(key)
    env.clock["now"] = P1
    assert call("GET", "/api/tenant", env.tok)[0] == 200   # the request-path sweep runs pass 1
    assert counter(env) == BASE + 10 * MB and res(env, key)["charged_bytes"] == 10 * MB
    assert res(env, key)["pass1_done"] is True


def test_r1c_site_delete_then_late_uploads_are_deleted_and_released_only_by_the_sweep(env):
    keys = [upload(env, 10 * MB, f"f{i}.bin") for i in range(3)]
    assert counter(env) == BASE + 30 * MB
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE + 30 * MB        # nothing released while the URLs are valid
    assert [res(env, k)["charged_bytes"] for k in keys] == [10 * MB] * 3
    for k in keys:
        land(k, 10 * MB)                         # the uploads land after the delete
    env.clock["now"] = T0 + 599
    assert call("GET", "/api/tenant", env.tok)[0] == 200   # not due: no sweep
    assert counter(env) == BASE + 30 * MB and all(exists(k) for k in keys)   # stored and still charged
    env.clock["now"] = P1
    assert call("GET", "/api/tenant", env.tok)[0] == 200   # pass 1, site gone: delete, then release
    assert not any(exists(k) for k in keys)
    assert counter(env) == BASE and [res(env, k)["charged_bytes"] for k in keys] == [0, 0, 0]


def test_m1_raising_a_charge_is_allowed_inside_the_window(env):
    key = upload(env, 1000)
    assert env.store.settle_upload_reservation("acme", key, 1000, 100) == tenant_store.CLAIMED
    assert ur.settle_charge(env.store, "acme", key, 500) == (ur.SETTLED, 100)
    assert res(env, key)["charged_bytes"] == 500 and counter(env) == BASE + 500
    assert ur.settle_charge(env.store, "acme", key, 200)[0] == ur.DEFERRED_TO_SWEEP  # lowering is not
    assert res(env, key)["charged_bytes"] == 500


def test_m1_window_boundary_and_sweep_exemption(env):
    key = upload(env, 1000)
    row = res(env, key)
    edge = EXP + ur.PASS1_GRACE_S
    assert ur.settle_charge(env.store, "acme", key, 0, row=row, now=edge) == (ur.DEFERRED_TO_SWEEP, 1000)
    assert ur.settle_charge(env.store, "acme", key, 0, row=row, now=T0, sweep=True) == (ur.SETTLED, 1000)
    assert counter(env) == BASE


def test_m1_quota_failure_frees_space_from_deferred_rows_once_due(env):
    """Rows left charged by a media create, a media delete and a site delete inside the window are
    settled by upload-url's quota-failure sweep once they are due."""
    created = upload(env, 1000, "created.jpg")
    land(created, 400)
    create_media(env, created)                   # deferred: stays 1000, actual 400
    deleted = upload(env, 2000, "deleted.jpg")
    land(deleted, 2000)
    delete_media(env, create_media(env, deleted))  # deferred: stays 2000, object gone
    other = create_site(env.api, env.tok, slug="band2")
    gone = upload(env, 3000, "gone.jpg", site=other)
    assert call("DELETE", f"/api/tenant/sites/{other}", env.tok) == (204, None)  # deferred: stays 3000
    assert counter(env) == BASE + 6000
    quota = storage_quota_bytes("PRO")
    set_counter(env, quota)                      # full; 600 + 2000 + 3000 of it are settleable
    env.clock["now"] = T0 + 600
    upload(env, 5000, expect=413)                # not due yet: nothing to free
    env.clock["now"] = P1
    upload(env, 5000)                            # the sweep frees 5600, then the retry fits
    assert counter(env) == quota - 5600 + 5000
    assert [res(env, k)["charged_bytes"] for k in (created, deleted, gone)] == [400, 0, 0]


# ---------------------------------------------------------------------------
# M2: keys with no row are adopted, so N deletes release once
# ---------------------------------------------------------------------------


def _no_row_key_with_duplicates(env, monkeypatch, n=4):
    """A key whose row pass 2 removed, with ``n`` MEDIA rows (the 409 check is not atomic)."""
    key = upload(env, 1000)
    land(key, 1000)
    sweep(env, P1)
    sweep(env, P2)
    env.clock["now"] = P2
    assert res(env, key) is None and counter(env) == BASE + 1000
    real_put = DynamoDBTenantStore.put_content
    depth = {"n": 0}
    ids = []

    def racing_put(self, tenant, site, ctype, item, **kw):
        if ctype == "MEDIA" and depth["n"] < n - 1:
            depth["n"] += 1
            ids.append(create_media(env, key))   # another POST for the same key, before our put lands
        return real_put(self, tenant, site, ctype, item, **kw)

    monkeypatch.setattr(DynamoDBTenantStore, "put_content", racing_put)
    ids.append(create_media(env, key))
    monkeypatch.setattr(DynamoDBTenantStore, "put_content", real_put)
    assert len(ids) == n
    return key, ids


def atomic_dynamodb_calls(monkeypatch):
    """JIN-313: one DynamoDB call at a time across threads. moto's transact_write_items snapshots the whole
    table and restores the whole table when a transaction is cancelled, so a concurrent thread's write in
    between (a MEDIA claim, say) would be undone; real DynamoDB cancels only the transaction's own items.
    Interleavings between calls stay as they are (S3 calls and the barrier are not serialized)."""
    lock = threading.RLock()
    real = botocore.client.BaseClient._make_api_call

    def call_one_at_a_time(self, op, params):
        if self.meta.service_model.service_name != "dynamodb":
            return real(self, op, params)
        with lock:
            return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", call_one_at_a_time)


def test_r5_no_row_duplicates_and_concurrent_deletes_release_the_object_once(env, monkeypatch):
    key, ids = _no_row_key_with_duplicates(env, monkeypatch)
    atomic_dynamodb_calls(monkeypatch)
    real_head = content_handler.head_size
    barrier = threading.Barrier(len(ids), timeout=10)

    def head_then_wait(s3, k):                   # every DELETE HEADs 200 before any of them deletes
        size = real_head(s3, k)
        barrier.wait()
        return size

    monkeypatch.setattr(content_handler, "head_size", head_then_wait)
    errs = []

    def run(mid):
        try:
            delete_media(env, mid)
        except Exception as e:  # pragma: no cover
            errs.append(e)

    threads = [threading.Thread(target=run, args=(m,)) for m in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errs
    assert counter(env) == BASE                  # 1000 released once, not 4 x 1000
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"], row["adopted"]) == (0, True, True)
    assert not exists(key) and env.store.list_content("acme", env.site, "MEDIA") == []


def test_m2_a_deleter_that_loses_the_adopt_put_takes_the_row_path(env, monkeypatch):
    """Deterministic interleaving: deleter B adopts and releases between A's HEAD and A's Put."""
    key, (a, b) = _no_row_key_with_duplicates(env, monkeypatch, n=2)
    monkeypatch.setattr(content_handler, "head_size", lambda s3, k: 1000)  # both HEADs saw the object
    real_adopt = DynamoDBTenantStore.adopt_upload_reservation
    puts = []

    def b_first(self, *args, **kw):
        if not puts:
            puts.append("B")
            content_handler._delete_media(env.store, env.s3, "acme", env.site, b)
        won = real_adopt(self, *args, **kw)
        puts.append(won)
        return won

    monkeypatch.setattr(DynamoDBTenantStore, "adopt_upload_reservation", b_first)
    content_handler._delete_media(env.store, env.s3, "acme", env.site, a)
    assert puts == ["B", tenant_store.ADOPTED, tenant_store.KEY_TAKEN]   # B's Put won, A's lost, A re-read the row
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0


def test_m2_adopted_row_needs_head_200_and_pass_2_removes_it(env, fail_ops):
    gone = f"acme/{env.site}/gone.jpg"
    land(gone, 100)
    mid = create_media(env, gone)
    env.s3.delete_object(Bucket=MEDIA, Key=gone)
    delete_media(env, mid)                       # HEAD 404: nothing to release, nothing adopted
    err = f"acme/{env.site}/err.jpg"
    land(err, 100)
    mid = create_media(env, err)
    fail_ops.plan["HeadObject"] = [client_error("500")]
    delete_media(env, mid)                       # HEAD error: object deleted, stays counted, no row
    assert res(env, gone) is None and res(env, err) is None and counter(env) == BASE
    legacy = f"acme/{env.site}/legacy.jpg"
    land(legacy, 300)
    add_counter(env, 300)
    delete_media(env, create_media(env, legacy))
    row = res(env, legacy)
    assert (row["charged_bytes"], row["reserved_bytes"], row["pass1_done"]) == (0, 300, True)
    assert row["expires_at"] == T0 - ur.PASS2_AFTER_S + ur.ADOPTED_ROW_LIFE_S   # JIN-313: pass 2 in 15 min
    assert counter(env) == BASE
    assert sweep(env, T0 + ur.ADOPTED_ROW_LIFE_S)["due"] == 0   # no pass 1 for an adopted row, pass 2 not yet
    sweep(env, row["expires_at"] + ur.PASS2_AFTER_S + 1)
    assert res(env, legacy) is None and counter(env) == BASE


# ---------------------------------------------------------------------------
# M3: site delete deletes the objects first and settles the rows after
# ---------------------------------------------------------------------------


def _past_window_media(env, uploaded=1000, landed=400):
    key = upload(env, uploaded)
    land(key, landed)
    create_media(env, key)
    sweep(env, P1)                               # pass 1 done: the next settle is pass 2, 24 h later
    env.clock["now"] = P1
    assert counter(env) == BASE + landed
    return key


def test_r2_failed_site_delete_leaves_the_counter_and_rows_unchanged(env, monkeypatch):
    key = _past_window_media(env)

    class Down:
        def delete_files(self, *a, **k):
            raise RuntimeError("S3 delete_objects failed")

    real_media = site_storage.media_storage
    monkeypatch.setattr(site_storage, "media_storage", lambda: Down())
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok)[0] == 500
    monkeypatch.setattr(site_storage, "media_storage", real_media)
    env.clock["now"] = P1 + 3600
    # Before any retry: the site, its object and its charge are all still there.
    assert call("GET", f"/api/tenant/sites/{env.site}", env.tok)[0] == 200
    assert exists(key) and res(env, key)["charged_bytes"] == 400
    assert call("GET", "/api/tenant", env.tok)[0] == 200
    assert counter(env) == BASE + 400
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert not exists(key) and counter(env) == BASE and res(env, key)["charged_bytes"] == 0


def test_m3_s3_delete_objects_error_leaves_reserved_keys_counted(env, fail_ops):
    key = _past_window_media(env)
    fail_ops.plan["DeleteObjects"] = [client_error("InternalError", "DeleteObjects")]
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok)[0] == 500
    assert exists(key) and counter(env) == BASE + 400 and res(env, key)["charged_bytes"] == 400  # before retry
    env.clock["now"] += tenant_store.SITE_DELETE_LEASE_S + 1   # JIN-313: the lease outlives the failure
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE


def test_m3_rows_are_settled_only_after_delete_files_returns(env, monkeypatch):
    _past_window_media(env)
    real = site_storage.media_storage
    seen = []

    class Spy:
        def delete_files(self, *a, **k):
            seen.append(counter(env))            # the charge is still in the counter here
            return real().delete_files(*a, **k)

    monkeypatch.setattr(site_storage, "media_storage", lambda: Spy())
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert seen == [BASE + 400] and counter(env) == BASE


# ---------------------------------------------------------------------------
# Minor 1: a lost sweep claim re-runs the whole row (fresh HEAD and site check)
# ---------------------------------------------------------------------------


class HookS3(StubS3):
    """After the sweep's first HEAD returns, run ``hook`` once (a concurrent request)."""

    def __init__(self, hook):
        super().__init__()
        self.hook = hook

    def head_object(self, Bucket, Key):
        out_exc = out = None
        try:
            out = super().head_object(Bucket, Key)
        except Exception as e:  # 404
            out_exc = e
        if self.hook:
            hook, self.hook = self.hook, None
            hook()
        if out_exc:
            raise out_exc
        return out


def test_r4a_sweep_vs_media_delete_between_head_and_claim(env):
    key = upload(env, 1000)
    land(key, 400)
    mid = create_media(env, key)
    env.clock["now"] = P1
    s3 = HookS3(lambda: delete_media(env, mid))
    out = sweep(env, P1, s3=s3)
    assert out["results"][0]["status"] == ur.SETTLED and s3.heads == [key, key]  # re-HEADed
    assert not exists(key)
    assert res(env, key)["charged_bytes"] == 0 and counter(env) == BASE
    assert res(env, key)["pass1_done"] is True


def test_r4b_sweep_vs_late_landing_and_media_create_between_head_and_claim(env):
    key = upload(env, 1000)
    env.clock["now"] = P1

    def lands_and_is_registered():
        land(key, 600)
        create_media(env, key)                   # charge 1000 -> 600

    s3 = HookS3(lands_and_is_registered)
    out = sweep(env, P1, s3=s3)                  # the first HEAD said 404, before the hook
    assert out["results"][0]["status"] == ur.SETTLED and s3.heads == [key, key]
    assert exists(key)
    assert res(env, key)["charged_bytes"] == 600 and counter(env) == BASE + 600
    assert res(env, key)["pass1_done"] is True


# ---------------------------------------------------------------------------
# Minor 2: a failed S3 delete releases nothing
# ---------------------------------------------------------------------------


def test_r3_no_row_media_delete_releases_nothing_when_the_s3_delete_failed(env, fail_ops):
    key = f"acme/{env.site}/legacy.jpg"
    land(key, 300)
    add_counter(env, 300)
    mid = create_media(env, key)
    fail_ops.plan["DeleteObject"] = [client_error("InternalError", "DeleteObject")]
    delete_media(env, mid)
    assert exists(key)                           # the object is still stored
    assert counter(env) == BASE + 300            # ... and still counted
    # JIN-313: adopted before the S3 delete, so the row stays charged at the HEAD size with the object
    assert res(env, key)["charged_bytes"] == 300 and res(env, key)["adopted"] is True


def test_minor2_row_media_delete_releases_nothing_when_the_s3_delete_failed(env, fail_ops):
    key = _past_window_media(env)
    mid = env.store.list_content("acme", env.site, "MEDIA")[0]["id"]
    fail_ops.plan["DeleteObject"] = [ReadTimeoutError(endpoint_url="https://s3")]
    delete_media(env, mid)
    assert exists(key) and counter(env) == BASE + 400 and res(env, key)["charged_bytes"] == 400


# ---------------------------------------------------------------------------
# Minor 3: the reconcile CLI never needs PyJWT
# ---------------------------------------------------------------------------


def test_minor3_reconcile_imports_without_pyjwt():
    code = (
        "import sys; sys.modules['jwt'] = None; sys.path.insert(0, 'api');\n"
        "import importlib.util, storage_reconcile, upload_reservations\n"
        "assert 'upload_handler' not in sys.modules and 'request_context' not in sys.modules\n"
        "spec = importlib.util.spec_from_file_location('cli', 'scripts/reconcile_storage_bytes.py')\n"
        "spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
        "assert storage_reconcile.MIN_REPORT_AGE.total_seconds() == upload_reservations.UPLOAD_URL_TTL_SECONDS + 300\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    import upload_handler
    assert upload_handler.UPLOAD_URL_TTL_SECONDS is ur.UPLOAD_URL_TTL_SECONDS == 600


# ---------------------------------------------------------------------------
# Minor 4: --sweep and the bucket
# ---------------------------------------------------------------------------


def _load_script():
    import importlib.util
    spec = importlib.util.spec_from_file_location("reconcile_cli", ROOT / "scripts" / "reconcile_storage_bytes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("argv", [
    ["--table", "9host-main-copy", "--sweep", "--apply"],
    ["--table", "9host-main-copy", "--sweep"],
    ["--table", "9host-main", "--bucket", "media-copy", "--sweep", "--apply"],
])
def test_minor4_sweep_refuses_a_mismatched_table_and_bucket(env, argv, monkeypatch):
    calls = []
    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", lambda self, op, p: calls.append(op))
    with pytest.raises(SystemExit) as e:
        _load_script().main(argv)
    assert e.value.code == 2 and calls == []    # refused before any AWS call


def test_minor4_sweep_heads_and_deletes_in_the_given_bucket(env, monkeypatch):
    copy = "media-copy"
    env.s3.create_bucket(Bucket=copy)
    gone = upload(env, 1000, "gone.jpg")
    other = create_site(env.api, env.tok, slug="band2")
    live = upload(env, 1000, "live.jpg", site=other)
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    land(gone, 700)                              # a late lander in 9host-media ...
    land(live, 300)
    env.s3.put_object(Bucket=copy, Key=gone, Body=b"y" * 50)   # ... and in the copy
    env.s3.put_object(Bucket=copy, Key=live, Body=b"y" * 40)
    monkeypatch.setattr(storage_reconcile, "list_tenant_slugs", lambda store: ["acme"])
    art = storage_reconcile.sweep_tenants(env.store, env.s3, account_id="1", table_name="t", bucket=copy,
                                          dry_run=False, now=datetime.fromtimestamp(P1, timezone.utc))
    rows = {r["key"]: r for r in art["results"][0]["rows"]}
    assert (rows[gone]["reason"], rows[live]["new"]) == ("site_gone", 40)   # HEAD went to the copy
    assert exists(gone) and exists(live)         # 9host-media untouched
    assert [o["Key"] for o in env.s3.list_objects_v2(Bucket=copy)["Contents"]] == [live]


# ---------------------------------------------------------------------------
# Minor 5: request-path timeouts
# ---------------------------------------------------------------------------


def test_minor5_boto_configs():
    """JIN-313 N2: 2 attempts for the sweep's DynamoDB calls (JIN-330: the settle transaction included; the
    one-attempt counter handle is gone), 1 for S3."""
    assert ur.SWEEP_DDB_CONFIG.retries["total_max_attempts"] == 2
    assert not hasattr(ur, "SWEEP_COUNTER_CONFIG")
    assert ur.SWEEP_S3_CONFIG.retries["total_max_attempts"] == 1  # (botocore adds mode=standard)
    for cfg in (ur.SWEEP_DDB_CONFIG, ur.SWEEP_S3_CONFIG):
        assert (cfg.connect_timeout, cfg.read_timeout) == (2, 2)
    assert ur.CLI_BOTO_CONFIG.retries["total_max_attempts"] == 2
    batch = (ROOT / "docs" / "BATCH_JOBS.md").read_text()
    assert "2 s boto timeouts and no retry" not in batch
    assert "2 attempts for its DynamoDB calls" in batch and "one-attempt counter handle" in batch   # JIN-330


def test_minor5_get_tenant_queries_due_rows_on_the_short_timeout_client(env, monkeypatch):
    upload(env, 10)
    env.clock["now"] = P1
    seen = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        if is_uploadres_query(op, params):
            seen.append(self.meta.config.retries)
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    assert call("GET", "/api/tenant", env.tok)[0] == 200
    assert seen and all(r.get("total_max_attempts") == 2 for r in seen)   # JIN-313 N2: idempotent, 2 attempts


def test_minor5_hung_head_stops_the_request_path_sweep(env, monkeypatch):
    """A HEAD that hangs ~2 s (the client's read timeout) then times out: GET answers right after it,
    and the sweep stops at that first deferred row."""
    keys = [upload(env, 10, f"f{i}.jpg") for i in range(10)]
    env.clock["now"] = P1

    class Hung(StubS3):
        def head_object(self, Bucket, Key):
            self.heads.append(Key)
            time.sleep(2.0)
            raise ReadTimeoutError(endpoint_url="https://s3")

    hung = Hung()
    monkeypatch.setattr(ur, "sweep_s3", lambda: hung)
    start = time.monotonic()
    code, body = call("GET", "/api/tenant", env.tok)
    elapsed = time.monotonic() - start
    assert code == 200 and 2.0 <= elapsed < 3.0
    assert len(hung.heads) == 1
    assert body["usage"]["storage_bytes"] == BASE + 100
    first = res(env, hung.heads[0])
    assert first["sweep_retry_at"] == P1 + ur.RETRY_DELAY_S
    assert all(res(env, k).get("sweep_retry_at") is None for k in keys if k != hung.heads[0])


def test_minor5_errored_row_stops_the_request_path_sweep(env, monkeypatch):
    [upload(env, 10, f"f{i}.jpg") for i in range(3)]
    env.clock["now"] = P1
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("store down")

    monkeypatch.setattr(ur, "settle_row", boom)
    assert ur.sweep_best_effort("acme")["processed"] == 1 and calls == [1]
    deferred = [r for r in all_reservations(env) if r.get("sweep_retry_at")]
    assert [r["sweep_retry_at"] for r in deferred] == [P1 + ur.RETRY_DELAY_S]   # JIN-313 N3
    assert sweep(env, P1)["processed"] == 2      # the CLI / direct sweep keeps going (the deferred row waits)


# ---------------------------------------------------------------------------
# Minor 6: site delete lists the rows strongly consistent
# ---------------------------------------------------------------------------


def test_minor6_site_delete_lists_rows_with_consistent_read(env, monkeypatch):
    upload(env, 10)
    seen = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        if is_uploadres_query(op, params):
            seen.append(params.get("ConsistentRead"))
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert seen == [True]


# ---------------------------------------------------------------------------
# Minor 7: other writers of the tenant row and SITE_META# retry a conflict
# ---------------------------------------------------------------------------


def _item_conflict(op):
    return ClientError({"Error": {"Code": "TransactionConflictException", "Message": "x"}}, op)


def test_minor7_update_tenant_put_site_and_update_site_retry_conflicts(env, fail_ops):
    fail_ops.plan["UpdateItem"] = [_item_conflict("UpdateItem")] * 2
    assert env.store.update_tenant("acme", {"name": "Acme 2"})["name"] == "Acme 2"
    site = env.store.get_site("acme", env.site)
    fail_ops.plan["PutItem"] = [_item_conflict("PutItem"), _item_conflict("PutItem")]
    env.store.put_site("acme", {**site, "name": "Renamed"})
    assert env.store.get_site("acme", env.site)["name"] == "Renamed"
    fail_ops.plan["TransactWriteItems"] = [_conflict(), _conflict()]
    assert env.store.update_site("acme", env.site, {"name": "Again"})["name"] == "Again"
    fail_ops.plan["TransactWriteItems"] = [_conflict()] * 4
    with pytest.raises(tenant_store.StorageBusyError):
        env.store.update_site("acme", env.site, {"name": "Busy"})


# ---------------------------------------------------------------------------
# Minor 8: the reserve transaction is idempotent across botocore retries
# ---------------------------------------------------------------------------


def test_minor8_reserve_carries_a_client_request_token_per_attempt(env, monkeypatch):
    tokens = []
    real = botocore.client.BaseClient._make_api_call
    pending = [_conflict()]

    def spy(self, op, params):
        if op == "TransactWriteItems" and any("Put" in it for it in params["TransactItems"]):
            tokens.append(params.get("ClientRequestToken"))
            if pending:
                raise pending.pop()
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    upload(env, 100)
    upload(env, 100)
    assert len(tokens) == 3 and all(t and len(t) <= 36 for t in tokens)
    assert len(set(tokens)) == 3                 # fresh per attempt; botocore's own retries reuse it


# ---------------------------------------------------------------------------
# Minor 9: --sweep IAM docs name s3:ListBucket
# ---------------------------------------------------------------------------


def test_minor9_sweep_iam_docs_include_list_bucket():
    batch = (ROOT / "docs" / "BATCH_JOBS.md").read_text()
    sweep_iam = batch[batch.index("--sweep` IAM"):][:600]
    assert "s3:ListBucket" in sweep_iam
    script = (ROOT / "scripts" / "reconcile_storage_bytes.py").read_text()
    assert "s3:ListBucket" in script[script.index("  --sweep: dynamodb:Query"):][:400]


# ---------------------------------------------------------------------------
# Minor 10: the clamp to 0 never overwrites a concurrent ADD
# ---------------------------------------------------------------------------


class _InjectTable:
    """Delegates to the real table; runs ``hook`` once right after the first failed decrement."""

    def __init__(self, table, hook):
        self._t, self._hook = table, hook

    def __getattr__(self, name):
        return getattr(self._t, name)

    def update_item(self, **kw):
        try:
            return self._t.update_item(**kw)
        except ClientError:
            if self._hook and "- :abs_delta" in kw.get("UpdateExpression", ""):
                hook, self._hook = self._hook, None
                hook()
            raise


def test_minor10_clamp_is_conditional_and_retries_the_decrement(env):
    set_counter(env, 100)
    store = DynamoDBTenantStore(_InjectTable(env.api.table, lambda: add_counter(env, 1000)))
    assert store.adjust_storage_bytes("acme", -300) == 800   # the concurrent +1000 is kept
    assert counter(env) == 800
    store = DynamoDBTenantStore(env.api.table)
    assert store.adjust_storage_bytes("acme", -5000) == 0 and counter(env) == 0   # a plain clamp still works
    env.api.table.delete_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})
    assert store.adjust_storage_bytes("acme", -10) == 0 and counter(env) is None  # no phantom row


# ---------------------------------------------------------------------------
# Docs: the user-visible cost of M1
# ---------------------------------------------------------------------------


def test_docs_state_the_deferred_release():
    for path in ("docs/API.md", "docs/BATCH_JOBS.md"):
        text = (ROOT / path).read_text()
        assert "next sweep" in text and "15 min" in text, path
