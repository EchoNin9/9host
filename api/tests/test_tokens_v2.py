"""T-47: real design tokens for the five templates (ADR-0004 §1.5).

- Each renderer's DEFAULT_TOKENS (its seeded V0002) mirror its render_css() and validate as schema 2.
- With those tokens, style.css items 3-4 change no resolved value of the frozen CSS: every selector
  in every media context resolves to the same longhands (css_cascade), except the documented font
  stack substitutions (FONT_EQUIVALENTS).
- Every site ``style`` field changes the compiled CSS of every template, and the variable it sets is
  read by that template (secondary: see SECONDARY_UNUSED).
- Schema-1 versions are never reinterpreted; schema-2 font tokens are catalogue keys.
- Seed, publish, canvas CSS and the republish dry run all carry the same pinned tokens.
"""

import importlib.util
import json
import os
import pathlib
import re
import sys

import pytest

import publish_handler
from blocks import DocValidationError
from fonts.catalog import FONTS, SANS_STACK, SERIF_STACK
from site_compiler import compile_site
from site_storage import InMemorySiteStorage
from template_schema import validate_tokens, validate_version
from templates import TEMPLATE_RENDERERS, get_renderer
from templates.base_layout import TEMPLATE_TOKENS, template_tokens_css
from templates.site_style import RHYTHM_RULES, site_style_css
from templates.tokens_v2 import is_schema2, item3_tokens, pinned_tokens, ratio, schema2_token_css
from tenant_store import DynamoDBTenantStore, InMemoryTenantStore
from tests import css_cascade
from tests.test_site_compiler import make_snapshot

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
import seed_templates  # noqa: E402

SLUGS = sorted(TEMPLATE_RENDERERS)
BLOCKS_SITE = {"name": "Acme", "slug": "acme", "editor": "blocks", "branding": {}}


def _v2(slug):
    return {"slug": slug, "tokens": dict(get_renderer(slug).DEFAULT_TOKENS), "tokens_schema": 2}


def _css(bundle) -> str:
    return bundle.files["style.css"].decode("utf-8")


# ---------------------------------------------------------------------------
# DEFAULT_TOKENS mirror the frozen render_css()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("slug", SLUGS)
def test_default_tokens_mirror_render_css(slug):
    r = get_renderer(slug)
    t = r.DEFAULT_TOKENS
    root = dict(re.findall(r"(--template-[a-z-]+):\s*([^;]+);", r.render_css().split("}")[0]))
    for key in ("primary", "secondary", "bg", "text"):
        assert t[key] == root[f"--template-{key}"] == r.DEFAULT_COLORS[key]
    assert t["accent"] == t["primary"]  # the templates' accent decorations are primary-coloured today
    assert t["radius"] == r.RADIUS_BASE and t["spacing"] == "1rem"
    assert validate_tokens(t) == t  # catalogue fonts with the right role, schema 2
    assert set(t) <= set(TEMPLATE_TOKENS)
    for key in ("heading_font", "body_font"):
        assert key not in t or FONTS[t[key]].category == "system"  # no web font is loaded by default


def test_ratio_is_exact():
    assert [ratio(6, "8px"), ratio(8, "8px"), ratio(10, "8px"), ratio(6, "4px"), ratio(4, "8px")] == \
        ["0.75", "1", "1.25", "1.5", "0.5"]
    with pytest.raises(ValueError):
        ratio(8, "6px")
    with pytest.raises(ValueError):
        ratio(8, "0.5rem")


# ---------------------------------------------------------------------------
# Default tokens leave every resolved value unchanged
# ---------------------------------------------------------------------------

