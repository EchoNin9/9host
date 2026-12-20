"""T-60b (JIN-58 fix list K5, K6, K7): AA contrast of the template-default colours and of the
ButtonGroup secondary button on coloured sections.

- K5/K6 ship as new token values in a new template version (ADR-0003 §5, ADR-0004 §1.5): each
  renderer's ``CONTRAST_TOKENS`` is layered over its V0002 ``DEFAULT_TOKENS`` by
  ``scripts/seed_templates.py`` (``TOKEN_RELEASES``). Two schema-2 tokens are new: ``muted``
  (``--template-muted``) and ``on_primary`` (button text on the primary colour). Sites pinned to an
  older version keep their bytes: the new tokens add output only when a version sets them.
- K7 is ButtonGroup module CSS: on a coloured section the secondary button is see-through, so its
  text keeps the section's own contrast.
- T-60f (JIN-125): a second token release (musician-band links/buttons and footer, personal-resume
  hero alt button), and the T-60b release now reaches personal-tech, whose stage/prod versions were
  token-less schema 1. ``CONTRAST_TOKENS`` is what all releases together layer over ``DEFAULT_TOKENS``.

The stylesheet checks resolve the real cascade (``tests.css_cascade``) of style.css items 1-7 for a
blocks site pinned to the new version, and compare the colours the affected selectors resolve to.
"""

import functools
import json
import os
import pathlib
import re
import sys

import pytest

from blocks import DocValidationError
from site_compiler import compile_site
from template_schema import validate_tokens
from templates import TEMPLATE_RENDERERS, get_renderer
from templates.base_layout import TEMPLATE_TOKENS, template_tokens_css
from templates.colors import AA, contrast, normalize_hex, on
from templates.css_modules import BUTTON_GROUP_CSS, CSS_MODULES
from templates.site_style import ON_PRIMARY_BUTTON_RULE, derived_colors_css, effective_colors
from templates.tokens_v2 import ON_PRIMARY_TOKEN_RULE, is_schema2, item3_tokens, schema2_token_css
from tenant_store import InMemoryTenantStore
from tests import css_cascade
from tests.test_site_compiler import make_snapshot
from tests.test_templates_versioning import NO_WRITES

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
import seed_templates  # noqa: E402

SLUGS = sorted(TEMPLATE_RENDERERS)
LEGACY_SLUGS = ("business-generic", "musician-band", "personal-resume", "personal-tech", "professional-services")
# Templates whose defaults the T-60 matrix (axe, template-default) found below AA and that ship a
# contrast version: all five legacy templates since T-60f (musician-band links and footer,
# personal-resume hero alt). musician-band's current-nav colour on its black header is T-60a (K1).
FIXED = LEGACY_SLUGS

# The 12 bundled palettes (frontend/src/editor/style-presets.ts).
PALETTES = {
    "harbour": {"primary": "#1d4ed8", "bg": "#ffffff", "text": "#111827"},
    "evergreen": {"primary": "#166534", "bg": "#fbfaf5", "text": "#1c2a1f"},
    "terracotta": {"primary": "#b4441c", "bg": "#fdf8f3", "text": "#2b1d16"},
    "plum": {"primary": "#6d28d9", "bg": "#faf7ff", "text": "#1e1b2e"},
    "coastal": {"primary": "#0e7490", "bg": "#f5fbfc", "text": "#0f2a33"},
    "rosewood": {"primary": "#9f1239", "bg": "#fff7f8", "text": "#2a1215"},
    "sandstone": {"primary": "#92400e", "bg": "#faf6ef", "text": "#292524"},
    "sunflower": {"primary": "#facc15", "bg": "#fffdf5", "text": "#1f2937"},
    "ink": {"primary": "#0f172a", "bg": "#f8fafc", "text": "#0f172a"},
    "monochrome": {"primary": "#171717", "bg": "#ffffff", "text": "#171717"},
    "midnight": {"primary": "#8ab4ff", "bg": "#0b1020", "text": "#e5e7eb"},
    "night-forest": {"primary": "#4ade80", "bg": "#0c1410", "text": "#e6efe9"},
}

# Every selector of blocks_css() and the block modules that reads --template-muted.
MUTED_SELECTORS = (
    ".b-hero__subheading", ".b-image figcaption", ".b-postlist__excerpt", ".b-eventlist__date",
    ".b-eventlist__venue", ".b-gallery figcaption", ".b-postlist__date", ".b-features__intro",
    ".b-features__text", ".b-testimonials__role", ".b-pricing__period", ".b-stats__label", ".b-team__bio",
    ".b-logos__heading", ".b-cards__text",
)


