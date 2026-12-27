"""JIN-561: presigned S3 URLs never stored, rendered or published.

Helper units (media_urls), the render path (rewrite_body_media_urls / legacy_content_html / post
detail / block rich text), the save path (content_handler: POST body, PAGE body, PAGE doc), the
end-to-end compile and the publish guard. Every signing value below is a fake placeholder.
"""

import json
import logging

import pytest

from blocks import RenderContext, render_doc
from media_urls import (
    count_presigned_urls, has_presigned_url, is_signed_query, strip_presigned_in_doc_json, strip_presigned_urls,
)
from site_compiler import _guard_presigned, compile_site
from templates.base_layout import legacy_content_html, rewrite_body_media_urls
from tests.test_handlers_integration import api, call, cognito, create_site, owner, rsa_key  # noqa: F401
from tests.test_site_compiler import make_snapshot

T, S = "acme", "s1"
MARKERS = ("AWSAccessKeyId", "X-Amz-Signature", "X-Amz-Credential", "X-Amz-Security-Token",
           "x-amz-security-token", "Signature=", "Expires=")
FILE = "abcd1234-photo.png"
SIGV2_Q = "AWSAccessKeyId=ASIAFAKEFAKEFAKE&Signature=c2lnbmF0dXJl%2B&x-amz-security-token=VE9LRU4%3D&Expires=1767225600"
SIGV4_Q = ("X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=AKIDEXAMPLE%2F20260101%2Fus-east-1%2Fs3%2Faws4_request"
           "&X-Amz-Date=20260101T000000Z&X-Amz-Expires=3600&X-Amz-SignedHeaders=host"
           "&X-Amz-Security-Token=VE9LRU4&X-Amz-Signature=" + "ab" * 32)
S3_HOST = "https://9host-media.s3.amazonaws.com"


def amp(q: str) -> str:
    return q.replace("&", "&amp;")


def no_markers(text: str) -> bool:
    return not any(m.lower() in text.lower() for m in MARKERS)


# --- helper ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("query", [SIGV2_Q, SIGV4_Q, amp(SIGV2_Q), amp(SIGV4_Q)])
def test_signed_own_site_s3_url_becomes_stable_media_url(query):
    html = f'<img src="{S3_HOST}/{T}/{S}/{FILE}?{query}" alt="x">'
    assert is_signed_query(query)
    assert strip_presigned_urls(html, T, S, "/media/") == f'<img src="/media/{T}/{S}/{FILE}" alt="x">'


@pytest.mark.parametrize("query", [SIGV2_Q, amp(SIGV4_Q)])
def test_relative_media_url_with_signed_query_loses_the_query(query):
    html = f'<p><img src="/media/{T}/{S}/{FILE}?{query}"></p>'
    assert strip_presigned_urls(html, T, S, "/media/") == f'<p><img src="/media/{T}/{S}/{FILE}"></p>'
    # No tenant/site known: still query-less.
    assert strip_presigned_urls(html) == f'<p><img src="/media/{T}/{S}/{FILE}"></p>'


def test_foreign_host_signed_url_keeps_path_and_fragment_drops_query():
    html = f'<a href="https://other-bucket.s3.eu-west-1.amazonaws.com/docs/menu.pdf?{amp(SIGV4_Q)}#page=2">Menu</a>'
    out = strip_presigned_urls(html, T, S, "/media/")
    assert out == '<a href="https://other-bucket.s3.eu-west-1.amazonaws.com/docs/menu.pdf#page=2">Menu</a>'


def test_case_insensitive_signing_params():
    q = "x-amz-signature=1&X-AMZ-CREDENTIAL=2"
    assert is_signed_query(q)
    assert strip_presigned_urls(f"https://x.example/a.png?{q}") == "https://x.example/a.png"


@pytest.mark.parametrize("html", [
    '<a href="https://example.com/search?q=1&amp;b=2">n</a>',
    f'<img src="/media/{T}/{S}/{FILE}?v=3">',
    '<a href="https://example.com/?a=1&b=2">x</a>',
    "<p>Never paste X-Amz-Signature or AWSAccessKeyId values into a post.</p>",
    "<p>What? Really? x-amz-security-token is a header name.</p>",
])
def test_normal_urls_and_prose_are_untouched(html):
    assert not has_presigned_url(html)
    assert strip_presigned_urls(html, T, S, "/media/") is html


