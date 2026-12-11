"""JIN-135 (CSP plan rev 3, §4 Phase 0): scripts/csp_scan_sites.py is read-only and finds what §3.2 blocks."""
import importlib.util
import io
import json
import pathlib
import sys
import types

import pytest

_spec = importlib.util.spec_from_file_location(
    "csp_scan_sites", pathlib.Path(__file__).resolve().parents[2] / "scripts" / "csp_scan_sites.py")
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


class ReadOnlyStubS3:
    """Exposes exactly list_objects_v2 and get_object. Any other attribute fails the test."""

    _ALLOWED = frozenset({"list_objects_v2", "get_object"})

    def __init__(self, objects: dict[str, str], page_size: int = 2):
        object.__setattr__(self, "_objects", objects)
        object.__setattr__(self, "_page_size", page_size)
        object.__setattr__(self, "calls", [])

    def __getattribute__(self, name):
        if name.startswith("_") or name in ReadOnlyStubS3._ALLOWED or name == "calls":
            return object.__getattribute__(self, name)
        pytest.fail(f"scanner touched S3 client attribute {name!r}; only list_objects_v2/get_object are allowed")

    def __setattr__(self, name, value):
        pytest.fail(f"scanner set S3 client attribute {name!r}")

    def list_objects_v2(self, **kw):
        assert set(kw) <= {"Bucket", "Prefix", "ContinuationToken"}, kw
        self.calls.append(("list_objects_v2", kw))
        keys = sorted(k for k in self._objects if k.startswith(kw.get("Prefix", "")))
        start = int(kw.get("ContinuationToken", 0))
        page = keys[start:start + self._page_size]
        resp = {"Contents": [{"Key": k} for k in page], "IsTruncated": start + self._page_size < len(keys)}
        if resp["IsTruncated"]:
            resp["NextContinuationToken"] = str(start + self._page_size)
        return resp

    def get_object(self, **kw):
        assert set(kw) == {"Bucket", "Key"}, kw
        self.calls.append(("get_object", kw))
        return {"Body": io.BytesIO(self._objects[kw["Key"]].encode())}


CLEAN = '<!doctype html><html><head><link rel="stylesheet" href="/style.css"></head>' \
        '<body><img src="https://cdn.example.com/a.png"><a href="https://other.example.org/">x</a>' \
        '<iframe src="https://www.youtube-nocookie.com/embed/x"></iframe></body></html>'
DIRTY = (
    '<html><head><script>alert(1)</script><script src="https://evil.example/x.js"></script>'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">'
    '<style>@import url("https://rsms.me/inter/inter.css"); .h{background:url(http://plain.example/b.png)}'
    '@font-face{font-family:X;src:url(https://fonts.gstatic.com/x.woff2)}</style><base href="/"></head>'
    '<body onload="x()"><a href="javascript:void(0)">j</a><div style="color:red">s</div>'
    '<img src="http://insecure.example/i.png" srcset="https://cdn.example.com/a.png 1x, http://insecure.example/b.png 2x">'
    '<iframe src="https://maps.example.net/embed"></iframe><iframe src="/local"></iframe>'
    '<video src="https://vid.example/v.mp4" poster="https://cdn.example.com/p.jpg"></video>'
    '<form action="/x"></form><object data="/o"></object><embed src="/e"></body></html>'
)
OBJECTS = {
    "acme/s1/published/current/index.html": CLEAN,
    "acme/s1/published/current/style.css": "body{background:url(/media/x.png)}",
    "acme/s1/published/current.json": "{}",
    "acme/s1/published/v3/index.html": DIRTY,          # old version: not live, not scanned
    "acme/s1/draft/index.html": DIRTY,                 # draft: not scanned
    "beta/s2/published/current/blog/post.html": DIRTY,
    "beta/s2/published/current/style.css": "@font-face{src:url('https://fonts.gstatic.com/f.woff2')}",
    "beta/s2/published/current/logo.png": "binary",
}


