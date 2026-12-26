"""JIN-468 / JIN-507: publish and rollback prune stale files from published/current/.

Order under test: v{N}/ + copy to current/ -> v{N}/manifest.json -> current.json -> prune. A failure
before the prune deletes nothing; a prune failure never fails the publish. The per-site publish lease
(JIN-520: its own item SITELEASE#{id}#publish, publishing_until / publish_token) turns a concurrent
publish or rollback into a 409 and stops a publisher that lost its lease from pruning; put_site never
drops or restores it. scripts/prune_published_orphans.py only reads.
"""

import importlib.util
import json
import logging
import pathlib
import time

import boto3
import pytest

from botocore.exceptions import ClientError

import publish_handler
import site_storage
import tenant_store
from request_context import HttpError
from site_compiler import CompiledSiteBundle, content_type_for
from site_storage import (PRUNE_FAILED, PRUNE_OK, PRUNE_REFUSED, PRUNE_SUPERSEDED, InMemorySiteStorage,
                          S3SiteStorageAdapter, classify_current_keys)
from tenant_store import (LEASE_HELD, LEASED, SITE_MISSING, SITE_PUBLISH_LEASE_S, DynamoDBTenantStore,
                          InMemoryTenantStore, StorageBusyError)
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401

BUCKET = "9host-sites"
T, S = "acme", "s1"
CUR = f"{T}/{S}/published/current/"
PUB = f"{T}/{S}/published/"

_SCRIPTS = pathlib.Path(__file__).resolve().parents[2] / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def bundle(*paths: str) -> CompiledSiteBundle:
    files = {p: f"<html>{p}</html>".encode() for p in paths}
    return CompiledSiteBundle(
        files=files,
        content_types={p: content_type_for(p) for p in paths},
        manifest={"files": [{"path": p, "sha256": "0" * 64} for p in paths]},
    )


V1 = ("index.html", "discography/index.html", "posts/old-slug/index.html", "style.css")


class Spy:
    """Wraps a boto3 S3 client: records every call; ``fail`` maps a method to a raise-on-call predicate."""

    def __init__(self, client):
        self._c = client
        self.calls: list[str] = []
        self.log: list[tuple[str, dict]] = []
        self.fail: dict = {}
        self.delete_errors: list[dict] | None = None

    def get_paginator(self, op):
        """list_objects_v2 pages go through the spy too, so list calls are recorded (and can fail)."""
        assert op == "list_objects_v2"
        spy = self

        class Paginator:
            def paginate(self, **kw):
                size = (kw.pop("PaginationConfig", None) or {}).get("PageSize")
                if size:
                    kw["MaxKeys"] = size
                while True:
                    page = spy.list_objects_v2(**kw)
                    yield page
                    if not page.get("IsTruncated"):
                        return
                    kw["ContinuationToken"] = page["NextContinuationToken"]
        return Paginator()

    def __getattr__(self, name):
        target = getattr(self._c, name)
        if not callable(target):
            return target

        def wrapper(*a, **k):
            self.calls.append(name)
            self.log.append((name, k))
            pred = self.fail.get(name)
            if pred is not None and pred(k, self.calls.count(name)):
                raise RuntimeError(f"injected {name} failure")
            out = target(*a, **k)
            if name == "delete_objects" and self.delete_errors is not None:
                out = {**out, "Errors": self.delete_errors}
            return out
        return wrapper


@pytest.fixture
def s3(dynamodb_table):
    client = boto3.client("s3", region_name="us-east-1")
    client.create_bucket(Bucket=BUCKET)
    return Spy(client)


def keys(s3, prefix=""):
    out = []
    for page in s3._c.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        out.extend(o["Key"] for o in page.get("Contents", []))
    return set(out)


def pointer(s3):
    return json.loads(s3._c.get_object(Bucket=BUCKET, Key=f"{PUB}current.json")["Body"].read())


def publish(storage, *paths, at="2026-12-25T10:00:00+00:00", lease_check=None):
    return storage.publish(T, S, bundle(*paths), published_at=at, lease_check=lease_check)


# --- brief (a)-(d) against S3SiteStorageAdapter (moto) ---------------------------------------

def test_a_deleted_page_is_pruned_from_current_but_kept_in_v1(s3):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    v2 = ("index.html", "posts/old-slug/index.html", "style.css")
    out = publish(st, *v2, at="t2")
    assert out["prune_status"] == PRUNE_OK and out["pruned"] == 1 and out["prune_failed"] == 0
    have = keys(s3)
    assert f"{CUR}discography/index.html" not in have
    assert f"{PUB}v1/discography/index.html" in have
    assert all(f"{CUR}{p}" in have and f"{PUB}v2/{p}" in have for p in v2)


def test_b_renamed_post_old_key_gone_new_key_present(s3):
    st = S3SiteStorageAdapter(s3)
    publish(st, "index.html", "posts/old-slug/index.html", at="t1")
    out = publish(st, "index.html", "posts/new-slug/index.html", at="t2")
    have = keys(s3, CUR)
    assert f"{CUR}posts/old-slug/index.html" not in have
    assert f"{CUR}posts/new-slug/index.html" in have
    assert out["pruned"] == 1


def test_c_unchanged_republish_never_calls_delete_objects(s3):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    out = publish(st, *V1, at="t2")
    assert "delete_objects" not in s3.calls
    assert out == {**out, "prune_status": PRUNE_OK, "pruned": 0, "prune_failed": 0}
    assert keys(s3, CUR) == {f"{CUR}{p}" for p in V1}


