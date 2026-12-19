"""
JIN-288 Part B: api/storage_reconcile.py + scripts/reconcile_storage_bytes.py against moto DynamoDB
and a versioned moto 9host-media bucket. The dry run is read-only (only Query / GetItem /
ListObjectsV2, plus STS GetCallerIdentity in the CLI); --apply writes exactly an approved report's
values, or skips with a reason.
"""

import hashlib
import importlib.util
import json
import os
import time
from datetime import datetime, timedelta, timezone

import boto3
import botocore.client
import pytest

import storage_reconcile as sr
from tenant_store import BY_ENTITY_MIGRATION_SK, DynamoDBTenantStore
from tier_config import storage_quota_bytes

MEDIA = "9host-media"
ACCOUNT = "123456789012"  # moto's account
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def env(dynamodb_table):
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket=MEDIA)
    s3.put_bucket_versioning(Bucket=MEDIA, VersioningConfiguration={"Status": "Enabled"})
    store = DynamoDBTenantStore(dynamodb_table)
    store._put({"pk": "TENANT#_platform", "sk": BY_ENTITY_MIGRATION_SK})
    return type("Env", (), {"table": dynamodb_table, "s3": s3, "store": store})


def tenant(env, slug, counter=None, tier="FREE"):
    attrs = {"name": slug, "tier": tier}
    if counter is not None:
        attrs["storage_used_bytes"] = counter
    env.store.put_tenant(slug, attrs)


def site(env, slug, site_id, logo=None):
    body = {"id": site_id, "name": site_id, "slug": f"{slug}-{site_id}"}
    if logo:
        body["branding"] = {"logo_s3_key": logo}
    env.store.put_site(slug, body)


def media(env, slug, site_id, key, size, row=True):
    env.s3.put_object(Bucket=MEDIA, Key=key, Body=b"x" * size)
    if row:
        env.store.put_content(slug, site_id, "MEDIA", {"s3_key": key, "size_bytes": size})


def report(env, **kw):
    kw.setdefault("now", NOW)
    return sr.build_report(env.store, env.s3, bucket=MEDIA, table_name=env.table.name, account_id=ACCOUNT, **kw)


def rows(rep):
    return {r["tenant"]: r for r in rep["rows"]}


def counter(env, slug):
    item = env.table.get_item(Key={"pk": f"TENANT#{slug}", "sk": "TENANT"}, ConsistentRead=True).get("Item")
    if item is None:
        return "gone"
    v = item.get("storage_used_bytes")
    return None if v is None else int(v)


# ---------------------------------------------------------------------------
# Dry run: totals and classification
# ---------------------------------------------------------------------------


def test_totals_two_tenants_two_sites_paginated(env):
    tenant(env, "acme", counter=5000, tier="PRO")
    tenant(env, "zeta", counter=100)
    for slug in ("acme", "zeta"):
        for sid in ("s1", "s2"):
            site(env, slug, sid)
            for i in range(3):
                media(env, slug, sid, f"{slug}/{sid}/f{i}.jpg", 10 * (i + 1))  # 60 B per site
    rep = report(env, page_size=2)
    got = rows(rep)
    assert set(got) == {"acme", "zeta"}
    a, z = got["acme"], got["zeta"]
    assert (a["actual"], a["object_count"], a["counter"], a["drift"], a["direction"]) == (120, 6, 5000, 4880, "lower")
    assert (z["actual"], z["counter"], z["drift"], z["direction"]) == (120, 100, -20, "raise")
    assert a["tier"] == "PRO" and a["quota"] == storage_quota_bytes("PRO")
    assert a["over_quota_after"] is False and a["pct_after"] == round(120 * 100 / a["quota"], 1)
    assert a["newest_object_at"] is not None
    assert set(sr.ROW_FIELDS) <= set(a)
    assert rep["totals"]["actual"] == 240 and rep["totals"]["counter"] == 5100 and rep["totals"]["drift"] == 4860
    assert rep["tenantless_prefixes"] == [] and rep["warnings"] == []
    json.dumps(rep)  # serialisable as-is


