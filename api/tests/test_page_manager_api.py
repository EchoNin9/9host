"""T-56 Part 1: page-manager API. Site PUT ``page_order`` / ``home_page`` (with the demoted ``_home``
slug), page POST/PUT ``seo``, cleanup on page DELETE and snapshot plumbing."""

import pytest

from publish_handler import _collect_content
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, cognito, create_site, owner, rsa_key  # noqa: F401


def _doc(html="<p>x</p>", title=""):
    return {"schema": 1, "root": {"props": {"title": title}},
            "content": [{"type": "RichText", "props": {"id": "b1", "html": html}}]}


def pages_url(site_id, path=""):
    return f"/api/tenant/sites/{site_id}/pages" + (f"/{path}" if path else "")


def add_page(api, site_id, path, **body):
    code, resp = call("POST", pages_url(site_id), owner(api), body={"path": path, **body})
    assert code == 201, resp
    return resp["page"]


def put_site(api, site_id, body):
    return call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body=body)


def store(api):
    return DynamoDBTenantStore(api.table)


def stored_site(api, site_id):
    return store(api).get_site("acme", site_id)


def stored_page(api, site_id, path):
    return store(api).get_content("acme", site_id, "PAGE", path)


def add_media(api, site_id, media_id="m1"):
    store(api).put_content("acme", site_id, "MEDIA", {"id": media_id, "s3_key": f"acme/{site_id}/a.png"})


@pytest.fixture
def site(api):
    site_id = create_site(api)
    for path in ("about", "contact", "team"):
        add_page(api, site_id, path, title=path.title())
    return site_id


# --- page order ------------------------------------------------------------------------------

def test_page_order_put_get_and_null(api, site):
    code, body = put_site(api, site, {"page_order": ["team", "about"]})
    assert code == 200, body
    assert body["site"]["page_order"] == ["team", "about"]
    assert stored_site(api, site)["page_order"] == ["team", "about"]
    assert call("GET", f"/api/tenant/sites/{site}", owner(api))[1]["site"]["page_order"] == ["team", "about"]
    assert "page_order" not in call("GET", "/api/tenant/sites", owner(api))[1]["sites"][0]
    assert put_site(api, site, {"name": "Other"})[1]["site"]["page_order"] == ["team", "about"]  # untouched
    code, body = put_site(api, site, {"page_order": None})
    assert code == 200 and "page_order" not in body["site"] and "page_order" not in stored_site(api, site)


@pytest.mark.parametrize("value,path,error", [
    ("about", "page_order", "must be a list"),
    (["about", "nope"], "page_order[1]", "unknown page"),
    (["about", "about"], "page_order[1]", "listed twice"),
    ([1], "page_order[0]", "must be a string"),
])
def test_page_order_400_writes_nothing(api, site, value, path, error):
    before = stored_site(api, site)
    code, body = put_site(api, site, {"page_order": value, "name": "Changed"})
    assert code == 400 and body == {"error": error, "path": path}
    assert stored_site(api, site) == before


def test_page_manager_writes_need_a_manager(api, site):
    store(api).put_member("acme", {"sub": "m-1", "role": "member", "name": "M"})
    member = cognito(api.key, "m-1")
    for body in ({"page_order": ["about"]}, {"home_page": "about"}):
        assert call("PUT", f"/api/tenant/sites/{site}", member, body=body)[0] == 403
    assert call("PUT", pages_url(site, "about"), member, body={"seo": {"title": "T"}})[0] == 403
    s = stored_site(api, site)
    assert "page_order" not in s and "home_page" not in s and "seo" not in stored_page(api, site, "about")


# --- home pointer ----------------------------------------------------------------------------

def test_home_page_set_and_clear(api, site):
    code, body = put_site(api, site, {"home_page": "about"})
    assert code == 200 and body["site"]["home_page"] == "about"
    assert stored_page(api, site, "about")["path"] == "about"  # no rename
    code, body = put_site(api, site, {"home_page": None})
    assert code == 200 and "home_page" not in body["site"] and "home_page" not in stored_site(api, site)


@pytest.mark.parametrize("value,error", [("nope", "unknown page"), (7, "must be a string")])
def test_home_page_400(api, site, value, error):
    code, body = put_site(api, site, {"home_page": value})
    assert code == 400 and body == {"error": error, "path": "home_page"}
    assert "home_page" not in stored_site(api, site)