def test_d_copy_failure_midway_deletes_nothing_and_keeps_v1_pointer(s3):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    s3.calls.clear()
    s3.fail["copy_object"] = lambda k, n: n == 2  # second copy of v2
    with pytest.raises(RuntimeError, match="injected copy_object"):
        publish(st, "index.html", "a/index.html", "b/index.html", at="t2")
    assert "delete_objects" not in s3.calls
    assert f"{CUR}discography/index.html" in keys(s3) and f"{CUR}posts/old-slug/index.html" in keys(s3)
    assert pointer(s3)["version"] == 1


@pytest.mark.parametrize("failing_key", ["v2/manifest.json", "current.json"])
def test_manifest_or_pointer_put_failure_leaves_no_prune(s3, failing_key):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    s3.calls.clear()
    s3.log.clear()
    s3.fail["put_object"] = lambda k, n: k["Key"] == f"{PUB}{failing_key}"
    with pytest.raises(RuntimeError):
        publish(st, "index.html", at="t2")
    assert "delete_objects" not in s3.calls
    assert not any(n == "list_objects_v2" and k.get("Prefix") == CUR for n, k in s3.log)  # never reached the prune
    assert f"{CUR}discography/index.html" in keys(s3)
    assert pointer(s3)["version"] == 1


def test_versioned_bucket_prune_leaves_a_delete_marker_and_old_version(s3):
    s3._c.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    publish(st, "index.html", at="t2")
    key = f"{CUR}discography/index.html"
    assert key not in keys(s3)
    vers = s3._c.list_object_versions(Bucket=BUCKET, Prefix=key)
    assert [m["Key"] for m in vers.get("DeleteMarkers", [])] == [key]
    assert len(vers.get("Versions", [])) == 1  # the pre-prune object is still restorable


def prune_lines(caplog):
    return [(r.levelno, json.loads(r.getMessage().split(" ", 1)[1])) for r in caplog.records
            if r.getMessage().startswith("site_prune ")]


def test_more_than_1000_orphans_are_deleted_in_batches(s3, monkeypatch, caplog):
    st = S3SiteStorageAdapter(s3)
    many = ["index.html"] + [f"p{i}/index.html" for i in range(1005)]
    for p in many:  # seed current/ directly: a site with 1,005 pages now down to its home page
        s3._c.put_object(Bucket=BUCKET, Key=f"{CUR}{p}", Body=b"x")
    s3.calls.clear()
    monkeypatch.setattr(site_storage, "PRUNE_LOG_LINE_MAX", 10_000)  # ~45 KB of keys -> several parts
    out = publish(st, "index.html", at="t2")
    assert out["prune_status"] == PRUNE_OK and out["pruned"] == 1005
    assert s3.calls.count("delete_objects") == 2
    assert keys(s3, CUR) == {f"{CUR}index.html"}
    msgs = [r.getMessage() for r in caplog.records if r.getMessage().startswith("site_prune ")]
    lines = [line for _, line in prune_lines(caplog)]
    assert len(lines) > 1
    assert all(len(m) - len("site_prune ") <= 10_000 for m in msgs)
    assert [(ln["part"], ln["parts"]) for ln in lines] == [(n, len(lines)) for n in range(1, len(lines) + 1)]
    assert all(ln["count"] == 1005 and ln["version"] == out["version"] and ln["status"] == "ok" for ln in lines)
    deleted = [k for ln in lines for k in ln["keys"]]
    assert sorted(deleted) == sorted(f"{CUR}p{i}/index.html" for i in range(1005))  # each key once


def test_default_size_limit_keeps_1005_keys_on_one_line():
    keys_ = [f"{CUR}p{i}/index.html" for i in range(1005)]
    [line] = site_storage.prune_log_lines({"event": "site_prune", "keys": keys_, "failed_keys": [],
                                           "skipped_keys": []})
    assert len(line) < site_storage.PRUNE_LOG_LINE_MAX < 256 * 1024


def test_log_lines_split_failed_and_skipped_keys_by_size_too():
    long = "x" * 900  # S3 keys go up to 1,024 bytes
    record = {"event": "site_prune", "tenant": T, "site": S, "version": 3, "status": "failed", "count": 50,
              "keys": [f"{CUR}k{i}{long}" for i in range(50)],
              "failed_keys": [f"{CUR}f{i}{long}" for i in range(400)],
              "skipped_keys": [f"{CUR}s{i}{long}" for i in range(30)]}
    out = site_storage.prune_log_lines(record, limit=50_000)
    lines = [json.loads(s) for s in out]
    assert len(lines) > 1 and all(len(s) <= 50_000 for s in out)
    assert all(ln["parts"] == len(lines) and ln["count"] == 50 and ln["status"] == "failed" for ln in lines)
    for field in ("keys", "failed_keys", "skipped_keys"):
        assert [k for ln in lines for k in ln[field]] == record[field]  # order kept, nothing lost or repeated


def test_valid_site_ids_rejects_a_trailing_newline():
    assert site_storage.valid_site_ids(T, S)
    assert not site_storage.valid_site_ids("acme\n", S)
    assert not site_storage.valid_site_ids(T, "s1\n")
    assert not site_storage.valid_site_ids(T, "")


def test_prune_never_touches_versions_draft_pointer_or_a_prefix_sibling_site(s3):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    others = [f"{T}/{S}/draft/old/index.html", f"{T}/s10/published/current/discography/index.html",
              f"{T}/s10/published/current.json", f"{T}/{S}/published/current.json.bak",
              f"{T}/{S}/published/currently/x.html"]
    for k in others:
        s3._c.put_object(Bucket=BUCKET, Key=k, Body=b"x")
    publish(st, "index.html", at="t2")
    have = keys(s3)
    assert set(others) <= have
    assert {f"{PUB}v1/{p}" for p in V1} <= have
    assert f"{PUB}current.json" in have and pointer(s3)["version"] == 2


