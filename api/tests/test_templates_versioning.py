"""T-32a: platform template data + versioning (ADR-0003 §5).

Store-level versioning/immutability, token/preset validation, seed idempotency, the superadmin
admin API (versions, publish, deprecate, preview, bulk upgrade), site pinning / "update to vN",
preset seeding on apply, and token emission only for block-editor sites.
"""

import json
import os
import sys

import pytest

from blocks import DocValidationError
from blocks.catalog import T50_BLOCKS, T51_BLOCKS, V1_BLOCKS
from publish_handler import _compile_inputs
from site_compiler import compile_site
from template_schema import validate_allowed_blocks, validate_page_presets, validate_tokens, validate_version
from templates.base_layout import template_tokens_css
from templates import TEMPLATE_RENDERERS, get_renderer
from tenant_store import DynamoDBTenantStore, InMemoryTenantStore
from tests.test_handlers_integration import api, call, owner, rsa_key, superadmin, tuser  # noqa: F401
from tests.test_site_compiler import make_snapshot

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
import seed_templates  # noqa: E402

DOC = {"schema": 1, "root": {"props": {"title": "About us"}},
       "content": [{"type": "RichText", "props": {"html": "<p>Hi<script>x</script></p>"}}]}


def _head(store, slug="tpl", **extra):
    return store.put_template_head(slug, {"name": slug, "tier_required": "FREE", "base_renderer": "personal-tech",
                                          "latest_version": 0, "published_version": 0, **extra})


# ---------------------------------------------------------------------------
# TenantStore
# ---------------------------------------------------------------------------


@pytest.fixture(params=["memory", "dynamodb"])
def store(request, dynamodb_table):
    return InMemoryTenantStore() if request.param == "memory" else DynamoDBTenantStore(dynamodb_table)


def test_versions_append_and_are_immutable(store):
    _head(store)
    assert store.put_template_version("tpl", {"tokens": {"primary": "#111"}}) == 1
    assert store.put_template_version("tpl", {"tokens": {"primary": "#222"}}) == 2
    assert store.get_template("tpl")["latest_version"] == 2
    with pytest.raises(KeyError):  # explicit existing n: conditional put refuses
        store.put_template_version("tpl", {"tokens": {"primary": "#999"}}, n=1)
    assert store.get_template_version("tpl", 1)["tokens"] == {"primary": "#111"}
    assert [v["version"] for v in store.list_template_versions("tpl")] == [1, 2]
    with pytest.raises(KeyError):
        store.put_template_version("missing", {})


def test_list_templates_returns_heads_only(store):
    _head(store, "a")
    _head(store, "b")
    store.put_template_version("a", {})
    store.put_template_version("a", {})
    assert [t["slug"] for t in store.list_templates()] == ["a", "b"]
    assert [v["version"] for v in store.list_template_versions("a")] == [1, 2]
    assert store.list_template_versions("b") == []


def test_head_create_only_conflicts(store):
    _head(store)
    with pytest.raises(KeyError):
        store.put_template_head("tpl", {"name": "x"}, create_only=True)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_token_validation():
    good = {"primary": "#ff0000", "secondary": "#0f0", "bg": "#ffffff", "text": "#111111",
            "heading_font": "Georgia, 'Times New Roman'", "body_font": "Inter", "radius": "8px", "spacing": "1.5rem"}
    assert validate_tokens(good, schema=1) == good  # pre-T-47 rule: free-text fonts (schema 2: test_tokens_v2)
    for bad in ({"primary": "red"}, {"primary": "#fff;}body{x:y"}, {"radius": "100px"}, {"radius": "8em"},
                {"spacing": "1rem;"}, {"body_font": "x</style>"}, {"nope": "#fff"}, {"primary": 3}):
        for schema in (1, 2):
            with pytest.raises(DocValidationError):
                validate_tokens(bad, schema=schema)
    css = template_tokens_css({"primary": "#ff0000", "radius": "8px", "bg": "url(x)"})
    assert "--template-primary: #ff0000;" in css and "--template-radius: 8px;" in css and "url(" not in css


def test_preset_and_allowed_blocks_validation():
    presets = validate_page_presets({"_home": DOC, "about": DOC})
    assert "<script" not in json.dumps(presets)  # richtext sanitized like a page save
    for path in ("admin", "blog", "About", "a/b", "_other"):
        with pytest.raises(DocValidationError):
            validate_page_presets({path: DOC})
    with pytest.raises(DocValidationError) as e:
        validate_page_presets({"about": {"schema": 1, "content": [{"type": "Nope", "props": {}}]}})
    assert e.value.path.startswith("page_presets.about.content[0]")
    assert validate_allowed_blocks(["Hero", "RichText"]) == {"Hero": True, "RichText": True}
    assert validate_allowed_blocks({"Columns": "pro", "Hero": False}) == {"Columns": "PRO"}
    with pytest.raises(DocValidationError):
        validate_allowed_blocks({"Script": True})
    with pytest.raises(DocValidationError):
        validate_version({"header": {"nav_style": "fancy"}})
    v = validate_version({"footer": {"text": "Hi", "links": [{"label": "X", "link": {"kind": "page", "path": "about"}}]}})
    # T-43: dense header/footer (ADR-0004 §3.1); nav_style is an input-only alias, never stored.
    assert v["header"] == {"layout": "classic", "sticky": False, "show_logo": True, "show_title": True}
    assert v["footer"]["text"] == "Hi" and v["footer"]["layout"] == "simple" and v["footer"]["show_copyright"] is True
    with pytest.raises(DocValidationError):
        validate_version({"footer": {"links": [{"label": "X", "link": {"kind": "external", "url": "javascript:x"}}]}})


# ---------------------------------------------------------------------------
# Seed migration
# ---------------------------------------------------------------------------


