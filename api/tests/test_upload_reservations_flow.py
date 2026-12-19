"""
JIN-297 end to end through ``handler.lambda_handler`` (moto DynamoDB + moto 9host-media): upload-url
reservations, media create/delete settlement, the two-pass sweep, site delete with its lease, failure
isolation of the request-path sweep, tenant isolation and no phantom tenant rows.

The invariant under test: while a reservation row exists for a key, that key's share of
``storage_used_bytes`` is exactly the row's ``charged_bytes``; with no row, size-based releases apply.
"""

import ast
import base64
import json
import pathlib
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import boto3
import botocore.client
import pytest
from boto3.dynamodb.conditions import ConditionBase, ConditionExpressionBuilder
from botocore.exceptions import ClientError, ReadTimeoutError

import site_storage
import sites_handler
import storage_reconcile
import tenant_store
import upload_handler
import upload_reservations as ur
from cloudflare_saas import CloudflareAPIError
from tenant_store import LEASED, DynamoDBTenantStore
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tier_config import storage_quota_bytes

MEDIA = "9host-media"
ROOT = pathlib.Path(__file__).resolve().parents[2]
T0 = 1_800_000_000
EXP = T0 + 600  # upload URL expiry for a reservation made at T0
P1 = EXP + ur.PASS1_GRACE_S + 1  # pass 1 due
P2 = EXP + ur.PASS2_AFTER_S + 1  # pass 2 due
BASE = 5_000  # counter before each test's uploads
MB = 1024 * 1024


def _s3():
    return boto3.client("s3", region_name="us-east-1")


@pytest.fixture
def env(api, monkeypatch):  # noqa: F811
    clock = {"now": T0}
    monkeypatch.setattr(ur, "now_epoch", lambda: clock["now"])
    monkeypatch.setattr(tenant_store, "_sleep", lambda s: None)
    api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :v",
                          ExpressionAttributeValues={":v": BASE})
    tok = owner(api)
    return SimpleNamespace(api=api, tok=tok, site=create_site(api), clock=clock, s3=_s3(),
                           store=DynamoDBTenantStore(api.table))


def counter(env, tenant="acme"):
    item = env.api.table.get_item(Key={"pk": f"TENANT#{tenant}", "sk": "TENANT"}, ConsistentRead=True).get("Item")
    return None if item is None else int(item.get("storage_used_bytes", 0))


def upload(env, n, name="a.jpg", site=None, expect=200):
    code, body = call("POST", f"/api/tenant/sites/{site or env.site}/upload-url", env.tok,
                      body={"content_length": n, "filename": name})
    assert code == expect, body
    return body["key"] if code == 200 else body


def land(key, size):
    _s3().put_object(Bucket=MEDIA, Key=key, Body=b"x" * size)


def exists(key):
    return any(o["Key"] == key for o in _s3().list_objects_v2(Bucket=MEDIA).get("Contents", []))


def create_media(env, key, expect=201):
    code, body = call("POST", f"/api/tenant/sites/{env.site}/media", env.tok, body={"s3_key": key})
    assert code == expect, body
    return body["media"]["id"] if code == 201 else body


def delete_media(env, media_id, expect=204):
    code, body = call("DELETE", f"/api/tenant/sites/{env.site}/media/{media_id}", env.tok)
    assert code == expect, body
    return body


def res(env, key):
    return env.store.get_upload_reservation("acme", key)


def sweep(env, now, s3=None, **kw):
    return ur.settle_reservations(env.store, s3 or env.s3, "acme", now, **kw)


def all_reservations(env):
    return env.store.list_upload_reservations("acme")


class StubS3:
    """Real moto client, except HeadObject for keys in ``fail`` raises / sleeps."""

    def __init__(self, fail=None, delay=0.0):
        self.real, self.fail, self.delay, self.heads = _s3(), dict(fail or {}), delay, []

    def __getattr__(self, name):
        return getattr(self.real, name)

    def head_object(self, Bucket, Key):
        self.heads.append(Key)
        if self.delay:
            time.sleep(self.delay)
        if Key in self.fail:
            raise self.fail[Key]
        return self.real.head_object(Bucket=Bucket, Key=Key)


def client_error(code, op="HeadObject"):
    return ClientError({"Error": {"Code": code, "Message": "x"}}, op)


# ---------------------------------------------------------------------------
# Criterion 1: presign window
# ---------------------------------------------------------------------------


