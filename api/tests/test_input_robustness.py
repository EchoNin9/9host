"""T-59a: low-severity input-robustness fixes from the T-59 security review (findings F-3 to F-7).

F-3  non-ASCII digits in a version parameter are a 400/404, never an unhandled 500.
F-4  content create/update reject non-string text fields (400 with a ``path``; ``null`` stores ""), and
     the render paths replace a stored non-string with "" instead of crashing.
F-5  the token/colour/path patterns use ``\\Z``: a value with a trailing newline is rejected.
F-6  bidi and C1 controls: stripped from block text, rejected in external URLs, SEO text and saved menus;
     a stored menu that carries one still renders as that menu (render never rejects it).
F-7  font names need balanced quotes.
"""

import pytest

from blocks import DocValidationError, RenderContext, render_doc
from blocks.core import _PATH_RE, _external_ok, link_href, row_text_safe, text
from page_manager import validate_seo
from site_compiler import compile_site
from site_nav import validate_nav
from templates.base_layout import _COLOR_RE, _FONT_RE, _LENGTH_RE, branding_styles
from templates.colors import _HEX_RE, parse_hex
from templates.site_style import STYLE_COLOR_RE
from tenant_store import DynamoDBTenantStore
from tests.test_chrome import header_of, page, snap
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key, superadmin  # noqa: F401
from tests.test_site_compiler import make_snapshot

RLO, CSI, RLM, ZWJ, NEL = "‮", "\u009b", "‏", "‍", "\u0085"


# --- F-3: version parameters -----------------------------------------------------------------------

def _css(version):
    import handler

    event = {"rawPath": "/api/templates/business-generic/css", "queryStringParameters": {"version": version},
             "requestContext": {"http": {"method": "GET"}, "requestId": "r"}, "headers": {}}
    return handler.lambda_handler(event, None)


@pytest.mark.parametrize("version", ["²", "٣", "12345", "١٢", "1²"])
def test_css_endpoint_rejects_non_ascii_and_long_versions(version):
    resp = _css(version)
    assert resp["statusCode"] == 400, resp
    assert version not in resp["body"]


@pytest.mark.parametrize("version", ["²", "٣"])
def test_rollback_rejects_non_ascii_digits(api, version):
    site_id = create_site(api)
    code, body = call("POST", f"/api/tenant/sites/{site_id}/rollback", owner(api), query={"version": version})
    assert code == 400, body


@pytest.mark.parametrize("version", ["²", "٣"])
def test_admin_template_version_route_non_ascii_digits_404(api, version):
    code, body = call("POST", "/api/admin/templates", superadmin(api), tenant=None,
                      body={"slug": "studio", "name": "Studio", "tier_required": "FREE", "base_renderer": "musician-band"})
    assert code == 201, body
    code, body = call("GET", f"/api/admin/templates/studio/versions/{version}", superadmin(api), tenant=None)
    assert code == 404, body


# --- F-4: content create / update ------------------------------------------------------------------

def _url(site_id, entity, item=""):
    return f"/api/tenant/sites/{site_id}/{entity}" + (f"/{item}" if item else "")


def _media_key(api, site_id, name="a.jpg"):
    import boto3

    key = f"acme/{site_id}/{name}"
    boto3.client("s3", region_name="us-east-1").put_object(Bucket="9host-media", Key=key, Body=b"x")
    return key


CREATE_FIELDS = [
    ("pages", "title"), ("pages", "body"), ("pages", "path"),
    ("posts", "title"), ("posts", "slug"),
    ("events", "title"), ("events", "event_date"), ("events", "venue"), ("events", "location"),
    ("media", "caption"), ("media", "s3_key"),
]


def _create_body(api, site_id, entity):
    if entity == "pages":
        return {"path": "about", "title": "About"}
    if entity == "posts":
        return {"slug": "hello", "title": "Hello"}
    if entity == "events":
        return {"title": "Gig"}
    return {"s3_key": _media_key(api, site_id)}