class CountingStore(InMemoryTenantStore):
    def __init__(self):
        super().__init__()
        self.writes = []

    def _put(self, item):
        self.writes.append(item["sk"])
        super()._put(item)

    def _set_attrs_if_exists(self, pk, sk, attrs):
        self.writes.append(sk)
        super()._set_attrs_if_exists(pk, sk, attrs)


NO_WRITES = {"heads_created": 0, "heads_updated": 0, "versions_created": 0, "token_versions_created": 0,
             "release_versions_created": 0, "token_release_versions_created": 0}
# T-60b, T-60f: versions the contrast token releases add per template (renderer CONTRAST_TOKENS):
# one each, two for personal-resume (in both releases).
TOKEN_RELEASE_VERSIONS = {s: sum(s in by_slug for _, by_slug, _ in seed_templates.TOKEN_RELEASES)
                          for s in TEMPLATE_RENDERERS}


def test_seed_migrates_legacy_heads_once():
    store = CountingStore()
    for t in seed_templates.TEMPLATES:  # prod today: legacy heads, possibly superadmin-edited
        store._put({"pk": "TENANT#_platform", "sk": f"TEMPLATE#{t['slug']}", "slug": t["slug"],
                    "name": "Edited", "tier_required": t["tier_required"], "components": t["components"]})
    store.writes.clear()

    n_legacy = len(seed_templates.TEMPLATES)
    n_v2 = len(seed_templates.V2_TEMPLATES)
    planned = {"heads_created": n_v2, "heads_updated": n_legacy, "versions_created": n_legacy + n_v2,
               "token_versions_created": n_legacy, "release_versions_created": n_legacy * 2,
               "token_release_versions_created": 6}
    assert seed_templates.seed(store, dry_run=True) == planned
    assert store.writes == []

    counts = seed_templates.seed(store)
    assert counts == planned
    # per legacy template: head SET, V0001, V0002 (T-47 tokens) + latest_version SET, V0003 (T-50 blocks) +
    # latest_version SET, V0004 (T-51 blocks) + latest_version SET; 6 contrast token versions (T-60b:
    # 4 templates, T-60f: 2) + latest_version SET each; plus 2 writes (head + V0001) per V2_TEMPLATES entry.
    assert len(store.writes) == 52 + 2 * n_v2
    assert all(pk == "TENANT#_platform" and sk.startswith("TEMPLATE#") for pk, sk in store.items)
    head = store.get_template("personal-tech")
    assert head["name"] == "Edited"  # never overwritten
    # V0002 (T-47 tokens), V0003 (T-50), V0004 (T-51 blocks) and V0005 (T-60b tokens) are appended
    # but not published.
    assert (head["base_renderer"], head["latest_version"], head["published_version"]) == ("personal-tech", 5, 1)
    v1 = store.get_template_version("personal-tech", 1)
    presets = {p: json.loads(d) for p, d in v1["page_presets"].items()}
    assert sorted(presets) == ["_home", "about", "contact", "projects"]  # "blog" is compiler-generated
    assert len(presets["_home"]["content"]) == 3  # hero, projects-preview, cta
    validate_page_presets(presets)

    store.writes.clear()
    assert seed_templates.seed(store) == NO_WRITES
    assert store.writes == []