def contrast_tokens(slug: str) -> dict:
    r = get_renderer(slug)
    return {**r.DEFAULT_TOKENS, **r.CONTRAST_TOKENS}


def _known_media_only(css: str) -> str:
    """Drop @media blocks css_cascade does not model (the modules' 480px phone rules)."""
    out, i = "", 0
    while (m := re.search(r"@media ([^{]+)\{", css[i:])):
        start, k = i + m.start(), i + m.end()
        depth = 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        out += css[i:start] + (css[start:k] if m.group(1).strip() in css_cascade.MEDIA else "")
        i = k
    return out + css[i:]


def stylesheet(slug: str, tokens: dict) -> str:
    """style.css items 1-7 for a blocks site with no style, pinned to a schema-2 version with ``tokens``
    and using every module (derived colours emitted, as for any site using sections)."""
    r = get_renderer(slug)
    eff = effective_colors(None, None, tokens, r.DEFAULT_COLORS)
    return r.render_site_css(blocks=True, tokens=item3_tokens(tokens, 2), token_css=schema2_token_css(r, tokens, 2),
                             css_features=CSS_MODULES, derived_colors_css=derived_colors_css(eff))


def resolved(slug: str, tokens: dict) -> dict:
    return css_cascade.resolve(_known_media_only(stylesheet(slug, tokens)), frozenset())


def _colour(value: str) -> str:
    hexes = re.findall(r"#[0-9a-fA-F]{3,8}\b", value)
    assert len(hexes) == 1, value
    return normalize_hex(hexes[0])


def _get(res: dict, sel: str, prop: str) -> str:
    return _colour(res[sel][prop])


# ---------------------------------------------------------------------------
# Token vocabulary: muted and on_primary are schema-2 colour tokens, emitted last
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("slug", SLUGS)
def test_contrast_tokens_validate_as_schema_2(slug):
    tokens = contrast_tokens(slug)
    assert validate_tokens(tokens) == tokens
    if slug in LEGACY_SLUGS:
        assert bool(get_renderer(slug).CONTRAST_TOKENS) == (slug in FIXED)


@pytest.mark.parametrize("key", ["muted", "on_primary"])
def test_new_tokens_are_schema_2_only(key):
    assert validate_tokens({key: "#123456"}) == {key: "#123456"}
    with pytest.raises(DocValidationError) as e:
        validate_tokens({key: "#123456"}, schema=1)
    assert e.value.path == f"tokens.{key}"
    with pytest.raises(DocValidationError):
        validate_tokens({key: "red;}"})


def test_new_tokens_are_emitted_after_every_existing_token():
    old = {"primary": "#111111", "bg": "#222222", "accent": "#333333"}
    assert template_tokens_css({**old, "muted": "#444444", "on_primary": "#555555"}) == template_tokens_css(old).replace(
        "  --template-accent: #333333;\n",
        "  --template-accent: #333333;\n  --template-muted: #444444;\n  --template-on-primary: #555555;\n")


TOKENS_CSS_FIXTURE = json.loads(
    (pathlib.Path(__file__).parent / "fixtures" / "template_tokens_css.json").read_text(encoding="utf-8"))


def test_template_tokens_css_matches_the_shared_fixture():
    """The TypeScript mirror (templateTokensCss) is checked against the same file by vitest."""
    assert TOKENS_CSS_FIXTURE["keys"] == list(TEMPLATE_TOKENS)
    for case in TOKENS_CSS_FIXTURE["cases"]:
        assert template_tokens_css(case["tokens"]) == case["css"], case["name"]


@pytest.mark.parametrize("slug", SLUGS)
def test_versions_without_the_new_tokens_emit_nothing_new(slug):
    """V0002-V0004 (DEFAULT_TOKENS) and token-less versions: items 3-4 are exactly as before T-60b."""
    r = get_renderer(slug)
    css = template_tokens_css(item3_tokens(r.DEFAULT_TOKENS, 2)) + schema2_token_css(r, r.DEFAULT_TOKENS, 2)
    assert "--template-muted" not in css and "--template-on-primary" not in css
    assert ON_PRIMARY_TOKEN_RULE not in css and (not r.muted_token_css() or r.muted_token_css() not in css)