def test_rollback_prunes_to_the_target_versions_manifest(s3):
    st = S3SiteStorageAdapter(s3)
    publish(st, "index.html", at="t1")
    publish(st, "index.html", "new-page/index.html", at="t2")
    out = st.rollback(T, S, 1, now="t3")
    assert out["prune_status"] == PRUNE_OK and out["pruned"] == 1
    assert keys(s3, CUR) == {f"{CUR}index.html"}
    assert f"{PUB}v2/new-page/index.html" in keys(s3)
    assert pointer(s3) == {"version": 1, "published_at": "t1", "manifest": "v1/manifest.json"}


def test_missing_index_html_is_refused_and_deletes_nothing(s3, caplog):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    s3.calls.clear()
    with caplog.at_level(logging.ERROR, logger="site_storage"):
        out = publish(st, "about/index.html", at="t2")
    assert out["prune_status"] == PRUNE_REFUSED and out["pruned"] == 0
    assert "delete_objects" not in s3.calls
    assert {f"{CUR}{p}" for p in V1} <= keys(s3, CUR)
    assert any('"status":"refused"' in r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)


def test_invalid_ids_are_refused(s3):
    st = S3SiteStorageAdapter(s3)
    assert st._prune_current("Acme", S, {"index.html"}, 1, "t")["prune_status"] == PRUNE_REFUSED
    assert st._prune_current(T, "s/1", {"index.html"}, 1, "t")["prune_status"] == PRUNE_REFUSED
    assert "list_objects_v2" not in s3.calls


def test_odd_keys_are_skipped_reported_and_do_not_abort(s3, caplog):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    odd = f"{CUR}a/../../../v1/index.html"
    s3._c.put_object(Bucket=BUCKET, Key=odd, Body=b"x")
    with caplog.at_level(logging.INFO, logger="site_storage"):
        out = publish(st, "index.html", at="t2")
    assert out["prune_status"] == PRUNE_OK and out["pruned"] == 3
    assert odd in keys(s3)
    line = next(json.loads(r.getMessage().split(" ", 1)[1]) for r in caplog.records
                if r.getMessage().startswith("site_prune "))
    assert line["skipped_keys"] == [odd] and line["count"] == 3


def test_classify_handles_odd_keys_explicitly():
    orphans, odd = classify_current_keys(CUR, [CUR, f"{T}/x/other", f"{CUR}a/../b", f"{CUR}gone.html",
                                               f"{CUR}index.html"], {"index.html"})
    assert orphans == [f"{CUR}gone.html"]
    assert odd == [CUR, f"{T}/x/other", f"{CUR}a/../b"]


def test_structured_log_lists_every_pruned_key(s3, caplog):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    with caplog.at_level(logging.INFO, logger="site_storage"):
        publish(st, "index.html", at="t2")
    lines = [json.loads(r.getMessage().split(" ", 1)[1]) for r in caplog.records
             if r.getMessage().startswith("site_prune ")]
    assert len(lines) == 1
    assert lines[0] | {} == {**lines[0], "event": "site_prune", "tenant": T, "site": S, "version": 2,
                             "status": "ok", "count": 3}
    assert sorted(lines[0]["keys"]) == sorted(f"{CUR}{p}" for p in V1 if p != "index.html")


@pytest.mark.parametrize("action", ["publish", "rollback"])
def test_a_prune_that_deletes_logs_at_warning_without_raising_the_log_level(s3, caplog, action):
    """Prod runs the API's root logger at WARNING: the restore record must get through it untouched
    (no caplog.at_level / setLevel here, unlike the tests above)."""
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    if action == "rollback":
        publish(st, *V1, "extra/index.html", at="t2")
        caplog.clear()
        st.rollback(T, S, 1, now="t3")
    else:
        caplog.clear()
        publish(st, "index.html", at="t2")
    [(level, line)] = prune_lines(caplog)
    assert level == logging.WARNING
    assert line["status"] == "ok" and line["count"] == len(line["keys"]) > 0


def test_a_failed_delete_logs_at_error(s3, caplog):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    s3.delete_errors = [{"Key": f"{CUR}style.css", "Code": "AccessDenied", "Message": "no"}]
    caplog.clear()
    publish(st, "index.html", at="t2")
    [(level, line)] = prune_lines(caplog)
    assert level == logging.ERROR and line["failed_keys"] == [f"{CUR}style.css"]


def test_a_no_op_prune_stays_at_info(s3, caplog):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    with caplog.at_level(logging.INFO, logger="site_storage"):
        caplog.clear()
        publish(st, *V1, at="t2")
    [(level, line)] = prune_lines(caplog)
    assert level == logging.INFO and line["count"] == 0 and line["keys"] == []


def test_delete_errors_are_failed_and_publish_still_succeeds(s3):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    s3.delete_errors = [{"Key": f"{CUR}style.css", "Code": "AccessDenied", "Message": "no"}]
    out = publish(st, "index.html", at="t2")
    assert out["version"] == 2 and out["prune_status"] == PRUNE_FAILED
    assert out["prune_failed"] == 1 and out["pruned"] == 2
    assert pointer(s3)["version"] == 2


@pytest.mark.parametrize("method", ["list_objects_v2", "delete_objects"])
def test_list_or_delete_exception_is_failed_not_raised(s3, method):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    s3.fail[method] = lambda k, n: method == "delete_objects" or k.get("Prefix") == CUR
    out = publish(st, "index.html", at="t2")
    assert out["version"] == 2 and out["prune_status"] == PRUNE_FAILED
    if method == "delete_objects":
        assert out["prune_failed"] == 3 and out["pruned"] == 0