def test_only_current_versions_count(env):
    tenant(env, "acme", counter=0)
    site(env, "acme", "s1")
    media(env, "acme", "s1", "acme/s1/a.jpg", 500)
    media(env, "acme", "s1", "acme/s1/a.jpg", 70)  # overwrite: the 500 B version is noncurrent
    media(env, "acme", "s1", "acme/s1/b.jpg", 300)
    env.s3.delete_object(Bucket=MEDIA, Key="acme/s1/b.jpg")  # delete marker
    r = rows(report(env))["acme"]
    assert (r["actual"], r["object_count"]) == (70, 1)


def test_unmigrated_legacy_site_counts_and_is_not_backfilled(env):
    tenant(env, "acme", counter=10)
    env.table.put_item(Item={"pk": "TENANT#acme", "sk": "SITE#old1", "name": "Old", "slug": "old",
                             "branding": {"logo_s3_key": "acme/old1/logo.png"}})
    media(env, "acme", "old1", "acme/old1/logo.png", 40, row=False)
    r = rows(report(env))["acme"]
    assert (r["actual"], r["orphan_bytes"], r["unreferenced_bytes"]) == (40, 0, 0)
    assert "Item" not in env.table.get_item(Key={"pk": "TENANT#acme", "sk": "SITE_META#old1"})
    assert "Item" not in env.table.get_item(Key={"pk": "TENANT#acme", "sk": "MIGRATION#SITE_META"})


def test_tenant_with_no_sites(env):
    tenant(env, "empty", counter=900)
    tenant(env, "blank")  # no counter attribute, nothing stored
    got = rows(report(env))
    assert (got["empty"]["actual"], got["empty"]["drift"], got["empty"]["direction"]) == (0, 900, "lower")
    assert (got["blank"]["counter"], got["blank"]["drift"], got["blank"]["direction"]) == (None, 0, "none")


def test_prefix_isolation_acme_vs_acme_2(env):
    tenant(env, "acme", counter=0)
    tenant(env, "acme-2", counter=0)
    site(env, "acme", "s1")
    site(env, "acme-2", "s1")
    media(env, "acme", "s1", "acme/s1/a.jpg", 11)
    media(env, "acme-2", "s1", "acme-2/s1/a.jpg", 22)
    got = rows(report(env, tenants=["acme"]))
    assert list(got) == ["acme"] and got["acme"]["actual"] == 11
    assert rows(report(env))["acme-2"]["actual"] == 22


def test_excluded_bytes_are_reported(env):
    tenant(env, "acme", counter=0)
    site(env, "acme", "s1", logo="acme/s1/logo.png")
    media(env, "acme", "s1", "acme/s1/listed.jpg", 100)
    media(env, "acme", "s1", "acme/s1/logo.png", 7, row=False)  # referenced by branding
    media(env, "acme", "s1", "acme/s1/abandoned.jpg", 30, row=False)  # no MEDIA row, no logo ref
    media(env, "acme", "gone", "acme/gone/old.jpg", 50, row=False)  # deleted site's prefix
    media(env, "acme", "s1", "acme/_fonts/v1/inter.woff2", 1000, row=False)
    media(env, "acme", "s1", "acme/loose.txt", 3, row=False)
    media(env, "acme", "s1", "acme/_tmp/x", 4, row=False)
    media(env, "ghost", "s1", "ghost/s1/x.jpg", 9, row=False)  # no tenant row
    rep = report(env)
    r = rows(rep)["acme"]
    assert (r["actual"], r["object_count"]) == (137, 3)
    assert (r["fonts_bytes"], r["orphan_bytes"], r["other_bytes"], r["unreferenced_bytes"]) == (1000, 50, 7, 30)
    assert r["orphan_site_ids"] == ["gone"]
    assert rep["tenantless_prefixes"] == ["ghost"]