# Font stacks that items 3-4 legitimately replace (V0002 font tokens are catalogue system stacks).
# Each pair renders the same face for visitors: Georgia is first in both serif stacks; system-ui is
# Segoe UI on Windows, so the Segoe-first stack and SANS_STACK pick the same face everywhere; the
# 'Inter' stack only showed Inter where it was installed locally (it was never loaded).
_SANS = css_cascade.font_stack(SANS_STACK)
_SERIF = css_cascade.font_stack(SERIF_STACK)
FONT_EQUIVALENTS = {
    (("inter", "system-ui", "-apple-system", "sans-serif"), _SANS),
    (("segoe ui", "system-ui", "-apple-system", "sans-serif"), _SANS),
    (("georgia", "times new roman", "serif"), _SERIF),
    (("georgia", "serif"), _SERIF),
    (("georgia", "cambria", "times new roman", "serif"), _SERIF),
}
# Selectors item 4 adds with a different selector text than the rule they refine.
ALIASES = {".b-cta.b-cta--tone-accent": ".b-cta--tone-accent"}


def _sheets(slug):
    r = get_renderer(slug)
    t = r.DEFAULT_TOKENS
    features = {"cta-variants"}  # so the accent refinement has its module rule to compare against
    before = r.render_site_css(blocks=True, tokens={}, css_features=features)
    after = r.render_site_css(blocks=True, tokens=item3_tokens(t, 2), token_css=schema2_token_css(r, t, 2),
                              css_features=features)
    return before, after


@pytest.mark.parametrize("slug", SLUGS)
@pytest.mark.parametrize("context", css_cascade.CONTEXTS, ids=lambda c: "+".join(sorted(c)) or "screen")
def test_default_tokens_resolve_to_the_frozen_values(slug, context):
    before, after = _sheets(slug)
    a, b = css_cascade.resolve(before, context), css_cascade.resolve(after, context)
    for alias, target in ALIASES.items():
        if alias in b:
            b[target] = {**b.get(target, {}), **b.pop(alias)}
    body_font = a["body"]["font-family"]
    checked = 0
    for sel in sorted(set(a) | set(b)):
        for prop in sorted(set(a.get(sel, {})) | set(b.get(sel, {}))):
            old = a.get(sel, {}).get(prop, body_font if prop == "font-family" else None)  # inherited
            new = b.get(sel, {}).get(prop)
            checked += 1
            if old == new:
                continue
            if prop == "font-family":
                pair = (css_cascade.font_stack(old), css_cascade.font_stack(new))
                assert pair in FONT_EQUIVALENTS, (slug, sel, old, new)
                continue
            raise AssertionError(f"{slug} {sorted(context)} {sel} {prop}: {old!r} -> {new!r}")
    assert checked > 300


@pytest.mark.parametrize("slug", SLUGS)
def test_tokens_v2_css_reads_every_token(slug):
    """Each token reaches the template: fonts, radius, spacing and accent are read by its rules."""
    r = get_renderer(slug)
    v2 = r.tokens_v2_css()
    assert "var(--template-radius" in v2 and "var(--template-spacing" in v2 and "var(--template-accent" in v2
    assert "var(--template-body-font" in v2
    assert "var(--template-heading-font" in v2
    assert "!important" not in v2 and "url(" not in v2
    assert r.render_css() in _sheets(slug)[1]  # render_css() text itself is untouched


# ---------------------------------------------------------------------------
# Every site style field changes every template (V0002)
# ---------------------------------------------------------------------------

STYLE_SAMPLES = {
    "primary": "#aa0000", "secondary": "#00aa00", "accent": "#0000aa", "bg": "#101010", "text": "#eeeeee",
    "heading_font": "playfair-display", "body_font": "inter", "radius": "lg", "spacing": "relaxed",
    "button": "outline",
}
# The variable a style key sets, which a rule of the compiled CSS must read.
STYLE_VARS = {"primary": "--brand-primary", "secondary": "--template-secondary", "accent": "--brand-accent",
              "bg": "--template-bg", "text": "--template-text", "heading_font": "--brand-heading-font",
              "body_font": "--brand-font", "radius": "--brand-radius", "spacing": "--brand-space"}
# These three templates declare a secondary colour in :root but no rule paints with it, on V0001 or
# V0002, so a site secondary only shows in blocks/modules that use it (open question on the PR).
SECONDARY_UNUSED = {"business-generic", "musician-band", "personal-resume"}


