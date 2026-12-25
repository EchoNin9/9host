"""T-43/T-48: site header/footer/nav API (sparse overrides, menu), snapshot plumbing and
POST .../chrome-preview."""

import pytest

from publish_handler import _compile_inputs, pinned_chrome
from site_chrome import MAX_SITE_SETTINGS_BYTES, settings_size, validate_site_footer
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, cognito, create_site, owner, rsa_key, superadmin, tuser  # noqa: F401

SOCIAL = [{"network": "github", "url": "https://github.com/acme"}]


def put(api, site_id, body, token=None):
    return call("PUT", f"/api/tenant/sites/{site_id}", token or owner(api), body=body)


def preview(api, site_id, body, token=None):
    return call("POST", f"/api/tenant/sites/{site_id}/chrome-preview", token or owner(api), body=body)


def stored(api, site_id):
    return DynamoDBTenantStore(api.table).get_site("acme", site_id)


def test_put_stores_sparse_header_footer_and_null_removes(api):
    site_id = create_site(api)
    code, body = put(api, site_id, {"header": {"sticky": True, "layout": None}, "footer": {"social": SOCIAL}})
    assert code == 200, body
    assert body["site"]["header"] == {"sticky": True} and body["site"]["footer"] == {"social": SOCIAL}
    assert stored(api, site_id)["header"] == {"sticky": True}
    # single-site GET returns them; the list does not
    assert call("GET", f"/api/tenant/sites/{site_id}", owner(api))[1]["site"]["footer"] == {"social": SOCIAL}
    listed = call("GET", "/api/tenant/sites", owner(api))[1]["sites"][0]
    assert "header" not in listed and "footer" not in listed
    # an object replaces the stored object; omitting a key leaves it alone; null removes it
    assert put(api, site_id, {"header": {"layout": "split"}})[1]["site"]["header"] == {"layout": "split"}
    assert put(api, site_id, {"name": "Renamed"})[1]["site"]["header"] == {"layout": "split"}
    code, body = put(api, site_id, {"header": None, "footer": None})
    assert code == 200 and "header" not in body["site"] and "footer" not in body["site"]
    assert "header" not in stored(api, site_id) and "footer" not in stored(api, site_id)


@pytest.mark.parametrize("body,path", [
    ({"header": {"layout": "mega"}}, "header.layout"),
    ({"header": {"bogus": 1}}, "header.bogus"),
    ({"header": {"show_logo": False, "show_title": False}}, "header.show_title"),
    ({"footer": {"social": [{"network": "x", "url": "javascript:alert(1)"}]}}, "footer.social[0].url"),
    ({"footer": {"social": [{"network": "x", "url": "data:text/html,hi"}]}}, "footer.social[0].url"),
    ({"footer": {"social": [{"network": "x", "url": "x.com/acme"}]}}, "footer.social[0].url"),
    ({"footer": {"links": [{"label": "a", "link": {"kind": "external", "url": "javascript:1"}}]}},
     "footer.links[0].link.url"),
    ({"footer": {"layout": "mega"}}, "footer.layout"),
    ({"footer": "simple"}, "footer"),
])
def test_put_rejects_invalid_with_400_and_writes_nothing(api, body, path):
    site_id = create_site(api)
    before = stored(api, site_id)
    code, resp = put(api, site_id, {**body, "name": "Changed"})
    assert code == 400 and resp["path"] == path and resp["error"], resp
    assert stored(api, site_id) == before


def test_put_rejects_settings_over_32kb(api):
    site_id = create_site(api)
    big = {"columns": [{"heading": "h" * 60, "links": [
        {"label": "l" * 100, "link": {"kind": "external", "url": "https://example.com/" + "p" * 1500}}] * 8}] * 4}
    code, resp = put(api, site_id, {"footer": big})
    assert code == 400 and resp == {"error": "Site settings larger than 32 KB", "path": ""}