def test_missing_by_entity_marker_and_unknown_tenant_warn(env):
    env.table.delete_item(Key={"pk": "TENANT#_platform", "sk": BY_ENTITY_MIGRATION_SK})
    tenant(env, "acme", counter=0)
    rep = report(env, tenants=["acme", "nope"])
    assert [r["tenant"] for r in rep["rows"]] == ["acme"]
    assert any("marker missing" in w for w in rep["warnings"]) and any("'nope'" in w for w in rep["warnings"])
    assert "Item" not in env.table.get_item(Key={"pk": "TENANT#_platform", "sk": BY_ENTITY_MIGRATION_SK})


# ---------------------------------------------------------------------------
# Read-only guarantee (recorder pattern, as in test_by_entity.py)
# ---------------------------------------------------------------------------


@pytest.fixture
def api_ops(monkeypatch):
    ops: list[str] = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, operation_name, api_params):
        ops.append(operation_name)
        return real(self, operation_name, api_params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    return ops


def _load_script():
    path = os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "reconcile_storage_bytes.py")
    spec = importlib.util.spec_from_file_location("reconcile_storage_bytes", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed_mixed(env):
    tenant(env, "acme", counter=5000)
    tenant(env, "zeta", counter=10)
    site(env, "acme", "s1", logo="acme/s1/logo.png")
    env.table.put_item(Item={"pk": "TENANT#acme", "sk": "SITE#old1", "name": "Old", "slug": "old"})
    media(env, "acme", "s1", "acme/s1/a.jpg", 100)
    media(env, "acme", "old1", "acme/old1/b.jpg", 20, row=False)
    media(env, "acme", "gone", "acme/gone/c.jpg", 5, row=False)
    media(env, "acme", "s1", "acme/_fonts/v1/f.woff2", 9, row=False)
    site(env, "zeta", "z1")
    media(env, "zeta", "z1", "zeta/z1/d.jpg", 30)
    media(env, "ghost", "x", "ghost/x/e.jpg", 1, row=False)


def reservation(env, slug, key, charged, expires_at=None, pass1_done=False):
    if expires_at is None:  # expired an hour ago (real clock: the CLI sweeps at now): pass 1 due
        expires_at = int(time.time()) - 3600
    env.table.put_item(Item={"pk": f"TENANT#{slug}", "sk": f"UPLOADRES#{key}", "s3_key": key,
                             "site_id": key.split("/")[1], "reserved_bytes": charged, "charged_bytes": charged,
                             "expires_at": expires_at, "created_at": "2027-01-15T08:00:00+00:00",
                             "pass1_done": pass1_done})


def _snapshot(table):
    return sorted(json.dumps(i, sort_keys=True, default=str) for i in table.scan()["Items"])


def test_dry_run_makes_only_read_calls(env, api_ops, tmp_path, capsys):
    _seed_mixed(env)
    reservation(env, "zeta", "zeta/z1/d.jpg", charged=50)  # JIN-297: landed 30 of 50
    reservation(env, "zeta", "zeta/z1/never.jpg", charged=8)  # abandoned
    before = _snapshot(env.table)
    api_ops.clear()
    out = tmp_path / "report.json"
    assert _load_script().main(["--table", env.table.name, "--json-out", str(out)]) == 0
    assert set(api_ops) <= {"Query", "GetItem", "ListObjectsV2", "GetCallerIdentity"}, sorted(set(api_ops))
    assert {"Query", "GetItem", "ListObjectsV2"} <= set(api_ops)
    assert _snapshot(env.table) == before

    rep = json.loads(out.read_text())
    assert (rep["account_id"], rep["table"], rep["bucket"]) == (ACCOUNT, env.table.name, MEDIA)
    assert rows(rep)["acme"]["actual"] == 120 and rows(rep)["zeta"]["direction"] == "raise"
    z, a = rows(rep)["zeta"], rows(rep)["acme"]
    assert (z["open_reservations"], z["reserved_pending_bytes"]) == (2, (50 - 30) + (8 - 0))
    assert (a["open_reservations"], a["reserved_pending_bytes"]) == (0, 0)
    assert (rep["totals"]["open_reservations"], rep["totals"]["reserved_pending_bytes"]) == (2, 28)
    text = capsys.readouterr().out
    assert "Dry run: nothing was written." in text and "ghost" in text and "TOTAL" in text
    assert "open_res" in text and "pending" in text


def test_core_dry_run_never_calls_lazy_writers(env, monkeypatch):
    _seed_mixed(env)
    for name in ("list_all_tenants", "list_sites", "get_site", "_put", "_put_if_absent", "_set_attrs_if_exists",
                 "backfill_by_entity"):
        monkeypatch.setattr(DynamoDBTenantStore, name, lambda *a, **k: pytest.fail("write path called"))
    assert len(report(env)["rows"]) == 2


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------


def apply(env, rep, now=NOW + timedelta(minutes=70), **kw):
    return sr.apply_report(rep, env.store, env.s3, account_id=ACCOUNT, table_name=env.table.name, bucket=MEDIA,
                           report_sha256="abc", now=now, **kw)


def statuses(artifact):
    return {r["tenant"]: (r["status"], r["reason"]) for r in artifact["results"]}


def test_apply_refuses_report_outside_age_window_or_target(env):
    tenant(env, "acme", counter=50)
    rep = report(env)
    assert sr.MIN_REPORT_AGE == timedelta(minutes=15)  # JIN-297: 600 s presign + 5 min
    for now in (NOW, NOW + timedelta(minutes=14, seconds=59), NOW + timedelta(hours=24, seconds=1)):
        with pytest.raises(sr.ReportError):
            apply(env, rep, now=now)
    with pytest.raises(sr.ReportError, match="account_id"):
        sr.apply_report(rep, env.store, env.s3, account_id="999", table_name=env.table.name, bucket=MEDIA,
                        report_sha256="x", now=NOW + timedelta(hours=2))
    with pytest.raises(sr.ReportError, match="bucket"):
        sr.apply_report(rep, env.store, env.s3, account_id=ACCOUNT, table_name=env.table.name, bucket="other",
                        report_sha256="x", now=NOW + timedelta(hours=2))
    assert counter(env, "acme") == 50
    assert statuses(apply(env, rep, now=NOW + timedelta(minutes=15)))["acme"] == ("applied", None)


def test_apply_writes_exactly_the_report_values_then_second_apply_is_noop(env):
    _seed_mixed(env)
    tenant(env, "fresh")  # no counter, nothing stored
    rep = report(env)
    art = apply(env, rep)
    assert statuses(art) == {"acme": ("applied", None), "zeta": ("skipped", "increase_not_allowed"),
                             "fresh": ("unchanged", None)}
    assert counter(env, "acme") == 120 and counter(env, "zeta") == 10 and counter(env, "fresh") is None
    acme = next(r for r in art["results"] if r["tenant"] == "acme")
    assert (acme["old"], acme["new"]) == (5000, 120)
    assert (art["account_id"], art["table"], art["bucket"], art["report_sha256"]) == (ACCOUNT, env.table.name, MEDIA, "abc")

    again = apply(env, rep)
    assert statuses(again)["acme"] == ("skipped", "counter_changed")
    assert counter(env, "acme") == 120


def test_apply_allow_increase_raises(env):
    _seed_mixed(env)
    tenant(env, "nocount")
    site(env, "nocount", "n1")
    media(env, "nocount", "n1", "nocount/n1/a.jpg", 8)
    art = apply(env, report(env), allow_increase=True)
    assert statuses(art)["zeta"] == ("applied", None) and counter(env, "zeta") == 30
    assert statuses(art)["nocount"] == ("applied", None) and counter(env, "nocount") == 8  # absent -> 8


def test_apply_skip_reasons(env):
    for slug in ("counter", "objects", "gone", "sitegone"):
        tenant(env, slug, counter=1000)
        site(env, slug, "s1")
        media(env, slug, "s1", f"{slug}/s1/a.jpg", 100)
    rep = report(env)
    env.store.adjust_storage_bytes("counter", 5)  # an upload URL issued after the report
    env.s3.put_object(Bucket=MEDIA, Key="objects/s1/late.jpg", Body=b"")  # same bytes, one more object
    env.store.delete_tenant_cascade("gone")
    env.store.delete_site_cascade("sitegone", "s1")  # the site's bytes are no longer "actual"
    art = apply(env, rep)
    assert statuses(art) == {"counter": ("skipped", "counter_changed"), "gone": ("skipped", "tenant_gone"),
                             "objects": ("skipped", "objects_changed"), "sitegone": ("skipped", "objects_changed")}
    assert counter(env, "counter") == 1005 and counter(env, "objects") == 1000
    assert counter(env, "gone") == "gone"  # no phantom tenant row


def test_apply_race_between_reread_and_write_is_skipped(env, monkeypatch):
    tenant(env, "acme", counter=1000)
    rep = report(env)
    real = DynamoDBTenantStore.set_storage_bytes_if

    def racing(self, slug, expected, new):
        self.adjust_storage_bytes(slug, 7)  # a reservation lands just before the write
        return real(self, slug, expected, new)

    monkeypatch.setattr(DynamoDBTenantStore, "set_storage_bytes_if", racing)
    assert statuses(apply(env, rep))["acme"] == ("skipped", "counter_changed")
    assert counter(env, "acme") == 1007


def test_apply_tenant_filter(env):
    tenant(env, "acme", counter=10)
    tenant(env, "zeta", counter=10)
    art = apply(env, report(env), tenants=["zeta"])
    assert statuses(art) == {"zeta": ("applied", None)}
    assert counter(env, "acme") == 10 and counter(env, "zeta") == 0


def test_cli_apply_writes_rollback_artifact(env, tmp_path, capsys):
    _seed_mixed(env)
    script = _load_script()
    rep_path = tmp_path / "report.json"
    assert script.main(["--table", env.table.name, "--json-out", str(rep_path)]) == 0
    assert script.main(["--table", env.table.name, "--apply", "--from-report", str(rep_path),
                        "--out-dir", str(tmp_path)]) == 2  # too young
    assert "Refusing to apply" in capsys.readouterr().err
    assert counter(env, "acme") == 5000

    rep = json.loads(rep_path.read_text())
    rep["generated_at"] = (datetime.now(timezone.utc) - timedelta(minutes=66)).isoformat()
    rep_path.write_text(json.dumps(rep))
    assert script.main(["--table", env.table.name, "--apply", "--from-report", str(rep_path),
                        "--out-dir", str(tmp_path)]) == 0
    artifacts = list(tmp_path.glob("reconcile-apply-*.json"))
    assert len(artifacts) == 1
    art = json.loads(artifacts[0].read_text())
    assert art["report_sha256"] == hashlib.sha256(rep_path.read_bytes()).hexdigest()
    assert (art["account_id"], art["table"], art["bucket"]) == (ACCOUNT, env.table.name, MEDIA)
    assert {r["tenant"]: (r["old"], r["new"], r["status"]) for r in art["results"]} == {
        "acme": (5000, 120, "applied"), "zeta": (10, 30, "skipped")}
    assert counter(env, "acme") == 120
    assert "Applied 1 of 2 tenant(s)" in capsys.readouterr().out


def test_cli_flag_validation(env):
    script = _load_script()
    for argv in (["--apply"], ["--from-report", "x.json"], ["--allow-increase"],
                 ["--apply", "--from-report", "x.json", "--json-out", "y.json"]):
        with pytest.raises(SystemExit):
            script.main(argv)


# ---------------------------------------------------------------------------
# JIN-297: open reservations block apply; --sweep
# ---------------------------------------------------------------------------


def test_apply_skips_a_tenant_with_any_reservation_row(env):
    tenant(env, "acme", counter=5000)
    tenant(env, "zeta", counter=5000)
    rep = report(env)
    reservation(env, "acme", "acme/s1/k.jpg", charged=0, pass1_done=True)  # even a settled-to-0 row
    art = apply(env, rep)
    assert statuses(art) == {"acme": ("skipped", "open_reservations"), "zeta": ("applied", None)}
    assert counter(env, "acme") == 5000 and counter(env, "zeta") == 0


def _seed_sweep(env):
    tenant(env, "acme", counter=1000)
    site(env, "acme", "s1")
    media(env, "acme", "s1", "acme/s1/short.jpg", 30, row=False)
    reservation(env, "acme", "acme/s1/short.jpg", charged=400)  # landed 30 of 400
    reservation(env, "acme", "acme/s1/gone.jpg", charged=500)  # abandoned
    reservation(env, "acme", "acme/s1/fresh.jpg", charged=70, expires_at=int(time.time()) + 600)  # not yet due
    tenant(env, "zeta", counter=10)


def test_sweep_dry_run_is_read_only_and_writes_its_record(env, api_ops, tmp_path, capsys):
    _seed_sweep(env)
    before = _snapshot(env.table)
    api_ops.clear()
    script = _load_script()
    assert script.main(["--table", env.table.name, "--sweep", "--out-dir", str(tmp_path)]) == 0
    assert set(api_ops) <= {"Query", "GetItem", "HeadObject", "GetCallerIdentity"}, sorted(set(api_ops))
    assert _snapshot(env.table) == before
    (path,) = tmp_path.glob("reconcile-sweep-*.json")
    art = json.loads(path.read_text())
    assert art["kind"] == sr.SWEEP_KIND and art["dry_run"] is True
    acme = next(r for r in art["results"] if r["tenant"] == "acme")
    assert (acme["counter_before"], acme["counter_after"], acme["due"], acme["settled"]) == (1000, 1000, 2, 0)
    assert {r["key"]: (r["status"], r["old"], r["new"]) for r in acme["rows"]} == {
        "acme/s1/gone.jpg": ("would_settle", 500, 0), "acme/s1/short.jpg": ("would_settle", 400, 30)}
    assert "dry run, nothing written" in capsys.readouterr().out


def test_sweep_apply_settles_and_records_counters(env, tmp_path, capsys):
    _seed_sweep(env)
    script = _load_script()
    assert script.main(["--table", env.table.name, "--sweep", "--apply", "--out-dir", str(tmp_path)]) == 0
    assert counter(env, "acme") == 1000 - 370 - 500
    (path,) = tmp_path.glob("reconcile-sweep-*.json")
    art = json.loads(path.read_text())
    assert art["dry_run"] is False
    acme = next(r for r in art["results"] if r["tenant"] == "acme")
    assert (acme["counter_before"], acme["counter_after"], acme["settled"]) == (1000, 130, 2)
    left = {r["s3_key"]: int(r["charged_bytes"]) for r in env.store.list_upload_reservations("acme")}
    assert left == {"acme/s1/short.jpg": 30, "acme/s1/gone.jpg": 0, "acme/s1/fresh.jpg": 70}  # pass 1 keeps rows
    assert "Sweep (applied)" in capsys.readouterr().out


def test_sweep_flag_validation(env):
    script = _load_script()
    for argv in (["--sweep", "--from-report", "x.json"], ["--sweep", "--json-out", "y.json"],
                 ["--sweep", "--allow-increase"]):
        with pytest.raises(SystemExit):
            script.main(argv)
