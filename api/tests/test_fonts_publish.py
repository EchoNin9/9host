"""@font-face in compiled sites and font copies at publish (ADR-0004 §2.3–2.4, T-42)."""

import hashlib
import re
from html.parser import HTMLParser

import boto3
import pytest
from moto import mock_aws

import publish_handler
from fonts.catalog import FONT_CATALOG_VERSION, font_file_path, font_files
from request_context import HttpError
from site_compiler import _version_css_link, compile_site
from site_storage import FONT_CACHE_CONTROL, HTML_CACHE_CONTROL, InMemorySiteStorage, S3SiteStorageAdapter
from templates import TEMPLATE_RENDERERS
from tests.test_site_compiler import make_snapshot

TEMPLATES = sorted(TEMPLATE_RENDERERS)
TWO_FONTS = {"heading_font": "playfair-display", "body_font": "inter"}
THIRD_PARTY = ("fonts.googleapis.com", "fonts.gstatic.com", "@import", 'url("http', "url(http", "url('http")
BASE = f"/media/acme/_fonts/{FONT_CATALOG_VERSION}/"


def _site(**extra):
    return {"name": "Acme", "slug": "acme-band", "branding": {"logo_s3_key": "acme/s1/logo.png"}, **extra}


def _faces(css: str) -> list[str]:
    return re.findall(r"@font-face\{[^}]*\}", css)


def _families(css: str) -> set[str]:
    return set(re.findall(r'@font-face\{font-family:"([^"]+)"', css))


# --- compile_site ------------------------------------------------------------------------------

@pytest.mark.parametrize("slug", TEMPLATES)
@pytest.mark.parametrize("editor", ["blocks", None])
def test_two_catalogue_fonts_emit_exactly_their_rules(slug, editor):
    site = _site(style=dict(TWO_FONTS), **({"editor": editor} if editor else {}))
    bundle = compile_site(make_snapshot(slug, site=site))
    css = bundle.files["style.css"].decode()
    expected = font_files(["inter", "playfair-display"])
    assert bundle.font_files == expected
    assert _families(css) == {"Inter", "Playfair Display"}
    assert re.findall(r'url\("([^"]+)"\)', "".join(_faces(css))) == [BASE + f for f in expected]
    assert all("font-display:swap" in rule for rule in _faces(css))
    # Appended after the template CSS (ADR §5.4 order), so the prefix is unchanged.
    plain = compile_site(make_snapshot(slug, site=_site(**({"editor": editor} if editor else {}))))
    assert css.startswith(plain.files["style.css"].decode())
    # Font rules live in style.css only, never in the page HTML.
    assert not any("@font-face" in b.decode() for p, b in bundle.files.items() if p != "style.css")


def test_draft_inlines_the_same_rules():
    bundle = compile_site(make_snapshot(site=_site(style=dict(TWO_FONTS))), mode="draft")
    assert bundle.font_files == font_files(["inter", "playfair-display"])
    index = bundle.files["index.html"].decode()
    assert len(_faces(index)) == len(bundle.font_files)
    assert BASE + "inter-latin-400-normal.woff2" in index  # same root-relative URL; /media is outside /preview


@pytest.mark.parametrize("slug", TEMPLATES)
def test_sites_without_catalogue_fonts_emit_nothing(slug):
    variants = [
        _site(),
        _site(branding={"font_family": "Lato", "primary_color": "#123456"}),   # legacy free text
        _site(style={}),
        _site(style={"body_font": "system-serif", "heading_font": "system-sans"}),
        _site(style={"body_font": "comic-sans"}),                              # never stored; ignored
        _site(editor="blocks"),
    ]
    for site in variants:
        for mode in ("live", "draft"):
            bundle = compile_site(make_snapshot(slug, site=site), mode=mode)
            assert bundle.font_files == ()
            assert not any(b"@font-face" in body for body in bundle.files.values()), (site, mode)


def test_stored_tokens_are_never_loaded_without_schema_2():
    tokens = {"heading_font": "lora", "body_font": "inter"}
    blocks = _site(editor="blocks")
    old = compile_site(make_snapshot(site=blocks, template={"slug": "business-generic", "tokens": tokens}))
    assert old.font_files == () and b"@font-face" not in old.files["style.css"]
    new = compile_site(make_snapshot(site=blocks, template={"slug": "business-generic", "tokens": tokens,
                                                            "tokens_schema": 2}))
    assert new.font_files == font_files(["inter", "lora"])
    # Tokens apply to blocks sites only.
    legacy = compile_site(make_snapshot(template={"slug": "business-generic", "tokens": tokens, "tokens_schema": 2}))
    assert legacy.font_files == ()


def test_font_base_ignores_absolute_media_base():
    bundle = compile_site(make_snapshot(site=_site(style=dict(TWO_FONTS)), media_base="https://cdn.example.com/"))
    css = bundle.files["style.css"].decode()
    assert all(u.startswith(BASE) for u in re.findall(r'url\("([^"]+)"\)', "".join(_faces(css))))