def test_put_size_check_uses_post_update_style(api):
    """§7: the 32 KB limit applies to the settings the PUT leaves behind. Shrinking style while growing
    header/footer in one request must not be checked against the old style (mixed old/new state)."""
    site_id = create_site(api)
    full_style = {"primary": "#112233", "secondary": "#223344", "accent": "#334455", "bg": "#fefefe",
                  "text": "#111111", "heading_font": "figtree", "body_font": "inter", "radius": "lg",
                  "spacing": "relaxed", "button": "soft"}
    assert put(api, site_id, {"style": full_style})[0] == 200
    header = {"sticky": True, "layout": "split"}
    link = {"label": "l" * 100, "link": {"kind": "external", "path": "", "new_tab": False,
                                         "url": "https://example.com/" + "p" * 800}}  # stored (normalized) form

    def footer(pad):
        return {"columns": [{"heading": "h" * 60, "links": [link] * 8}] * 4,
                "social": [{"network": "github", "url": "https://github.com/" + "a" * pad}]}

    pad = MAX_SITE_SETTINGS_BYTES - settings_size({"style": {}, "header": header, "footer": footer(0)})
    final = {"style": {}, "header": header, "footer": footer(pad)}
    assert validate_site_footer(footer(pad)) == footer(pad)
    assert settings_size(final) == MAX_SITE_SETTINGS_BYTES
    assert settings_size({**final, "style": full_style}) > MAX_SITE_SETTINGS_BYTES  # old style + new chrome
    code, resp = put(api, site_id, {"header": header, "footer": footer(pad)})  # keeps the large style
    assert code == 400 and resp == {"error": "Site settings larger than 32 KB", "path": ""}
    code, body = put(api, site_id, final)
    assert code == 200, body
    saved = stored(api, site_id)
    assert saved["style"] == {} and saved["header"] == header and saved["footer"] == footer(pad)


def test_footer_links_to_own_host_become_internal(api, monkeypatch):
    monkeypatch.setenv("DOMAINS", "echo9.net")
    site_id = create_site(api)
    DynamoDBTenantStore(api.table).put_content("acme", site_id, "PAGE", {"path": "about", "title": "About",
                                                                          "status": "PUBLISHED"})
    code, body = put(api, site_id, {"footer": {
        "links": [{"label": "Home", "link": {"kind": "external", "url": "https://band.echo9.net/"}}],
        "columns": [{"heading": "C", "links": [{"label": "About", "link": {"kind": "external",
                                                                           "url": "https://band.echo9.net/about/"}}]}]}})
    assert code == 200, body
    footer = body["site"]["footer"]
    assert footer["links"][0]["link"]["kind"] == "home"
    assert footer["columns"][0]["links"][0]["link"] == {"kind": "page", "path": "about", "url": "", "new_tab": False}


def test_member_cannot_put_or_preview(api):
    site_id = create_site(api)
    DynamoDBTenantStore(api.table).put_member("acme", {"sub": "m-1", "role": "member", "name": "M"})
    member = cognito(api.key, "m-1")
    assert put(api, site_id, {"header": {"sticky": True}}, member)[0] == 403
    assert preview(api, site_id, {"header": {"sticky": True}}, member)[0] == 403
    assert preview(api, site_id, {}, tuser(role="member"))[0] == 403
    assert preview(api, site_id, {}, tuser("mgr", role="manager"))[0] == 200
    assert call("POST", f"/api/tenant/sites/{site_id}/chrome-preview", None, body={})[0] == 401


def test_chrome_preview_renders_unsaved_settings(api):
    site_id = create_site(api)
    store = DynamoDBTenantStore(api.table)
    store.put_content("acme", site_id, "PAGE", {"path": "about", "title": "About", "status": "DRAFT"})
    put(api, site_id, {"footer": {"text": "Saved text"}})
    code, out = preview(api, site_id, {"header": {"layout": "minimal", "sticky": True}})
    assert code == 200, out
    assert out["header_html"].startswith('<header class="site-header site-header--minimal site-header--sticky">')
    assert '<p class="site-footer__text">Saved text</p>' in out["footer_html"]  # omitted key: saved value
    assert out["nav"] == [{"label": "About", "href": "/about/", "source": "auto", "resolved": True, "hidden": False,
                           "children": []}]
    code, out = preview(api, site_id, {"footer": None})  # null: inherit (no site footer)
    assert code == 200 and "Saved text" not in out["footer_html"]
    assert stored(api, site_id)["footer"] == {"text": "Saved text"}  # nothing is written
    assert "header" not in stored(api, site_id)