def test_text_url_and_entity_boundaries():
    text = f"See &quot;{S3_HOST}/{T}/{S}/{FILE}?{amp(SIGV2_Q)}&quot; and https://cdn.example/x.js?{SIGV4_Q}."
    out = strip_presigned_urls(text, T, S, "/media/")
    assert out == f"See &quot;/media/{T}/{S}/{FILE}&quot; and https://cdn.example/x.js"
    assert count_presigned_urls(text) == 2


def test_own_site_match_must_start_the_url():
    out = strip_presigned_urls(f"foo/{T}/{S}/{FILE}?{SIGV2_Q}", T, S, "/media/")
    assert out == f"foo/{T}/{S}/{FILE}"


def test_percent_encoded_nested_signed_url_in_a_query():
    share = "https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Fb.s3.amazonaws.com%2Fk%3FX-Amz-Signature%3Dab"
    assert strip_presigned_urls(share) == "https://www.facebook.com/sharer/sharer.php"


def test_long_runs_stay_fast():
    big = "data:image/png;base64," + "A" * 500_000 + "?x=1 " + "B" * 500_000
    assert strip_presigned_urls(big) is big


# --- render path -----------------------------------------------------------------------------------

def test_rewrite_body_media_urls_strips_signed_and_keeps_plain_queries():
    body = (f'<img src="{S3_HOST}/{T}/{S}/{FILE}?{amp(SIGV2_Q)}">'
            f'<img src="{S3_HOST}/{T}/{S}/b.png?sig=1">'
            f'<img src="/media/{T}/{S}/{FILE}?{amp(SIGV4_Q)}">')
    out = rewrite_body_media_urls(body, T, S, "/media/")
    assert out == (f'<img src="/media/{T}/{S}/{FILE}"><img src="/media/{T}/{S}/b.png?sig=1">'
                   f'<img src="/media/{T}/{S}/{FILE}">')


def test_legacy_content_html_without_site_still_strips():
    assert no_markers(legacy_content_html(f'<img src="{S3_HOST}/{T}/{S}/{FILE}?{SIGV2_Q}">', "", "", "/media/"))


def test_block_rich_text_paths_strip():
    rctx = RenderContext.build(tenant_slug=T, site_id=S, media_base="/media/")
    img = f'<p>x</p><img src="{S3_HOST}/{T}/{S}/{FILE}?{amp(SIGV4_Q)}">'
    doc = {"schema": 1, "root": {"props": {"title": "t"}}, "content": [
        {"type": "RichText", "props": {"id": "a", "html": img}},
        {"type": "FAQ", "props": {"id": "b", "heading": "", "items": [{"question": "q", "answer": img}]}},
    ]}
    html = render_doc(doc, rctx)
    assert no_markers(html) and f'src="/media/{T}/{S}/{FILE}"' in html


# --- end-to-end compile + guard --------------------------------------------------------------------

def _signed_img(q=SIGV2_Q):
    return f'<p>Hi</p><img src="{S3_HOST}/{T}/{S}/{FILE}?{amp(q)}" alt="p">'


@pytest.mark.parametrize("mode", ["live", "draft"])
def test_compile_post_body_legacy_page_body_and_page_doc_have_no_markers(mode):
    doc = {"schema": 1, "root": {"props": {"title": "Home"}}, "content": [
        {"type": "RichText", "props": {"id": "b1", "html": _signed_img(SIGV4_Q)}},
        {"type": "CallToAction", "props": {"id": "b2", "heading": "Menu", "text": "", "variant": "primary",
                                            "button": {"label": "PDF", "link": {
                                                "kind": "external",
                                                "url": f"https://other.s3.amazonaws.com/m.pdf?{SIGV4_Q}"}}}},
    ]}
    legacy = compile_site(make_snapshot(body=_signed_img()), mode)
    blocks = compile_site(make_snapshot(
        body=_signed_img(),
        site={"name": "Acme", "slug": "acme-band", "editor": "blocks"},
        pages=[{"path": "_home", "title": "Home", "body": "", "doc": json.dumps(doc)},
               {"path": "about", "title": "About", "body": _signed_img()}],
    ), mode)
    for bundle in (legacy, blocks):
        texts = {p: b.decode() for p, b in bundle.files.items()}
        assert texts["posts/hello/index.html"].count(f"/media/{T}/{S}/{FILE}") >= 1
        for path, text in texts.items():
            assert no_markers(text), path
    assert f'src="/media/{T}/{S}/{FILE}"' in legacy.files["about/index.html"].decode()
    assert 'href="https://other.s3.amazonaws.com/m.pdf"' in blocks.files["index.html"].decode()


