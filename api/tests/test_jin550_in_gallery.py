"""JIN-550: MEDIA ``in_gallery`` (owner decision JIN-510): a row stored with ``in_gallery: false`` (e.g. a
wide wordmark logo) is left out of /gallery/ and of Gallery ``source: all``; everything that looks a media
row up by id (LogoRow, Image, a selected Gallery) still resolves it. Stored only when false; a site with no
such row compiles byte-identically (the golden corpus checks that)."""

import pytest

from blocks import RenderContext, render_doc
from blocks.core import gallery_media, resolve_href
from publish_handler import _collect_content
from site_compiler import chrome_preview, compile_site
from tenant_store import DynamoDBTenantStore
from tests.test_chrome import snap
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tests.test_site_compiler import html_files, make_snapshot

OUT = {"in_gallery": False}


def _url(site_id, item=""):
    return f"/api/tenant/sites/{site_id}/media" + (f"/{item}" if item else "")


def _media_key(site_id, name="a.jpg", upload=True):
    import boto3

    key = f"acme/{site_id}/{name}"
    if upload:
        boto3.client("s3", region_name="us-east-1").put_object(Bucket="9host-media", Key=key, Body=b"x")
    return key


def _stored(site_id, item_id):
    return DynamoDBTenantStore().get_content("acme", site_id, "MEDIA", item_id)


def _create(api, site_id, name="a.jpg", **extra):
    code, resp = call("POST", _url(site_id), owner(api), body={"s3_key": _media_key(site_id, name), **extra})
    assert code == 201, resp
    return resp["media"]


# --- API ---------------------------------------------------------------------------------------------

BAD = ["false", "true", 0, 1, {"x": 1}, []]


@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_create_rejects_non_bool(api, bad):
    site_id = create_site(api)
    code, resp = call("POST", _url(site_id), owner(api), body={"s3_key": _media_key(site_id), "in_gallery": bad})
    assert code == 400, resp
    assert resp["path"] == "in_gallery" and resp["error"]
    assert call("GET", _url(site_id), owner(api))[1]["media"] == []


def test_create_validates_before_the_s3_head(api):
    """A bad flag is a 400 even when the object is missing (the HEAD would answer 404)."""
    site_id = create_site(api)
    body = {"s3_key": _media_key(site_id, "never-uploaded.jpg", upload=False), "in_gallery": "false"}
    code, resp = call("POST", _url(site_id), owner(api), body=body)
    assert code == 400 and resp["path"] == "in_gallery", resp


def test_create_false_is_stored(api):
    site_id = create_site(api)
    row = _create(api, site_id, in_gallery=False)
    assert row["in_gallery"] is False
    assert _stored(site_id, row["id"])["in_gallery"] is False
    assert call("GET", _url(site_id, row["id"]), owner(api))[1]["media"]["in_gallery"] is False
    assert call("GET", _url(site_id), owner(api))[1]["media"][0]["in_gallery"] is False


@pytest.mark.parametrize("value", [True, None, "absent"])
def test_create_true_null_or_absent_stores_nothing(api, value):
    site_id = create_site(api)
    row = _create(api, site_id, **({} if value == "absent" else {"in_gallery": value}))
    assert row["in_gallery"] is True  # GET default
    assert "in_gallery" not in _stored(site_id, row["id"])


@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_update_rejects_non_bool(api, bad):
    site_id = create_site(api)
    row = _create(api, site_id)
    code, resp = call("PUT", _url(site_id, row["id"]), owner(api), body={"in_gallery": bad, "caption": "new"})
    assert code == 400 and resp["path"] == "in_gallery", resp
    stored = _stored(site_id, row["id"])
    assert "in_gallery" not in stored and stored["caption"] == ""  # nothing written


def test_update_false_then_true_or_null_removes_the_key(api):
    site_id = create_site(api)
    row = _create(api, site_id, caption="Logo")
    never_touched = _stored(site_id, row["id"])
    for reset in (True, None):
        code, resp = call("PUT", _url(site_id, row["id"]), owner(api), body={"in_gallery": False})
        assert code == 200 and resp["media"]["in_gallery"] is False, resp
        assert _stored(site_id, row["id"])["in_gallery"] is False
        code, resp = call("PUT", _url(site_id, row["id"]), owner(api), body={"in_gallery": reset})
        assert code == 200 and resp["media"]["in_gallery"] is True, resp
        stored = _stored(site_id, row["id"])
        assert "in_gallery" not in stored
        # A reset row has exactly the never-touched row's attributes (only the stamp moved).
        assert {k: v for k, v in stored.items() if k != "updated_at"} == \
            {k: v for k, v in never_touched.items() if k != "updated_at"}


def test_update_without_the_field_keeps_it(api):
    site_id = create_site(api)
    row = _create(api, site_id, in_gallery=False)
    code, resp = call("PUT", _url(site_id, row["id"]), owner(api), body={"caption": "Wordmark"})
    assert code == 200 and resp["media"]["in_gallery"] is False and resp["media"]["caption"] == "Wordmark"