# ---------------------------------------------------------------------------
# K5: muted text reaches 4.5:1 wherever it sits
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("slug", SLUGS)
def test_muted_block_text_reaches_aa_on_page_surface_and_tint(slug):
    res = resolved(slug, contrast_tokens(slug))
    backgrounds = {
        "page": _colour(res["body"]["background"]),
        "surface": normalize_hex(get_renderer(slug).DEFAULT_COLORS["surface"]),
        "tint": _get(res, ".b-section--bg-tint", "background"),
    }
    for sel in MUTED_SELECTORS:
        fg = _get(res, sel, "color")
        for name, bg in backgrounds.items():
            assert contrast(fg, bg) >= AA, (slug, sel, fg, name, bg, round(contrast(fg, bg), 2))


@pytest.mark.parametrize("slug", ["business-generic", "musician-band", "professional-services"])
def test_footer_text_reaches_aa_on_the_footer(slug):
    """business-generic: muted on its #f3f4f6 footer. professional-services: its footer is dark
    (#0f172a), so a darker muted token must not reach it: muted_token_css pins its own light grey.
    musician-band (T-60f R2): its #555 footer text (2.65:1 on #0a0a0a) reads the muted token instead."""
    res = resolved(slug, contrast_tokens(slug))
    bg = _get(res, ".site-footer", "background")
    for sel in (".site-footer", ".site-footer a"):
        fg = _get(res, sel, "color")
        assert contrast(fg, bg) >= AA, (slug, sel, fg, bg)


def test_personal_resume_blockquote_text_reaches_aa():
    res = resolved("personal-resume", contrast_tokens("personal-resume"))
    fg, bg = _get(res, ".content blockquote", "color"), _get(res, ".content blockquote", "background")
    assert contrast(fg, bg) >= AA, (fg, bg)


def test_the_t60_matrix_failures_are_real_on_the_current_defaults():
    """Guard for the tests above: with today's V0004 tokens the same checks fail as T-60 measured
    (axe truncates its ratios to two decimals)."""
    def ratio(res, fg_sel, bg):
        return contrast(_get(res, fg_sel, "color"), bg)

    res = resolved("business-generic", get_renderer("business-generic").DEFAULT_TOKENS)
    assert ratio(res, ".site-footer", _get(res, ".site-footer", "background")) == pytest.approx(4.39, abs=0.01)
    assert ratio(res, ".b-features__text", _get(res, ".b-section--bg-tint", "background")) == \
        pytest.approx(4.21, abs=0.01)
    res = resolved("professional-services", get_renderer("professional-services").DEFAULT_TOKENS)
    assert ratio(res, ".b-features__text", _colour(res["body"]["background"])) == pytest.approx(2.45, abs=0.01)
    res = resolved("personal-tech", get_renderer("personal-tech").DEFAULT_TOKENS)
    assert ratio(res, ".b-button", _get(res, ".b-button", "background")) == pytest.approx(2.52, abs=0.01)


# ---------------------------------------------------------------------------
# K6: button text on the primary, and the primary as nav text
# ---------------------------------------------------------------------------


def _button_text(res: dict) -> str:
    token_rule = res.get(".b-button:not(:where(.b-button--alt))", {})
    return _colour(token_rule["color"]) if "color" in token_rule else _get(res, ".b-button", "color")


@pytest.mark.parametrize("slug", SLUGS)
def test_button_text_on_primary_reaches_aa(slug):
    res = resolved(slug, contrast_tokens(slug))
    fg, bg = _button_text(res), _get(res, ".b-button", "background")
    assert contrast(fg, bg) >= AA, (slug, fg, bg, round(contrast(fg, bg), 2))


@pytest.mark.parametrize("slug", [s for s in SLUGS if s != "musician-band"])  # black header: T-60a (K1)
def test_current_nav_item_reaches_aa_on_the_header(slug):
    res = resolved(slug, contrast_tokens(slug))
    fg = _get(res, '.site-nav [aria-current="page"]', "color")
    bg = _get(res, ".site-header", "background")
    assert contrast(fg, bg) >= AA, (slug, fg, bg, round(contrast(fg, bg), 2))


def test_professional_services_primary_reads_as_text_and_carries_white_text():
    t = contrast_tokens("professional-services")
    for bg in ("#ffffff", t["bg"]):
        assert contrast(t["primary"], bg) >= AA
    assert contrast("#ffffff", t["primary"]) >= AA
    assert contrast("#ffffff", t["secondary"]) >= AA  # .content CTA hover background