@pytest.mark.parametrize("slug", TEMPLATES)
def test_no_third_party_font_hosts_in_any_output(slug):
    for style in (TWO_FONTS, {"heading_font": "bebas-neue", "body_font": "jetbrains-mono"}):
        for mode in ("live", "draft"):
            bundle = compile_site(make_snapshot(slug, site=_site(style=dict(style), editor="blocks")), mode=mode)
            for path, body in bundle.files.items():
                text = body.decode()
                for needle in THIRD_PARTY:
                    assert needle not in text, (slug, mode, path, needle)


def test_font_sites_link_a_content_versioned_stylesheet():
    """Adding fonts changes style.css at the same path, so returning visitors must fetch a new URL
    (Codex review on PR #26)."""
    bundle = compile_site(make_snapshot(site=_site(style=dict(TWO_FONTS))))
    css = bundle.files["style.css"]
    href = f'/style.css?v={hashlib.sha256(css).hexdigest()[:12]}'
    html_paths = [p for p in bundle.files if p.endswith(".html")]
    assert html_paths
    for path in html_paths:
        page = bundle.files[path].decode()
        assert f'<link rel="stylesheet" href="{href}">' in page, path
        assert 'href="/style.css"' not in page, path
    # Different fonts, different stylesheet, different URL.
    other = compile_site(make_snapshot(site=_site(style={"body_font": "lora"})))
    assert other.files["index.html"] != bundle.files["index.html"]
    assert b"/style.css?v=" in other.files["index.html"]


class _StylesheetLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and (a.get("rel") or "").lower() == "stylesheet":
            self.hrefs.append(a.get("href") or "")


def _stylesheet_hrefs(html: str) -> list[str]:
    parser = _StylesheetLinks()
    parser.feed(html)
    return parser.hrefs


@pytest.mark.parametrize("slug", TEMPLATES)
@pytest.mark.parametrize("editor", ["blocks", None])
def test_every_live_page_of_a_font_site_links_the_versioned_stylesheet(slug, editor):
    """Review on PR #26: the versioned link is a string replace on rendered pages, so a change to
    the link markup must not leave any page on the plain (stale-cacheable) URL. Parses the link
    tags rather than matching the exact markup the replace looks for."""
    site = _site(style=dict(TWO_FONTS), **({"editor": editor} if editor else {}))
    pages = [{"path": "about", "title": "About", "body": "<p>Hi</p>"}]
    if editor == "blocks":
        pages.append({"path": "_home", "title": "Home", "doc": '{"content":[],"root":{"props":{}}}'})
    bundle = compile_site(make_snapshot(slug, site=site, pages=pages))
    version = hashlib.sha256(bundle.files["style.css"]).hexdigest()[:12]
    html_paths = {p for p in bundle.files if p.endswith(".html")}
    assert {"index.html", "about/index.html", "blog/index.html", "posts/hello/index.html",
            "404.html"} <= html_paths
    for path in sorted(html_paths):
        hrefs = _stylesheet_hrefs(bundle.files[path].decode())
        css_hrefs = [h for h in hrefs if h.split("?")[0].endswith("/style.css")]
        assert css_hrefs == [f"/style.css?v={version}"], (path, hrefs)
        assert re.fullmatch(r"/style\.css\?v=[0-9a-f]{12}", css_hrefs[0])


def test_versioning_a_page_without_the_plain_link_fails_loudly():
    pages = {"index.html": '<head><link rel="stylesheet" href="/style.css"></head>',
             "404.html": "<head><link href='/style.css' rel='stylesheet'></head>"}
    with pytest.raises(RuntimeError, match="404.html"):
        _version_css_link(pages, "body{}")


@pytest.mark.parametrize("slug", TEMPLATES)
def test_sites_without_catalogue_fonts_keep_the_plain_stylesheet_link(slug):
    for site in (_site(), _site(editor="blocks"), _site(branding={"font_family": "Lato"})):
        bundle = compile_site(make_snapshot(slug, site=site))
        assert b'<link rel="stylesheet" href="/style.css">' in bundle.files["index.html"]
        assert not any(b"style.css?v=" in body for body in bundle.files.values())


def test_style_css_is_revalidated_not_immutable():
    storage = InMemorySiteStorage()
    storage.publish("acme", "s1", compile_site(make_snapshot(site=_site(style=dict(TWO_FONTS)))), "2026-12-08T00:00:00Z")
    for key, (_, _, cache) in storage.objects.items():
        if key.endswith("/style.css"):
            assert cache == HTML_CACHE_CONTROL, key


def test_font_files_stay_out_of_the_manifest():
    bundle = compile_site(make_snapshot(site=_site(style=dict(TWO_FONTS))))
    assert "font_files" not in bundle.manifest
    assert not any(f["path"].endswith(".woff2") for f in bundle.manifest["files"])
    assert not any(p.endswith(".woff2") for p in bundle.files)


# --- ensure_fonts ------------------------------------------------------------------------------