@pytest.mark.parametrize("bad", [{"x": 1}, 7], ids=["dict", "number"])
@pytest.mark.parametrize("entity,field", CREATE_FIELDS)
def test_create_rejects_non_string_field_with_path(api, entity, field, bad):
    site_id = create_site(api)
    body = {**_create_body(api, site_id, entity), field: bad}
    code, resp = call("POST", _url(site_id, entity), owner(api), body=body)
    assert code == 400, resp
    assert resp["path"] == field and resp["error"]
    assert call("GET", _url(site_id, entity), owner(api))[1][entity] == []  # nothing stored


@pytest.mark.parametrize("entity,field,cap", [
    ("pages", "title", 200), ("posts", "title", 200), ("events", "title", 200), ("events", "venue", 200),
    ("events", "location", 200), ("events", "event_date", 40), ("media", "caption", 500),
])
def test_create_caps_text_fields(api, entity, field, cap):
    site_id = create_site(api)
    ok = {**_create_body(api, site_id, entity), field: "a" * cap}
    code, resp = call("POST", _url(site_id, entity), owner(api), body=ok)
    assert code == 201, resp
    site_id = create_site(api, slug="band2")
    too_long = {**_create_body(api, site_id, entity), field: "a" * (cap + 1)}
    code, resp = call("POST", _url(site_id, entity), owner(api), body=too_long)
    assert code == 400 and resp["path"] == field, resp


@pytest.mark.parametrize("entity", ["pages", "posts", "events", "media"])
def test_create_null_text_stores_empty_string(api, entity):
    site_id = create_site(api)
    field = "caption" if entity == "media" else "title"
    code, resp = call("POST", _url(site_id, entity), owner(api), body={**_create_body(api, site_id, entity), field: None})
    assert code == 201, resp
    key = {"pages": "page", "posts": "post", "events": "event", "media": "media"}[entity]
    assert resp[key][field] == ""


def test_create_null_key_is_treated_as_missing(api):
    site_id = create_site(api)
    assert call("POST", _url(site_id, "pages"), owner(api), body={"path": None})[0] == 400
    assert call("POST", _url(site_id, "media"), owner(api), body={"s3_key": None})[0] == 400
    code, resp = call("POST", _url(site_id, "posts"), owner(api), body={"slug": None, "title": "T"})
    assert code == 201 and resp["post"]["slug"]  # a generated slug, as before


UPDATE_FIELDS = [
    ("pages", "title"), ("pages", "body"), ("posts", "title"), ("posts", "body"), ("posts", "slug"),
    ("events", "title"), ("events", "event_date"), ("events", "venue"), ("events", "location"),
    ("media", "caption"),
]


def _created(api, site_id, entity):
    code, resp = call("POST", _url(site_id, entity), owner(api), body=_create_body(api, site_id, entity))
    assert code == 201, resp
    row = resp[{"pages": "page", "posts": "post", "events": "event", "media": "media"}[entity]]
    return row.get("path") or row["id"]


@pytest.mark.parametrize("entity,field", UPDATE_FIELDS)
def test_update_rejects_dict_and_stores_null_as_empty(api, entity, field):
    site_id = create_site(api)
    item = _created(api, site_id, entity)
    code, resp = call("PUT", _url(site_id, entity, item), owner(api), body={field: {"x": 1}})
    assert code == 400 and resp["path"] == field, resp
    if field == "slug":
        return  # a null slug is "no slug", which _validate_slug rejects as before
    code, resp = call("PUT", _url(site_id, entity, item), owner(api), body={field: None})
    assert code == 200, resp
    key = {"pages": "page", "posts": "post", "events": "event", "media": "media"}[entity]
    assert resp[key][field] == ""
    stored = call("GET", _url(site_id, entity, item), owner(api))[1][key]
    assert stored[field] == ""


def test_update_caps_title(api):
    site_id = create_site(api)
    item = _created(api, site_id, "events")
    code, resp = call("PUT", _url(site_id, "events", item), owner(api), body={"title": "a" * 201})
    assert code == 400 and resp["path"] == "title"