def test_presign_window_is_600_from_one_constant(env):
    assert upload_handler.UPLOAD_URL_TTL_SECONDS == 600
    tree = ast.parse((ROOT / "api" / "upload_handler.py").read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "generate_presigned_post"]
    kw = {k.arg: ast.unparse(k.value) for k in calls[0].keywords}
    assert kw["ExpiresIn"] == "UPLOAD_URL_TTL_SECONDS"
    before = time.time()
    code, up = call("POST", f"/api/tenant/sites/{env.site}/upload-url", env.tok, body={"content_length": 10, "filename": "a.png"})
    policy = json.loads(base64.b64decode(up["fields"]["policy"]))
    expiry = datetime.strptime(policy["expiration"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    assert code == 200 and 590 <= expiry - before <= 610
    assert res(env, up["key"])["expires_at"] == T0 + 600
    assert storage_reconcile.MIN_REPORT_AGE == timedelta(minutes=15)


def test_docs_and_docstrings_agree_on_the_window():
    batch = (ROOT / "docs" / "BATCH_JOBS.md").read_text()
    assert "600 s" in batch and "15 min" in batch and "65 min" in batch  # window, apply age, deploy note
    assert "1 h upload-URL lifetime" not in batch and "65 minutes (the 1 h" not in batch
    for path in ("api/storage_reconcile.py", "scripts/reconcile_storage_bytes.py"):
        text = (ROOT / path).read_text()
        assert "1 h upload-URL" not in text and "be 65 min to 24 h old" not in text, path
    assert "UPLOADRES#" in (ROOT / "docs" / "SCHEMA.md").read_text()
    assert "upload-url" in (ROOT / "docs" / "API.md").read_text()


# ---------------------------------------------------------------------------
# Criterion 2: reserve
# ---------------------------------------------------------------------------


def test_upload_url_writes_exactly_one_row_with_the_counter(env):
    key = upload(env, 1000, "My Photo.PNG")
    assert key.startswith(f"acme/{env.site}/") and key.endswith("-My_Photo.png")
    assert counter(env) == BASE + 1000
    rows = all_reservations(env)
    assert len(rows) == 1 and rows[0]["s3_key"] == key
    assert (rows[0]["reserved_bytes"], rows[0]["charged_bytes"], rows[0]["site_id"]) == (1000, 1000, env.site)


def test_upload_url_quota_failure_writes_neither_and_is_413(env):
    quota = storage_quota_bytes("PRO")
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :v",
                              ExpressionAttributeValues={":v": quota - 10})
    body = upload(env, 11, expect=413)
    assert "quota" in body["error"]
    assert counter(env) == quota - 10 and all_reservations(env) == []
    upload(env, 10)
    assert counter(env) == quota


@pytest.fixture
def fail_ops(monkeypatch):
    plan: dict[str, list] = {}
    calls: list[str] = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        calls.append(op)
        if plan.get(op):
            raise plan[op].pop(0)
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    return SimpleNamespace(plan=plan, calls=calls)


def _conflict():
    return ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                        "CancellationReasons": [{"Code": "TransactionConflict"}, {"Code": "None"}, {"Code": "None"}]},
                       "TransactWriteItems")


def test_upload_url_retries_a_transaction_conflict_never_413(env, fail_ops):
    fail_ops.plan["TransactWriteItems"] = [_conflict(), _conflict(), _conflict()]
    upload(env, 1000)
    assert fail_ops.calls.count("TransactWriteItems") == 4
    assert counter(env) == BASE + 1000 and len(all_reservations(env)) == 1


def test_upload_url_persistent_conflict_is_503_and_writes_nothing(env, fail_ops):
    fail_ops.plan["TransactWriteItems"] = [_conflict()] * 4
    body = upload(env, 1000, expect=503)
    assert "busy" in body["error"].lower()
    assert counter(env) == BASE and all_reservations(env) == []


def test_upload_url_key_collision_regenerates_the_key(env, monkeypatch):
    real = upload_handler._new_key
    prefixes = iter(["11111111", "11111111", "22222222"])
    monkeypatch.setattr(upload_handler, "_new_key",
                        lambda t, s, f: real(t, s, f).rsplit("/", 1)[0] + f"/{next(prefixes)}-{f}")
    first = upload(env, 100)
    second = upload(env, 200)  # its first candidate collides with `first`
    assert first.endswith("/11111111-a.jpg") and second.endswith("/22222222-a.jpg")
    assert res(env, first)["charged_bytes"] == 100 and res(env, second)["charged_bytes"] == 200
    assert counter(env) == BASE + 300