# ---------------------------------------------------------------------------
# on_primary: where it applies
# ---------------------------------------------------------------------------


def _compile_css(slug, tokens, **site):
    snap = make_snapshot(slug, site={"name": "Acme", "slug": "acme", "editor": "blocks", **site},
                         template={"slug": slug, "tokens": tokens, "tokens_schema": 2})
    return compile_site(snap).files["style.css"].decode("utf-8")


def test_on_primary_token_sets_button_text_unless_the_site_brings_its_own_primary():
    tokens = contrast_tokens("personal-tech")
    css = _compile_css("personal-tech", tokens, branding={})
    assert ON_PRIMARY_TOKEN_RULE in css and "--template-on-primary: #0e1117;" in css
    # Site style primary: its own on-colour rule comes later (item 8) and wins.
    css = _compile_css("personal-tech", tokens, branding={}, style={"primary": "#1d4ed8"})
    assert css.index(ON_PRIMARY_TOKEN_RULE) < css.index(ON_PRIMARY_BUTTON_RULE)
    # Legacy branding primary (no style): the token was chosen for the template's primary, not theirs.
    css = _compile_css("personal-tech", tokens, branding={"primary_color": "#000000"})
    assert ON_PRIMARY_TOKEN_RULE not in css
    # An invalid legacy colour never reaches CSS, so the template primary (and the token) stay.
    css = _compile_css("personal-tech", tokens, branding={"primary_color": "red"})
    assert ON_PRIMARY_TOKEN_RULE in css


def test_muted_token_css_only_with_the_muted_token():
    r = get_renderer("professional-services")
    pin = r.muted_token_css()
    assert pin and pin in schema2_token_css(r, contrast_tokens("professional-services"), 2)
    assert pin not in schema2_token_css(r, {**contrast_tokens("professional-services"), "muted": ""}, 2)


# ---------------------------------------------------------------------------
# K7: ButtonGroup secondary on a coloured section
# ---------------------------------------------------------------------------


def test_button_group_secondary_on_colour_is_see_through():
    """Brand section and both overlays: no background of its own, the section's text colour."""
    assert "currentColor 18%" not in BUTTON_GROUP_CSS
    sel = ":is(.b-section--bg-brand, .b-section--overlay-dark, .b-section--overlay-light) " \
          ".b-buttons .b-buttons__button--secondary"
    for slug in SLUGS:
        rule = resolved(slug, contrast_tokens(slug))[sel]
        assert rule["background"] == "transparent" and rule["color"] == "inherit", (slug, rule)


@pytest.mark.parametrize("name", [*PALETTES, *(f"default:{s}" for s in SLUGS)])
def test_button_group_secondary_text_reaches_aa_on_brand_sections(name):
    """The secondary button is transparent on .b-section--bg-brand, so its text is the section's
    --brand-on-primary on the section's primary: >= 4.5:1 for every palette and template default.
    Before T-60b it sat on an 18% currentColor mix (3.8:1 with Coastal, 3.97:1 with Terracotta)."""
    primary = PALETTES[name]["primary"] if name in PALETTES else contrast_tokens(name.split(":")[1])["primary"]
    assert contrast(on(primary), primary) >= AA, (name, primary, on(primary))


# ---------------------------------------------------------------------------
# Seed: the contrast tokens ship as a new, unpublished version (ADR-0003 §5)
# ---------------------------------------------------------------------------