# --- F-4: render guard ------------------------------------------------------------------------------

def test_row_text_safe_replaces_non_strings_only():
    row = {"id": "m1", "title": {"x": 1}, "caption": 5, "body": None, "venue": "Hall", "location": ["x"],
           "event_date": 2026, "sort_order": 3}
    out = row_text_safe(row)
    assert out == {"id": "m1", "title": "", "caption": "", "body": "", "venue": "Hall", "location": "",
                   "event_date": "", "sort_order": 3}
    clean = {"id": "m1", "caption": "c"}
    assert row_text_safe(clean) is clean  # untouched rows are passed through as is
    assert row_text_safe({"id": "m1"}) == {"id": "m1"}  # missing keys are not added


def test_render_context_build_guards_rows():
    ctx = RenderContext.build(pages=[{"path": "about", "title": {"x": 1}}], posts=[{"slug": "p", "title": 3}],
                              events=[{"title": "E", "venue": {"v": 1}}],
                              media=[{"id": "m1", "s3_key": "acme/s1/a.jpg", "caption": {"x": 1}}])
    assert ctx.pages["about"]["title"] == "" and ctx.posts[0]["title"] == ""
    assert ctx.events[0]["venue"] == "" and ctx.media["m1"]["caption"] == ""


def test_compile_site_legacy_site_with_non_string_title_and_caption():
    snapshot = make_snapshot(
        pages=[{"path": "about", "title": {"x": 1}, "body": "<p>a</p>"}],
        posts=[{"slug": "hello", "title": 42, "body": "<p>h</p>", "excerpt": "", "featured_image_s3_key": ""}],
        events=[{"title": ["x"], "event_date": 20261201, "venue": {"v": 1}, "location": 3}],
        media=[{"s3_key": "acme/s1/photo.jpg", "caption": {"x": 1}}],
    )
    assert "editor" not in snapshot.site  # legacy (no-doc) compile branch
    bundle = compile_site(snapshot)
    html = "".join(b.decode() for p, b in bundle.files.items() if p.endswith(".html"))
    assert "{'x': 1}" not in html and "{&#39;x&#39;: 1}" not in html
    assert "<img" in bundle.files["gallery/index.html"].decode()


# --- F-5: \Z, not $ ---------------------------------------------------------------------------------

@pytest.mark.parametrize("pattern,value", [
    (_PATH_RE, "about"), (STYLE_COLOR_RE, "#abcdef"), (_COLOR_RE, "#abcdef"),
    (_FONT_RE, "Open Sans"), (_LENGTH_RE, "8px"), (_HEX_RE, "#abc"),
], ids=["path", "style-color", "color", "font", "length", "hex"])
def test_patterns_reject_trailing_newline(pattern, value):
    assert pattern.match(value)
    assert not pattern.match(value + "\n")


def test_trailing_newline_rejected_at_the_call_sites():
    assert link_href({"kind": "page", "path": "about\n"}) == ""
    assert parse_hex("#abc\n") is None
    assert "--brand-primary" not in branding_styles({"primary_color": "#123456\n"})


@pytest.mark.parametrize("value", ["١٢px", "1٢px", "١rem", "8.٥px"])
def test_length_rejects_non_ascii_digits(value):
    assert not _LENGTH_RE.match(value)


# --- F-6: bidi and C1 controls ----------------------------------------------------------------------

def test_text_strips_bidi_and_c1_and_keeps_legitimate_marks():
    v = text(100)
    assert v(f"a{RLO}b{CSI}c\u0080d\u009fe‪f⁦g⁩h", "p") == "abcdefgh"
    for keep in (RLM, "‎", "؜", ZWJ, "‌", "­", "﻿"):
        assert v(f"a{keep}b", "p") == f"a{keep}b"


def test_external_ok_rejects_bidi_and_c1():
    assert _external_ok("https://example.com/a")
    for ch in (RLO, CSI, "⁦", "‪"):
        assert not _external_ok(f"https://example.com/{ch}a")