def test_get_defaults_to_true_for_a_legacy_row(api):
    site_id = create_site(api)
    row = _create(api, site_id)
    assert call("GET", _url(site_id, row["id"]), owner(api))[1]["media"]["in_gallery"] is True
    assert [m["in_gallery"] for m in call("GET", _url(site_id), owner(api))[1]["media"]] == [True]


# --- snapshot ----------------------------------------------------------------------------------------

def test_snapshot_passes_the_flag_only_when_false(api):
    site_id = create_site(api)
    shown = _create(api, site_id, "a.jpg", caption="Photo")
    hidden = _create(api, site_id, "logo.png", in_gallery=False)
    media = {m["id"]: m for m in _collect_content(DynamoDBTenantStore().table, "acme", site_id)["media"]}
    assert media[shown["id"]] == {"id": shown["id"], "s3_key": f"acme/{site_id}/a.jpg", "caption": "Photo"}
    assert media[hidden["id"]] == {"id": hidden["id"], "s3_key": f"acme/{site_id}/logo.png", "caption": "",
                                   "in_gallery": False}


# --- renderer ----------------------------------------------------------------------------------------

LOGO = {"id": "logo", "s3_key": "acme/s1/wordmark.png", "caption": "Wordmark", **OUT}
PHOTO = {"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "Photo"}


def test_gallery_media_keeps_order_and_accepts_a_mapping():
    rows = [PHOTO, LOGO, {"id": "m2", "s3_key": "k", "in_gallery": True}, {"id": "m3", "s3_key": "k"}]
    assert [m["id"] for m in gallery_media(rows)] == ["m1", "m2", "m3"]
    assert [m["id"] for m in gallery_media({m["id"]: m for m in rows})] == ["m1", "m2", "m3"]
    assert gallery_media([LOGO]) == [] and gallery_media([]) == []
    # Only a stored false excludes (the API writes nothing else, but a None or "false" is not False).
    assert len(gallery_media([{"id": "x", "in_gallery": None}, {"id": "y", "in_gallery": "false"}])) == 2


def test_gallery_page_skips_excluded_media():
    files = html_files(compile_site(make_snapshot(media=[LOGO, PHOTO])))
    gallery = files["gallery/index.html"]
    assert "acme/s1/photo.jpg" in gallery and "wordmark.png" not in gallery
    assert 'href="/gallery/"' in files["index.html"]  # nav link stays: one item is still shown


def test_all_media_excluded_means_no_gallery_page_link_or_sitemap_entry():
    bundle = compile_site(make_snapshot(media=[LOGO, {**PHOTO, **OUT}]))
    assert "gallery/index.html" not in bundle.files
    for path, html in html_files(bundle).items():
        assert "/gallery/" not in html, path
    assert "/gallery/" not in bundle.files["sitemap.xml"].decode()
    with_media = compile_site(make_snapshot(media=[LOGO, PHOTO]))
    assert "/gallery/" in with_media.files["sitemap.xml"].decode()


def test_chrome_preview_agrees_with_compile_site():
    labels = [n["label"] for n in chrome_preview(snap(media=[LOGO]))["nav"]]
    assert "Gallery" not in labels
    assert "Gallery" in [n["label"] for n in chrome_preview(snap(media=[LOGO, PHOTO]))["nav"]]


def _render(content, media, **kw):
    rctx = RenderContext.build(media=media, **kw)
    return render_doc({"schema": 1, "root": {"props": {"title": "t"}}, "content": content}, rctx)


def test_gallery_block_source_all_skips_but_selected_items_render():
    all_ = [{"type": "Gallery", "props": {"id": "g", "source": "all"}}]
    html = _render(all_, [LOGO, PHOTO])
    assert "photo.jpg" in html and "wordmark.png" not in html
    assert _render(all_, [LOGO]) == ""
    picked = [{"type": "Gallery", "props": {"id": "g", "source": "selected",
                                            "items": [{"media_id": "logo"}, {"media_id": "m1"}]}}]
    html = _render(picked, [LOGO, PHOTO])
    assert html.index("wordmark.png") < html.index("photo.jpg")


def test_logo_row_and_image_still_resolve_an_excluded_item():
    logos = [{"type": "LogoRow", "props": {"id": "l", "logos": [
        {"image": {"media_id": "logo"}, "alt": "Acme"}, {"image": {"media_id": "m1"}, "alt": "Photo"}]}},
        {"type": "Image", "props": {"id": "i", "image": {"media_id": "logo"}, "alt": "Acme"}}]
    html = _render(logos, [LOGO, PHOTO])
    assert html.count("wordmark.png") == 2


def test_resolve_href_drops_a_gallery_link_only_when_all_media_is_excluded():
    link = {"kind": "gallery"}
    assert resolve_href(link, RenderContext.build(media=[LOGO, PHOTO])) == "/gallery/"
    assert resolve_href(link, RenderContext.build(media=[LOGO])) == ""
    assert resolve_href(link, RenderContext.build(media=[])) == ""
    # Unchanged: block links check media only, not the module (ADR-0004 lead decision 4).
    assert resolve_href(link, RenderContext.build(media=[PHOTO], gallery=False)) == "/gallery/"


def test_module_off_still_has_no_gallery_page():
    bundle = compile_site(make_snapshot(media=[PHOTO], gallery=False))
    assert "gallery/index.html" not in bundle.files