def test_upload_url_rejects_zero_length_and_caps_the_filename(env):
    body = upload(env, 0, expect=400)
    assert "positive" in body["error"]
    assert all_reservations(env) == [] and counter(env) == BASE
    key = upload(env, 5, "n" * 600 + ".jpeg")
    name = key.split("/")[-1].split("-", 1)[1]
    assert len(name) == upload_handler.MAX_FILENAME_CHARS and name.endswith(".jpeg")
    assert len(("UPLOADRES#" + key).encode()) < 1024
    assert len(upload_handler._safe_filename("x" * 900)) == 200
    assert upload_handler._safe_filename("a" * 300 + ".tar_gz_x") == "a" * 200  # not a short ext: cut plain
    assert upload_handler._safe_filename("My Photo.PNG") == "My_Photo.png"


def test_upload_url_sweeps_then_retries_on_quota(env):
    quota = storage_quota_bytes("PRO")
    abandoned = upload(env, 1000)
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :v",
                              ExpressionAttributeValues={":v": quota})  # full, 1000 B of it abandoned
    upload(env, 500, expect=413)  # not yet due: nothing to settle
    env.clock["now"] = P1
    upload(env, 500)  # the sweep released the abandoned 1000 B, then the retry fit
    assert counter(env) == quota - 1000 + 500
    assert res(env, abandoned)["charged_bytes"] == 0


# ---------------------------------------------------------------------------
# Criterion 3: media create
# ---------------------------------------------------------------------------


def test_media_create_inside_the_window_defers_a_lower_charge_to_the_sweep(env):
    """JIN-311 M1: the URL can still be replayed, so the charge is not lowered until pass 1."""
    key = upload(env, 1000)
    land(key, 400)
    create_media(env, key)
    assert counter(env) == BASE + 1000 and res(env, key)["charged_bytes"] == 1000
    env.clock["now"] = EXP + ur.PASS1_GRACE_S  # last second of the window: still deferred
    assert ur.settle_charge(env.store, "acme", key, 400) == (ur.DEFERRED_TO_SWEEP, 1000)
    sweep(env, P1)
    assert counter(env) == BASE + 400 and res(env, key)["charged_bytes"] == 400


def test_media_create_after_the_window_charges_the_actual_size(env):
    key = upload(env, 1000)
    land(key, 400)
    env.clock["now"] = P1  # window over, sweep not yet run
    create_media(env, key)
    assert counter(env) == BASE + 400 and res(env, key)["charged_bytes"] == 400


def test_media_create_without_a_row_changes_nothing(env):
    key = f"acme/{env.site}/legacy.jpg"
    land(key, 300)
    create_media(env, key)
    assert counter(env) == BASE


def test_media_create_duplicate_key_is_409(env):
    key = upload(env, 1000)
    land(key, 400)
    create_media(env, key)
    body = create_media(env, key, expect=409)
    assert "already exists" in body["error"]
    assert counter(env) == BASE + 1000  # inside the window: still the reserved size
    assert len(env.store.list_content("acme", env.site, "MEDIA")) == 1


@pytest.mark.parametrize("code", ["403", "500"])
def test_media_create_head_error_is_a_server_error_not_404(env, fail_ops, code):
    key = upload(env, 1000)
    land(key, 400)
    fail_ops.plan["HeadObject"] = [client_error(code)]
    assert call("POST", f"/api/tenant/sites/{env.site}/media", env.tok, body={"s3_key": key})[0] == 500
    assert env.store.list_content("acme", env.site, "MEDIA") == [] and counter(env) == BASE + 1000
    _s3().delete_object(Bucket=MEDIA, Key=key)
    assert create_media(env, key, expect=404)["error"].startswith("S3 object not found")


def test_media_create_lost_claim_rereads(env, monkeypatch):
    key = upload(env, 1000)
    env.clock["now"] = P1
    sweep(env, P1)  # pass 1 before anything landed: charged 0
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0
    land(key, 400)
    real = DynamoDBTenantStore.claim_upload_reservation
    raced = []

    def racing(self, tenant, k, old, new, mark_pass1=False):
        if not raced:  # a concurrent settle moves the row between our read and our claim
            raced.append(1)
            assert real(self, tenant, k, old, 50, mark_pass1)
            self.adjust_storage_bytes(tenant, 50 - old)
        return real(self, tenant, k, old, new, mark_pass1)

    monkeypatch.setattr(DynamoDBTenantStore, "claim_upload_reservation", racing)
    create_media(env, key)
    assert res(env, key)["charged_bytes"] == 400 and counter(env) == BASE + 400