def test_seed_creates_missing_templates_and_is_idempotent_on_dynamodb(dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    n_legacy = len(seed_templates.TEMPLATES)
    n_v2 = len(seed_templates.V2_TEMPLATES)
    assert seed_templates.seed(store) == {"heads_created": n_legacy + n_v2, "heads_updated": 0,
                                          "versions_created": n_legacy + n_v2,
                                          "token_versions_created": n_legacy,
                                          "release_versions_created": n_legacy * 2,
                                          "token_release_versions_created": 6}
    before = sorted(json.dumps(i, default=str, sort_keys=True) for i in dynamodb_table.scan()["Items"])
    # 5 legacy heads + versions (31) + 2 items (head + V0001) per V2_TEMPLATES entry
    assert len(before) == 31 + 2 * n_v2
    assert seed_templates.seed(store) == NO_WRITES
    assert sorted(json.dumps(i, default=str, sort_keys=True) for i in dynamodb_table.scan()["Items"]) == before


# ---------------------------------------------------------------------------
# Compile: tokens only for block-editor sites
# ---------------------------------------------------------------------------

TOKENS = {"primary": "#ff0000", "body_font": "Georgia"}


def test_tokens_emitted_only_for_blocks_sites():
    legacy = compile_site(make_snapshot(template={"slug": "personal-tech", "tokens": TOKENS}))
    assert legacy.files == compile_site(make_snapshot(template={"slug": "personal-tech"})).files
    assert b"--template-primary: #ff0000" not in legacy.files["style.css"]
    blocks_site = {"name": "A", "slug": "a", "editor": "blocks", "branding": {}}
    css = compile_site(make_snapshot(site=blocks_site, template={"slug": "personal-tech", "tokens": TOKENS}))
    assert b"--template-primary: #ff0000;" in css.files["style.css"]
    assert b"var(--brand-font, var(--template-body-font))" in css.files["style.css"]


def test_base_renderer_selects_renderer():
    a = compile_site(make_snapshot(template={"slug": "custom", "base_renderer": "musician-band"}))
    b = compile_site(make_snapshot(template={"slug": "musician-band"}))
    assert a.files == b.files


def test_publish_loads_pinned_version_tokens():
    store = InMemoryTenantStore()
    store.put_tenant("acme", {"tier": "PRO"})
    _head(store, published_version=2)
    store.put_template_version("tpl", {"tokens": {"primary": "#111111"}})
    store.put_template_version("tpl", {"tokens": {"primary": "#222222"}})
    site = {"template_id": "tpl", "editor": "blocks", "template_version": 1}
    assert _compile_inputs(store, "acme", site)[0]["tokens"] == {"primary": "#111111"}
    assert _compile_inputs(store, "acme", {**site, "template_version": None})[0]["tokens"] == {"primary": "#111111"}
    assert "tokens" not in _compile_inputs(store, "acme", {**site, "editor": "richtext"})[0]


# ---------------------------------------------------------------------------
# Admin API + sites (moto, full handler)
# ---------------------------------------------------------------------------

T = "/api/admin/templates"


def sa(api, method, path, body=None):
    return call(method, path, superadmin(api), tenant=None, body=body)


def make_template(api, slug="studio", tier="FREE", presets=None):
    code, body = sa(api, "POST", T, {"slug": slug, "name": "Studio", "tier_required": tier,
                                     "base_renderer": "musician-band"})
    assert code == 201, body
    assert body["latest_version"] == 0 and body["published_version"] == 0
    code, v = sa(api, "POST", f"{T}/{slug}/versions",
                 {"tokens": {"primary": "#123456"}, "page_presets": presets or {"_home": DOC, "about": DOC}})
    assert code == 201 and v["version"] == 1, v
    code, head = sa(api, "POST", f"{T}/{slug}/publish", {"version": 1})
    assert code == 200 and head["published_version"] == 1
    return head


def test_admin_template_lifecycle(api):
    assert sa(api, "POST", T, {"slug": "Bad Slug"})[0] == 400
    assert sa(api, "POST", T, {"slug": "x", "base_renderer": "nope"})[0] == 400
    make_template(api)
    assert sa(api, "POST", T, {"slug": "studio"})[0] == 409

    # draft V2 inherits omitted fields from V1
    code, v2 = sa(api, "POST", f"{T}/studio/versions", {"tokens": {"primary": "#654321"}})
    assert code == 201 and v2["version"] == 2 and sorted(v2["page_presets"]) == ["_home", "about"]
    code, bad = sa(api, "POST", f"{T}/studio/versions", {"tokens": {"primary": "red"}})
    assert code == 400 and bad["path"] == "tokens.primary"
    code, bad = sa(api, "POST", f"{T}/studio/versions", {"components": {}})
    assert code == 400

    code, head = sa(api, "GET", f"{T}/studio")
    assert code == 200 and head["latest_version"] == 2 and head["published_version"] == 1
    assert head["versions"] == [{"version": 1, "created_at": head["versions"][0]["created_at"], "published": True},
                                {"version": 2, "created_at": head["versions"][1]["created_at"], "published": False}]
    assert sa(api, "GET", f"{T}/studio/versions/2")[1]["tokens"] == {"primary": "#654321"}
    assert sa(api, "GET", f"{T}/studio/versions/9")[0] == 404
    assert sa(api, "POST", f"{T}/studio/publish", {"version": 7})[0] == 400

    code, head = sa(api, "PUT", f"{T}/studio", {"name": "Studio 2", "tier_required": "PRO"})
    assert code == 200 and head["name"] == "Studio 2" and head["tier_required"] == "PRO"
    assert sa(api, "PUT", f"{T}/studio", {"base_renderer": "evil"})[0] == 400
    assert [t["slug"] for t in sa(api, "GET", T)[1]["templates"]] == ["studio"]  # no version rows


def test_preview_returns_sandbox_safe_html(api):
    make_template(api)
    code, body = sa(api, "POST", f"{T}/studio/preview", {})
    assert code == 200 and body["version"] == 1 and body["preset"] == "_home"
    html = body["html"]
    assert "<script" not in html and "<style>" in html and "--template-primary: #123456;" in html
    assert 'rel="stylesheet"' not in html  # CSS inlined, nothing to fetch
    about = sa(api, "POST", f"{T}/studio/preview", {"preset": "about"})[1]["html"]
    assert "About us" in about and "<script" not in about
    assert sa(api, "POST", f"{T}/studio/preview", {"preset": "nope"})[0] == 404
    assert sa(api, "POST", f"{T}/studio/preview", {"version": 5})[0] == 400
    assert api.storage.objects == {}  # no storage write


def test_deprecate_hides_from_tenant_list_but_site_keeps_working(api):
    make_template(api)
    sa(api, "POST", T, {"slug": "draft-only", "base_renderer": "personal-tech"})  # never published
    assert [t["slug"] for t in call("GET", "/api/templates", owner(api))[1]["templates"]] == ["studio"]

    code, body = call("POST", "/api/tenant/sites", owner(api), body={"name": "Band", "slug": "band",
                                                                     "template_id": "studio"})
    assert code == 201 and body["site"]["template_version"] == 1
    site_id = body["site"]["id"]
    assert sa(api, "PUT", f"{T}/studio", {"deprecated": True})[1]["deprecated"] is True
    assert call("GET", "/api/templates", owner(api))[1]["templates"] == []
    assert call("GET", f"/api/tenant/sites/{site_id}", owner(api))[1]["site"]["template_id"] == "studio"
    assert call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"name": "Renamed", "template_id": "studio"})[0] == 200
    assert call("POST", "/api/tenant/sites", owner(api), body={"name": "New", "slug": "new", "template_id": "studio"})[0] == 400
    assert call("POST", "/api/tenant/sites", owner(api), body={"name": "N", "slug": "n2", "template_id": "draft-only"})[0] == 400
    assert sa(api, "PUT", f"{T}/studio", {"deprecated": False})[0] == 200
    assert [t["slug"] for t in call("GET", "/api/templates", owner(api))[1]["templates"]] == ["studio"]