@pytest.mark.parametrize("slug", SLUGS)
@pytest.mark.parametrize("key", sorted(STYLE_SAMPLES))
def test_every_style_field_changes_the_compiled_css(slug, key):
    base = _css(compile_site(make_snapshot(site={**BLOCKS_SITE, "style": {}}, template=_v2(slug))))
    css = _css(compile_site(make_snapshot(site={**BLOCKS_SITE, "style": {key: STYLE_SAMPLES[key]}},
                                          template=_v2(slug))))
    assert css != base
    if key == "button":
        assert ".b-button{background:transparent" in css
        return
    if key == "secondary" and slug in SECONDARY_UNUSED:
        return
    var = STYLE_VARS[key]
    reads = [m.start() for m in re.finditer(re.escape(f"var({var}"), css)]
    assert reads, f"{slug}: nothing reads {var}"


# ---------------------------------------------------------------------------
# Gating: schema 1 untouched, schema 2 needs tokens, rule sets emitted once
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("slug", SLUGS)
def test_schema1_tokens_are_never_reinterpreted(slug):
    tokens = dict(get_renderer(slug).DEFAULT_TOKENS)
    tokens.pop("accent")
    old = make_snapshot(site=BLOCKS_SITE, template={"slug": slug, "tokens": tokens})
    css = _css(compile_site(old))
    assert "schema 2" not in css and re.search(r"--template-(heading|body)-font: system-", css)  # free text
    assert css == get_renderer(slug).render_site_css(blocks=True, tokens=tokens)
    assert schema2_token_css(get_renderer(slug), tokens, None) == ""
    assert item3_tokens(tokens, 1) is tokens


def test_schema2_without_tokens_adds_nothing():
    r = get_renderer("business-generic")
    assert schema2_token_css(r, {}, 2) == "" and schema2_token_css(r, {"heading_font": "nope"}, 2) == ""
    a = compile_site(make_snapshot(site=BLOCKS_SITE, template={"slug": "business-generic", "tokens": {}}))
    b = compile_site(make_snapshot(site=BLOCKS_SITE, template={"slug": "business-generic", "tokens": {},
                                                                "tokens_schema": 2}))
    assert a.files == b.files


def test_is_schema2():
    from decimal import Decimal

    assert is_schema2(2) and is_schema2(Decimal(2))
    assert not any(is_schema2(v) for v in (None, 1, "2", True, 2.5))


def test_schema2_fonts_resolve_and_load():
    r = get_renderer("musician-band")
    tokens = {"heading_font": "oswald", "body_font": "lora"}
    assert item3_tokens(tokens, 2) == {}
    css = schema2_token_css(r, tokens, 2)
    assert ':root{--template-heading-font:"Oswald", ' in css and '--template-body-font:"Lora", ' in css
    bundle = compile_site(make_snapshot(site=BLOCKS_SITE, template={"slug": "musician-band", "tokens": tokens,
                                                                     "tokens_schema": 2}))
    out = _css(bundle)
    assert "--template-heading-font: oswald" not in out and "h1, h2, h3, h4 { font-family" not in out
    assert '@font-face{font-family:"Oswald"' in out and '@font-face{font-family:"Lora"' in out
    assert set(bundle.font_files) >= {"oswald-latin-400-normal.woff2", "lora-latin-400-normal.woff2"}
    assert 'href="/style.css?v=' in bundle.files["index.html"].decode()  # slot 4 versions the link
    # a wrong-role or unknown stored font token is dropped at render, never printed
    assert "--template-body-font" not in schema2_token_css(r, {"body_font": "oswald"}, 2)


def test_v0002_site_with_system_fonts_loads_no_font_files():
    bundle = compile_site(make_snapshot(site=BLOCKS_SITE, template=_v2("business-generic")))
    assert bundle.font_files == () and "@font-face" not in _css(bundle)