def test_media_create_row_gone_mid_claim_takes_the_no_row_path(env, monkeypatch):
    key = upload(env, 1000)
    land(key, 400)
    env.clock["now"] = P1  # past the window, so the create would lower the charge
    real = DynamoDBTenantStore.claim_upload_reservation

    def vanish(self, tenant, k, old, new, mark_pass1=False):
        self.delete_upload_reservation_if(tenant, k, old)  # a pass-2 sweep won (it settled the counter)
        return real(self, tenant, k, old, new, mark_pass1)

    monkeypatch.setattr(DynamoDBTenantStore, "claim_upload_reservation", vanish)
    create_media(env, key)
    assert res(env, key) is None and counter(env) == BASE + 1000  # no change by us


# ---------------------------------------------------------------------------
# Criterion 4: media delete
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("when", [T0, EXP + 60, EXP + ur.PASS1_GRACE_S], ids=["valid", "expired", "grace_end"])
def test_media_delete_inside_the_window_releases_at_the_sweep(env, when):
    """JIN-311 M1: the MEDIA row and the object go at once; the charge stays until pass 1."""
    key = upload(env, 1000)
    land(key, 400)
    mid = create_media(env, key)
    env.clock["now"] = when
    delete_media(env, mid)
    assert env.store.list_content("acme", env.site, "MEDIA") == [] and not exists(key)
    assert counter(env) == BASE + 1000 and res(env, key)["charged_bytes"] == 1000
    sweep(env, P1)
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0


def test_media_delete_after_the_window_releases_exactly_charged(env):
    key = upload(env, 1000)
    land(key, 400)
    env.clock["now"] = P1  # window over, sweep not yet run
    mid = create_media(env, key)
    land(key, 900)  # never the HEAD size: exactly the 400 charged
    delete_media(env, mid)
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0 and not exists(key)


def test_replay_after_media_delete_inside_the_window_is_settled_by_the_sweep(env):
    key = upload(env, 10 * MB)
    land(key, 1024)
    mid = create_media(env, key)
    land(key, 10 * MB)  # replay, then delete: the delete removes the replayed object too
    delete_media(env, mid)
    assert counter(env) == BASE + 10 * MB
    sweep(env, P1)
    assert counter(env) == BASE


@pytest.mark.parametrize("head,released", [(None, 300), ("404", 0), ("403", 0), ("500", 0), ("timeout", 0)])
def test_media_delete_without_a_row_releases_head_size_only_on_200(env, fail_ops, head, released):
    key = f"acme/{env.site}/legacy.jpg"
    land(key, 300)
    mid = create_media(env, key)
    if head == "404":
        _s3().delete_object(Bucket=MEDIA, Key=key)
    elif head == "timeout":
        fail_ops.plan["HeadObject"] = [ReadTimeoutError(endpoint_url="https://s3")]
    elif head:
        fail_ops.plan["HeadObject"] = [client_error(head)]
    delete_media(env, mid)
    assert counter(env) == BASE - released
    assert env.store.list_content("acme", env.site, "MEDIA") == [] and not exists(key)


def test_media_double_delete_never_releases_twice(env):
    import content_handler

    key = upload(env, 1000)
    land(key, 400)
    env.clock["now"] = P1  # past the window: the row path releases at once
    mid = create_media(env, key)
    # Both callers passed their get_content before either claimed the row.
    item = env.store.get_content("acme", env.site, "MEDIA", mid)
    content_handler._delete_media(env.store, env.s3, "acme", env.site, mid, item)
    content_handler._delete_media(env.store, env.s3, "acme", env.site, mid, item)
    assert counter(env) == BASE
    legacy = f"acme/{env.site}/legacy.jpg"
    land(legacy, 300)
    lid = create_media(env, legacy)
    item = env.store.get_content("acme", env.site, "MEDIA", lid)
    content_handler._delete_media(env.store, env.s3, "acme", env.site, lid, item)
    content_handler._delete_media(env.store, env.s3, "acme", env.site, lid, item)
    assert counter(env) == BASE - 300
    delete_media(env, lid, expect=404)


@pytest.mark.parametrize("with_row", [True, False])
def test_two_media_rows_for_one_key_never_release_twice(env, with_row):
    if with_row:
        key = upload(env, 1000)
        land(key, 400)
        env.clock["now"] = P1  # past the window
        create_media(env, key)
        size = 400
    else:
        key = f"acme/{env.site}/legacy.jpg"
        land(key, 300)
        create_media(env, key)
        size = 300
    env.store.put_content("acme", env.site, "MEDIA", {"s3_key": key, "size_bytes": size})  # pre-JIN-297 duplicate
    before = counter(env)
    for m in env.store.list_content("acme", env.site, "MEDIA"):
        delete_media(env, m["id"])
    assert counter(env) == before - size


