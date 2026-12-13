"""T-41 (ADR-0004 §1): site style validation, colour maths, CSS emission, precedence, compile.

Golden CSS shared with the TypeScript mirror: fixtures/site_style/{name}.json -> {name}.css (vitest
checks frontend/src/editor/site-style.ts against the same files). Regenerate the .css only for an
intentional change:  UPDATE_SITE_STYLE_GOLDENS=1 ../.venv/bin/pytest tests/test_site_style.py
"""

import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

from blocks import DocValidationError
from fonts.catalog import FONTS, font_family_css
from site_compiler import compile_site
from site_style import validate_style
from templates import TEMPLATE_RENDERERS, get_renderer
from templates.css_modules import CSS_MODULES
from templates.colors import contrast, derived_palette, luminance, mix, muted, normalize_hex, on, parse_hex, step
from templates.site_style import (
    PRIMARY_INK_RULES, clean_style, derived_colors_css, effective_colors, primary_ink_css, site_style_block,
    site_style_css, wants_derived_colors,
)
from tests.test_golden_sites import FIXTURES

ROOT = Path(__file__).resolve().parents[2]
GOLDENS = Path(__file__).parent / "fixtures" / "site_style"
TEMPLATES = sorted(TEMPLATE_RENDERERS)


# --- colour maths ---------------------------------------------------------------------------------

def test_parse_and_normalize_hex():
    assert parse_hex("#ABC") == (0xaa, 0xbb, 0xcc)
    assert parse_hex("#abcd") == (0xaa, 0xbb, 0xcc)  # alpha dropped
    assert parse_hex("#1d4ed8cc") == (0x1d, 0x4e, 0xd8)
    for bad in ("#12345", "#1234567", "#12", "red", "", None, 5, "#ggg"):
        assert parse_hex(bad) is None
    assert normalize_hex("#FfF") == "#ffffff"


def test_contrast_and_on_colour():
    assert contrast("#ffffff", "#000000") == pytest.approx(21.0)
    assert contrast("#000000", "#ffffff") == contrast("#ffffff", "#000000")
    assert on("#2563eb") == "#ffffff"
    assert on("#facc15") == "#111827"
    # Mid luminance: neither text colour reaches 4.5; white wins on the higher ratio.
    assert 4.2 < contrast("#ffffff", "#d9480f") < 4.5 and contrast("#111827", "#d9480f") < 4.5
    assert on("#d9480f") == "#ffffff"
    assert on("#e8590c") == "#111827"  # white 3.58 < dark 4.96


def test_mix_endpoints_and_oklab_midpoint():
    assert mix("#ABC", "#000", 0) == "#aabbcc" and mix("#abc", "#000", 1) == "#000000"
    assert mix("#000000", "#ffffff", 0.5) == "#636363"  # OKLab L = 0.5
    assert mix("#ff0000", "#0000ff", 0.5) == "#8c53a2"  # not the sRGB midpoint #800080


def test_step_and_muted_reach_aa():
    ink = step("#facc15", ["#ffffff"], "#111827")
    assert contrast(ink, "#ffffff") >= 4.5 and ink != "#facc15"
    assert step("#1d4ed8", ["#ffffff"], "#111827") == "#1d4ed8"  # already readable: t = 0
    assert step("#ffffff", ["#ffffff"], "#ffffff") == "#ffffff"  # nothing reaches 4.5: text
    for bg, text in (("#ffffff", "#111827"), ("#0f0f0f", "#f5f5f5"), ("#fafafa", "#64748b")):
        m = muted(bg, text)
        assert contrast(m, bg) >= 4.5 or m == text


def test_derived_palette_tint_switches_on_dark_backgrounds():
    light = derived_palette("#1d4ed8", "#ffffff", "#111827")
    dark = derived_palette("#1d4ed8", "#0f0f0f", "#f5f5f5")
    assert light["tint"] == mix("#ffffff", "#1d4ed8", 0.08) and luminance("#ffffff") > 0.2
    assert dark["tint"] == mix("#0f0f0f", "#1d4ed8", 0.14)
    assert light["heading"] == "#111827" and light["surface"] == mix("#ffffff", "#111827", 0.04)
    for p in (light, dark):
        assert all(re.fullmatch(r"#[0-9a-f]{6}", v) for v in p.values())