def test_demoting_home_gives_it_a_stable_unique_slug(api, site):
    add_page(api, site, "_home", doc=_doc(title="About"))  # its title clashes with "about"
    assert put_site(api, site, {"home_page": "contact"})[0] == 200
    home = stored_page(api, site, "_home")
    assert home["public_path"] == "about-2" and home["path"] == "_home"
    _, listed = call("GET", pages_url(site), owner(api))
    assert {p["path"]: p.get("public_path") for p in listed["pages"]}["_home"] == "about-2"
    # renaming it or choosing other homes never changes the slug
    code, _ = call("PUT", pages_url(site, "_home"), owner(api), body={"title": "Brand new"})
    assert code == 200
    put_site(api, site, {"home_page": "team"})
    put_site(api, site, {"home_page": "_home"})  # back home: the pointer clears
    assert "home_page" not in stored_site(api, site)
    put_site(api, site, {"home_page": "about"})
    assert stored_page(api, site, "_home")["public_path"] == "about-2"
    # nobody else can take the slug
    code, body = call("POST", pages_url(site), owner(api), body={"path": "about-2", "title": "X"})
    assert code == 409, body


def test_home_created_after_a_pointer_is_demoted_at_once(api, site):
    put_site(api, site, {"home_page": "about"})
    page = add_page(api, site, "_home", doc=_doc(title="Welcome"))
    assert page["public_path"] == "welcome"


def test_richtext_site_home_is_never_given_a_slug(api, site):
    add_page(api, site, "_home", doc=_doc(title="Welcome"))
    code, _ = put_site(api, site, {"editor": "richtext", "home_page": "about"})
    assert code == 200
    assert "public_path" not in stored_page(api, site, "_home")


def test_no_path_changes_so_nav_and_footer_are_untouched(api, site):
    nav = {"auto_add": True, "items": [{"link": {"kind": "page", "path": "about"}}]}
    footer = {"links": [{"label": "Contact", "link": {"kind": "page", "path": "contact"}}]}
    assert put_site(api, site, {"nav": nav, "footer": footer})[0] == 200
    add_page(api, site, "_home", doc=_doc(title="Welcome"))
    before = stored_site(api, site)
    put_site(api, site, {"home_page": "about", "page_order": ["contact", "about"]})
    after = stored_site(api, site)
    assert after["nav"] == before["nav"] and after["footer"] == before["footer"]
    assert {p["path"] for p in store(api).list_content("acme", site, "PAGE")} == {"_home", "about", "contact", "team"}


# --- delete ----------------------------------------------------------------------------------

def test_deleting_a_page_drops_it_from_order_and_home(api, site):
    put_site(api, site, {"page_order": ["team", "about", "contact"], "home_page": "about"})
    assert call("DELETE", pages_url(site, "about"), owner(api))[0] == 204
    s = stored_site(api, site)
    assert s["page_order"] == ["team", "contact"] and "home_page" not in s
    assert call("DELETE", pages_url(site, "team"), owner(api))[0] == 204
    assert stored_site(api, site)["page_order"] == ["contact"]


# --- seo -------------------------------------------------------------------------------------

def test_seo_put_stores_normalized_and_null_removes(api, site):
    add_media(api, site)
    seo = {"title": " Tacos  & more ", "description": "D", "image": {"media_id": "m1"}, "noindex": True}
    code, body = call("PUT", pages_url(site, "about"), owner(api), body={"seo": seo})
    assert code == 200, body
    want = {"title": "Tacos & more", "description": "D", "image": {"media_id": "m1"}, "noindex": True}
    assert body["page"]["seo"] == want and stored_page(api, site, "about")["seo"] == want
    assert call("GET", pages_url(site, "about"), owner(api))[1]["page"]["seo"] == want
    listed = {p["path"]: p for p in call("GET", pages_url(site), owner(api))[1]["pages"]}
    assert listed["about"]["seo"] == want and "seo" not in listed["team"]
    code, body = call("PUT", pages_url(site, "about"), owner(api), body={"title": "Renamed"})
    assert body["page"]["seo"] == want  # untouched when absent
    for empty in (None, {}, {"title": "", "noindex": False}):
        call("PUT", pages_url(site, "about"), owner(api), body={"seo": seo})
        code, body = call("PUT", pages_url(site, "about"), owner(api), body={"seo": empty})
        assert code == 200 and "seo" not in body["page"] and "seo" not in stored_page(api, site, "about")


def test_seo_on_create(api, site):
    page = add_page(api, site, "menu", title="Menu", seo={"description": "Our menu"})
    assert page["seo"] == {"description": "Our menu"}