@pytest.mark.parametrize("body,path", [
    ({"header": {"layout": "mega"}}, "header.layout"),
    ({"footer": {"social": [{"network": "x", "url": "javascript:x"}]}}, "footer.social[0].url"),
    ({"style": {}}, "style"),
    ({"nav": {"items": [{"label": "x", "link": {"kind": "external", "url": "javascript:1"}}]}},
     "nav.items[0].link.url"),
    ({"nav": {"items": [{"link": {"kind": "home"}, "id": "dnd-1"}]}}, "nav.items[0].id"),
    ({"nav": "auto"}, "nav"),
])
def test_chrome_preview_errors(api, body, path):
    site_id = create_site(api)
    code, resp = preview(api, site_id, body)
    assert code == 400 and resp["path"] == path


def test_chrome_preview_unknown_site_404_and_admin_route(api):
    assert preview(api, "nope", {})[0] == 404
    site_id = create_site(api)
    code, out = call("POST", f"/api/admin/tenants/acme/sites/{site_id}/chrome-preview", superadmin(api), body={})
    assert code == 200 and "header_html" in out


def test_compile_inputs_carry_raw_header_footer_and_trigger(dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    dynamodb_table.put_item(Item={"pk": "TENANT#acme", "sk": "TENANT", "tier": "PRO"})
    store.put_template_head("studio", {"name": "S", "base_renderer": "musician-band", "latest_version": 0,
                                       "published_version": 0})
    old = {"header": {"show_logo": False, "nav_style": "minimal"}, "footer": {"text": "t", "links": []}}
    store.put_template_version("studio", {"tokens": {}, **old})                       # V1: pre-T-43
    store.put_template_version("studio", {"tokens": {}, "header": {"layout": "classic"}, "footer": {}})  # V2
    site = {"template_id": "studio", "template_version": 1, "editor": "blocks"}
    template, _, _ = _compile_inputs(store, "acme", site)
    assert template["header"] == old["header"] and template["chrome_v2_version"] is False
    template, _, _ = _compile_inputs(store, "acme", {**site, "template_version": 2})
    assert template["chrome_v2_version"] is True
    template, _, _ = _compile_inputs(store, "acme", {**site, "template_version": 2, "editor": "richtext"})
    assert "header" not in template and "chrome_v2_version" not in template  # blocks sites only
    assert pinned_chrome(None) == {"header": {}, "footer": {}, "chrome_v2_version": False}


def test_admin_template_versions_are_dense_and_accept_nav_style_alias(api):
    from tests.test_templates_versioning import T, make_template, sa
    make_template(api)
    code, v = sa(api, "POST", f"{T}/studio/versions", {"header": {"nav_style": "centered"}})
    assert code == 201 and v["header"] == {"layout": "centered", "sticky": False, "show_logo": True, "show_title": True}
    assert v["footer"]["layout"] == "simple" and v["footer"]["social"] == []
    code, bad = sa(api, "POST", f"{T}/studio/versions", {"footer": {"social": [{"network": "x", "url": "javascript:1"}]}})
    assert code == 400 and bad["path"] == "footer.social[0].url"


def test_publish_snapshot_from_admin_created_version_is_v2(api):
    """A version created through the admin API after T-43 is stored dense (has ``layout``), so a
    blocks site pinned to it compiles with chrome v2."""
    from publish_handler import _build_snapshot
    from site_compiler import compile_site
    from tests.test_templates_versioning import make_template
    make_template(api)
    site_id = create_site(api, slug="gig")
    code, _ = put(api, site_id, {"template_id": "studio"})
    assert code == 200
    store = DynamoDBTenantStore(api.table)
    site = store.get_site("acme", site_id)
    assert site.get("editor") == "blocks"
    template, features, media_base = _compile_inputs(store, "acme", site)
    assert template["chrome_v2_version"] is True
    snapshot = _build_snapshot(api.table, "acme", site_id, site, template, media_base, features,
                               published_only=True, generated_at="2026-12-08T00:00:00Z")
    html = compile_site(snapshot, mode="live").files["index.html"]
    html = html.decode() if isinstance(html, bytes) else html
    assert 'class="site-header site-header--classic"' in html and 'id="main"' in html


def test_admin_template_preview_shows_the_version_chrome(api):
    """The superadmin preview compiles what a blocks site pinned to the version will publish, except
    footer.social: the preview shows the version's social links as the sample site's own, and a
    pinned site shows only its own (JIN-499)."""
    from tests.test_templates_versioning import T, make_template, sa
    make_template(api)
    code, v = sa(api, "POST", f"{T}/studio/versions",
                 {"header": {"layout": "split", "sticky": True}, "footer": {"layout": "social", "social": SOCIAL}})
    assert code == 201, v
    code, out = sa(api, "POST", f"{T}/studio/preview", {"version": v["version"]})
    assert code == 200, out
    html = out["html"]
    assert 'site-header--split' in html and 'site-header--sticky' in html and 'id="main"' in html
    assert 'href="https://github.com/acme"' in html


def test_chrome_preview_inherited_footer_shows_no_template_social(api):
    """JIN-499: a site pinned to a version with footer social links, footer inherited (null), gets
    the version's footer layout but none of its social links; its own links still show."""
    from tests.test_templates_versioning import T, make_template, sa
    make_template(api)
    placeholders = [{"network": "instagram", "url": "https://instagram.com/example"},
                    {"network": "email", "url": "mailto:studio@example.com"}]
    code, v = sa(api, "POST", f"{T}/studio/versions", {"footer": {"layout": "social", "social": placeholders}})
    assert code == 201, v
    assert sa(api, "POST", f"{T}/studio/publish", {"version": v["version"]})[0] == 200
    site_id = create_site(api)
    assert put(api, site_id, {"template_id": "studio"})[0] == 200
    assert stored(api, site_id).get("editor") == "blocks"
    code, out = preview(api, site_id, {"footer": None})
    assert code == 200, out
    assert "site-footer--social" in out["footer_html"]
    assert not any(s["url"] in out["footer_html"] for s in placeholders)
    assert "site-footer__social" not in out["footer_html"]
    code, out = preview(api, site_id, {"footer": {"social": SOCIAL}})
    assert code == 200 and 'href="https://github.com/acme"' in out["footer_html"]
    assert "instagram.com/example" not in out["footer_html"]


def test_admin_template_preview_of_pre_t43_version_keeps_legacy_chrome(api):
    from tests.test_templates_versioning import T, make_template, sa
    make_template(api)
    store = DynamoDBTenantStore(api.table)
    n = store.put_template_version("studio", {"tokens": {}, "header": {"show_logo": True, "nav_style": "default"},
                                              "footer": {"text": "", "links": []}})
    code, out = sa(api, "POST", f"{T}/studio/preview", {"version": n})
    assert code == 200, out
    assert 'class="site-header' in out["html"] and 'site-header--classic' not in out["html"]


# --- T-48: site nav --------------------------------------------------------------------------

MENU = {"items": [{"link": {"kind": "page", "path": "about"}},
                  {"label": "More", "children": [{"label": "Shop", "link": {"kind": "external",
                                                                            "url": "https://shop.example.com"}}]},
                  {"link": {"kind": "page", "path": "old"}, "hidden": True}]}


def test_put_stores_nav_and_null_removes(api):
    site_id = create_site(api)
    code, body = put(api, site_id, {"nav": MENU})
    assert code == 200, body
    saved = body["site"]["nav"]
    assert saved["auto_add"] is True and len(saved["items"]) == 3 and saved["items"][2]["hidden"] is True
    assert saved["items"][0]["link"] == {"kind": "page", "path": "about", "url": "", "new_tab": False}
    assert stored(api, site_id)["nav"] == saved
    assert call("GET", f"/api/tenant/sites/{site_id}", owner(api))[1]["site"]["nav"] == saved
    assert "nav" not in call("GET", "/api/tenant/sites", owner(api))[1]["sites"][0]
    assert put(api, site_id, {"name": "Renamed"})[1]["site"]["nav"] == saved  # omitted: unchanged
    code, body = put(api, site_id, {"nav": None})
    assert code == 200 and "nav" not in body["site"] and "nav" not in stored(api, site_id)


@pytest.mark.parametrize("nav,path", [
    ({"items": [{"label": "x", "link": {"kind": "external", "url": "javascript:alert(1)"}}]}, "nav.items[0].link.url"),
    ({"items": [{"label": "x", "link": {"kind": "external", "url": "data:text/html,hi"}}]}, "nav.items[0].link.url"),
    ({"items": [{"label": "x", "link": {"kind": "external", "url": "shop.example.com"}}]}, "nav.items[0].link.url"),
    ({"items": [{"label": "G", "children": [{"label": "S", "children": []}]}]}, "nav.items[0].children[0].children"),
    ({"items": [{"link": {"kind": "home"}}] * 13}, "nav.items"),
    ({"items": [{"label": "x" * 61, "link": {"kind": "home"}}]}, "nav.items[0].label"),
    ({"items": [{"label": "a\x00b", "link": {"kind": "home"}}]}, "nav.items[0].label"),
    ({"items": [], "theme": "dark"}, "nav.theme"),
])
def test_put_rejects_invalid_nav_and_writes_nothing(api, nav, path):
    site_id = create_site(api)
    before = stored(api, site_id)
    code, resp = put(api, site_id, {"nav": nav, "name": "Changed"})
    assert code == 400 and resp["path"] == path and resp["error"], resp
    assert stored(api, site_id) == before


def test_nav_counts_toward_the_32kb_site_settings(api):
    site_id = create_site(api)
    item = {"label": "l" * 60, "link": {"kind": "external", "url": "https://example.com/" + "p" * 1800}}
    nav = {"items": [item] * 8}  # under 16 KB on its own
    footer = {"columns": [{"heading": "h" * 60, "links": [
        {"label": "l" * 100, "link": {"kind": "external", "url": "https://example.com/" + "p" * 500}}] * 8}] * 4}
    assert put(api, site_id, {"footer": footer})[0] == 200
    code, resp = put(api, site_id, {"nav": nav})
    assert code == 400 and resp == {"error": "Site settings larger than 32 KB", "path": ""}


def test_nav_links_to_own_host_become_internal(api, monkeypatch):
    monkeypatch.setenv("DOMAINS", "echo9.net")
    site_id = create_site(api)
    DynamoDBTenantStore(api.table).put_content("acme", site_id, "PAGE", {"path": "about", "title": "About",
                                                                          "status": "PUBLISHED"})
    code, body = put(api, site_id, {"nav": {"items": [
        {"label": "Home", "link": {"kind": "external", "url": "https://band.echo9.net/"}},
        {"label": "G", "children": [{"label": "About", "link": {"kind": "external",
                                                                "url": "https://band.echo9.net/about/"}}]}]}})
    assert code == 200, body
    items = body["site"]["nav"]["items"]
    assert items[0]["link"]["kind"] == "home"
    assert items[1]["children"][0]["link"] == {"kind": "page", "path": "about", "url": "", "new_tab": False}


def test_chrome_preview_renders_unsaved_nav(api):
    site_id = create_site(api)
    store = DynamoDBTenantStore(api.table)
    store.put_content("acme", site_id, "PAGE", {"path": "about", "title": "About", "status": "DRAFT"})
    store.put_content("acme", site_id, "PAGE", {"path": "team", "title": "Team", "status": "DRAFT"})
    code, out = preview(api, site_id, {"nav": MENU})
    assert code == 200, out
    assert [(n["label"], n["source"], n["resolved"], n["hidden"]) for n in out["nav"]] == [
        ("About", "listed", True, False), ("More", "listed", True, False), ("old", "listed", False, True),
        ("Team", "auto", True, False)]
    assert out["nav"][1]["children"][0]["href"] == "https://shop.example.com"
    assert '<details name="site-nav"><summary>More</summary>' in out["header_html"]
    assert '<details class="site-menu">' in out["header_html"] and "<script" not in out["header_html"]
    assert "nav" not in stored(api, site_id)  # nothing is written
    put(api, site_id, {"nav": MENU})
    code, out = preview(api, site_id, {"nav": None})  # null: the auto-nav
    assert code == 200 and [n["label"] for n in out["nav"]] == ["About", "Team"]
    assert {n["source"] for n in out["nav"]} == {"auto"}