# --- DEFAULT_COLORS mirror the frozen render_css() -----------------------------------------------

@pytest.mark.parametrize("slug", TEMPLATES)
def test_default_colors_equal_render_css_root(slug):
    r = get_renderer(slug)
    root = re.search(r":root\s*{([^}]*)}", r.render_css()).group(1)
    literals = {m[0]: normalize_hex(m[1]) for m in re.findall(r"--template-([a-z-]+):\s*(#[0-9a-fA-F]+);", root)}
    assert set(r.DEFAULT_COLORS) == {"primary", "secondary", "bg", "text", "surface", "border", "muted", "heading"}
    for key, value in r.DEFAULT_COLORS.items():
        expected = literals.get(key, literals["text"] if key == "heading" else None)  # no heading var: text
        assert value == expected, (slug, key)


# --- validation ------------------------------------------------------------------------------------

def test_validate_style_normalizes():
    out = validate_style({"primary": "#ABC", "bg": "#FFFFFF", "heading_font": "playfair-display",
                          "body_font": "inter", "radius": "md", "spacing": "default", "button": "solid",
                          "accent": "", "text": None})
    assert out == {"primary": "#aabbcc", "bg": "#ffffff", "heading_font": "playfair-display",
                   "body_font": "inter", "radius": "md"}
    assert validate_style(None) is None
    assert validate_style({}) == {}
    assert validate_style({"radius": "default", "spacing": "default", "button": "solid"}) == {}


BAD = [
    ({"primary": "#12345"}, "style.primary"),
    ({"primary": "#1d4ed8cc"}, "style.primary"),  # no alpha
    ({"primary": "red"}, "style.primary"),
    ({"bg": "url(javascript:alert(1))"}, "style.bg"),
    ({"text": "#fff;}body{display:none"}, "style.text"),
    ({"accent": "#fff}"}, "style.accent"),
    ({"secondary": "</style><script>alert(1)</script>"}, "style.secondary"),
    ({"primary": "expression(alert(1))"}, "style.primary"),
    ({"primary": "#" + "a" * 300}, "style.primary"),
    ({"primary": 255}, "style.primary"),
    ({"heading_font": "comic-sans"}, "style.heading_font"),
    ({"body_font": "x" * 41}, "style.body_font"),
    ({"body_font": "Inter; color:red"}, "style.body_font"),
    ({"body_font": "inter</style>"}, "style.body_font"),
    ({"body_font": "bebas-neue"}, "style.body_font"),  # display face: heading only
    ({"radius": "xl"}, "style.radius"),
    ({"radius": "4px"}, "style.radius"),
    ({"spacing": "huge"}, "style.spacing"),
    ({"button": "ghost"}, "style.button"),
    ({"button": ["pill"]}, "style.button"),
    ({"background": "#fff"}, "style.background"),  # bg, not background
    ({"preset_id": "x"}, "style.preset_id"),
]


@pytest.mark.parametrize("value,path", BAD)
def test_validate_style_rejects(value, path):
    with pytest.raises(DocValidationError) as e:
        validate_style(value)
    assert e.value.path == path


def test_validate_style_messages():
    for value, message in (({"zz": 1}, "unknown field"), ({"primary": "x"}, "must be a #rgb or #rrggbb colour"),
                           ({"body_font": "oswald"}, "Oswald is a heading-only font"),
                           ({"heading_font": "nope"}, "unknown font")):
        with pytest.raises(DocValidationError) as e:
            validate_style(value)
        assert e.value.message == message
    with pytest.raises(DocValidationError) as e:
        validate_style(["primary"])
    assert (e.value.path, e.value.message) == ("style", "must be an object")


