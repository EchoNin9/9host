"""JIN-561: scripts/migrate_presigned_media_urls.py (moto DynamoDB + S3)."""

import importlib.util
import json
import pathlib
import sys

import boto3
import pytest

from tenant_store import DynamoDBTenantStore

_spec = importlib.util.spec_from_file_location(
    "migrate_presigned_media_urls",
    pathlib.Path(__file__).resolve().parents[2] / "scripts" / "migrate_presigned_media_urls.py")
mod = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = mod  # dataclasses resolve annotations through sys.modules
_spec.loader.exec_module(mod)

BUCKET = "9host-sites"
SIG = "AWSAccessKeyId=ASIAFAKEFAKEFAKE&amp;Signature=c2ln%2B&amp;x-amz-security-token=VE9LRU4&amp;Expires=1"
MARKERS = ("AWSAccessKeyId", "Signature=", "x-amz-security-token", "Expires=")


def _img(site_id, file="abcd1234-a.png"):
    return f'<img src="https://9host-media.s3.amazonaws.com/acme/{site_id}/{file}?{SIG}">'


def clean(text):
    return not any(m.lower() in text.lower() for m in MARKERS)


class _CF:
    def __init__(self):
        self.calls = []

    def create_invalidation(self, **kw):
        self.calls.append(kw)
        return {"Invalidation": {"Id": "I1"}}


@pytest.fixture
def env(dynamodb_table):
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket=BUCKET)
    store = DynamoDBTenantStore(dynamodb_table)
    site = store.put_site("acme", {"name": "S", "slug": "s", "status": "published"})["id"]
    doc = {"schema": 1, "root": {"props": {"title": "About"}}, "content": [
        {"type": "RichText", "props": {"id": "b1", "html": 'q "\\" ' + _img(site).replace("&amp;", "&")}}]}
    store.put_content("acme", site, "POST", {"id": "p1", "slug": "p1", "title": "P", "body": _img(site),
                                             "updated_at": "2026-01-01T00:00:00+00:00"})
    store.put_content("acme", site, "PAGE", {"path": "about", "title": "A", "body": _img(site),
                                             "doc": json.dumps(doc, separators=(",", ":")),
                                             "updated_at": "2026-01-01T00:00:00+00:00"})
    store.put_content("acme", site, "PAGE", {"path": "clean", "title": "C", "body": "<p>ok?a=1</p>",
                                             "updated_at": "2026-01-01T00:00:00+00:00"})
    store.put_content("other", "s9", "POST", {"id": "p9", "slug": "p9", "title": "P", "body": "<p>x</p>"})
    page = f"<html><body>{_img(site)}</body></html>"
    keys = {
        f"acme/{site}/published/current/index.html": page,
        f"acme/{site}/published/current/posts/p1/index.html": page,
        f"acme/{site}/published/current/style.css": "body{}",
        f"acme/{site}/published/v1/index.html": page,
        f"acme/{site}/published/v2/about/index.html": page,
        f"acme/{site}/draft/index.html": page,
        f"acme/default/index.html": page,
        f"acme/_fonts/v1/x.woff2": "?AWSAccessKeyId=binary-not-scanned",
        f"acme/{site}/published/current.json": '{"version": 2}',
    }
    for k, body in keys.items():
        s3.put_object(Bucket=BUCKET, Key=k, Body=body.encode(), ContentType="text/html; charset=utf-8",
                      CacheControl="max-age=60, s-maxage=300")
    s3.put_object(Bucket=BUCKET, Key="acme/default.json", Body=json.dumps({"site_id": site}).encode())
    return dynamodb_table, s3, site


def _row(table, site, ctype, item_id):
    return table.get_item(Key={"pk": "TENANT#acme", "sk": f"SITE#{site}#{ctype}#{item_id}"})["Item"]


def test_dry_run_counts_and_writes_nothing(env, capsys):
    table, s3, site = env
    before_rows = table.scan()["Items"]
    before_obj = s3.get_object(Bucket=BUCKET, Key=f"acme/{site}/published/current/index.html")["Body"].read()
    assert mod.run(table, s3, None, BUCKET) == 0
    out = capsys.readouterr().out
    assert table.scan()["Items"] == before_rows
    assert s3.get_object(Bucket=BUCKET, Key=f"acme/{site}/published/current/index.html")["Body"].read() == before_obj
    line = next(ln for ln in out.splitlines() if ln.startswith(f"acme/{site}"))
    # rows scanned 3, found 2, fixed 0 | objects scanned 6 (css too), found 5, fixed 0
    assert line.split()[1:5] == ["3", "2", "0", "0"]
    assert line.split()[6:10] == ["6", "5", "0", "0"]
    assert next(ln for ln in out.splitlines() if ln.startswith("acme/default")).split()[6:8] == ["1", "1"]
    assert "dry run: nothing written" in out
    assert clean(out) and "ASIA" not in out