def test_guard_strips_and_warns_without_logging_the_url(caplog):
    files = {
        "index.html": f'<meta name="description" content="see https://b.s3.amazonaws.com/k.png?{amp(SIGV2_Q)}">',
        "about/index.html": "<p>Mentions X-Amz-Signature only.</p>",
        "sitemap.xml": f"<loc>https://x/{T}/{S}/{FILE}?{amp(SIGV4_Q)}</loc>",
    }
    with caplog.at_level(logging.WARNING, logger="site_compiler"):
        out = _guard_presigned(files, T, S, "/media/")
    assert out["index.html"] == '<meta name="description" content="see https://b.s3.amazonaws.com/k.png">'
    assert out["about/index.html"] is files["about/index.html"]
    assert out["sitemap.xml"] == f"<loc>/media/{T}/{S}/{FILE}</loc>"
    msgs = [r.getMessage() for r in caplog.records]
    assert len(msgs) == 2 and all("presigned_url_stripped" in m for m in msgs)
    assert all(no_markers(m) and "ASIA" not in m for m in msgs)


def test_guard_covers_plain_text_fields_through_compile():
    snap = make_snapshot(
        events=[{"title": "Gig", "event_date": "2026-12-01", "venue": f"https://v.example/m.png?{SIGV2_Q}"}],
        site={"name": "Acme", "slug": "acme-band"},
    )
    for text in (b.decode() for b in compile_site(snap).files.values()):
        assert no_markers(text)


# --- save path -------------------------------------------------------------------------------------

def _raw(api, site_id, ctype, item_id):
    return api.table.get_item(Key={"pk": "TENANT#acme", "sk": f"SITE#{site_id}#{ctype}#{item_id}"})["Item"]


def _img(site_id, q=SIGV2_Q):
    return f'<p>x</p><img src="{S3_HOST}/acme/{site_id}/{FILE}?{amp(q)}" alt="p">'


def test_post_body_saved_stable_on_create_and_update(api):
    site_id = create_site(api)
    code, body = call("POST", f"/api/tenant/sites/{site_id}/posts", owner(api),
                      body={"slug": "p1", "title": "P", "body": _img(site_id)})
    assert code == 201, body
    post_id = body["post"]["id"]
    stored = _raw(api, site_id, "POST", post_id)["body"]
    assert no_markers(stored) and f'src="/media/acme/{site_id}/{FILE}"' in stored
    code, body = call("PUT", f"/api/tenant/sites/{site_id}/posts/{post_id}", owner(api),
                      body={"body": _img(site_id, SIGV4_Q)})
    assert code == 200, body
    assert no_markers(_raw(api, site_id, "POST", post_id)["body"]) and no_markers(body["post"]["body"])


def test_legacy_page_body_saved_stable(api):
    site_id = create_site(api)
    code, body = call("POST", f"/api/tenant/sites/{site_id}/pages", owner(api),
                      body={"path": "about", "title": "A", "body": _img(site_id)})
    assert code == 201, body
    assert f'src="/media/acme/{site_id}/{FILE}"' in _raw(api, site_id, "PAGE", "about")["body"]
    code, _ = call("PUT", f"/api/tenant/sites/{site_id}/pages/about", owner(api), body={"body": _img(site_id, SIGV4_Q)})
    assert code == 200
    assert no_markers(_raw(api, site_id, "PAGE", "about")["body"])