# ---------------------------------------------------------------------------
# Criterion 5: sweep
# ---------------------------------------------------------------------------


def test_sweep_abandoned_upload_full_release_at_pass_1(env):
    key = upload(env, 1000)
    assert sweep(env, EXP + ur.PASS1_GRACE_S)["due"] == 0  # not yet due
    out = sweep(env, P1)
    assert out["settled"] == 1 and counter(env) == BASE
    row = res(env, key)
    assert (row["charged_bytes"], row["pass1_done"]) == (0, True)
    assert sweep(env, P1 + 60)["due"] == 0  # pass 1 runs once
    sweep(env, P2)
    assert res(env, key) is None and counter(env) == BASE


def test_sweep_short_upload_without_media_row_charges_actual(env):
    key = upload(env, 1000)
    land(key, 300)
    sweep(env, P1)
    assert counter(env) == BASE + 300 and res(env, key)["charged_bytes"] == 300
    sweep(env, P2)
    assert counter(env) == BASE + 300 and res(env, key) is None and exists(key)


def test_sweep_logo_style_upload_is_counted_not_deleted(env):
    key = upload(env, 1000, "logo.png")
    land(key, 250)
    assert call("PUT", f"/api/tenant/sites/{env.site}", env.tok, body={"branding": {"logo_s3_key": key}})[0] == 200
    sweep(env, P1)
    sweep(env, P2)
    assert exists(key) and counter(env) == BASE + 250 and res(env, key) is None


def test_sweep_slow_lander_after_pass_1_is_charged_back_at_pass_2(env):
    key = upload(env, 1000)
    sweep(env, P1)
    assert counter(env) == BASE
    land(key, 600)
    sweep(env, P2)
    assert counter(env) == BASE + 600 and res(env, key) is None


def test_sweep_slow_lander_after_pass_1_then_media_create(env):
    key = upload(env, 1000)
    sweep(env, P1)
    land(key, 600)
    env.clock["now"] = P1 + 10
    create_media(env, key)
    assert counter(env) == BASE + 600
    sweep(env, P2)
    assert counter(env) == BASE + 600 and res(env, key) is None


def test_sweep_charges_back_a_replay_after_media_delete(env):
    key = upload(env, 1000)
    land(key, 1000)
    mid = create_media(env, key)
    delete_media(env, mid)
    assert counter(env) == BASE + 1000  # inside the window: the release waits for pass 1
    land(key, 1000)  # replay before expiry
    sweep(env, P1)
    assert counter(env) == BASE + 1000 and res(env, key)["charged_bytes"] == 1000


@pytest.mark.parametrize("error", [client_error("403"), client_error("500"), ReadTimeoutError(endpoint_url="https://s3")],
                         ids=["403", "500", "timeout"])
def test_sweep_head_error_leaves_the_row_and_continues(env, error):
    bad = upload(env, 1000, "bad.jpg")
    env.clock["now"] = T0 + 1
    good = upload(env, 700, "good.jpg")  # expires later: processed after `bad`
    land(good, 200)
    stub = StubS3(fail={bad: error})
    out = sweep(env, P1 + 5, s3=stub)
    assert [r["status"] for r in out["results"]] == [ur.DEFERRED, ur.SETTLED]
    row = res(env, bad)
    assert (row["charged_bytes"], row["pass1_done"], row["sweep_retry_at"]) == (1000, False, P1 + 5 + ur.RETRY_DELAY_S)
    assert res(env, good)["charged_bytes"] == 200
    assert counter(env) == BASE + 1000 + 200
    assert sweep(env, P1 + 60, s3=stub)["due"] == 0  # deferred
    stub.fail.clear()
    sweep(env, P1 + 5 + ur.RETRY_DELAY_S, s3=stub)
    assert res(env, bad)["charged_bytes"] == 0 and counter(env) == BASE + 200


def test_concurrent_double_sweep_settles_once(env):
    a, b = upload(env, 1000, "a.jpg"), upload(env, 500, "b.jpg")
    land(b, 100)
    stale = ur.due_reservations(env.store, "acme", P1)  # both sweeps read the rows before either claims
    sweep(env, P1, rows=stale)
    out = sweep(env, P1, rows=stale)
    assert out["settled"] == 0 and {r["status"] for r in out["results"]} == {ur.GAVE_UP}
    assert counter(env) == BASE + 100
    land(a, 300)  # slow lander, then two pass-2 sweeps on the same stale read
    stale = ur.due_reservations(env.store, "acme", P2)
    sweep(env, P2, rows=stale)
    out = sweep(env, P2, rows=stale)
    assert out["settled"] == 0 and counter(env) == BASE + 100 + 300 and all_reservations(env) == []