@pytest.mark.parametrize("key,rules", [("radius", ".b-cta,.b-hero__image{border-radius"), ("spacing", RHYTHM_RULES)])
def test_token_rule_sets_are_emitted_once(key, rules):
    tpl = _v2("personal-tech")
    token_only = _css(compile_site(make_snapshot(site=BLOCKS_SITE, template=tpl)))
    with_site = _css(compile_site(make_snapshot(
        site={**BLOCKS_SITE, "style": {key: STYLE_SAMPLES[key]}}, template=tpl)))
    marker = rules.splitlines()[0][:40]
    assert token_only.count(marker) == 1
    if key == "spacing":
        assert with_site.count(marker) == 1 and with_site.rindex(marker) > with_site.index("/* Site style")
    else:  # the site's flat rule set (item 8) replaces the proportional token one
        assert with_site.count(marker) == 0 and ".b-button,.b-cta,.b-hero__image" in with_site


def test_site_body_font_does_not_reassert_headings_on_schema2():
    """The §1.2 h1-h4 re-assert only undoes the frozen schema-1 token rule, absent on schema 2."""
    tpl = _v2("business-generic")
    css = _css(compile_site(make_snapshot(site={**BLOCKS_SITE, "style": {"body_font": "inter"}}, template=tpl)))
    assert "h1,h2,h3,h4{font-family:var(--template-heading-font)}" not in css
    eff = {"primary": "#2563eb", "bg": "#ffffff", "text": "#111111"}
    legacy = site_style_css({"body_font": "inter"}, eff, {"heading_font": "Georgia"})
    assert "h1,h2,h3,h4{font-family:var(--template-heading-font)}" in legacy


def test_template_tokens_css_ignores_accent_order_for_old_tokens():
    old = {"primary": "#111111", "radius": "8px"}
    assert template_tokens_css(old) == template_tokens_css({**old})  # accent appended last
    assert template_tokens_css({**old, "accent": "#222222"}).endswith(
        "  --template-radius: 8px;\n  --template-accent: #222222;\n}\n")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_schema2_token_validation():
    good = {"primary": "#ff0000", "accent": "#00f", "heading_font": "playfair-display", "body_font": "system-sans",
            "radius": "6px", "spacing": "1.25rem"}
    assert validate_tokens(good) == good
    for bad, path in (({"heading_font": "Georgia, serif"}, "tokens.heading_font"),
                      ({"body_font": "oswald"}, "tokens.body_font"),  # display face: heading only
                      ({"accent": "teal"}, "tokens.accent"), ({"radius": "8em"}, "tokens.radius")):
        with pytest.raises(DocValidationError) as e:
            validate_tokens(bad)
        assert e.value.path == path
    with pytest.raises(DocValidationError):
        validate_tokens({"accent": "#fff"}, schema=1)
    assert validate_tokens({"body_font": "Inter, sans-serif"}, schema=1) == {"body_font": "Inter, sans-serif"}
    v = validate_version({"tokens": good})
    assert v["tokens_schema"] == 2 and v["tokens"] == good
    assert validate_version({})["tokens_schema"] == 2


# ---------------------------------------------------------------------------
# Seed: V0001 untouched, V0002 = DEFAULT_TOKENS
# ---------------------------------------------------------------------------