def test_page_doc_saved_stable_and_escapes_round_trip(api):
    site_id = create_site(api)
    tricky = 'He said "hi" \\ C:\\new\\table \\" done'
    html = f"<p>{tricky}</p>" + _img(site_id, SIGV4_Q)
    doc = {"schema": 1, "root": {"props": {"title": "About"}}, "content": [
        {"type": "RichText", "props": {"id": "b1", "html": html}},
        {"type": "CallToAction", "props": {"id": "b2", "heading": tricky, "text": "", "variant": "primary",
                                            "button": {"label": "PDF", "link": {
                                                "kind": "external",
                                                "url": f"https://other.s3.amazonaws.com/m.pdf?{SIGV2_Q}"}}}},
    ]}
    code, body = call("POST", f"/api/tenant/sites/{site_id}/pages", owner(api),
                      body={"path": "about", "title": "About", "doc": doc})
    assert code == 201, body
    row = _raw(api, site_id, "PAGE", "about")
    assert no_markers(row["doc"]) and no_markers(row["body"])
    stored = json.loads(row["doc"])
    assert stored["content"][1]["props"]["heading"] == tricky
    assert "\\ C:\\new\\table \\" in stored["content"][0]["props"]["html"]
    assert stored["content"][1]["props"]["button"]["link"]["url"] == "https://other.s3.amazonaws.com/m.pdf"
    assert f'src="/media/acme/{site_id}/{FILE}"' in stored["content"][0]["props"]["html"]


def test_any_page_save_cleans_a_doc_stored_before_the_fix(api):
    site_id = create_site(api)
    assert call("POST", f"/api/tenant/sites/{site_id}/pages", owner(api),
                body={"path": "about", "title": "A", "body": "<p>x</p>"})[0] == 201
    old_doc = {"schema": 1, "root": {"props": {"title": "A"}}, "content": [
        {"type": "RichText", "props": {"id": "b1", "html": 'q "\\" ' + _img(site_id)}}]}
    key = {"pk": "TENANT#acme", "sk": f"SITE#{site_id}#PAGE#about"}
    api.table.update_item(Key=key, UpdateExpression="SET #d = :d", ExpressionAttributeNames={"#d": "doc"},
                          ExpressionAttributeValues={":d": json.dumps(old_doc, separators=(",", ":"))})
    assert call("PUT", f"/api/tenant/sites/{site_id}/pages/about", owner(api), body={"title": "B"})[0] == 200
    stored = _raw(api, site_id, "PAGE", "about")["doc"]
    assert no_markers(stored)
    assert json.loads(stored)["content"][0]["props"]["html"].startswith('q "\\" <p>x</p>')


def test_doc_json_helper_never_edits_text():
    raw = json.dumps({"a": 'x "\\" ' + f"/media/{T}/{S}/{FILE}?{SIGV2_Q}", "b": ["\\\\?AWSAccessKeyId=1"]})
    out = json.loads(strip_presigned_in_doc_json(raw, T, S))
    assert out == {"a": f'x "\\" /media/{T}/{S}/{FILE}', "b": ["\\\\"]}  # backslashes kept
    assert strip_presigned_in_doc_json("{not json?AWSAccessKeyId=1", T, S) == "{not json?AWSAccessKeyId=1"
    clean = json.dumps({"a": "b"})
    assert strip_presigned_in_doc_json(clean, T, S) is clean


def test_stored_media_path_maps_onto_an_absolute_media_base():
    """Codex P2 on #208: the save path stores /media/{t}/{s}/...; an absolute CLOUDFRONT_MEDIA_URL must
    still serve it from the CDN. A URL already on the base is not rewritten twice."""
    cdn = "https://cdn.example/media/"
    body = (f'<img src="/media/{T}/{S}/{FILE}"><img src="/media/{T}/{S}/b.png?{amp(SIGV4_Q)}">'
            f'<img src="{S3_HOST}/{T}/{S}/c.png?{amp(SIGV2_Q)}"><img src="https://cdn.example/media/{T}/{S}/d.png">'
            f'<a href="/media/other/site/x.png">o</a>')
    out = rewrite_body_media_urls(body, T, S, cdn)
    assert out == (f'<img src="https://cdn.example/media/{T}/{S}/{FILE}">'
                   f'<img src="https://cdn.example/media/{T}/{S}/b.png">'
                   f'<img src="https://cdn.example/media/{T}/{S}/c.png">'
                   f'<img src="https://cdn.example/media/{T}/{S}/d.png">'
                   '<a href="/media/other/site/x.png">o</a>')
    # The default base leaves stored paths byte-identical.
    plain = f'<img src="/media/{T}/{S}/{FILE}">'
    assert rewrite_body_media_urls(plain, T, S, "/media/") == plain