@pytest.mark.parametrize("version,published_at", [(9, "t9"), (1, "t1-republished")],
                         ids=["version-changed", "published_at-changed-same-version"])
def test_current_json_changed_by_someone_else_is_superseded(s3, version, published_at):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    st._put_json(f"{PUB}current.json",
                 {"version": version, "published_at": published_at, "manifest": f"v{version}/manifest.json"})
    s3.calls.clear()
    out = st._prune_current(T, S, {"index.html"}, 1, "t1")
    assert out["prune_status"] == PRUNE_SUPERSEDED and "delete_objects" not in s3.calls


def test_lost_lease_check_is_superseded(s3):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    s3.calls.clear()
    out = publish(st, "index.html", at="t2", lease_check=lambda: False)
    assert out["prune_status"] == PRUNE_SUPERSEDED and "delete_objects" not in s3.calls
    assert out["version"] == 2


def test_in_memory_adapter_prunes_the_same_way():
    st = InMemorySiteStorage()
    publish(st, *V1, at="t1")
    out = publish(st, "index.html", "posts/new-slug/index.html", at="t2")
    assert out["pruned"] == 3
    assert {k for k in st.objects if k.startswith(CUR)} == {f"{CUR}index.html", f"{CUR}posts/new-slug/index.html"}
    assert f"{PUB}v1/discography/index.html" in st.objects
    rb = st.rollback(T, S, 1, now="t3")
    assert rb["pruned"] == 1 and {k for k in st.objects if k.startswith(CUR)} == {f"{CUR}{p}" for p in V1}


# --- publish_handler: lease, site row, KVS --------------------------------------------------

def _seed(table):
    """A legacy-only site: SITE#{id} with no SITE_META# row (the acquire backfills it)."""
    item = {"pk": f"TENANT#{T}", "sk": f"SITE#{S}", "id": S, "name": "Acme", "slug": "acme-band",
            "template_id": "musician-band"}
    table.put_item(Item=item)
    return item


def _publish_site(table, storage, site_item):
    return publish_handler._publish_site(table, None, T, S, site_item, {"slug": "musician-band"}, "/media/", {},
                                         storage=storage)


def _row(table, sk=f"SITE#{S}"):
    return table.get_item(Key={"pk": f"TENANT#{T}", "sk": sk}, ConsistentRead=True).get("Item")


LEASE_SK = f"SITELEASE#{S}#publish"


def _lease(table):
    """JIN-520: the publish lease item, or None."""
    return _row(table, LEASE_SK)


def test_failed_prune_still_updates_site_row_and_kvs(dynamodb_table, monkeypatch):
    storage = InMemorySiteStorage()
    site = _seed(dynamodb_table)
    _publish_site(dynamodb_table, storage, site)
    storage.objects[f"{CUR}stale/index.html"] = (b"x", "text/html", None)
    monkeypatch.setattr(storage, "_delete_keys", lambda ks: list(ks))  # every delete reported failed
    monkeypatch.setattr(publish_handler, "_now", lambda: "2026-12-25T12:00:00+00:00")
    out = _publish_site(dynamodb_table, storage, site)
    assert out["prune_status"] == PRUNE_FAILED and out["prune_failed"] == 1
    row = _row(dynamodb_table)
    assert int(row["published_version"]) == 2 and row["published_at"] == "2026-12-25T12:00:00+00:00"
    assert len(storage.host_mappings) == 2
    assert _lease(dynamodb_table) is None  # released
    assert "publish_token" not in row and "publishing_until" not in row  # never on the site row


def test_publish_and_rollback_get_409_while_the_lease_is_held(dynamodb_table):
    storage = InMemorySiteStorage()
    site = _seed(dynamodb_table)
    _publish_site(dynamodb_table, storage, site)
    store = DynamoDBTenantStore(dynamodb_table)
    status, token = store.acquire_site_publish_lease(T, S, int(time.time()))
    assert status == LEASED
    before = dict(storage.objects)
    with pytest.raises(HttpError) as e:
        _publish_site(dynamodb_table, storage, site)
    assert e.value.status == 409
    with pytest.raises(HttpError) as e:
        publish_handler._rollback_site(dynamodb_table, None, T, S, 1, storage=storage)
    assert e.value.status == 409
    assert storage.objects == before  # nothing written
    assert store.holds_site_publish_lease(T, S, token)  # the holder's lease is untouched


def test_rollback_route_returns_409_on_contention(api):  # noqa: F811
    site_id = create_site(api)
    store = DynamoDBTenantStore(api.table)
    assert store.acquire_site_publish_lease(T, site_id, int(time.time()))[0] == LEASED
    code, body = call("POST", f"/api/tenant/sites/{site_id}/rollback", owner(api), query={"version": "1"})
    assert code == 409 and body["error"] == publish_handler.PUBLISH_BUSY