def _stage_like_store(store):
    """Stage and prod today: V0001-V0004 seeded, nothing superadmin-edited, V0004 published (O1)."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(seed_templates, "TOKEN_RELEASES", ())
        m.setattr(seed_templates, "V2_TEMPLATES", [])
        seed_templates.seed(store, now="2026-12-09")
    for t in seed_templates.TEMPLATES:
        store.update_template_head(t["slug"], {"published_version": 4})
    return {t["slug"]: [store.get_template_version(t["slug"], n) for n in (1, 2, 3, 4)] for t in seed_templates.TEMPLATES}


# The T-60b release exactly as it shipped (47db637): later releases never change it.
T60B = {
    "business-generic": {"muted": "#4b5563"},
    "personal-resume": {"muted": "#566375"},
    "personal-tech": {"on_primary": "#0e1117"},
    "professional-services": {"primary": "#0f766e", "secondary": "#115e59", "muted": "#566375"},
}
# personal-tech V0002 on stage and prod: authored in the admin UI after T-43 (chrome v2) and before
# T-47 (no tokens, no tokens_schema), so the seed skipped its own V0002 and T-60b skipped the template.
STAGE_TECH_HEADER = {"layout": "classic", "show_logo": True, "show_title": True, "sticky": False}
STAGE_TECH_FOOTER = {"layout": "simple", "columns": [], "links": [], "show_copyright": True, "social": [], "text": ""}


def stage_store() -> InMemoryTenantStore:
    """Stage and prod as stored after the T-60b deploy (47db637), every latest version published:
    business-generic, personal-resume and professional-services at V0005 (T-60b), musician-band at
    V0004, personal-tech at V0004 = its superadmin V0002 + the T-50 and T-51 block releases."""
    store = InMemoryTenantStore()
    tech = next(t for t in seed_templates.TEMPLATES if t["slug"] == "personal-tech")
    store.put_template_head("personal-tech", {"name": tech["name"], "latest_version": 2, "published_version": 2,
                                              "base_renderer": "personal-tech"})
    v1 = seed_templates.v1_version(tech, "2026-11-14")
    store.put_template_version("personal-tech", v1, n=1)
    store.put_template_version("personal-tech", {**v1, "header": dict(STAGE_TECH_HEADER),
                                                 "footer": dict(STAGE_TECH_FOOTER), "created_at": "2026-12-09"}, n=2)
    assert "tokens_schema" not in store.get_template_version("personal-tech", 2)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(seed_templates, "TOKEN_RELEASES", ())
        m.setattr(seed_templates, "V2_TEMPLATES", [])
        seed_templates.seed(store, now="2026-12-09")
        # T-60b as it ran: personal-tech skipped ("V0004 is not tokens_schema 2").
        m.setattr(seed_templates, "TOKEN_RELEASES", (
            ("T-60b", {s: v for s, v in T60B.items() if s != "personal-tech"}, ("muted", "on_primary")),))
        seed_templates.seed(store, now="2026-12-11")
    for t in seed_templates.TEMPLATES:
        store.update_template_head(t["slug"], {"published_version": store.get_template(t["slug"])["latest_version"]})
    return store


@functools.lru_cache(maxsize=None)
def latest_versions(env: str) -> dict:
    """{slug: the latest version once the seed has run}, in a fresh environment or on stage/prod."""
    store = InMemoryTenantStore() if env == "fresh" else stage_store()
    seed_templates.seed(store, now="2026-12-12")
    return {s: store.get_template_version(s, store.get_template(s)["latest_version"]) for s in SLUGS}


def _all_versions(store) -> dict:
    return {s: store.list_template_versions(s) for s in LEGACY_SLUGS}


def test_token_releases_add_up_to_each_renderers_contrast_tokens():
    names = [name for name, _, _ in seed_templates.TOKEN_RELEASES]
    assert names == ["T-60b", "T-60f"]
    assert seed_templates.TOKEN_RELEASES[0][1] == T60B  # frozen as shipped
    for slug in LEGACY_SLUGS:
        tokens = dict(get_renderer(slug).DEFAULT_TOKENS)
        for _, by_slug, _ in seed_templates.TOKEN_RELEASES:
            tokens.update(by_slug.get(slug, {}))
        assert tokens == contrast_tokens(slug), slug
    for _, by_slug, markers in seed_templates.TOKEN_RELEASES:  # idempotency needs a marker (or the values)
        assert markers is None or all(set(tokens) & set(markers) for tokens in by_slug.values())


def test_seed_appends_the_contrast_versions_unpublished(capsys, monkeypatch):
    """From stage before T-60b (V0004 published): T-60b then T-60f, each a new unpublished version."""
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    store = InMemoryTenantStore()
    before = _stage_like_store(store)
    capsys.readouterr()
    planned = seed_templates.seed(store, dry_run=True)
    assert planned == {**NO_WRITES, "token_release_versions_created": 6}
    out = capsys.readouterr().out
    assert "write business-generic V0005 (V0004 + T-60b tokens)" in out
    assert "write personal-resume V0006 (V0005 + T-60f tokens)" in out
    assert "write musician-band V0005 (V0004 + T-60f tokens)" in out
    assert seed_templates.seed(store, now="2026-12-11") == planned
    for slug in LEGACY_SLUGS:
        assert [store.get_template_version(slug, n) for n in (1, 2, 3, 4)] == before[slug]  # never edited
        head = store.get_template(slug)
        latest = 6 if slug == "personal-resume" else 5
        assert (head["latest_version"], head["published_version"]) == (latest, 4)  # a superadmin publishes it
        v4, new = before[slug][3], store.get_template_version(slug, latest)
        assert new["tokens"] == {**v4["tokens"], **get_renderer(slug).CONTRAST_TOKENS}
        assert validate_tokens(new["tokens"]) == new["tokens"]
        same = ("tokens", "version", "created_at")
        assert {k: v for k, v in new.items() if k not in same} == {k: v for k, v in v4.items() if k not in same}
        assert new["created_at"] == "2026-12-11"
    assert seed_templates.seed(store) == NO_WRITES


def test_seed_on_stage_after_t60b_reaches_personal_tech_musician_band_and_personal_resume(capsys, monkeypatch):
    """T-60f R1-R3 on stage/prod as stored today. Existing versions and published_version are untouched."""
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    store = stage_store()
    before = _all_versions(store)
    heads = {s: dict(store.get_template(s)) for s in LEGACY_SLUGS}
    capsys.readouterr()
    planned = seed_templates.seed(store, dry_run=True)
    assert planned == {**NO_WRITES, "token_release_versions_created": 3}
    out = capsys.readouterr().out
    assert "write personal-tech V0005 (V0004 + T-60b tokens, tokens_schema 2 from the template defaults)" in out
    assert "write musician-band V0005 (V0004 + T-60f tokens)" in out
    assert "write personal-resume V0006 (V0005 + T-60f tokens)" in out
    assert seed_templates.seed(store, now="2026-12-12") == planned
    new = {"personal-tech": 5, "musician-band": 5, "personal-resume": 6}
    for slug in LEGACY_SLUGS:
        assert store.list_template_versions(slug)[:len(before[slug])] == before[slug]  # never edited
        head = store.get_template(slug)
        assert head["published_version"] == heads[slug]["published_version"]
        if slug not in new:
            assert store.list_template_versions(slug) == before[slug] and head == heads[slug]
            continue
        assert head["latest_version"] == new[slug]
        prev, v = before[slug][-1], store.get_template_version(slug, new[slug])
        assert v["tokens"] == contrast_tokens(slug) and is_schema2(v["tokens_schema"])
        same = ("tokens", "tokens_schema", "version", "created_at")
        assert {k: x for k, x in v.items() if k not in same} == {k: x for k, x in prev.items() if k not in same}
    tech = store.get_template_version("personal-tech", 5)
    assert (tech["header"], tech["footer"]) == (STAGE_TECH_HEADER, STAGE_TECH_FOOTER)  # its chrome v2 is kept
    assert seed_templates.seed(store) == NO_WRITES


def test_seed_from_scratch_plans_and_writes_the_same_versions(monkeypatch):
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    store = InMemoryTenantStore()
    planned = seed_templates.seed(store, dry_run=True)
    assert planned == seed_templates.seed(store) == {
        "heads_created": 5, "heads_updated": 0, "versions_created": 5, "token_versions_created": 5,
        "release_versions_created": 10, "token_release_versions_created": 6}
    assert {t["slug"]: store.get_template(t["slug"])["latest_version"] for t in seed_templates.TEMPLATES} == \
        {s: 6 if s == "personal-resume" else 5 for s in LEGACY_SLUGS}
    for slug in LEGACY_SLUGS:
        v = store.get_template_version(slug, store.get_template(slug)["latest_version"])
        assert v["tokens"] == contrast_tokens(slug) and is_schema2(v["tokens_schema"])


def test_v2_templates_seed_cleanly_and_idempotently():
    from blocks.catalog import BLOCKS

    store = InMemoryTenantStore()
    planned = seed_templates.seed(store, dry_run=True)
    assert planned == seed_templates.seed(store)
    assert planned["heads_created"] == len(seed_templates.TEMPLATES) + len(seed_templates.V2_TEMPLATES)
    assert planned["versions_created"] == len(seed_templates.TEMPLATES) + len(seed_templates.V2_TEMPLATES)
    for t in seed_templates.V2_TEMPLATES:
        slug = t["slug"]
        head = store.get_template(slug)
        assert (head["latest_version"], head["published_version"], head["base_renderer"]) == (1, 0, slug)
        v1 = store.get_template_version(slug, 1)
        assert is_schema2(v1["tokens_schema"])
        assert len(v1["allowed_blocks"]) == len(BLOCKS)
        assert v1["header"] == t["header"]
        assert all(v1["footer"][k] == v for k, v in t["footer"].items())
    assert seed_templates.seed(store) == NO_WRITES


def test_token_release_layers_over_a_superadmin_version_and_never_repeats(monkeypatch):
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    store = InMemoryTenantStore()
    _stage_like_store(store)
    slug = "business-generic"
    v4 = {k: v for k, v in store.get_template_version(slug, 4).items() if k != "version"}
    custom = {**v4, "tokens": {"primary": "#7c3aed", "bg": "#ffffff"}}  # a superadmin V0005
    assert store.put_template_version(slug, custom) == 5
    seed_templates.seed(store, now="2026-12-11")
    assert store.get_template_version(slug, 6)["tokens"] == {"primary": "#7c3aed", "bg": "#ffffff", "muted": "#4b5563"}
    # The superadmin then changes the muted token: the release is done and is not re-applied.
    v6 = {k: v for k, v in store.get_template_version(slug, 6).items() if k != "version"}
    assert store.put_template_version(slug, {**v6, "tokens": {**v6["tokens"], "muted": "#374151"}}) == 7
    assert seed_templates.seed(store) == NO_WRITES


def test_token_release_value_marker_is_not_reapplied(monkeypatch):
    """T-60f has no new token key to mark it: it is done once a version holds all of its values."""
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    store = InMemoryTenantStore()
    seed_templates.seed(store)
    slug = "personal-resume"
    v6 = {k: v for k, v in store.get_template_version(slug, 6).items() if k != "version"}
    assert store.put_template_version(slug, {**v6, "tokens": {**v6["tokens"], "primary": "#2563eb"}}) == 7
    assert seed_templates.seed(store) == NO_WRITES


def test_token_release_skips_a_latest_version_with_schema_1_tokens(capsys, monkeypatch):
    """Schema-1 tokens are never reinterpreted (ADR-0004 §0): only a token-less schema-1 version
    (personal-tech on stage) is moved to schema 2, from the template's own defaults."""
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    store = InMemoryTenantStore()
    for t in seed_templates.TEMPLATES:  # a superadmin pinned the head past V0001 before T-47
        store.put_template_head(t["slug"], {"name": t["name"], "latest_version": 1, "published_version": 1,
                                            "base_renderer": t["slug"]})
        v1 = seed_templates.v1_version(t, "2026-01-01")
        store.put_template_version(t["slug"], v1, n=1)
        store.put_template_version(t["slug"], {**v1, "allowed_blocks": {}, "tokens": {"primary": "#123456"}},
                                   n=2)  # no tokens_schema
    capsys.readouterr()
    assert seed_templates.seed(store) == NO_WRITES
    out = capsys.readouterr().out
    assert "skip T-60b tokens for business-generic: V0002 has tokens_schema 1 tokens" in out
    assert "skip T-60f tokens for musician-band: V0002 has tokens_schema 1 tokens" in out


def test_token_release_moves_a_token_less_schema_1_version_to_schema_2(monkeypatch):
    monkeypatch.setattr(seed_templates, "V2_TEMPLATES", [])
    store = InMemoryTenantStore()
    t = next(t for t in seed_templates.TEMPLATES if t["slug"] == "business-generic")
    store.put_template_head(t["slug"], {"name": t["name"], "latest_version": 1, "published_version": 1,
                                        "base_renderer": t["slug"]})
    v1 = seed_templates.v1_version(t, "2026-01-01")
    store.put_template_version(t["slug"], v1, n=1)
    store.put_template_version(t["slug"], {**v1, "allowed_blocks": {}}, n=2)  # no tokens, no tokens_schema
    seed_templates.seed(store, now="2026-12-12")
    v2, v3 = store.get_template_version(t["slug"], 2), store.get_template_version(t["slug"], 3)
    assert "tokens_schema" not in v2 and v2["tokens"] == {}
    assert v3["tokens"] == contrast_tokens(t["slug"]) and is_schema2(v3["tokens_schema"])
    assert validate_tokens(v3["tokens"]) == v3["tokens"]
    assert store.get_template(t["slug"])["published_version"] == 1