def test_pin_update_available_and_update_to_published(api):
    make_template(api)
    site = call("POST", "/api/tenant/sites", owner(api), body={"name": "B", "slug": "b", "template_id": "studio"})[1]["site"]
    assert site["template_version"] == 1 and site["template_update_available"] is False
    sa(api, "POST", f"{T}/studio/versions", {"tokens": {"primary": "#000000"}})
    sa(api, "POST", f"{T}/studio/publish", {"version": 2})
    listed = call("GET", "/api/tenant/sites", owner(api))[1]["sites"][0]
    assert listed["template_version"] == 1 and listed["template_update_available"] is True

    path = f"/api/tenant/sites/{site['id']}/template-update"
    assert call("POST", path, tuser(role="member"))[0] == 403
    code, body = call("POST", path, owner(api))
    assert code == 200 and body["site"]["template_version"] == 2 and body["site"]["template_update_available"] is False


def test_bulk_upgrade_all_sites_on_template(api):
    make_template(api)
    api.table.put_item(Item={"pk": "TENANT#beta", "sk": "TENANT", "tier": "FREE", "name": "Beta"})
    a = call("POST", "/api/tenant/sites", owner(api), body={"name": "A", "slug": "sa", "template_id": "studio"})[1]["site"]
    store = DynamoDBTenantStore(api.table)
    b = store.put_site("beta", {"name": "B", "slug": "sb", "template_id": "studio", "template_version": 1})
    store.put_site("beta", {"name": "C", "slug": "sc", "template_id": "other"})
    sa(api, "POST", f"{T}/studio/versions", {})
    assert sa(api, "POST", f"{T}/studio/upgrade-sites", {"version": 9})[0] == 400

    code, body = sa(api, "POST", f"{T}/studio/upgrade-sites", {"version": 2})
    assert code == 200 and body["updated"] == 2
    assert {(s["tenant_slug"], s["site_id"]) for s in body["sites"]} == {("acme", a["id"]), ("beta", b["id"])}
    assert store.get_site("acme", a["id"])["template_version"] == 2
    assert store.get_site("beta", b["id"])["template_version"] == 2
    assert sa(api, "POST", f"{T}/studio/upgrade-sites", {"version": 2})[1]["updated"] == 0


def test_delete_refused_while_a_site_uses_template(api):
    make_template(api)
    site = call("POST", "/api/tenant/sites", owner(api), body={"name": "B", "slug": "b", "template_id": "studio"})[1]["site"]
    code, body = sa(api, "DELETE", f"{T}/studio")
    assert code == 409 and body["sites"] == 1
    call("DELETE", f"/api/tenant/sites/{site['id']}", owner(api))
    assert sa(api, "DELETE", f"{T}/studio")[0] == 204
    assert not [i for i in api.table.scan()["Items"] if i["sk"].startswith("TEMPLATE#studio")]


def test_apply_to_blocks_site_seeds_missing_preset_pages_only(api):
    make_template(api)
    site_id = call("POST", "/api/tenant/sites", owner(api), body={"name": "B", "slug": "b"})[1]["site"]["id"]
    call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"editor": "blocks"})
    pages = f"/api/tenant/sites/{site_id}/pages"
    assert call("POST", pages, owner(api), body={"path": "about", "title": "Mine", "body": "<p>mine</p>"})[0] == 201

    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"template_id": "studio"})
    assert code == 200 and body["seeded_pages"] == ["_home"] and body["site"]["template_version"] == 1
    store = DynamoDBTenantStore(api.table)
    assert store.get_content("acme", site_id, "PAGE", "about")["body"] == "<p>mine</p>"  # untouched
    home = store.get_content("acme", site_id, "PAGE", "_home")
    assert home["status"] == "DRAFT" and json.loads(home["doc"])["root"]["props"]["title"] == "About us"


def test_apply_to_richtext_site_does_not_seed(api):
    make_template(api)
    site_id = call("POST", "/api/tenant/sites", owner(api), body={"name": "B", "slug": "b"})[1]["site"]["id"]
    call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"editor": "richtext"})  # new sites default to blocks
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"template_id": "studio"})
    assert code == 200 and "seeded_pages" not in body
    assert DynamoDBTenantStore(api.table).list_content("acme", site_id, "PAGE") == []


def test_template_css_resolves_data_only_template(api):
    make_template(api)
    from tests.test_template_css import _get
    from templates import get_renderer
    resp = _get("/api/templates/studio/css")
    assert resp["statusCode"] == 200 and resp["body"] == get_renderer("musician-band").canvas_css()


# ---------------------------------------------------------------------------
# T-46b: the tenant site response carries the resolved base_renderer
# ---------------------------------------------------------------------------

def _site(api, site_id):
    code, body = call("GET", f"/api/tenant/sites/{site_id}", owner(api))
    assert code == 200, body
    return body["site"]


def _tenant_templates(api):
    return [t["slug"] for t in call("GET", "/api/templates", owner(api))[1]["templates"]]


def test_site_base_renderer_for_deprecated_data_only_template(api):
    make_template(api)  # data-only "studio" on musician-band
    code, body = call("POST", "/api/tenant/sites", owner(api), body={"name": "Band", "slug": "band",
                                                                     "template_id": "studio"})
    assert code == 201 and body["site"]["base_renderer"] == "musician-band"
    site_id = body["site"]["id"]
    sa(api, "PUT", f"{T}/studio", {"deprecated": True})
    assert "studio" not in _tenant_templates(api)  # the list the preview used to read
    assert _site(api, site_id)["base_renderer"] == "musician-band"
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"name": "Renamed"})
    assert code == 200 and body["site"]["base_renderer"] == "musician-band"


def test_site_base_renderer_for_above_tier_template(api):
    make_template(api)
    site_id = call("POST", "/api/tenant/sites", owner(api), body={"name": "B", "slug": "b",
                                                                  "template_id": "studio"})[1]["site"]["id"]
    sa(api, "PUT", f"{T}/studio", {"tier_required": "BUSINESS"})  # tenant acme is PRO
    assert "studio" not in _tenant_templates(api)
    assert _site(api, site_id)["base_renderer"] == "musician-band"
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api), body={"style": {"primary": "#123456"}})
    assert code == 200 and body["site"]["base_renderer"] == "musician-band"