def test_sweep_leaves_unexpired_rows_and_respects_limit_and_budget(env):
    keys = []
    for i in range(4):
        env.clock["now"] = T0 + i
        keys.append(upload(env, 100, f"f{i}.jpg"))
    env.clock["now"] = T0 + 1000
    fresh = upload(env, 100, "fresh.jpg")
    out = sweep(env, P1 + 3, limit=2)
    assert (out["due"], out["processed"]) == (4, 2)
    assert [res(env, k)["charged_bytes"] for k in keys] == [0, 0, 100, 100]
    ticks = iter(range(100))
    out = sweep(env, P1 + 3, budget_s=1.5, clock=lambda: next(ticks))
    assert (out["due"], out["processed"]) == (2, 2)  # checks at t=1 (go), then t=2 would stop
    assert (res(env, fresh)["charged_bytes"], res(env, fresh)["pass1_done"]) == (100, False)  # unexpired: untouched
    assert counter(env) == BASE + 100


def test_sweep_skips_a_leased_site(env):
    key = upload(env, 1000)
    status, _ = env.store.acquire_site_delete_lease("acme", env.site, P1 - 10)
    assert status == LEASED
    out = sweep(env, P1)
    assert [r["status"] for r in out["results"]] == [ur.SKIPPED_LEASED]
    assert res(env, key)["charged_bytes"] == 1000 and counter(env) == BASE + 1000


def test_get_tenant_runs_the_sweep(env):
    key = upload(env, 1000)
    land(key, 100)
    env.clock["now"] = P1
    code, body = call("GET", "/api/tenant", env.tok)
    assert code == 200 and body["usage"]["storage_bytes"] == BASE + 100
    assert res(env, key)["pass1_done"] is True


# ---------------------------------------------------------------------------
# Criterion 6: site delete
# ---------------------------------------------------------------------------


def test_site_delete_with_media_then_sweep_drops_once(env):
    key = upload(env, 1000)
    land(key, 400)
    create_media(env, key)
    assert counter(env) == BASE + 1000  # inside the window: not lowered to 400
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert not exists(key) and counter(env) == BASE + 1000 and res(env, key)["charged_bytes"] == 1000
    sweep(env, P1)
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0
    sweep(env, P2)
    assert counter(env) == BASE and all_reservations(env) == []


def test_site_delete_after_the_window_settles_rows_at_once(env):
    key = upload(env, 1000)
    land(key, 400)
    create_media(env, key)
    sweep(env, P1)
    env.clock["now"] = P1 + 60
    assert counter(env) == BASE + 400
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert not exists(key) and counter(env) == BASE and res(env, key)["charged_bytes"] == 0
    sweep(env, P2)
    assert counter(env) == BASE and all_reservations(env) == []


def test_site_delete_uploaded_object_without_media_row_and_legacy_key(env):
    key = upload(env, 1000)
    land(key, 400)  # charged 1000 (no media create), listed 400
    legacy = f"acme/{env.site}/legacy.jpg"
    land(legacy, 70)  # no reservation row: released by listed size
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="ADD storage_used_bytes :v",
                              ExpressionAttributeValues={":v": 70})
    assert counter(env) == BASE + 1000 + 70
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    # 70 via the listing at once; the row's 1000 at pass 1 (inside the window); the 400 listed never
    assert counter(env) == BASE + 1000
    sweep(env, P1)
    assert counter(env) == BASE
    sweep(env, P2)
    assert counter(env) == BASE


def test_late_lander_after_site_delete_is_deleted_without_extra_release(env):
    key = upload(env, 1000)
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE + 1000  # released by the sweep, after it deletes any late lander
    land(key, 700)  # the presigned POST lands after the delete
    out = sweep(env, P1)
    assert out["results"][0]["reason"] == "site_gone"
    assert not exists(key) and counter(env) == BASE and res(env, key)["charged_bytes"] == 0
    land(key, 700)  # a later replay too
    sweep(env, P2)
    assert not exists(key) and counter(env) == BASE and all_reservations(env) == []


def test_concurrent_site_delete_is_409_while_leased(env):
    status, tok = env.store.acquire_site_delete_lease("acme", env.site, T0)
    assert status == LEASED
    code, body = call("DELETE", f"/api/tenant/sites/{env.site}", env.tok)
    assert (code, body) == (409, {"error": "Site delete already in progress."})
    assert call("GET", f"/api/tenant/sites/{env.site}", env.tok)[0] == 200
    env.store.release_site_delete_lease("acme", env.site, tok)
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)