def test_publish_lease_does_not_block_uploads_or_touch_the_delete_lease(dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    _seed(dynamodb_table)
    now = int(time.time())
    status, token = store.acquire_site_publish_lease(T, S, now)
    assert status == LEASED
    for sk in (f"SITE#{S}", f"SITE_META#{S}"):
        row = _row(dynamodb_table, sk)
        assert not {"deleting_until", "delete_token", "publishing_until", "publish_token"} & set(row)
    # JIN-520: its own item, exactly these attributes (no GSI keys, no TTL)
    assert _lease(dynamodb_table) == {"pk": f"TENANT#{T}", "sk": LEASE_SK, "site_id": S,
                                      "publishing_until": now + SITE_PUBLISH_LEASE_S, "publish_token": token}
    assert store.acquire_site_delete_lease(T, S, now)[0] == LEASED  # independent leases


def test_stale_lease_is_taken_over_and_old_holder_loses_it(dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    _seed(dynamodb_table)
    now = int(time.time())
    _, old = store.acquire_site_publish_lease(T, S, now - SITE_PUBLISH_LEASE_S - 1)  # until = now - 1
    assert store.holds_site_publish_lease(T, S, old)
    assert store.acquire_site_publish_lease(T, S, now)[0] == LEASED  # expired: taken over
    assert not store.holds_site_publish_lease(T, S, old)
    assert store.acquire_site_publish_lease(T, S, now + 1)[0] == LEASE_HELD
    store.release_site_publish_lease(T, S, old)  # a stale release never drops the new holder
    assert _lease(dynamodb_table)["publish_token"] not in (None, old)


def test_publish_that_lost_its_lease_prunes_nothing(dynamodb_table, monkeypatch):
    storage = InMemorySiteStorage()
    site = _seed(dynamodb_table)
    _publish_site(dynamodb_table, storage, site)
    storage.objects[f"{CUR}stale/index.html"] = (b"x", "text/html", None)
    store_cls = DynamoDBTenantStore
    monkeypatch.setattr(store_cls, "holds_site_publish_lease", lambda self, t, s, tok: False)
    out = _publish_site(dynamodb_table, storage, site)
    assert out["prune_status"] == PRUNE_SUPERSEDED
    assert f"{CUR}stale/index.html" in storage.objects
    assert int(_row(dynamodb_table)["published_version"]) == 2


def test_lease_released_when_the_publish_raises(dynamodb_table):
    storage = InMemorySiteStorage()
    site = _seed(dynamodb_table)

    def boom(*a, **k):
        raise RuntimeError("s3 down")
    storage.publish = boom
    with pytest.raises(RuntimeError):
        _publish_site(dynamodb_table, storage, site)
    assert _lease(dynamodb_table) is None


def test_missing_site_is_404_and_writes_nothing(dynamodb_table):
    storage = InMemorySiteStorage()
    with pytest.raises(HttpError) as e:
        publish_handler._rollback_site(dynamodb_table, None, T, "nope", 1, storage=storage)
    assert e.value.status == 404 and storage.objects == {}
    assert _row(dynamodb_table, "SITELEASE#nope#publish") is None


def test_deleted_site_publish_and_rollback_are_404(dynamodb_table):
    storage = InMemorySiteStorage()
    site = _seed(dynamodb_table)
    _publish_site(dynamodb_table, storage, site)
    store = DynamoDBTenantStore(dynamodb_table)
    store.delete_site_cascade(T, S)
    before = dict(storage.objects)
    with pytest.raises(HttpError) as e:
        _publish_site(dynamodb_table, storage, site)  # a request that loaded the site before the delete
    assert e.value.status == 404
    with pytest.raises(HttpError) as e:
        publish_handler._rollback_site(dynamodb_table, None, T, S, 1, storage=storage)
    assert e.value.status == 404
    assert storage.objects == before and _lease(dynamodb_table) is None


def test_in_memory_tenant_store_publish_lease():
    store = InMemoryTenantStore()
    store.put_site(T, {"id": S, "name": "x", "slug": "x"})
    status, tok = store.acquire_site_publish_lease(T, S, 1000)
    assert status == LEASED and store.holds_site_publish_lease(T, S, tok)
    assert store.acquire_site_publish_lease(T, S, 1001)[0] == LEASE_HELD
    store.release_site_publish_lease(T, S, tok)
    assert not store.holds_site_publish_lease(T, S, tok)
    assert store.acquire_site_publish_lease(T, S, 1002)[0] == LEASED


# --- JIN-520: the lease on its own item, on both stores ---------------------------------------

@pytest.fixture(params=["dynamodb", "memory"])
def lstore(request):
    if request.param == "memory":
        return InMemoryTenantStore()
    return DynamoDBTenantStore(request.getfixturevalue("dynamodb_table"))


def _raw(store, sk):
    """The stored item (strongly consistent), or None."""
    return store._get(f"TENANT#{T}", sk, consistent=True)


def _set_attrs(store, sk, **attrs):
    """Write attributes straight onto an existing row (what the previous release's lease did)."""
    if isinstance(store, InMemoryTenantStore):
        store.items[(f"TENANT#{T}", sk)].update(attrs)
    else:
        store.table.update_item(Key={"pk": f"TENANT#{T}", "sk": sk},
                                UpdateExpression="SET " + ", ".join(f"{k} = :{k}" for k in attrs),
                                ExpressionAttributeValues={f":{k}": v for k, v in attrs.items()})


def _new_site(store):
    store.put_site(T, {"id": S, "name": "Acme", "slug": "acme-band", "template_id": "musician-band"})


def _legacy_only_site(store):
    store._put({"pk": f"TENANT#{T}", "sk": f"SITE#{S}", "id": S, "name": "Acme", "slug": "acme-band"})


def test_concurrent_put_site_does_not_drop_the_lease(lstore):
    _new_site(lstore)
    now = int(time.time())
    status, a = lstore.acquire_site_publish_lease(T, S, now)
    assert status == LEASED
    snapshot = lstore.get_site(T, S)  # a settings save that read the site while A holds the lease
    lstore.put_site(T, snapshot)
    assert lstore.holds_site_publish_lease(T, S, a)
    assert lstore.acquire_site_publish_lease(T, S, now + 1)[0] == LEASE_HELD


def test_concurrent_put_site_does_not_restore_the_lease(lstore):
    _new_site(lstore)
    now = int(time.time())
    _, a = lstore.acquire_site_publish_lease(T, S, now)
    snapshot = lstore.get_site(T, S)  # read while A holds the lease
    lstore.release_site_publish_lease(T, S, a)
    lstore.put_site(T, snapshot)  # ...written back after A released
    status, b = lstore.acquire_site_publish_lease(T, S, now + 1)
    assert status == LEASED and lstore.holds_site_publish_lease(T, S, b)


def test_put_site_strips_an_expired_lease_from_a_snapshot(lstore):
    _new_site(lstore)
    now = int(time.time())
    snapshot = {**lstore.get_site(T, S), "publishing_until": now - 1, "publish_token": "stale"}
    out = lstore.put_site(T, snapshot)
    assert "publishing_until" not in out and "publish_token" not in out
    for sk in (f"SITE_META#{S}", f"SITE#{S}"):
        row = _raw(lstore, sk)
        assert row["name"] == "Acme" and "publishing_until" not in row and "publish_token" not in row
    assert lstore.acquire_site_publish_lease(T, S, now)[0] == LEASED


def test_put_site_keeps_a_live_legacy_lease_for_the_compat_release(lstore):
    """JIN-520 compat (Codex P2 on #196): a snapshot carrying a previous-release publish's live on-row
    lease keeps it, so a new publish cannot start while that publish is still writing. It blocks only
    until its own publishing_until; afterwards the next write scrubs it."""
    _new_site(lstore)
    now = int(time.time())
    snapshot = {**lstore.get_site(T, S), "publishing_until": now + 60, "publish_token": "old"}
    lstore.put_site(T, snapshot)
    for sk in (f"SITE_META#{S}", f"SITE#{S}"):
        assert int(_raw(lstore, sk)["publishing_until"]) == now + 60  # never extended
    assert lstore.acquire_site_publish_lease(T, S, now) == (LEASE_HELD, None)
    assert lstore.acquire_site_publish_lease(T, S, now + 60)[0] == LEASED  # expired: free


def test_put_site_scrubs_a_legacy_on_row_lease(lstore):
    """A get_site snapshot of a row still carrying the previous release's lease writes it back without it."""
    _new_site(lstore)
    now = int(time.time())
    _set_attrs(lstore, f"SITE_META#{S}", publishing_until=now - 1, publish_token="old")
    lstore.put_site(T, lstore.get_site(T, S))
    assert "publish_token" not in _raw(lstore, f"SITE_META#{S}")


@pytest.mark.parametrize("row", ["SITE_META", "SITE"])
def test_compat_live_lease_on_a_site_row_is_held_until_it_expires(lstore, row):
    """JIN-520 compat: the previous release's lease, on either site row, still blocks for one release."""
    _new_site(lstore)
    now = int(time.time())
    _set_attrs(lstore, f"{row}#{S}", publishing_until=now + 60, publish_token="old")
    assert lstore.acquire_site_publish_lease(T, S, now) == (LEASE_HELD, None)
    assert _raw(lstore, LEASE_SK) is None  # nothing written
    status, tok = lstore.acquire_site_publish_lease(T, S, now + 60)  # expired (until <= now)
    assert status == LEASED and lstore.holds_site_publish_lease(T, S, tok)


def test_legacy_check_passes_when_the_site_row_is_absent(lstore):
    _new_site(lstore)
    lstore._delete(f"TENANT#{T}", f"SITE#{S}")  # SITE_META# only
    assert lstore.acquire_site_publish_lease(T, S, int(time.time()))[0] == LEASED


def test_compat_live_lease_on_a_legacy_only_site(lstore):
    _legacy_only_site(lstore)
    now = int(time.time())
    _set_attrs(lstore, f"SITE#{S}", publishing_until=now + 60, publish_token="old")
    assert lstore.acquire_site_publish_lease(T, S, now) == (LEASE_HELD, None)
    meta = _raw(lstore, f"SITE_META#{S}")  # backfilled; the live legacy lease is kept (compat)
    assert meta is not None and int(meta["publishing_until"]) == now + 60
    assert lstore.acquire_site_publish_lease(T, S, now + 61)[0] == LEASED


def test_legacy_only_site_can_be_leased_and_a_stale_token_never_passes(lstore):
    """Replaces JIN-507's legacy-row test: A leases a legacy-only site (backfill, then lease); A's lease
    expires and B takes it over; A's token never passes again, and A's release leaves B's lease alone."""
    _legacy_only_site(lstore)
    now = int(time.time())
    status, a = lstore.acquire_site_publish_lease(T, S, now - SITE_PUBLISH_LEASE_S - 1)
    assert status == LEASED and _raw(lstore, f"SITE_META#{S}") is not None  # backfilled
    assert lstore.holds_site_publish_lease(T, S, a)
    status, b = lstore.acquire_site_publish_lease(T, S, now)
    assert status == LEASED
    assert not lstore.holds_site_publish_lease(T, S, a) and lstore.holds_site_publish_lease(T, S, b)
    lstore.release_site_publish_lease(T, S, a)
    assert lstore.holds_site_publish_lease(T, S, b)
    for sk in (f"SITE#{S}", f"SITE_META#{S}"):
        assert "publish_token" not in _raw(lstore, sk)


def test_delete_site_cascade_removes_the_lease_item(lstore):
    _new_site(lstore)
    now = int(time.time())
    _, tok = lstore.acquire_site_publish_lease(T, S, now)
    lstore.delete_site_cascade(T, S)
    assert _raw(lstore, LEASE_SK) is None and not lstore.holds_site_publish_lease(T, S, tok)
    assert lstore.acquire_site_publish_lease(T, S, now + 1) == (SITE_MISSING, None)
    assert lstore.acquire_site_publish_lease(T, "nope", now) == (SITE_MISSING, None)
    lstore.release_site_publish_lease(T, S, tok)  # a release after the delete is a no-op


def test_missing_site_with_a_leftover_live_lease_item_is_site_missing(lstore):
    """The SITE_META# check outranks the lease item's: a gone site is 404, not 409."""
    now = int(time.time())
    lstore._put({"pk": f"TENANT#{T}", "sk": LEASE_SK, "site_id": S, "publishing_until": now + 60,
                 "publish_token": "orphan"})
    assert lstore.acquire_site_publish_lease(T, S, now) == (SITE_MISSING, None)


def test_lease_item_is_invisible_to_site_and_content_reads(lstore):
    _new_site(lstore)
    lstore.put_content(T, S, "PAGE", {"path": "_home", "title": "Home"})
    lstore.acquire_site_publish_lease(T, S, int(time.time()))
    assert [s["id"] for s in lstore.list_sites(T)] == [S]
    assert [p["path"] for p in lstore.list_content(T, S, "PAGE")] == ["_home"]
    lstore.delete_site_cascade(T, S)
    assert lstore.list_sites(T) == [] and _raw(lstore, LEASE_SK) is None


def test_list_sites_legacy_backfill_ignores_the_lease_item(lstore):
    _legacy_only_site(lstore)  # no MIGRATION#SITE_META marker: list_sites reads the SITE# range
    _set_attrs(lstore, f"SITE#{S}", publishing_until=1, publish_token="old")
    lstore._put({"pk": f"TENANT#{T}", "sk": LEASE_SK, "site_id": S, "publishing_until": 1, "publish_token": "x"})
    assert [s["id"] for s in lstore.list_sites(T)] == [S]
    assert "publish_token" not in _raw(lstore, f"SITE_META#{S}")  # no lease copy on the backfill


def _cancelled(*codes):
    return ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                        "CancellationReasons": [{"Code": c} for c in codes]}, "TransactWriteItems")