def test_site_base_renderer_follows_head_and_is_never_stored(api):
    make_template(api)
    site_id = call("POST", "/api/tenant/sites", owner(api), body={"name": "B", "slug": "b",
                                                                  "template_id": "studio"})[1]["site"]["id"]
    # A client-sent value is ignored: not stored, not echoed.
    code, body = call("PUT", f"/api/tenant/sites/{site_id}", owner(api),
                      body={"name": "B2", "base_renderer": "personal-tech"})
    assert code == 200 and body["site"]["base_renderer"] == "musician-band"
    assert "base_renderer" not in DynamoDBTenantStore(api.table).get_site("acme", site_id)
    # Resolved per request from the head, so a superadmin repointing the template shows up.
    sa(api, "PUT", f"{T}/studio", {"base_renderer": "personal-resume"})
    assert _site(api, site_id)["base_renderer"] == "personal-resume"
    # The list endpoint stays lean (no per-site template reads).
    sites = call("GET", "/api/tenant/sites", owner(api))[1]["sites"]
    assert sites and all("base_renderer" not in s for s in sites)


def test_site_base_renderer_absent_without_template_and_builtin_without_head(api):
    code, body = call("POST", "/api/tenant/sites", owner(api), body={"name": "Plain", "slug": "plain",
                                                                     "base_renderer": "personal-tech"})
    assert code == 201 and "base_renderer" not in body["site"]
    site_id = body["site"]["id"]
    assert "base_renderer" not in _site(api, site_id)
    assert "base_renderer" not in DynamoDBTenantStore(api.table).get_site("acme", site_id)
    # A built-in renderer slug with no head row (pre-seed data) still resolves, as publish does.
    DynamoDBTenantStore(api.table).update_site("acme", site_id, {"template_id": "personal-tech"})
    assert _site(api, site_id)["base_renderer"] == "personal-tech"


def test_site_base_renderer_matches_publish_resolution():
    """renderer_slug is what the compiler uses, so the preview and the published site agree."""
    from site_compiler import DEFAULT_TEMPLATE, _renderer_for, renderer_slug
    from templates import get_renderer

    for template in ({"slug": "studio", "base_renderer": "musician-band"}, {"slug": "personal-tech"},
                     {"slug": "old-fork", "forked_from": "personal-resume"}, {"slug": "unknown"}, None):
        assert type(_renderer_for(template)) is type(get_renderer(renderer_slug(template)))
    assert renderer_slug({"slug": "unknown"}) == DEFAULT_TEMPLATE
    assert renderer_slug({"slug": "x", "base_renderer": " Musician-Band "}) == "musician-band"

# ---------------------------------------------------------------------------
# Seed: T-50 block release (lead decision on JIN-83: allowed_blocks is an explicit allowlist)
# ---------------------------------------------------------------------------

def test_seed_v0001_and_v0002_allow_the_v1_blocks_then_v0003_adds_t50_and_v0004_t51():
    store = InMemoryTenantStore()
    seed_templates.seed(store, now="2026-12-09T00:00:00+00:00")
    for t in seed_templates.TEMPLATES:
        v1, v2, v3 = (store.get_template_version(t["slug"], n) for n in (1, 2, 3))
        # V0001 is what stage and prod already store; V0002 (T-47) is what the develop seed wrote
        # before this change, so a fresh environment matches both.
        assert list(v1["allowed_blocks"]) == list(V1_BLOCKS)
        assert list(v2["allowed_blocks"]) == list(V1_BLOCKS) and v2["tokens_schema"] == 2
        assert v3["allowed_blocks"] == {**{b: True for b in V1_BLOCKS}, **{b: True for b in T50_BLOCKS}}
        # Everything else is the V0002 row unchanged: tokens, tokens_schema and legacy chrome (ADR-0004 §0, §3.2).
        same = {k: v for k, v in v2.items() if k not in ("allowed_blocks", "version")}
        assert {k: v for k, v in v3.items() if k not in ("allowed_blocks", "version")} == same
        assert v3["tokens"] == v2["tokens"] and v3["tokens"] and "layout" not in v3["header"]
        # V0004 (T-51) is V0003 unchanged plus the six T-51 blocks.
        v4 = store.get_template_version(t["slug"], 4)
        assert v4["allowed_blocks"] == {**v3["allowed_blocks"], **{b: True for b in T51_BLOCKS}}
        assert list(v4["allowed_blocks"])[-6:] == list(T51_BLOCKS)
        assert {k: v for k, v in v4.items() if k not in ("allowed_blocks", "version")} == same
        head = store.get_template(t["slug"])
        assert (head["latest_version"], head["published_version"]) == (4 + TOKEN_RELEASE_VERSIONS[t["slug"]], 1)