def test_writes_are_409_under_the_lease(env):
    key = upload(env, 1000)
    land(key, 400)
    mid = create_media(env, key)
    other = upload(env, 50, "b.jpg")
    land(other, 50)
    env.store.acquire_site_delete_lease("acme", env.site, T0)
    assert upload(env, 10, expect=409)["error"] == "Site delete in progress."
    assert create_media(env, other, expect=409)["error"] == "Site delete in progress."
    delete_media(env, mid, expect=409)
    assert counter(env) == BASE + 1000 + 50 and len(all_reservations(env)) == 2
    env.clock["now"] = T0 + 45
    upload(env, 10)  # lease expired


def test_upload_reserve_rechecks_the_lease_atomically(env, monkeypatch):
    """The handler's lease check passes, then a delete leases the site before the transaction."""
    real = DynamoDBTenantStore.reserve_upload

    def lease_first(self, tenant, site_id, *a, **k):
        self.acquire_site_delete_lease(tenant, site_id, T0)
        return real(self, tenant, site_id, *a, **k)

    monkeypatch.setattr(DynamoDBTenantStore, "reserve_upload", lease_first)
    assert upload(env, 10, expect=409)["error"] == "Site delete in progress."
    assert counter(env) == BASE and all_reservations(env) == []


def test_site_delete_releases_lease_after_cloudflare_error_and_retry_works(env, monkeypatch):
    env.api.table.put_item(Item={"pk": "TENANT#acme", "sk": "DOMAIN#band.example", "site_id": env.site,
                                 "status": "PENDING"})
    key = upload(env, 1000)

    def boom(table, row):
        raise CloudflareAPIError("Cloudflare is unavailable", http_status=502)

    monkeypatch.setattr(sites_handler, "remove_domain", boom)
    code, _ = call("DELETE", f"/api/tenant/sites/{env.site}", env.tok)
    assert code == 502
    assert "deleting_until" not in env.store.peek_site("acme", env.site)
    assert counter(env) == BASE + 1000  # stopped before any release
    monkeypatch.setattr(sites_handler, "remove_domain",
                        lambda table, row: table.delete_item(Key={"pk": row["pk"], "sk": row["sk"]}))
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE + 1000 and res(env, key)["charged_bytes"] == 1000  # inside the window
    sweep(env, P1)
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0


def test_site_delete_keeps_lease_after_s3_error_and_retry_works_once_it_expires(env, monkeypatch):
    """JIN-313: delete_files was called, so the failed delete keeps its lease (45 s) instead of dropping it."""
    key = upload(env, 1000)
    land(key, 400)
    legacy = f"acme/{env.site}/legacy.jpg"
    land(legacy, 70)
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="ADD storage_used_bytes :v",
                              ExpressionAttributeValues={":v": 70})
    real = site_storage.media_storage

    class Down:
        def delete_files(self, *a, **k):
            raise RuntimeError("S3 delete_objects failed")

    monkeypatch.setattr(site_storage, "media_storage", lambda: Down())
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok)[0] == 500
    assert env.store.peek_site("acme", env.site)["deleting_until"] == T0 + tenant_store.SITE_DELETE_LEASE_S
    assert counter(env) == BASE + 1000 + 70 and res(env, key)["charged_bytes"] == 1000  # nothing released
    monkeypatch.setattr(site_storage, "media_storage", real)
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok)[0] == 409   # still leased
    env.clock["now"] = T0 + tenant_store.SITE_DELETE_LEASE_S                     # expired (deleting_until <= now)
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert not exists(key) and not exists(legacy)
    assert counter(env) == BASE + 1000  # the legacy 70 by listed size; the row at pass 1 (window)
    sweep(env, P1)
    assert counter(env) == BASE


def test_legacy_only_site_delete_is_leased(env, monkeypatch):
    env.api.table.put_item(Item={"pk": "TENANT#acme", "sk": "SITE#old1", "name": "Old", "slug": "old-one"})
    leases = []
    real = DynamoDBTenantStore.acquire_site_delete_lease
    monkeypatch.setattr(DynamoDBTenantStore, "acquire_site_delete_lease",
                        lambda self, *a, **k: leases.append(real(self, *a, **k)) or leases[-1])
    assert call("DELETE", "/api/tenant/sites/old1", env.tok) == (204, None)
    assert leases[0][0] == LEASED