@pytest.mark.parametrize("codes,expected", [
    (["ConditionalCheckFailed", "None", "None"], "site_check"),
    (["ConditionalCheckFailed", "None", "ConditionalCheckFailed"], "site_check"),  # site check outranks
    (["None", "ConditionalCheckFailed", "None"], LEASE_HELD),
    (["None", "None", "ConditionalCheckFailed"], LEASE_HELD),
    (["None", "ConditionalCheckFailed", "ConditionalCheckFailed"], LEASE_HELD),
    (["TransactionConflict", "None", "None"], "conflict"),
    (["None", "None", "TransactionConflict"], "conflict"),
    (["None", "None", "ValidationError"], None),
])
def test_classify_publish_lease_cancellation(codes, expected):
    assert tenant_store.classify_publish_lease_cancellation(codes) == expected


def test_acquire_retries_a_transaction_conflict_with_a_fresh_token(dynamodb_table, monkeypatch):
    """upload-url holds SITE_META# in its reserve transaction: the acquire retries, never 409s."""
    store = DynamoDBTenantStore(dynamodb_table)
    _new_site(store)
    client = store.table.meta.client
    real, tokens = client.transact_write_items, []

    def flaky(**kw):
        tokens.append(kw["ClientRequestToken"])
        if len(tokens) <= 2:
            raise _cancelled("TransactionConflict", "None", "None")
        return real(**kw)
    monkeypatch.setattr(client, "transact_write_items", flaky)
    monkeypatch.setattr(tenant_store, "_sleep", lambda s: None)
    status, tok = store.acquire_site_publish_lease(T, S, int(time.time()))
    assert status == LEASED and store.holds_site_publish_lease(T, S, tok)
    assert len(tokens) == 3 and len(set(tokens)) == 3