def test_seed_release_copies_the_latest_superadmin_version_verbatim():
    store = InMemoryTenantStore()
    seed_templates.seed(store)
    slug = "musician-band"
    # A superadmin version after the seed already lists the blocks: nothing more is written.
    assert seed_templates.seed(store) == NO_WRITES
    # Prod-like: V0001 exists, then a superadmin V0002 with tokens and a dense header, no T-50 blocks.
    store2 = InMemoryTenantStore()
    for t in seed_templates.TEMPLATES:
        store2.put_template_head(t["slug"], {"name": t["name"], "latest_version": 1, "published_version": 1,
                                             "base_renderer": t["slug"]})
        store2.put_template_version(t["slug"], seed_templates.v1_version(t, "2026-01-01"), n=1)
    custom = validate_version({"tokens": {"primary": "#ff0000"}, "allowed_blocks": ["Hero", "RichText"],
                               "header": {"layout": "centered"}})
    custom["page_presets"] = {}
    custom["created_at"] = "2026-06-01"
    assert store2.put_template_version(slug, custom) == 2
    store2.update_template_head(slug, {"published_version": 2})
    with pytest.MonkeyPatch.context() as m:
        m.setattr(seed_templates, "V2_TEMPLATES", [])
        counts = seed_templates.seed(store2, now="2026-12-09")
    assert counts["release_versions_created"] == 10 and counts["versions_created"] == 0
    v3, v4 = store2.get_template_version(slug, 3), store2.get_template_version(slug, 4)
    assert v3["allowed_blocks"] == {"Hero": True, "RichText": True, **{b: True for b in T50_BLOCKS}}
    assert v4["allowed_blocks"] == {**v3["allowed_blocks"], **{b: True for b in T51_BLOCKS}}
    for v in (v3, v4):
        assert v["tokens"] == {"primary": "#ff0000"} and v["header"] == custom["header"]
        assert v["created_at"] == "2026-12-09"
    assert store2.get_template_version(slug, 2)["allowed_blocks"] == {"Hero": True, "RichText": True}  # untouched
    head = store2.get_template(slug)
    # V0005: the T-60f contrast tokens layered over the superadmin's (as T-60b does), unpublished.
    assert (head["latest_version"], head["published_version"]) == (5, 2)
    assert store2.get_template_version(slug, 5)["tokens"] == get_renderer(slug).CONTRAST_TOKENS


def test_seed_release_never_re_adds_blocks_a_superadmin_removed():
    store = InMemoryTenantStore()
    seed_templates.seed(store)
    slug = "personal-tech"
    v5 = store.get_template_version(slug, 5)  # V0004 + the T-60b tokens
    trimmed = {k: v for k, v in v5.items() if k != "version"}
    trimmed["allowed_blocks"] = {b: True for b in V1_BLOCKS}  # superadmin dropped every T-50 and T-51 block
    assert store.put_template_version(slug, trimmed) == 6
    assert seed_templates.seed(store) == NO_WRITES
    assert store.get_template(slug)["latest_version"] == 6
    # Dropping only the T-51 blocks is kept too.
    only_t50 = {**trimmed, "allowed_blocks": {**trimmed["allowed_blocks"], **{b: True for b in T50_BLOCKS}}}
    assert store.put_template_version(slug, only_t50) == 7
    assert seed_templates.seed(store) == NO_WRITES


def test_seed_t51_release_on_an_environment_that_already_has_the_t50_release(store, capsys, monkeypatch):
    """Stage and prod after T-50: V0001, V0002 (tokens) and V0003 (T-50) exist and none is edited;
    the seed appends only V0004 = V0003 + the T-51 blocks, on a dry run and for real."""
    for t in seed_templates.TEMPLATES:
        store.put_template_head(t["slug"], {"name": t["name"], "latest_version": 1, "published_version": 1,
                                            "base_renderer": t["slug"]})
        store.put_template_version(t["slug"], seed_templates.v1_version(t, "2026-01-01"), n=1)
    monkeypatch.setattr(seed_templates, "TOKEN_RELEASES", ())  # the T-51 run, before T-60b existed
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    with monkeypatch.context() as m:  # the T-50 seed run (before this release existed)
        m.setattr(seed_templates, "BLOCK_RELEASES", seed_templates.BLOCK_RELEASES[:1])
        seed_templates.seed(store, now="2026-12-09")
    before = {t["slug"]: [store.get_template_version(t["slug"], n) for n in (1, 2, 3)]
              for t in seed_templates.TEMPLATES}
    capsys.readouterr()
    planned = seed_templates.seed(store, dry_run=True)
    assert planned == {**NO_WRITES, "release_versions_created": 5}
    assert "V0004 (V0003 + T-51 blocks)" in capsys.readouterr().out
    assert seed_templates.seed(store, now="2026-12-10") == planned
    for t in seed_templates.TEMPLATES:
        assert [store.get_template_version(t["slug"], n) for n in (1, 2, 3)] == before[t["slug"]]  # untouched
        v3, v4 = before[t["slug"]][2], store.get_template_version(t["slug"], 4)
        assert v4["allowed_blocks"] == {**v3["allowed_blocks"], **{b: True for b in T51_BLOCKS}}
        assert {k: v for k, v in v4.items() if k not in ("allowed_blocks", "version", "created_at")} == \
            {k: v for k, v in v3.items() if k not in ("allowed_blocks", "version", "created_at")}
        head = store.get_template(t["slug"])
        assert (head["latest_version"], head["published_version"]) == (4, 1)
    assert seed_templates.seed(store) == NO_WRITES