def test_scan_uses_only_list_and_get_and_paginates():
    s3 = ReadOnlyStubS3(OBJECTS, page_size=2)
    result = mod._plain(mod.scan(s3, "9host-sites"))
    methods = {c[0] for c in s3.calls}
    assert methods == {"list_objects_v2", "get_object"}
    assert sum(1 for c in s3.calls if c[0] == "list_objects_v2") == 4  # 8 keys, pages of 2
    fetched = sorted(c[1]["Key"] for c in s3.calls if c[0] == "get_object")
    assert fetched == ["acme/s1/published/current/index.html", "acme/s1/published/current/style.css",
                       "beta/s2/published/current/blog/post.html", "beta/s2/published/current/style.css"]
    assert result["site_count"] == 2 and result["object_count"] == 4
    assert result["sites_with_blocking"] == ["beta/s2"]


def test_clean_site_has_only_info_findings():
    f = mod._plain(mod.scan(ReadOnlyStubS3(OBJECTS), "9host-sites"))["sites"]["acme/s1"]["findings"]
    assert set(f) == {"external_image", "link_host"}


def test_dirty_page_reports_every_category():
    f = mod.scan_object("t/s/published/current/index.html", DIRTY)
    for kind in ("script", "external_script", "external_style", "external_font", "http_image", "iframe_host",
                 "external_media", "event_handler", "javascript_url", "form", "object", "embed", "base",
                 "inline_style_element", "style_attribute", "external_image"):
        assert f.get(kind), kind
    assert any("rsms.me" in d for d in f["external_style"])
    assert any("fonts.googleapis.com" in d for d in f["external_style"])
    assert any("fonts.gstatic.com" in d for d in f["external_font"])
    assert sorted(f["http_image"]) == sorted([
        "css url() http://plain.example/b.png",
        "<img src> http://insecure.example/i.png",
        "<img srcset> http://insecure.example/b.png"])
    assert sorted(f["iframe_host"]) == ["maps.example.net", "same-origin /local"]
    assert "www.youtube-nocookie.com" not in str(f.get("iframe_host"))
    assert not any("rsms.me" in d for d in f.get("external_image", []))  # @import url() not double-counted


def test_tenant_prefix_limits_listing():
    s3 = ReadOnlyStubS3(OBJECTS)
    result = mod._plain(mod.scan(s3, "9host-sites", tenant="acme"))
    assert list(result["sites"]) == ["acme/s1"]
    assert all(c[1].get("Prefix") == "acme/" for c in s3.calls if c[0] == "list_objects_v2")


def test_main_builds_client_from_profile_and_stays_read_only(monkeypatch, capsys):
    stub = ReadOnlyStubS3(OBJECTS)
    seen = {}

    class Session:
        def __init__(self, profile_name=None, region_name=None):
            seen.update(profile=profile_name, region=region_name)

        def client(self, service, **kw):
            assert service == "s3" and not kw
            return stub

        def __getattr__(self, name):
            pytest.fail(f"scanner used boto3.Session.{name}")

    fake = types.ModuleType("boto3")
    fake.Session = Session
    fake.__getattr__ = lambda name: pytest.fail(f"scanner used boto3.{name}")
    monkeypatch.setitem(sys.modules, "boto3", fake)
    assert mod.main(["--profile", "echo9", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert seen == {"profile": "echo9", "region": "us-east-1"}
    assert out["bucket"] == "9host-sites" and out["sites_with_blocking"] == ["beta/s2"]
    assert mod.main(["--profile", "echo9"]) == 0
    text = capsys.readouterr().out
    assert "beta/s2" in text and "BLOCKING" in text and "TOTAL" in text


def test_stub_rejects_write_methods():
    """The guard itself: a write (or a paginator/resource call) through the stub fails the test."""
    s3 = ReadOnlyStubS3(OBJECTS)
    for name in ("put_object", "delete_object", "copy_object", "get_paginator", "delete_objects"):
        with pytest.raises(pytest.fail.Exception):
            getattr(s3, name)