def test_acquire_raises_storage_busy_when_the_conflict_persists(dynamodb_table, monkeypatch):
    store = DynamoDBTenantStore(dynamodb_table)
    _new_site(store)
    client = store.table.meta.client

    def always(**kw):
        raise _cancelled("TransactionConflict", "None", "None")
    monkeypatch.setattr(client, "transact_write_items", always)
    monkeypatch.setattr(tenant_store, "_sleep", lambda s: None)
    with pytest.raises(StorageBusyError):
        store.acquire_site_publish_lease(T, S, int(time.time()))


# --- scripts ----------------------------------------------------------------------------------

READS = {"list_objects_v2", "get_object", "get_paginator", "head_object"}


def test_orphan_script_reports_orphans_with_reads_only(s3, capsys):
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    s3._c.put_object(Bucket=BUCKET, Key=f"{CUR}gone/index.html", Body=b"12345")
    # A site with no manifest and one with an empty file list: skipped, never all-orphans.
    s3._c.put_object(Bucket=BUCKET, Key=f"{T}/s2/published/current.json", Body=b'{"version": 3}')
    s3._c.put_object(Bucket=BUCKET, Key=f"{T}/s2/published/current/index.html", Body=b"x")
    s3._c.put_object(Bucket=BUCKET, Key="other/s3/published/current.json", Body=b'{"version": 1}')
    s3._c.put_object(Bucket=BUCKET, Key="other/s3/published/v1/manifest.json", Body=b'{"files": []}')
    s3._c.put_object(Bucket=BUCKET, Key="other/default/index.html", Body=b"x")  # legacy copy: not a site
    mod = _load("prune_published_orphans")
    s3.calls.clear()
    rep = mod.report(mod.ReadOnlyS3(s3), BUCKET)
    assert set(s3.calls) <= READS
    by = {(r["tenant"], r["site"]): r for r in rep["sites"]}
    assert set(by) == {(T, S), (T, "s2"), ("other", "s3")}
    assert [o["key"] for o in by[(T, S)]["orphans"]] == [f"{CUR}gone/index.html"]
    assert by[(T, S)]["orphans"][0]["size"] == 5 and by[(T, S)]["orphans"][0]["last_modified"]
    assert by[(T, "s2")]["skipped"] and by[(T, "s2")]["orphans"] == []
    assert by[("other", "s3")]["skipped"] and by[("other", "s3")]["orphans"] == []
    assert rep["totals"] | {} == {**rep["totals"], "sites": 3, "orphans": 1, "orphan_bytes": 5, "sites_skipped": 2}

    mod.print_text(rep)
    assert f"{CUR}gone/index.html" in capsys.readouterr().out