def test_writer_journal_seed_and_free_tier_visibility(api, dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    head = store.get_template("writer-journal")
    assert head["tier_required"] == "FREE"
    assert head["published_version"] == 0
    # Unpublished draft is hidden from tenant gallery until superadmin publishes V1.
    assert "writer-journal" not in _tenant_templates(api)
    code, _ = sa(api, "POST", f"{T}/writer-journal/publish", {"version": 1})
    assert code == 200
    # Once published, FREE tier template is visible to any tenant (including FREE).
    store.update_tenant("acme", {"tier": "FREE"})
    code, body = call("GET", "/api/templates", owner(api))
    assert code == 200
    match = next(t for t in body["templates"] if t["slug"] == "writer-journal")
    assert match["tier_required"] == "FREE"
    assert match["published_version"] == 1


def test_boutique_studio_seed_and_business_tier_gating(api, dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    head = store.get_template("boutique-studio")
    assert head["tier_required"] == "BUSINESS"
    assert head["published_version"] == 0
    # Unpublished draft is hidden from tenant gallery until superadmin publishes V1.
    assert "boutique-studio" not in _tenant_templates(api)
    code, _ = sa(api, "POST", f"{T}/boutique-studio/publish", {"version": 1})
    assert code == 200

    # FREE and PRO tenants cannot see or select boutique-studio.
    for tier in ("FREE", "PRO"):
        store.update_tenant("acme", {"tier": tier})
        assert "boutique-studio" not in _tenant_templates(api)
        code, body = call("POST", "/api/tenant/sites", owner(api), body={
            "name": "Studio Test",
            "slug": f"studio-{tier.lower()}",
            "template_id": "boutique-studio",
        })
        assert code == 403 and "BUSINESS" in body["error"]

    # BUSINESS and VIP tenants can see and select boutique-studio once published.
    for tier in ("BUSINESS", "VIP"):
        store.update_tenant("acme", {"tier": tier})
        code, body = call("GET", "/api/templates", owner(api))
        assert code == 200
        match = next(t for t in body["templates"] if t["slug"] == "boutique-studio")
        assert match["tier_required"] == "BUSINESS"
        assert match["published_version"] == 1
        code, res = call("POST", "/api/tenant/sites", owner(api), body={
            "name": f"Studio {tier}",
            "slug": f"studio-{tier.lower()}",
            "template_id": "boutique-studio",
        })
        assert code == 201 and res["site"]["template_id"] == "boutique-studio"


def test_seed_release_keeps_the_meaning_of_an_empty_allowlist(monkeypatch):
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    store = InMemoryTenantStore()
    for t in seed_templates.TEMPLATES:
        store.put_template_head(t["slug"], {"name": t["name"], "latest_version": 2, "published_version": 1,
                                            "base_renderer": t["slug"]})
        store.put_template_version(t["slug"], seed_templates.v1_version(t, "2026-01-01"), n=1)
        v = seed_templates.v2_version(t, "2026-01-02")
        v["allowed_blocks"] = {}  # a superadmin's latest version with an empty allowlist
        store.put_template_version(t["slug"], v, n=2)
    # No block release; the token releases copy the empty allowlist verbatim (its meaning kept).
    assert seed_templates.seed(store) == {**NO_WRITES,
                                          "token_release_versions_created": sum(TOKEN_RELEASE_VERSIONS.values())}
    for t in seed_templates.TEMPLATES:
        latest = 2 + TOKEN_RELEASE_VERSIONS[t["slug"]]
        assert store.get_template(t["slug"])["latest_version"] == latest
        assert store.get_template_version(t["slug"], latest)["allowed_blocks"] == {}
    assert seed_templates.seed(store) == NO_WRITES


def test_seed_release_recovers_from_a_partial_earlier_run(store, capsys, monkeypatch):
    """V0002 written but the run died before moving the head (head still at 1): the release must
    write V0003 explicitly and move the head, not compute head + 1 = 2 and abort the seed."""
    monkeypatch.setattr(seed_templates, "TOKEN_RELEASES", ())  # T-60b: test_template_contrast.py
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    for t in seed_templates.TEMPLATES:
        store.put_template_head(t["slug"], {"name": t["name"], "latest_version": 1, "published_version": 1,
                                            "base_renderer": t["slug"]})
        store.put_template_version(t["slug"], seed_templates.v1_version(t, "2026-01-01"), n=1)
        store.put_template_version(t["slug"], seed_templates.v2_version(t, "2026-01-02"), n=2)
    planned = seed_templates.seed(store, dry_run=True)
    assert planned["release_versions_created"] == 10 and planned["token_versions_created"] == 0
    out = capsys.readouterr().out  # the dry run stacks T-51 on the planned (unwritten) T-50 version
    assert "V0003 (V0002 + T-50 blocks)" in out and "V0004 (V0003 + T-51 blocks)" in out
    counts = seed_templates.seed(store, now="2026-12-10")
    assert counts == {**NO_WRITES, "release_versions_created": 10}
    for t in seed_templates.TEMPLATES:
        v2, v3 = store.get_template_version(t["slug"], 2), store.get_template_version(t["slug"], 3)
        assert v3["allowed_blocks"] == {**v2["allowed_blocks"], **{b: True for b in T50_BLOCKS}}
        assert v3["tokens"] == v2["tokens"] and v3["created_at"] == "2026-12-10"
        v4 = store.get_template_version(t["slug"], 4)
        assert v4["allowed_blocks"] == {**v3["allowed_blocks"], **{b: True for b in T51_BLOCKS}}
        head = store.get_template(t["slug"])
        assert (head["latest_version"], head["published_version"]) == (4, 1)
    assert seed_templates.seed(store) == NO_WRITES


def test_writer_journal_seed_and_free_tier_visibility(api, dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    head = store.get_template("writer-journal")
    assert head["tier_required"] == "FREE"
    assert head["published_version"] == 0
    # Unpublished draft is hidden from tenant gallery until superadmin publishes V1.
    assert "writer-journal" not in _tenant_templates(api)
    code, _ = sa(api, "POST", f"{T}/writer-journal/publish", {"version": 1})
    assert code == 200
    # Once published, FREE tier template is visible to any tenant (including FREE).
    store.update_tenant("acme", {"tier": "FREE"})
    code, body = call("GET", "/api/templates", owner(api))
    assert code == 200
    match = next(t for t in body["templates"] if t["slug"] == "writer-journal")
    assert match["tier_required"] == "FREE"
    assert match["published_version"] == 1


def test_boutique_studio_seed_and_business_tier_gating(api, dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    head = store.get_template("boutique-studio")
    assert head["tier_required"] == "BUSINESS"
    assert head["published_version"] == 0
    # Unpublished draft is hidden from tenant gallery until superadmin publishes V1.
    assert "boutique-studio" not in _tenant_templates(api)
    code, _ = sa(api, "POST", f"{T}/boutique-studio/publish", {"version": 1})
    assert code == 200

    # FREE and PRO tenants cannot see or select boutique-studio.
    for tier in ("FREE", "PRO"):
        store.update_tenant("acme", {"tier": tier})
        assert "boutique-studio" not in _tenant_templates(api)
        code, body = call("POST", "/api/tenant/sites", owner(api), body={
            "name": "Studio Test",
            "slug": f"studio-{tier.lower()}",
            "template_id": "boutique-studio",
        })
        assert code == 403 and "BUSINESS" in body["error"]

    # BUSINESS and VIP tenants can see and select boutique-studio once published.
    for tier in ("BUSINESS", "VIP"):
        store.update_tenant("acme", {"tier": tier})
        code, body = call("GET", "/api/templates", owner(api))
        assert code == 200
        match = next(t for t in body["templates"] if t["slug"] == "boutique-studio")
        assert match["tier_required"] == "BUSINESS"
        assert match["published_version"] == 1
        code, res = call("POST", "/api/tenant/sites", owner(api), body={
            "name": f"Studio {tier}",
            "slug": f"studio-{tier.lower()}",
            "template_id": "boutique-studio",
        })
        assert code == 201 and res["site"]["template_id"] == "boutique-studio"


def test_cafe_restaurant_seed_and_pro_tier_gating(api, dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    head = store.get_template("cafe-restaurant")
    assert head["tier_required"] == "PRO"
    assert head["published_version"] == 0
    # Unpublished draft is hidden from tenant gallery until superadmin publishes V1.
    assert "cafe-restaurant" not in _tenant_templates(api)
    code, _ = sa(api, "POST", f"{T}/cafe-restaurant/publish", {"version": 1})
    assert code == 200

    # FREE tenants cannot see or select cafe-restaurant.
    store.update_tenant("acme", {"tier": "FREE"})
    assert "cafe-restaurant" not in _tenant_templates(api)
    code, body = call("POST", "/api/tenant/sites", owner(api), body={
        "name": "Cafe Free",
        "slug": "cafe-free",
        "template_id": "cafe-restaurant",
    })
    assert code == 403 and "PRO" in body["error"]

    # PRO, BUSINESS, and VIP tenants can see and select cafe-restaurant once published.
    for tier in ("PRO", "BUSINESS", "VIP"):
        store.update_tenant("acme", {"tier": tier})
        code, body = call("GET", "/api/templates", owner(api))
        assert code == 200
        match = next(t for t in body["templates"] if t["slug"] == "cafe-restaurant")
        assert match["tier_required"] == "PRO"
        assert match["published_version"] == 1
        code, res = call("POST", "/api/tenant/sites", owner(api), body={
            "name": f"Cafe {tier}",
            "slug": f"cafe-{tier.lower()}",
            "template_id": "cafe-restaurant",
        })
        assert code == 201 and res["site"]["template_id"] == "cafe-restaurant"


def test_creative_portfolio_seed_and_pro_tier_gating(api, dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    head = store.get_template("creative-portfolio")
    assert head["tier_required"] == "PRO"
    assert head["published_version"] == 0
    v1 = store.get_template_version("creative-portfolio", 1)
    assert v1["tokens"]["on_primary"] == "#111214"
    # Unpublished draft is hidden from tenant gallery until superadmin publishes V1.
    assert "creative-portfolio" not in _tenant_templates(api)
    code, _ = sa(api, "POST", f"{T}/creative-portfolio/publish", {"version": 1})
    assert code == 200

    # FREE tenants cannot see or select creative-portfolio.
    store.update_tenant("acme", {"tier": "FREE"})
    assert "creative-portfolio" not in _tenant_templates(api)
    code, body = call("POST", "/api/tenant/sites", owner(api), body={
        "name": "Portfolio Free",
        "slug": "portfolio-free",
        "template_id": "creative-portfolio",
    })
    assert code == 403 and "PRO" in body["error"]

    # PRO, BUSINESS, and VIP tenants can see and select creative-portfolio once published.
    for tier in ("PRO", "BUSINESS", "VIP"):
        store.update_tenant("acme", {"tier": tier})
        code, body = call("GET", "/api/templates", owner(api))
        assert code == 200
        match = next(t for t in body["templates"] if t["slug"] == "creative-portfolio")
        assert match["tier_required"] == "PRO"
        assert match["published_version"] == 1
        code, res = call("POST", "/api/tenant/sites", owner(api), body={
            "name": f"Portfolio {tier}",
            "slug": f"portfolio-{tier.lower()}",
            "template_id": "creative-portfolio",
        })
        assert code == 201 and res["site"]["template_id"] == "creative-portfolio"


def test_saas_product_seed_and_business_tier_gating(api, dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    head = store.get_template("saas-product")
    assert head["tier_required"] == "BUSINESS"
    assert head["published_version"] == 0
    # Unpublished draft is hidden from tenant gallery until superadmin publishes V1.
    assert "saas-product" not in _tenant_templates(api)
    code, _ = sa(api, "POST", f"{T}/saas-product/publish", {"version": 1})
    assert code == 200

    # FREE and PRO tenants cannot see or select saas-product.
    for tier in ("FREE", "PRO"):
        store.update_tenant("acme", {"tier": tier})
        assert "saas-product" not in _tenant_templates(api)
        code, body = call("POST", "/api/tenant/sites", owner(api), body={
            "name": "SaaS Test",
            "slug": f"saas-{tier.lower()}",
            "template_id": "saas-product",
        })
        assert code == 403 and "BUSINESS" in body["error"]

    # BUSINESS and VIP tenants can see and select saas-product once published.
    for tier in ("BUSINESS", "VIP"):
        store.update_tenant("acme", {"tier": tier})
        code, body = call("GET", "/api/templates", owner(api))
        assert code == 200
        match = next(t for t in body["templates"] if t["slug"] == "saas-product")
        assert match["tier_required"] == "BUSINESS"
        assert match["published_version"] == 1
        code, res = call("POST", "/api/tenant/sites", owner(api), body={
            "name": f"SaaS {tier}",
            "slug": f"saas-{tier.lower()}",
            "template_id": "saas-product",
        })
        assert code == 201 and res["site"]["template_id"] == "saas-product"