@pytest.mark.parametrize("seo,path,error", [
    ({"title": "x" * 71}, "seo.title", "longer than 70 characters"),
    ({"description": "x" * 201}, "seo.description", "longer than 200 characters"),
    ({"image": {"media_id": "nope"}}, "seo.image.media_id", "unknown media"),
    ({"image": "https://evil.example/x.png"}, "seo.image", "must be an object"),
    ({"image": {"media_id": "m1", "s3_key": "other/x"}}, "seo.image.s3_key", "unknown prop"),
    ({"noindex": 1}, "seo.noindex", "must be a boolean"),
    ({"keywords": "a"}, "seo.keywords", "unknown field"),
    ("title", "seo", "must be an object"),
])
def test_seo_400_writes_nothing(api, site, seo, path, error):
    add_media(api, site)
    before = stored_page(api, site, "about")
    code, body = call("PUT", pages_url(site, "about"), owner(api), body={"seo": seo, "title": "Changed"})
    assert code == 400 and body == {"error": error, "path": path}
    assert stored_page(api, site, "about") == before
    code, body = call("POST", pages_url(site), owner(api), body={"path": "new", "seo": seo})
    assert code == 400 and body["path"] == path
    assert stored_page(api, site, "new") is None


def test_snapshot_carries_seo_and_public_path_only_when_set(api, site):
    add_page(api, site, "_home", doc=_doc(title="Welcome"))
    put_site(api, site, {"home_page": "about"})
    call("PUT", pages_url(site, "about"), owner(api), body={"seo": {"title": "T"}})
    pages = {p["path"]: p for p in _collect_content(api.table, "acme", site, published_only=False)["pages"]}
    assert pages["about"]["seo"] == {"title": "T"}
    assert pages["_home"]["public_path"] == "welcome"
    assert set(pages["team"]) == {"path", "title", "body"}


def test_own_host_links_to_a_demoted_home_save_as_page_links(api, site):
    add_page(api, site, "_home", doc=_doc(title="Welcome"))
    put_site(api, site, {"home_page": "about"})
    own = {"kind": "external", "url": "https://band.echo9.net/welcome/"}
    code, body = put_site(api, site, {"nav": {"items": [{"label": "Old home", "link": own}]}})
    assert code == 200, body
    assert body["site"]["nav"]["items"][0]["link"] == {"kind": "page", "path": "welcome", "url": "", "new_tab": False}


# --- review round 1 (Capper): every path that makes another page home demotes _home ------------

def _apply_template(api, site_id, presets):
    from tests.test_templates_versioning import make_template

    make_template(api, presets=presets)
    code, body = put_site(api, site_id, {"template_id": "studio"})
    assert code == 200, body
    return body


def test_template_seeded_home_is_demoted_when_another_page_is_home(api, site):
    put_site(api, site, {"home_page": "about"})
    presets = {"_home": _doc(title="Welcome"), "welcome": _doc(title="Hello")}
    body = _apply_template(api, site, presets)
    assert sorted(body["seeded_pages"]) == ["_home", "welcome"]
    # unique against every page, the presets seeded in the same request included
    assert stored_page(api, site, "_home")["public_path"] == "welcome-2"


def test_template_preset_never_takes_a_demoted_home_slug(api, site):
    add_page(api, site, "_home", doc=_doc(title="Home"))
    put_site(api, site, {"home_page": "about"})
    assert stored_page(api, site, "_home")["public_path"] == "home"
    body = _apply_template(api, site, {"home": _doc(title="Preset home"), "extra": _doc(title="Extra")})
    assert body["seeded_pages"] == ["extra"]
    assert stored_page(api, site, "home") is None
    assert stored_page(api, site, "_home")["public_path"] == "home"


def test_template_seeding_without_a_pointer_leaves_home_alone(api, site):
    body = _apply_template(api, site, {"_home": _doc(title="Welcome")})
    assert body["seeded_pages"] == ["_home"]
    assert "public_path" not in stored_page(api, site, "_home")


def test_switching_to_blocks_with_a_pointer_demotes_home(api, site):
    put_site(api, site, {"editor": "richtext"})
    add_page(api, site, "_home", doc=_doc(title="Welcome"))
    put_site(api, site, {"home_page": "about"})
    assert "public_path" not in stored_page(api, site, "_home")  # richtext: _home is an ordinary page
    code, _ = put_site(api, site, {"editor": "blocks"})
    assert code == 200
    assert stored_page(api, site, "_home")["public_path"] == "welcome"
    # later unrelated saves keep it
    put_site(api, site, {"name": "Renamed"})
    assert stored_page(api, site, "_home")["public_path"] == "welcome"