@pytest.mark.parametrize("key", ["title", "description"])
@pytest.mark.parametrize("ch", [RLO, CSI, "⁨"])
def test_seo_rejects_bidi_and_c1(key, ch):
    with pytest.raises(DocValidationError) as e:
        validate_seo({key: f"a{ch}b"}, set())
    assert e.value.path == f"seo.{key}"


def test_seo_nel_is_whitespace_and_rtl_marks_are_kept():
    assert validate_seo({"title": f"a{NEL}b", "description": f"ש{RLM}x{ZWJ}y"}, set()) == {
        "title": "a b", "description": f"ש{RLM}x{ZWJ}y"}


def test_seo_save_with_rlo_is_400(api):
    site_id = create_site(api)
    code, resp = call("POST", _url(site_id, "pages"), owner(api), body={"path": "about", "seo": {"title": f"a{RLO}"}})
    assert code == 400 and resp["path"] == "seo.title", resp


def _put_site(api, site_id, body):
    return call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body=body)


@pytest.mark.parametrize("nav,path", [
    ({"items": [{"label": f"A{RLO}B", "link": {"kind": "home"}}]}, "nav.items[0].label"),
    ({"items": [{"label": f"G{CSI}", "children": []}]}, "nav.items[0].label"),
    ({"items": [{"label": "G", "children": [{"label": f"x{RLO}", "link": {"kind": "home"}}]}]},
     "nav.items[0].children[0].label"),
    ({"items": [{"label": "X", "link": {"kind": "external", "url": f"https://a.example/{RLO}"}}]},
     "nav.items[0].link.url"),
    ({"items": [{"label": "X", "link": {"kind": "page", "path": f"about{RLO}"}}]}, "nav.items[0].link.path"),
])
def test_nav_save_rejects_bidi_and_c1(api, nav, path):
    site_id = create_site(api)
    code, resp = _put_site(api, site_id, {"nav": nav})
    assert code == 400 and resp["path"] == path, resp
    assert "nav" not in DynamoDBTenantStore(api.table).get_site("acme", site_id)


def test_nav_save_accepts_nel_and_rtl_marks(api):
    site_id = create_site(api)
    nav = {"items": [{"label": f"a{NEL}b", "link": {"kind": "home"}}, {"label": f"ש{RLM}{ZWJ}", "link": {"kind": "home"}}]}
    code, resp = _put_site(api, site_id, {"nav": nav})
    assert code == 200, resp
    assert [i["label"] for i in resp["site"]["nav"]["items"]] == ["a b", f"ש{RLM}{ZWJ}"]


def test_stored_menu_with_bidi_still_renders_as_that_menu():
    stored = {"auto_add": False, "items": [{"label": f"Ab{RLO}out", "link": {"kind": "page", "path": "about"}}]}
    assert validate_nav(stored)["items"][0]["label"] == f"Ab{RLO}out"  # render-time validator unchanged
    html = header_of(page(snap(site_extra={"nav": stored})))
    assert f"Ab{RLO}out" in html
    assert "Privacy" not in html  # not the auto-nav


# --- F-7: font names --------------------------------------------------------------------------------

@pytest.mark.parametrize("font", ["Arial'", "it's", "''", "'Arial", "a''b", "Open Sans, 'Fira", "'"])
def test_font_rejects_unbalanced_or_empty_quotes(font):
    assert not _FONT_RE.match(font)
    assert "--brand-font" not in branding_styles({"font_family": font})


@pytest.mark.parametrize("font", ["Open Sans, 'Fira-Code'", "Georgia, 'Times New Roman'", "Poppins", "Merriweather",
                                  "'Lora', serif", "a" * 100])
def test_font_accepts_balanced_quotes_unchanged(font):
    assert _FONT_RE.match(font)
    assert f"--brand-font: {font}, sans-serif;" in branding_styles({"font_family": font})


def test_font_length_cap_kept():
    assert not _FONT_RE.match("a" * 101)
    assert not _FONT_RE.match("")