def test_ensure_fonts_writes_missing_files_once():
    fonts = InMemorySiteStorage()
    files = font_files(["inter"])
    assert fonts.ensure_fonts("acme", files) == len(files)
    for name in files:
        body, ctype, cache = fonts.objects[f"acme/_fonts/{FONT_CATALOG_VERSION}/{name}"]
        assert ctype == "font/woff2" and cache == FONT_CACHE_CONTROL
        assert body == open(font_file_path(name), "rb").read()
    assert FONT_CACHE_CONTROL == "public, max-age=31536000, immutable"
    assert fonts.ensure_fonts("acme", files) == 0  # already there
    assert fonts.ensure_fonts("acme", ()) == 0


@pytest.mark.parametrize("tenant,files", [
    ("acme", ["../x.woff2"]),
    ("acme", ["inter-latin-900-normal.woff2"]),
    ("", ["inter-latin-400-normal.woff2"]),
    ("a/b", ["inter-latin-400-normal.woff2"]),
])
def test_ensure_fonts_rejects_bad_input(tenant, files):
    with pytest.raises(ValueError):
        InMemorySiteStorage().ensure_fonts(tenant, files)


def test_ensure_fonts_s3_adapter_sets_headers():
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="9host-media")
        adapter = S3SiteStorageAdapter(s3, "9host-media")
        files = font_files(["bebas-neue"])
        assert adapter.ensure_fonts("acme", files) == 2
        head = s3.head_object(Bucket="9host-media", Key=f"acme/_fonts/{FONT_CATALOG_VERSION}/{files[0]}")
        assert head["ContentType"] == "font/woff2"
        assert head["CacheControl"] == "public, max-age=31536000, immutable"
        assert adapter.ensure_fonts("acme", files) == 0


# --- publish call site -------------------------------------------------------------------------

class _Fonts:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def ensure_fonts(self, tenant_slug, files):
        self.calls.append((tenant_slug, tuple(files)))
        if self.fail:
            raise RuntimeError("s3 down")
        return len(files)


class _NoFonts:
    def ensure_fonts(self, tenant_slug, files):  # pragma: no cover - must never be called
        raise AssertionError("ensure_fonts called for a site without catalogue fonts")


def _seed(table, **site_extra):
    from tenant_store import DynamoDBTenantStore

    site_item = {"pk": "TENANT#acme", "sk": "SITE#s1", "name": "Acme", "slug": "acme",
                 "template_id": "musician-band", **site_extra}
    table.put_item(Item=site_item)
    DynamoDBTenantStore(table).put_content("acme", "s1", "PAGE", {"path": "about", "title": "About", "body": "<p>x</p>",
                                                                  "status": "PUBLISHED"})
    return site_item


FEATURES = {"updates_blog": True, "events_shows": True, "branding": True}


@pytest.mark.parametrize("fn", ["_publish_site", "_draft_publish_site"])
def test_publish_copies_used_fonts_to_the_media_bucket(dynamodb_table, fn):
    site_item = _seed(dynamodb_table, style=dict(TWO_FONTS))
    storage, fonts = InMemorySiteStorage(), InMemorySiteStorage()
    getattr(publish_handler, fn)(dynamodb_table, None, "acme", "s1", site_item, {"slug": "musician-band"}, "/media/",
                                 FEATURES, storage=storage, fonts=fonts)
    expected = {f"acme/_fonts/{FONT_CATALOG_VERSION}/{f}" for f in font_files(["inter", "playfair-display"])}
    assert set(fonts.objects) == expected
    assert not any("_fonts" in k for k in storage.objects)  # sites bucket gets no font copies


@pytest.mark.parametrize("fn", ["_publish_site", "_draft_publish_site"])
def test_font_failure_is_502_and_writes_no_bundle(dynamodb_table, fn):
    site_item = _seed(dynamodb_table, style=dict(TWO_FONTS))
    storage, fonts = InMemorySiteStorage(), _Fonts(fail=True)
    with pytest.raises(HttpError) as e:
        getattr(publish_handler, fn)(dynamodb_table, None, "acme", "s1", site_item, {"slug": "musician-band"},
                                     "/media/", FEATURES, storage=storage, fonts=fonts)
    assert (e.value.status, e.value.message) == (502, "Font upload failed; try again.")
    assert storage.objects == {} and storage.host_mappings == []
    assert fonts.calls == [("acme", font_files(["inter", "playfair-display"]))]
    row = dynamodb_table.get_item(Key={"pk": "TENANT#acme", "sk": "SITE#s1"})["Item"]
    assert "published_version" not in row


@pytest.mark.parametrize("fn", ["_publish_site", "_draft_publish_site"])
def test_sites_without_fonts_never_touch_the_font_port(dynamodb_table, fn):
    site_item = _seed(dynamodb_table, branding={"font_family": "Lato"})
    storage = InMemorySiteStorage()
    getattr(publish_handler, fn)(dynamodb_table, None, "acme", "s1", site_item, {"slug": "musician-band"}, "/media/",
                                 FEATURES, storage=storage, fonts=_NoFonts())
    assert storage.objects