def test_seed_writes_v0002_tokens_and_is_idempotent(dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    n_legacy = len(seed_templates.TEMPLATES)
    n_v2 = len(seed_templates.V2_TEMPLATES)
    expected = {
        "heads_created": n_legacy + n_v2,
        "heads_updated": 0,
        "versions_created": n_legacy + n_v2,
        "token_versions_created": n_legacy,
        "release_versions_created": n_legacy * len(seed_templates.BLOCK_RELEASES),
        "token_release_versions_created": sum(len(by_slug) for _, by_slug, _ in seed_templates.TOKEN_RELEASES),
    }
    assert seed_templates.seed(store) == expected
    legacy_slugs = {t["slug"] for t in seed_templates.TEMPLATES}
    for slug in SLUGS:
        head = store.get_template(slug)
        if slug in legacy_slugs:
            v1, v2 = store.get_template_version(slug, 1), store.get_template_version(slug, 2)
            assert v1["tokens"] == {} and "tokens_schema" not in v1
            assert v2["tokens"] == get_renderer(slug).DEFAULT_TOKENS and is_schema2(v2["tokens_schema"])
            assert v2["header"] == v1["header"] == seed_templates.V0001_HEADER  # legacy chrome: tokens only
            assert v2["footer"] == v1["footer"] and v2["page_presets"] == v1["page_presets"]
            # V0003 and V0004 are the T-50 and T-51 block releases on top of V0002, then one version per
            # contrast token release listing the template (T-60b, T-60f); nothing is auto-published.
            latest = 4 + sum(slug in by_slug for _, by_slug, _ in seed_templates.TOKEN_RELEASES)
            assert (head["latest_version"], head["published_version"]) == (latest, 1)
        else:
            v1 = store.get_template_version(slug, 1)
            r = get_renderer(slug)
            assert v1["tokens"] == {**r.DEFAULT_TOKENS, **r.CONTRAST_TOKENS} and is_schema2(v1["tokens_schema"])
            assert (head["latest_version"], head["published_version"]) == (1, 0)
    before = sorted(json.dumps(i, default=str, sort_keys=True) for i in dynamodb_table.scan()["Items"])
    assert seed_templates.seed(store) == {"heads_created": 0, "heads_updated": 0, "versions_created": 0,
                                          "token_versions_created": 0, "release_versions_created": 0,
                                          "token_release_versions_created": 0}
    assert sorted(json.dumps(i, default=str, sort_keys=True) for i in dynamodb_table.scan()["Items"]) == before


def test_seed_skips_v0002_when_a_superadmin_already_authored_versions():
    store = InMemoryTenantStore()
    seed_templates.seed(store)
    store.update_template_head("musician-band", {"latest_version": 3})  # V0002 authored elsewhere, then gone
    store.items.pop(("TENANT#_platform", "TEMPLATE#musician-band#V#0002"), None)
    assert seed_templates.seed(store, dry_run=True)["token_versions_created"] == 0


# ---------------------------------------------------------------------------
# Publish, versioning, canvas CSS and republish all use the pinned tokens
# ---------------------------------------------------------------------------


def test_pinned_tokens():
    assert pinned_tokens(None) == {"tokens": {}}
    assert pinned_tokens({"tokens": {"primary": "#111"}}) == {"tokens": {"primary": "#111"}}
    assert pinned_tokens({"tokens": {}, "tokens_schema": 2}) == {"tokens": {}, "tokens_schema": 2}


def test_sites_pinned_to_v0001_and_v0002_compile_with_their_own_version(dynamodb_table):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    store.put_tenant("acme", {"tier": "PRO"})
    site = {"template_id": "personal-tech", "editor": "blocks", "template_version": 1}
    v1_tpl = publish_handler._compile_inputs(store, "acme", site)[0]
    v2_tpl = publish_handler._compile_inputs(store, "acme", {**site, "template_version": 2})[0]
    assert v1_tpl["tokens"] == {} and "tokens_schema" not in v1_tpl
    assert v2_tpl["tokens"] == get_renderer("personal-tech").DEFAULT_TOKENS and v2_tpl["tokens_schema"] == 2
    v1 = compile_site(make_snapshot(site=BLOCKS_SITE, template=v1_tpl))
    plain = compile_site(make_snapshot(site=BLOCKS_SITE, template={"slug": "personal-tech"}))
    assert v1.files == plain.files  # V0001-pinned sites are byte-identical
    assert "/* Template tokens, schema 2" in _css(compile_site(make_snapshot(site=BLOCKS_SITE, template=v2_tpl)))


def _get_css(path, query=None):
    import handler

    event = {"rawPath": path, "requestContext": {"http": {"method": "GET"}, "requestId": "r"}, "headers": {},
             "queryStringParameters": query}
    return handler.lambda_handler(event, None)


def test_canvas_css_applies_the_requested_version_tokens(dynamodb_table):
    seed_templates.seed(DynamoDBTenantStore(dynamodb_table))
    r = get_renderer("musician-band")
    plain = _get_css("/api/templates/musician-band/css")
    assert plain["body"] == r.canvas_css() and "schema 2" not in plain["body"]
    v1 = _get_css("/api/templates/musician-band/css", {"version": "1"})
    assert v1["statusCode"] == 200 and v1["body"] == plain["body"]  # V0001 has no tokens
    v2 = _get_css("/api/templates/musician-band/css", {"version": "2"})
    assert v2["statusCode"] == 200
    assert v2["body"] == r.canvas_css(r.DEFAULT_TOKENS, 2)
    assert "--template-primary: #e11d48;" in v2["body"] and "/* Template tokens, schema 2" in v2["body"]
    assert ".b-section" in v2["body"] and "@font-face" not in v2["body"]
    assert v2["headers"]["Cache-Control"] == "public, max-age=300"
    assert v2["headers"]["Content-Type"].startswith("text/css")
    assert _get_css("/api/templates/musician-band/css", {"version": "9"})["statusCode"] == 404
    for bad in ("0", "x", "-1", "1.5"):
        assert _get_css("/api/templates/musician-band/css", {"version": bad})["statusCode"] == 400


def _republish_module():
    spec = importlib.util.spec_from_file_location(
        "republish_all_sites_t47", pathlib.Path(__file__).resolve().parents[2] / "scripts" / "republish_all_sites.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _SpyStorage(InMemorySiteStorage):
    def publish(self, tenant_slug, site_id, bundle, published_at, lease_check=None):
        self.bundle = bundle
        return super().publish(tenant_slug, site_id, bundle, published_at=published_at, lease_check=lease_check)


def test_republish_dry_run_equals_a_normal_publish(dynamodb_table, monkeypatch):
    store = DynamoDBTenantStore(dynamodb_table)
    seed_templates.seed(store)
    store.put_tenant("acme", {"tier": "PRO"})
    site = store.put_site("acme", {
        "name": "Acme", "slug": "acme", "status": "published", "template_id": "professional-services",
        "editor": "blocks", "template_version": 2, "branding": {"logo_s3_key": "acme/x/logo.png"},
        "style": {"primary": "#7c2d12", "heading_font": "fraunces", "radius": "lg"},
        "header": {"layout": "centered"},
    })
    store.put_content("acme", site["id"], "PAGE", {"path": "about", "title": "About", "status": "PUBLISHED",
                                                   "body": "<p>Hello</p>"})
    monkeypatch.setattr(publish_handler, "_now", lambda: "2026-12-09T00:00:00+00:00")
    mod = _republish_module()
    monkeypatch.setattr(mod.boto3, "resource", lambda *a, **k: type("R", (), {"Table": lambda self, n: dynamodb_table})())
    listed = []  # JIN-507: the dry run lists published/current/ (its only S3 call) to show would-prune keys

    class ListOnlyS3:
        def get_paginator(self, op):
            listed.append(op)
            return type("P", (), {"paginate": lambda self, **k: iter([{"Contents": []}])})()
    monkeypatch.setattr(mod.boto3, "client", lambda *a, **k: ListOnlyS3())

    before = sorted(json.dumps(i, default=str, sort_keys=True) for i in dynamodb_table.scan()["Items"])
    results = mod.republish("9host-main", "us-east-1", "acme", dry_run=True)
    assert sorted(json.dumps(i, default=str, sort_keys=True) for i in dynamodb_table.scan()["Items"]) == before
    assert [r["status"] for r in results] == ["ok"] and listed == ["list_objects_v2"]
    dry = results[0]["bundle"]

    template, features, media_base = publish_handler._compile_inputs(store, "acme", store.get_site("acme", site["id"]))
    spy, fonts = _SpyStorage(), InMemorySiteStorage()
    publish_handler._publish_site(dynamodb_table, None, "acme", site["id"], store.get_site("acme", site["id"]),
                                  template, media_base, features, storage=spy, fonts=fonts)
    assert dry.files == spy.bundle.files and dry.font_files == spy.bundle.font_files
    assert mod.bundle_digest(dry) == mod.bundle_digest(spy.bundle)
    css = _css(dry)
    assert "/* Template tokens, schema 2" in css and "/* Site style" in css and '"Fraunces"' in css
    assert 'class="site-header site-header--centered' in dry.files["about/index.html"].decode()