def test_orphan_script_main_json_and_refuses_writes(s3, monkeypatch, capsys):
    mod = _load("prune_published_orphans")
    monkeypatch.setattr(mod.boto3, "client", lambda *a, **k: s3)
    assert mod.main(["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["totals"]["sites"] == 0
    ro = mod.ReadOnlyS3(s3)
    for name in ("put_object", "delete_objects", "copy_object", "delete_object"):
        with pytest.raises(PermissionError):
            getattr(ro, name)
    assert set(s3.calls) <= READS


def test_republish_dry_run_lists_would_prune_keys_and_writes_nothing(dynamodb_table, s3, monkeypatch, capsys):
    mod = _load("republish_all_sites")
    store = DynamoDBTenantStore(dynamodb_table)
    store.put_tenant(T, {"tier": "FREE"})
    site = store.put_site(T, {"id": S, "name": "S", "slug": "s", "status": "published", "template_id": "t1"})
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    monkeypatch.setattr(publish_handler, "_compile_inputs", lambda *a: ({"slug": "t1"}, {}, "/media/"))
    monkeypatch.setattr(publish_handler, "_compile_live",
                        lambda *a: (None, bundle("index.html", "style.css")))
    monkeypatch.setattr(mod.boto3, "resource", lambda *a, **k: type("R", (), {"Table": lambda self, n: dynamodb_table})())
    monkeypatch.setattr(mod.boto3, "client", lambda *a, **k: s3)
    s3.calls.clear()
    [res] = mod.republish("9host-main", "us-east-1", T, dry_run=True)
    assert set(s3.calls) <= READS
    assert sorted(res["would_prune"]) == [f"{CUR}discography/index.html", f"{CUR}posts/old-slug/index.html"]
    out = capsys.readouterr().out
    assert f"- {CUR}discography/index.html" in out and "would prune 2" in out and "go-ahead" in out
    assert site["id"] == S


def test_republish_dry_run_s3_list_failure_is_preview_unavailable_not_fail(dynamodb_table, s3, monkeypatch, capsys):
    mod = _load("republish_all_sites")
    store = DynamoDBTenantStore(dynamodb_table)
    store.put_tenant(T, {"tier": "FREE"})
    store.put_site(T, {"id": S, "name": "S", "slug": "s", "status": "published", "template_id": "t1"})
    monkeypatch.setattr(publish_handler, "_compile_inputs", lambda *a: ({"slug": "t1"}, {}, "/media/"))
    monkeypatch.setattr(publish_handler, "_compile_live", lambda *a: (None, bundle("index.html")))
    monkeypatch.setattr(mod.boto3, "resource", lambda *a, **k: type("R", (), {"Table": lambda self, n: dynamodb_table})())
    monkeypatch.setattr(mod.boto3, "client", lambda *a, **k: s3)
    s3.fail["list_objects_v2"] = lambda k, n: True  # e.g. no s3:ListBucket
    [res] = mod.republish("9host-main", "us-east-1", T, dry_run=True)
    assert res["status"] == "ok" and res["would_prune"] is None and "prune_preview_error" in res
    out = capsys.readouterr().out
    assert "FAIL" not in out and "prune preview unavailable" in out
    assert "1 compiled, 0 failed or skipped" in out and "Prune preview unavailable for 1 site(s)" in out


def test_republish_apply_prints_prune_status(dynamodb_table, monkeypatch, capsys):
    mod = _load("republish_all_sites")
    store = DynamoDBTenantStore(dynamodb_table)
    store.put_tenant(T, {"tier": "FREE"})
    store.put_site(T, {"id": S, "name": "S", "slug": "s", "status": "published", "template_id": "t1"})
    monkeypatch.setattr(publish_handler, "_compile_inputs", lambda *a: ({"slug": "t1"}, {}, "/media/"))
    monkeypatch.setattr(publish_handler, "_publish_site", lambda *a, **k: {
        "version": 4, "files_count": 2, "prune_status": "ok", "pruned": 3, "prune_failed": 0})
    monkeypatch.setattr(mod.boto3, "resource", lambda *a, **k: type("R", (), {"Table": lambda self, n: dynamodb_table})())
    monkeypatch.setattr(mod.boto3, "client", lambda *a, **k: object())
    [res] = mod.republish("9host-main", "us-east-1", T, dry_run=False)
    assert res["prune_status"] == "ok" and res["pruned"] == 3
    assert "prune ok (3 pruned, 0 failed)" in capsys.readouterr().out


def test_site_storage_never_calls_a_storage_release_on_prune(s3, monkeypatch):
    """The storage counter covers 9host-media only: pruning 9host-sites must not release bytes."""
    calls = []
    monkeypatch.setattr(site_storage.S3SiteStorageAdapter, "_delete_prefix",
                        lambda *a, **k: calls.append(a) or 0)
    st = S3SiteStorageAdapter(s3)
    publish(st, *V1, at="t1")
    publish(st, "index.html", at="t2")
    assert calls == []