# ---------------------------------------------------------------------------
# Criterion 7: failure isolation of the request-path sweep
# ---------------------------------------------------------------------------


def _due_rows(env, n):
    keys = [upload(env, 10, f"f{i}.jpg") for i in range(n)]
    env.clock["now"] = P1
    return keys


def test_slow_sweep_is_budgeted_and_never_fails_get_tenant(env, monkeypatch):
    keys = _due_rows(env, 10)
    slow = StubS3(delay=0.3)
    monkeypatch.setattr(ur, "sweep_s3", lambda: slow)
    start = time.monotonic()
    code, body = call("GET", "/api/tenant", env.tok)
    elapsed = time.monotonic() - start
    assert code == 200 and elapsed < 2.5
    assert 1 <= len(slow.heads) < 10  # stopped by the ~1 s budget
    settled = sum(1 for k in keys if res(env, k)["pass1_done"])
    assert settled == len(slow.heads) and body["usage"]["storage_bytes"] == BASE + 10 * (10 - settled)


@pytest.mark.parametrize("where", ["s3", "store", "list"])
def test_raising_sweep_never_fails_get_tenant_or_upload_url(env, monkeypatch, where):
    _due_rows(env, 2)
    if where == "s3":
        monkeypatch.setattr(ur, "sweep_s3", lambda: StubS3(fail={k: RuntimeError("boom") for k in
                                                                  [r["s3_key"] for r in all_reservations(env)]}))
    elif where == "store":
        monkeypatch.setattr(ur, "sweep_store", lambda: (_ for _ in ()).throw(RuntimeError("no dynamodb")))
    else:
        monkeypatch.setattr(DynamoDBTenantStore, "list_upload_reservations",
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("query failed")))
    assert call("GET", "/api/tenant", env.tok)[0] == 200
    quota = storage_quota_bytes("PRO")
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :v",
                              ExpressionAttributeValues={":v": quota})
    assert upload(env, 10, expect=413)["error"].startswith("Storage quota reached")


# ---------------------------------------------------------------------------
# Criterion 8: tenant isolation and no phantom tenant rows
# ---------------------------------------------------------------------------


def _pk(v):
    return v.get("S") if isinstance(v, dict) else v


def _partition_keys(op, params):
    """pk values a base-table DynamoDB call touches (GSI queries are skipped: no pk there)."""
    if op in ("GetItem", "DeleteItem", "UpdateItem"):
        return [_pk(params["Key"]["pk"])]
    if op == "PutItem":
        return [_pk(params["Item"]["pk"])]
    if op == "TransactWriteItems":
        out = []
        for it in params["TransactItems"]:
            (body,) = it.values()
            out.append(_pk((body.get("Key") or body["Item"])["pk"]))
        return out
    if op == "Query" and not params.get("IndexName"):
        cond = params["KeyConditionExpression"]
        if isinstance(cond, ConditionBase):
            values = ConditionExpressionBuilder().build_expression(cond, is_key_condition=True).attribute_value_placeholders
        else:
            values = params.get("ExpressionAttributeValues", {})
        pks = [v for v in map(_pk, values.values()) if str(v).startswith("TENANT#")]
        return pks or [f"no TENANT# partition in {values}"]
    return []


def test_every_dynamodb_access_uses_a_tenant_partition(env, monkeypatch):
    seen = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        if self.meta.service_model.service_name == "dynamodb":
            seen.extend((op, pk) for pk in _partition_keys(op, params))
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    key = upload(env, 1000)
    land(key, 400)
    mid = create_media(env, key)
    delete_media(env, mid)
    late = upload(env, 500, "late.jpg")
    env.clock["now"] = P1
    call("GET", "/api/tenant", env.tok)
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    land(late, 10)
    sweep(env, P2)
    assert seen and {op for op, _ in seen} >= {"GetItem", "UpdateItem", "TransactWriteItems", "Query", "DeleteItem"}
    assert [(op, pk) for op, pk in seen if not str(pk).startswith("TENANT#")] == []


def test_no_path_upserts_a_phantom_tenant_row(env):
    key = upload(env, 1000)
    land(key, 400)
    mid = create_media(env, key)
    slow = upload(env, 500, "slow.jpg")
    env.api.table.delete_item(Key={"pk": "TENANT#acme", "sk": "TENANT"})  # tenant row gone (delete racing)
    delete_media(env, mid)  # release through the row
    sweep(env, P1)  # abandoned: release
    land(slow, 300)
    sweep(env, P2)  # slow lander: charge-back (positive ADD)
    env.store.adjust_storage_bytes("acme", 5)
    assert counter(env) is None