def test_font_catalog_keys():
    assert len([k for k, f in FONTS.items() if f.family]) == 24
    assert {k for k, f in FONTS.items() if f.category == "display"} == {
        "oswald", "bebas-neue", "abril-fatface", "dm-serif-display", "caveat"}
    assert all(f.roles == ("heading",) for f in FONTS.values() if f.category == "display")
    assert {k for k, f in FONTS.items() if not f.family} == {"system-sans", "system-serif", "system-mono"}
    for k in FONTS:  # catalogue constants reach CSS: nothing that can break out of a declaration
        assert not re.search(r"[;{}<>\\]", font_family_css(k))


def test_font_catalog_json_matches_export():
    spec = importlib.util.spec_from_file_location("export_font_catalog", ROOT / "scripts" / "export_font_catalog.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert (ROOT / "frontend" / "src" / "editor" / "font-catalog.json").read_text() == mod.render(), \
        "run: python scripts/export_font_catalog.py"


# --- render-time re-check and CSS emission ----------------------------------------------------------

def test_clean_style_drops_anything_invalid():
    stored = {"primary": "#ABCDEF", "bg": "url(x)", "text": "#fff;}", "body_font": "bebas-neue",
              "heading_font": "oswald", "radius": "4px", "spacing": "normal", "button": "solid", "zz": "1"}
    assert clean_style(stored) == {"primary": "#abcdef", "heading_font": "oswald", "spacing": "normal"}
    assert clean_style(None) is None and clean_style("x") is None and clean_style({}) == {}


DEFAULTS = get_renderer("business-generic").DEFAULT_COLORS


def _css(style, tokens=None, palette=""):
    style = clean_style(style)
    eff = effective_colors(style, None, tokens, DEFAULTS)
    return site_style_css(style, eff, tokens, palette)


@pytest.mark.parametrize("key,value,expect", [
    ("primary", "#123456", "--brand-primary:#123456"),
    ("secondary", "#123456", "--brand-secondary:#123456;--template-secondary:var(--brand-secondary)"),
    ("accent", "#123456", "--brand-accent:#123456"),
    ("bg", "#123456", "--brand-bg:#123456"),
    ("text", "#123456", "--brand-text:#123456"),
    ("body_font", "inter", '--brand-font:"Inter", system-ui'),
    ("body_font", "system-serif", "--brand-font:Georgia, Cambria"),
    ("heading_font", "playfair-display", '--brand-heading-font:"Playfair Display", Georgia'),
    ("radius", "none", "--brand-radius:0"),
    ("radius", "lg", "--brand-radius:16px"),
    ("spacing", "compact", "--brand-space:0.75rem"),
    ("spacing", "relaxed", "--brand-space:1.375rem"),
    ("button", "pill", ".b-button{border-radius:999px}"),
])
def test_each_key_emits_its_variable(key, value, expect):
    css = _css({key: value})
    assert expect in css
    assert _css({key: value}) != _css({})


def test_rule_sets_follow_keys():
    assert ".b-button:not(:where(.b-button--alt)){color:var(--brand-on-primary)}" in _css({"primary": "#123456"})
    assert "--template-surface:" in _css({"bg": "#000000"}) and "--template-heading:" in _css({"text": "#eeeeee"})
    assert "--template-surface" not in _css({"primary": "#123456"})
    assert ".b-hero__heading{font-family:var(--brand-heading-font)}" in _css({"heading_font": "lora"})
    assert "border-radius:var(--brand-radius" in _css({"radius": "sm"})
    assert "calc(var(--brand-space, var(--template-spacing)) * 3)" in _css({"spacing": "normal"})
    assert "var(--brand-primary-ink)" in _css({"button": "outline"}) and "var(--brand-tint)" in _css({"button": "soft"})
    assert "PALETTE" in _css({"bg": "#000000"}, palette="PALETTE\n") and "PALETTE" not in _css({"primary": "#000000"}, palette="PALETTE\n")
    assert _css({}) == "" and _css(None) == ""
    # Order: button rules after the radius rule, so pill wins over the radius rule set.
    css = _css({"radius": "sm", "button": "pill", "primary": "#123456"})
    assert css.index("{border-radius:var(--brand-radius") < css.index("999px")
    assert css.index("{color:var(--brand-on-primary)}") < css.index("999px")


def _class_specificity(selector: str) -> int:
    """Class count of a compound selector; :where(...) contributes nothing and :not(X) counts X."""
    return len(re.findall(r"\.[\w-]+", re.sub(r":where\([^)]*\)", "", selector)))


@pytest.mark.parametrize("button", [None, "solid", "outline", "pill", "soft"])
def test_primary_does_not_give_alt_button_the_on_primary_colour(button):
    """T-46b regression: the hero's transparent second CTA (.b-button--alt, page background) kept
    getting --brand-on-primary (usually white) from a same-specificity rule emitted after the hero
    module. The on-primary rule must exclude .b-button--alt and stay at one class of specificity, so
    the section/CTA-tone .b-button overrides (two classes, earlier in style.css) still win."""
    style = {"primary": "#1d4ed8"} | ({"button": button} if button else {})
    css = _css(style)
    on_primary = [sel for sel, decls in re.findall(r"([^{}\n]+)\{([^}]*)\}", css)
                  if "color:var(--brand-on-primary)" in decls]
    assert on_primary == [".b-button:not(:where(.b-button--alt))"]
    assert _class_specificity(on_primary[0]) == 1
    assert ".b-button{color:var(--brand-on-primary)}" not in css


def test_derived_colors_trigger():
    assert not wants_derived_colors(None) and not wants_derived_colors({})
    assert not wants_derived_colors({"radius": "md", "button": "pill", "body_font": "inter"})
    assert all(wants_derived_colors({k: "#000000"}) for k in ("primary", "secondary", "accent", "bg", "text"))
    assert wants_derived_colors({"button": "outline"}) and wants_derived_colors({"button": "soft"})
    css = derived_colors_css({"primary": "#facc15", "bg": "#ffffff", "text": "#111827"})
    assert ":root{--brand-on-primary:#111827;--brand-tint:" in css and "--brand-primary-ink:#" in css


def test_effective_colors_precedence():
    tokens = {"primary": "#00ff00", "bg": "#000000ff", "text": "#12345"}
    legacy = {"primary_color": "#ff0000", "background_color": "#eeeeee"}
    assert effective_colors(None, None, None, DEFAULTS) == {"primary": "#2563eb", "bg": "#fafbfc", "text": "#1f2937"}
    assert effective_colors(None, None, tokens, DEFAULTS) == {"primary": "#00ff00", "bg": "#000000", "text": "#1f2937"}
    assert effective_colors(None, legacy, tokens, DEFAULTS) == {"primary": "#ff0000", "bg": "#eeeeee", "text": "#1f2937"}
    # style present (even {}): legacy branding is ignored
    assert effective_colors({}, legacy, tokens, DEFAULTS)["primary"] == "#00ff00"
    assert effective_colors({"primary": "#0000ff"}, legacy, tokens, DEFAULTS)["primary"] == "#0000ff"


def test_heading_font_edge_case():
    tok = {"heading_font": "Georgia, serif"}
    assert "h1,h2,h3,h4{font-family:var(--template-heading-font)}" in _css({"body_font": "inter"}, tok)
    assert "var(--template-heading-font)" not in _css({"body_font": "inter"})
    assert "var(--template-heading-font)" not in _css({"body_font": "inter", "heading_font": "lora"}, tok)
    assert "var(--template-heading-font)" not in _css({"body_font": "inter"}, {"heading_font": "bad;}"})


# --- shared goldens (TypeScript mirror) -----------------------------------------------------------

def golden_css(case: dict) -> str:
    style = clean_style(case["style"])
    eff = effective_colors(style, case["legacy_branding"], case["tokens"], case["defaults"])
    derived = derived_colors_css(eff) if wants_derived_colors(style) or case["force_derived"] else ""
    return derived + site_style_css(style, eff, case["tokens"], case["palette_css"])


GOLDEN_CASES = sorted(GOLDENS.glob("*.json"))


@pytest.mark.parametrize("path", GOLDEN_CASES, ids=lambda p: p.stem)
def test_site_style_goldens(path):
    case = json.loads(path.read_text())
    r = get_renderer(case["template"])
    assert case["defaults"] == r.DEFAULT_COLORS and case["palette_css"] == r.palette_css()
    css_path = path.with_suffix(".css")
    css = golden_css(case)
    if os.environ.get("UPDATE_SITE_STYLE_GOLDENS"):
        css_path.write_text(css)
    assert css == css_path.read_text()
    if case["force_derived"] is False and case["style"] is not None and case["legacy_branding"] is None:
        derived = derived_colors_css(effective_colors(clean_style(case["style"]), None, case["tokens"],
                                                      r.DEFAULT_COLORS))
        # site_style_block = site_style_css (these shared goldens) + primary_ink_css (T-60a, own tests).
        style = clean_style(case["style"])
        ink = primary_ink_css(style, effective_colors(style, None, case["tokens"], r.DEFAULT_COLORS), r)
        assert css + ink == (derived if wants_derived_colors(style) else "") + site_style_block(
            r, case["style"], case["tokens"])


def test_golden_cases_cover_the_adr_list():
    names = {p.stem for p in GOLDEN_CASES}
    assert {"light-all-keys", "dark-all-keys", "mid-luminance-primary", "light-primary", "legacy-8-digit-hex",
            "heading-edge-case"} <= names


# --- compile_site: byte identity, precedence, injection, draft == live ---------------------------

def _with_style(name, style, **site):
    snap = FIXTURES[name]
    return type(snap)(**{**snap.__dict__, "site": {**snap.site, **site, "style": style}})


def _sha(bundle):
    return {p: hashlib.sha256(b).hexdigest() for p, b in bundle.files.items()}


def test_no_style_is_byte_identical_and_empty_style_only_drops_legacy_branding():
    snap = FIXTURES["business-generic--branding-all"]
    plain = compile_site(snap)
    empty = compile_site(_with_style("business-generic--branding-all", {}))
    # style {} emits no style CSS; it is an opt-in trigger, so only the T-60d a11y module is added.
    assert empty.files["style.css"].decode().replace(CSS_MODULES["a11y"], "", 1) == plain.files["style.css"].decode()
    assert CSS_MODULES["a11y"] not in plain.files["style.css"].decode()
    html = empty.files["index.html"].decode()
    assert "--brand-primary" not in html and "<style>" not in html  # legacy colours/font off
    assert 'class="site-logo"' in html and 'og:image" content="/media/acme/s1/logo.png"' in html  # logo kept
    assert "--brand-primary: #1d4ed8;" in plain.files["index.html"].decode()


@pytest.mark.parametrize("slug", TEMPLATES)
def test_style_reaches_style_css_last(slug):
    snap = _with_style(f"{slug}--tokens", {"primary": "#123456", "heading_font": "lora"})
    css = compile_site(snap).files["style.css"].decode()
    base = compile_site(FIXTURES[f"{slug}--tokens"]).files["style.css"].decode()
    assert css.startswith(base)  # appended after render_css + blocks_css + template tokens
    assert css.index("--template-primary: #b91c1c;") < css.index("--brand-primary:#123456")
    # Site style ends with the heading rule set, then the primary-ink rules (T-60a) for its colour.
    heading = css.index(".b-hero__heading{font-family:var(--brand-heading-font)}")
    assert heading < css.index("/* Primary ink (T-60a, ADR-0004 §1.2) */") == css.rindex("/*")
    assert PRIMARY_INK_RULES in css[heading:]


def test_precedence_template_token_site_style_and_both():
    token_only = compile_site(FIXTURES["business-generic--tokens"])
    style_only = compile_site(_with_style("business-generic--no-branding", {"primary": "#123456"}))
    both = compile_site(_with_style("business-generic--tokens", {"primary": "#123456"}))
    t, s, b = (x.files["style.css"].decode() for x in (token_only, style_only, both))
    assert "--template-primary: #b91c1c;" in t and "--brand-primary:" not in t
    assert "--brand-primary:#123456" in s and "--template-primary: #b91c1c;" not in s
    assert b.index("--template-primary: #b91c1c;") < b.index("--brand-primary:#123456")
    # Templates read var(--brand-primary, var(--template-primary)): the set site value wins.
    assert "var(--brand-primary, var(--template-primary))" in b
    # Derived on-colour follows the effective primary (site style over token).
    assert f"--brand-on-primary:{on('#123456')}" in b
    tok_style = compile_site(_with_style("business-generic--tokens", {"button": "soft"})).files["style.css"].decode()
    assert f"--brand-on-primary:{on('#b91c1c')}" in tok_style  # token primary when style sets none
    # Legacy branding: inline <style> without site style, nothing with it.
    assert "--brand-primary: #0e7490;" in token_only.files["index.html"].decode()
    assert "--brand-primary: #0e7490;" not in both.files["index.html"].decode()


def test_style_applies_to_legacy_editor_sites_without_tokens():
    snap = _with_style("business-generic--legacy-richtext", {"primary": "#123456", "body_font": "inter"},
                       )
    css = compile_site(snap).files["style.css"].decode()
    assert "--brand-primary:#123456" in css and "/* Blocks (ADR-0003) */" not in css
    snap = _with_style("edge--richtext-editor-doc-ignored", {"body_font": "inter"})
    assert "--template-heading-font)}" not in compile_site(snap).files["style.css"].decode()  # tokens off


@pytest.mark.parametrize("mode", ["live", "draft"])
def test_stored_bad_values_never_reach_output(mode):
    evil = {"primary": "#fff;}body{display:none", "bg": "url(javascript:x)", "text": "</style><script>x</script>",
            "body_font": "inter;}</style>", "heading_font": "expression(alert(1))", "radius": "1px;color:red",
            "spacing": "}", "button": "pill;}", "evil": "</style>"}
    bundle = compile_site(_with_style("musician-band--blocks", evil), mode=mode)
    for body in bundle.files.values():
        text = body.decode()
        for marker in ("display:none", "javascript:", "<script>x", "expression(", "color:red", "pill;}"):
            assert marker not in text
    plain = compile_site(_with_style("musician-band--blocks", {}), mode=mode)
    assert bundle.files == plain.files  # every value dropped: same as style {}


DERIVED_MARK = "/* Derived colours (ADR-0004 §1.2) */"
SITE_STYLE_MARK = "/* Site style (ADR-0004 §1.2) */"


def _with_section(name, style=None, bg="tint"):
    """A copy of a blocks fixture whose about page's first block carries a ``section`` prop."""
    snap = FIXTURES[name]
    pages = []
    for p in snap.pages:
        if p.get("path") == "about":
            doc = json.loads(p["doc"])
            doc["content"][0]["props"]["section"] = {"bg": bg}
            p = {**p, "doc": json.dumps(doc)}
        pages.append(p)
    site = {**snap.site, **({"style": style} if style is not None else {})}
    return type(snap)(**{**snap.__dict__, "site": site, "pages": pages})


@pytest.mark.parametrize("case,expect", [
    ("neither", 0),        # no section module, no style colour
    ("style-enums", 0),    # style present but sets nothing that reads derived colours
    ("module", 1),         # bg-tint section, no style: css_features alone
    ("style", 1),          # style colour, no section
    ("both", 1),           # both triggers fire: still exactly one block
])
def test_derived_block_emitted_at_most_once(case, expect):
    name = "business-generic--blocks"
    snap = {
        "neither": FIXTURES[name],
        "style-enums": _with_style(name, {"radius": "md", "button": "pill"}),
        "module": _with_section(name),
        "style": _with_style(name, {"primary": "#123456"}),
        "both": _with_section(name, {"primary": "#123456", "bg": "#0b1020"}),
    }[case]
    for mode in ("live", "draft"):
        bundle = compile_site(snap, mode)
        css = (bundle.files["style.css"].decode() if mode == "live"
               else bundle.files["about/index.html"].decode())
        assert css.count(DERIVED_MARK) == expect and css.count("--brand-on-primary:") == expect, (case, mode)
    css = compile_site(snap).files["style.css"].decode()
    if case == "both":  # §5.4 order: modules -> derived colours -> site style
        assert css.index(".b-section") < css.index(DERIVED_MARK) < css.index(SITE_STYLE_MARK)
        assert f"--brand-on-primary:{on('#123456')}" in css  # site style primary wins over branding


def test_derived_colors_without_style_use_legacy_branding_then_tokens_then_defaults():
    def derived(snap):
        css = compile_site(snap).files["style.css"].decode()
        return css[css.index(DERIVED_MARK) - 1:]

    r = get_renderer("business-generic")
    # Legacy branding: 8-digit primary loses its alpha.
    snap = _with_section("business-generic--blocks")
    snap = type(snap)(**{**snap.__dict__, "site": {**snap.site, "branding": {"primary_color": "#ff8800cc"}}})
    assert derived(snap) == derived_colors_css(
        {"primary": "#ff8800", "bg": r.DEFAULT_COLORS["bg"], "text": r.DEFAULT_COLORS["text"]})
    # No branding colours: the pinned version's tokens.
    snap = _with_section("musician-band--tokens")
    snap = type(snap)(**{**snap.__dict__, "site": {**snap.site, "branding": {}}})
    assert derived(snap) == derived_colors_css({"primary": "#b91c1c", "bg": "#fffbeb", "text": "#1f2937"})
    # Neither: the renderer's DEFAULT_COLORS.
    snap = _with_section("business-generic--blocks")
    snap = type(snap)(**{**snap.__dict__, "site": {**snap.site, "branding": {}}})
    assert derived(snap) == derived_colors_css({k: r.DEFAULT_COLORS[k] for k in ("primary", "bg", "text")})


@pytest.mark.parametrize("case,versioned", [
    ("plain", False),           # none of §5.4 slots 6-8
    ("empty-style", False),     # style {} emits no CSS
    ("style-only", True),       # slot 8 (+ derived colours), no catalogue font, no section
    ("enums-only", True),       # slot 8 without a colour: no derived block
    ("sections-only", True),    # slot 7 from css_features alone, no style
])
def test_derived_colours_and_site_style_version_the_stylesheet_link(case, versioned):
    """style.css changes in place when site style or derived colours change on republish, so like
    catalogue fonts (T-42) they version the live link; other sites keep the plain one."""
    name = "business-generic--blocks"
    snap = {
        "plain": FIXTURES[name],
        "empty-style": _with_style(name, {}),
        "style-only": _with_style(name, {"primary": "#123456"}),
        "enums-only": _with_style(name, {"radius": "lg", "button": "pill"}),
        "sections-only": _with_section(name),
    }[case]
    live = compile_site(snap, "live")
    css = live.files["style.css"]
    assert b"@font-face" not in css
    pages = {p: b.decode() for p, b in live.files.items() if p.endswith(".html")}
    assert pages
    for path, html in pages.items():
        hrefs = re.findall(r'<link rel="stylesheet" href="([^"]*)">', html)
        if versioned:
            assert hrefs == [f"/style.css?v={hashlib.sha256(css).hexdigest()[:12]}"], (path, hrefs)
            assert re.fullmatch(r"/style\.css\?v=[0-9a-f]{12}", hrefs[0])
        else:
            assert hrefs == ["/style.css"], (path, hrefs)
    # Draft inlines the CSS: no link to version.
    assert all("style.css" not in b.decode() for p, b in compile_site(snap, "draft").files.items()
               if p.endswith(".html"))


def test_draft_and_live_agree_on_style():
    snap = _with_style("personal-tech--blocks", {"primary": "#facc15", "bg": "#ffffff", "text": "#111827",
                                                 "button": "outline", "radius": "lg"})
    live, draft = compile_site(snap, "live"), compile_site(snap, "draft")
    css = live.files["style.css"].decode()
    for path, body in draft.files.items():
        if path.endswith(".html"):
            assert f"<style>\n{css}\n</style>" in body.decode(), path
    assert "--brand-primary:#facc15" in css


def test_branding_module_off_drops_style(dynamodb_table):
    import publish_handler

    site = {"name": "A", "slug": "a", "template_id": "x", "editor": "blocks",
            "branding": {"logo_s3_key": "k", "primary_color": "#ff0000"}, "style": {"primary": "#123456"}}
    snap = publish_handler._build_snapshot(dynamodb_table, "acme", "s1", site, {"slug": "business-generic"},
                                           "/media/", {"branding": False}, True, "2026-01-01T00:00:00+00:00")
    assert "style" not in snap.site and snap.site["branding"] == {}
    snap = publish_handler._build_snapshot(dynamodb_table, "acme", "s1", site, {"slug": "business-generic"},
                                           "/media/", {"branding": True}, True, "2026-01-01T00:00:00+00:00")
    assert snap.site["style"] == {"primary": "#123456"}


MATH = Path(__file__).parent / "fixtures" / "site_style_math.json"
_SWEEP_COLORS = [f"#{r:02x}{g:02x}{b:02x}" for r in range(0, 256, 51) for g in range(0, 256, 85) for b in (0, 128, 255)]


def _math_sweep() -> dict:
    texts = ("#111827", "#f5f5f5")
    return {
        "mix": [[a, b, t / 10, mix(a, b, t / 10)] for a in _SWEEP_COLORS for b in texts for t in range(11)],
        "on": [[c, on(c)] for c in _SWEEP_COLORS],
        "palette": [[p, bg, text, derived_palette(p, bg, text)] for p in _SWEEP_COLORS[::4]
                    for bg, text in (("#ffffff", "#111827"), ("#0f0f0f", "#f5f5f5"), ("#fafbfc", "#1f2937"))],
    }


def test_math_sweep_golden():
    """Shared with vitest: catches Python/TypeScript float drift at rounding boundaries."""
    sweep = _math_sweep()
    if os.environ.get("UPDATE_SITE_STYLE_GOLDENS"):
        MATH.write_text(json.dumps(sweep, separators=(",", ":")) + "\n")
    assert json.loads(MATH.read_text()) == sweep


HEADINGS = Path(__file__).parent / "fixtures" / "site_style" / "headings"
HEADING_STYLE = {"heading_font": "playfair-display", "body_font": "inter", "primary": "#1d4ed8"}


@pytest.mark.parametrize("slug", TEMPLATES)
def test_heading_family_pages(slug):
    """Draft pages (CSS inlined) for vitest's computed heading-family check (ADR-0004 §1.2): the
    index from render_index (.hero-title) and a blocks page on a site with all 8 template tokens
    (.page-title, .content hN, .b-hero__heading, the frozen h1-h4 token rule)."""
    pages = {
        "index": compile_site(_with_style(f"{slug}--no-branding", HEADING_STYLE), "draft").files["index.html"],
        "about": compile_site(_with_style(f"{slug}--tokens", HEADING_STYLE), "draft").files["about/index.html"],
    }
    for name, body in pages.items():
        path = HEADINGS / f"{slug}.{name}.html"
        if os.environ.get("UPDATE_SITE_STYLE_GOLDENS"):
            HEADINGS.mkdir(exist_ok=True)
            path.write_bytes(body)
        assert path.read_bytes() == body