def test_apply_rewrites_rows_and_objects_then_verify_passes(env, capsys):
    table, s3, site = env
    cf = _CF()
    assert mod.run(table, s3, None, BUCKET, verify=True) == 1  # dirty before
    assert mod.run(table, s3, cf, BUCKET, apply=True, distribution_id="EDIST") == 0

    post = _row(table, site, "POST", "p1")
    assert clean(post["body"]) and f'src="/media/acme/{site}/abcd1234-a.png"' in post["body"]
    assert post["updated_at"] == "2026-01-01T00:00:00+00:00"  # not bumped
    page = _row(table, site, "PAGE", "about")
    assert clean(page["body"]) and clean(page["doc"])
    html = json.loads(page["doc"])["content"][0]["props"]["html"]
    assert html.startswith('q "\\" <img src="/media/acme/') and html.endswith('abcd1234-a.png">')
    assert _row(table, site, "PAGE", "clean")["body"] == "<p>ok?a=1</p>"

    for key in (f"acme/{site}/published/current/index.html", f"acme/{site}/published/v1/index.html",
                f"acme/{site}/published/v2/about/index.html", f"acme/{site}/draft/index.html",
                "acme/default/index.html"):
        obj = s3.get_object(Bucket=BUCKET, Key=key)
        body = obj["Body"].read().decode()
        assert clean(body) and f"/media/acme/{site}/abcd1234-a.png" in body, key
        assert obj["ContentType"] == "text/html; charset=utf-8" and obj["CacheControl"] == "max-age=60, s-maxage=300"
    assert s3.get_object(Bucket=BUCKET, Key="acme/_fonts/v1/x.woff2")["Body"].read().startswith(b"?AWS")

    # Only live paths (current/ + default/) are invalidated; v{N}/ and draft/ are not served from cache by path.
    assert len(cf.calls) == 1 and cf.calls[0]["DistributionId"] == "EDIST"
    assert sorted(cf.calls[0]["InvalidationBatch"]["Paths"]["Items"]) == [
        "/", "/index.html", "/posts/p1/", "/posts/p1/index.html"]

    capsys.readouterr()
    assert mod.run(table, s3, None, BUCKET, verify=True) == 0
    assert "verify: OK" in capsys.readouterr().out


def test_apply_is_conditional_on_updated_at(env, monkeypatch):
    table, s3, site = env
    rows = list(mod.iter_content_rows(table, "acme"))
    # A concurrent edit lands between the scan and the write.
    _row_key = {"pk": "TENANT#acme", "sk": f"SITE#{site}#POST#p1"}
    table.update_item(Key=_row_key, UpdateExpression="SET updated_at = :u, body = :b",
                      ExpressionAttributeValues={":u": "2026-02-02T00:00:00+00:00", ":b": "<p>new edit</p>"})
    monkeypatch.setattr(mod, "iter_content_rows", lambda t, tenant: iter(rows))
    report = mod.Report()
    mod.migrate_rows(table, report, "acme", True, "/media/")
    counts = report.site("acme", site)
    assert counts.items_conflict == 1 and counts.items_rewritten == 1
    assert _row(table, site, "POST", "p1")["body"] == "<p>new edit</p>"  # never clobbered


def test_apply_object_write_is_conditional_on_etag(env):
    table, s3, site = env
    key = f"acme/{site}/published/current/index.html"
    real_get = s3.get_object

    def racing_get(**kw):
        resp = real_get(**kw)
        if kw["Key"] == key:  # a publish rewrites the object after we read it
            s3.put_object(Bucket=BUCKET, Key=key, Body=b"<html>new publish</html>", ContentType="text/html")
        return resp

    s3.get_object = racing_get
    report = mod.Report()
    mod.migrate_objects(s3, BUCKET, report, "acme", True, "/media/")
    assert report.site("acme", site).objects_conflict == 1
    assert real_get(Bucket=BUCKET, Key=key)["Body"].read() == b"<html>new publish</html>"


def test_tenant_filter_and_many_paths_invalidate_everything(env, monkeypatch):
    table, s3, site = env
    report = mod.Report()
    mod.migrate_rows(table, report, "other", False, "/media/")
    assert set(report.sites) == {("other", "s9")}
    cf = _CF()
    assert mod.invalidate(cf, "E1", {f"/p{i}/" for i in range(mod.MAX_INVALIDATION_PATHS + 1)}) == "I1"
    assert cf.calls[0]["InvalidationBatch"]["Paths"] == {"Quantity": 1, "Items": ["/*"]}


@pytest.mark.parametrize("key, expected", [
    ("t/s/published/current/index.html", ("t", "s", "current", "index.html")),
    ("t/s/published/v12/blog/index.html", ("t", "s", "v12", "blog/index.html")),
    ("t/s/draft/style.css", ("t", "s", "draft", "style.css")),
    ("t/default/posts/x/index.html", ("t", "default", "default", "posts/x/index.html")),
    ("t/s/published/current.json", None),
    ("t/_fonts/v1/a.woff2", None),
    ("t/s/published/v1/manifest.json", None),
])
def test_classify_key(key, expected):
    assert mod.classify_key(key) == expected


def test_live_paths():
    assert mod.live_paths("index.html") == ["/", "/index.html"]
    assert mod.live_paths("blog/index.html") == ["/blog/", "/blog/index.html"]
    assert mod.live_paths("sitemap.xml") == ["/sitemap.xml"]
