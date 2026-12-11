"""T-60a (fix-list K1, K2): palette x template contrast matrix for primary used as text.

Every bundled palette (frontend/src/editor/style-presets.ts, copied below) and the template's own
default colours, on all five templates, compiled with ``compile_site`` and read back through a small
element-level cascade (tests/css_contrast.py). Each element below must reach 4.5:1 for its text and
3:1 for a thin UI border (WCAG 1.4.3 / 1.4.11) against the background actually painted behind it:

- the musician_band header bar (#000) nav: current link and dropdown summary (K1)
- current nav item and dropdown summary, dropdown and mobile-menu panels (K2)
- hero alt and outline buttons: text and border, page title, LinkList, PostList, RichText links (K2)

TypeScript mirror fixture (canvas parity, fix-list P14): tests/fixtures/primary_ink_css.json holds
``primary_ink_css`` for every template x palette. Regenerate ONLY for an intended change:
UPDATE_PRIMARY_INK_GOLDENS=1 ../.venv/bin/pytest tests/test_contrast_matrix.py
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import replace
from pathlib import Path

import pytest

from site_compiler import SiteSnapshot, compile_site
from templates import TEMPLATE_RENDERERS, get_renderer
from templates.colors import contrast
from templates.css_modules import CHROME_CSS
from templates.site_style import (
    OUTLINE_BORDER_RULE, PRIMARY_INK_RULES, clean_style, effective_colors, primary_ink_css, site_style_block,
)
from tests.css_contrast import Page, parse_color, ratio, specificity

TEMPLATES = sorted(TEMPLATE_RENDERERS)

# frontend/src/editor/style-presets.ts PALETTES (T-46), copied: keep in step when a palette changes.
PALETTES = {
    "harbour": {"primary": "#1d4ed8", "secondary": "#0f766e", "accent": "#f59e0b", "bg": "#ffffff", "text": "#111827"},
    "evergreen": {"primary": "#166534", "secondary": "#854d0e", "accent": "#ca8a04", "bg": "#fbfaf5", "text": "#1c2a1f"},
    "terracotta": {"primary": "#b4441c", "secondary": "#7c2d12", "accent": "#e9b949", "bg": "#fdf8f3", "text": "#2b1d16"},
    "plum": {"primary": "#6d28d9", "secondary": "#be185d", "accent": "#f472b6", "bg": "#faf7ff", "text": "#1e1b2e"},
    "coastal": {"primary": "#0e7490", "secondary": "#0369a1", "accent": "#f97316", "bg": "#f5fbfc", "text": "#0f2a33"},
    "rosewood": {"primary": "#9f1239", "secondary": "#4c0519", "accent": "#fb7185", "bg": "#fff7f8", "text": "#2a1215"},
    "sandstone": {"primary": "#92400e", "secondary": "#57534e", "accent": "#0d9488", "bg": "#faf6ef", "text": "#292524"},
    "sunflower": {"primary": "#facc15", "secondary": "#1f2937", "accent": "#ea580c", "bg": "#fffdf5", "text": "#1f2937"},
    "ink": {"primary": "#0f172a", "secondary": "#334155", "accent": "#f87171", "bg": "#f8fafc", "text": "#0f172a"},
    "monochrome": {"primary": "#171717", "secondary": "#525252", "accent": "#e11d48", "bg": "#ffffff", "text": "#171717"},
    "midnight": {"primary": "#8ab4ff", "secondary": "#c084fc", "accent": "#fbbf24", "bg": "#0b1020", "text": "#e5e7eb"},
    "night-forest": {"primary": "#4ade80", "secondary": "#22d3ee", "accent": "#facc15", "bg": "#0c1410", "text": "#e6efe9"},
}


def template_default_style(slug: str) -> dict:
    """The template's own colours as a site style, as if the owner picked them in the Style panel."""
    d = TEMPLATE_RENDERERS[slug].DEFAULT_COLORS
    return {k: d[k] for k in ("primary", "secondary", "bg", "text")}


NAV = {"auto_add": False, "items": [
    {"link": {"kind": "home"}},
    {"link": {"kind": "page", "path": "about"}},
    {"label": "More", "children": [{"link": {"kind": "page", "path": "privacy"}},
                                   {"link": {"kind": "page", "path": "contact"}}]},
]}


def _doc(title: str) -> dict:
    return {"schema": 1, "root": {"props": {"title": title}}, "content": [
        {"type": "Hero", "props": {
            "id": "h1", "heading": "Hello", "subheading": "Sub",
            "cta": {"label": "Primary", "link": {"kind": "page", "path": "contact"}},
            "cta2": {"label": "Secondary", "link": {"kind": "page", "path": "privacy"}}}},
        {"type": "RichText", "props": {"id": "h2", "html": '<p>Read <a href="/privacy/">the policy</a> now.</p>'}},
        {"type": "LinkList", "props": {"id": "h3", "heading": "Links", "items": [
            {"label": "Contact", "link": {"kind": "page", "path": "contact"}}]}},
        {"type": "PostList", "props": {"id": "h4", "heading": "Posts", "count": 3}},
    ]}


def snapshot(slug: str, style: dict | None, layout: str = "classic") -> SiteSnapshot:
    site = {"id": "s1", "name": "Acme", "slug": "acme", "editor": "blocks", "branding": {},
            "nav": NAV, "header": {"layout": layout}}
    if style is not None:
        site["style"] = style
    return SiteSnapshot(
        tenant_slug="acme", site_id="s1", site=site,
        template={"slug": slug, "base_renderer": slug, "tokens": {}},
        pages=[{"path": p, "title": t, "body": "", "doc": _doc(t)}
               for p, t in (("about", "About"), ("privacy", "Privacy"), ("contact", "Contact"))],
        posts=[{"slug": "hello", "title": "Hello", "body": "<p>h</p>", "excerpt": "", "featured_image_s3_key": ""}],
        events=[], media=[], generated_at="2026-12-11T00:00:00+00:00", media_base="/media/",
        base_domain="echo9.net",
    )


def pages(snap: SiteSnapshot, paths=("about/index.html", "privacy/index.html")) -> dict[str, Page]:
    files = {p: b.decode() for p, b in compile_site(snap).files.items() if p.endswith((".html", ".css"))}
    out = {}
    for path in paths:
        html = files[path]
        href = re.search(r'<link rel="stylesheet" href="/([^"?]+\.css)[^"]*"', html).group(1)
        out[path] = Page(html, files[href])
    return out


def _check_text(page: Page, sel: str, failures: list, *, min_ratio: float = 4.5, required: bool = True):
    els = page.select(sel)
    if required:
        assert els, f"no element matches {sel}"
    for el in els:
        r = ratio(page.color(el), page.background(el))
        if r < min_ratio:
            failures.append(f"{sel} {el!r}: text {r:.2f}:1")


def _check_border(page: Page, sel: str, failures: list):
    els = page.select(sel)
    assert els, f"no element matches {sel}"
    for el in els:
        bg = page.background(el)
        rings = [c for c in (page.inset_ring_color(el),) if c is not None]
        if page.has_border(el):
            rings.append(page.border_color(el))
        assert rings, f"{sel} {el!r} has no border or ring"
        for c in rings:
            if (r := ratio(c, bg)) < 3:
                failures.append(f"{sel} {el!r}: border {r:.2f}:1")


# Chrome elements whose colour the chrome module (or the template's bar) decides: the current item
# and the dropdown summary, desktop and mobile menu. These must pass for sites without style too.
CHROME_CURRENT = (
    '.site-nav [aria-current="page"]',
    ".site-nav .site-nav__group > details > summary",
    '.site-menu__nav [aria-current="page"]',
    ".site-menu__nav .site-nav__group > details > summary",
)
# With style: also the dropdown and mobile-menu panel links and the mobile Menu toggle.
CHROME_TEXT = CHROME_CURRENT + (".site-nav .site-nav__group ul a", ".site-menu__toggle", ".site-menu__nav a")
# Primary-as-text in the page (K2).
CONTENT_TEXT = (
    ".page-title",
    ".b-hero__cta.b-button--alt",
    ".b-linklist__link",
    ".b-postlist__list a",
    ".b-richtext p > a",
)


def _matrix_failures(slug: str, style: dict | None, *, chrome=CHROME_TEXT, content: bool,
                     layout: str = "classic") -> list[str]:
    failures: list[str] = []
    for path, page in pages(snapshot(slug, style, layout)).items():
        found: list[str] = []
        for sel in chrome:  # the minimal layout has no desktop nav, only the mobile menu
            _check_text(page, sel, found, required=layout != "minimal" or "site-nav " not in sel + " ")
        if content:
            for sel in CONTENT_TEXT:
                _check_text(page, sel, found)
            _check_border(page, ".b-hero__cta.b-button--alt", found)
        failures += [f"{path}: {f}" for f in found]
    return failures


@pytest.mark.parametrize("palette", sorted(PALETTES) + ["template-default"])
@pytest.mark.parametrize("slug", TEMPLATES)
def test_palette_contrast(slug, palette):
    style = template_default_style(slug) if palette == "template-default" else dict(PALETTES[palette])
    assert _matrix_failures(slug, style, content=True) == []


@pytest.mark.parametrize("palette", sorted(PALETTES) + ["template-default"])
@pytest.mark.parametrize("slug", TEMPLATES)
def test_outline_buttons_contrast(slug, palette):
    """``button: outline``: transparent buttons with primary-ink text and a 2px border."""
    style = template_default_style(slug) if palette == "template-default" else dict(PALETTES[palette])
    failures: list[str] = []
    page = pages(snapshot(slug, {**style, "button": "outline"}), ("about/index.html",))["about/index.html"]
    _check_text(page, ".b-hero__cta.b-button", failures)
    _check_border(page, ".b-hero__cta.b-button", failures)
    assert failures == []


@pytest.mark.parametrize("slug", TEMPLATES)
def test_chrome_nav_contrast_without_style(slug):
    """A chrome v2 site on the template's own colours (no ``style``): the current nav item and the
    dropdown summary read the chrome module's colours, so they must pass too (K1 template default)."""
    assert _matrix_failures(slug, None, chrome=CHROME_CURRENT, content=False) == []


@pytest.mark.parametrize("layout", ["centered", "minimal", "split"])
@pytest.mark.parametrize("palette", ["sunflower", "harbour", "midnight"])
def test_musician_band_header_layouts(layout, palette):
    """K1 on every header layout of the black musician_band bar, resting links included."""
    chrome = CHROME_TEXT + (".site-nav > ul > li > a",)
    assert _matrix_failures("musician-band", dict(PALETTES[palette]), chrome=chrome, content=False,
                            layout=layout) == []


# --- T-60f: template defaults (no style) on each template's latest version ------------------------
# A site with no style colours shows the template's own defaults, from the version it is pinned to. A
# site updating today gets the latest version the seed leaves, in either environment shape:
# - "fresh": a new environment (V0002 DEFAULT_TOKENS, the block releases, the token releases);
# - "stage": stage and prod as stored after T-60b (tests.test_template_contrast.stage_store): personal-tech
#   V0002-V0004 superadmin-authored before T-47 (chrome v2, no tokens), then the seed's releases.

LINK = {"kind": "page", "path": "contact"}
MEDIA = [{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "Photo"}]
SITE_FOOTER = {"layout": "columns", "text": "Small print", "show_copyright": True, "columns": [
    {"heading": "Visit", "links": [{"label": "About", "link": {"kind": "page", "path": "about"}}]}]}


def _blocks_doc(title: str) -> dict:
    """Every block the T-60 re-check found white-on-primary or primary-as-text in, plus muted text."""
    button = {"label": "Go", "link": LINK}
    doc = _doc(title)
    doc["content"] += [
        {"type": "Hero", "props": {"id": "t1", "heading": "On tint", "section": {"bg": "tint"},
                                   "cta": {"label": "Primary", "link": LINK}, "cta2": {"label": "Alt", "link": LINK}}},
        {"type": "RichText", "props": {"id": "t2", "section": {"bg": "tint"},
                                       "html": '<p>Tinted <a href="/about/">link</a>.</p>'}},
        {"type": "ImageText", "props": {"id": "b1", "image": {"media_id": "m1"}, "alt": "A", "heading": "H",
                                        "html": '<p>Body <a href="/about/">link</a></p>', "button": button}},
        {"type": "Banner", "props": {"id": "b2", "text": "Note", "button": button}},
        {"type": "PricingTable", "props": {"id": "b3", "heading": "Plans", "plans": [
            {"name": "Pro", "price": "$9", "period": "/m", "features": ["F"], "highlighted": True, "button": button},
            {"name": "Basic", "price": "$1", "button": button}]}},
        {"type": "ButtonGroup", "props": {"id": "b4", "buttons": [
            {**button, "style": "primary"}, {**button, "style": "secondary"}, {**button, "style": "outline"}]}},
        {"type": "CallToAction", "props": {"id": "b5", "heading": "Join", "text": "Now", "button": button}},
        {"type": "Features", "props": {"id": "b6", "heading": "F", "intro": "Intro", "items": [
            {"title": "A", "text": "Text"}, {"title": "B", "text": "More"}]}},
    ]
    return doc


def _latest_template(env: str, slug: str) -> dict:
    """The snapshot ``template`` for a site pinned to ``slug``'s latest version (as publish builds it)."""
    from site_chrome import pinned_chrome
    from templates.tokens_v2 import pinned_tokens
    from tests.test_template_contrast import latest_versions

    version = latest_versions(env)[slug]
    return {"slug": slug, "base_renderer": slug, **pinned_tokens(version), **pinned_chrome(version)}


def _default_snapshot(template: dict, chrome_v2: bool) -> SiteSnapshot:
    snap = snapshot(template["slug"], None)
    site = {k: v for k, v in snap.site.items() if k not in ("nav", "header")}
    if chrome_v2:
        site.update(nav=NAV, header={"layout": "classic"}, footer=SITE_FOOTER)
    pages_ = [{**p, "doc": _blocks_doc(p["title"])} for p in snap.pages]
    return replace(snap, site=site, template=template, pages=pages_, media=MEDIA)


# Primary as text, primary buttons (and on_primary), muted text and the footer (R1, R2, R3).
DEFAULT_TEXT = CONTENT_TEXT + (
    ".b-button", ".b-features__intro", ".b-features__text", ".b-imagetext a:not(.b-button)",
    ".site-footer", ".site-footer a",
)
OPTIONAL = (".b-imagetext a:not(.b-button)", ".site-footer a")  # the legacy footer has no links
FOOTER_V2_TEXT = (".site-footer__heading", ".site-footer__text", ".site-footer__copy", ".site-footer__col a")


def _default_failures(template: dict, chrome_v2: bool) -> list[str]:
    failures: list[str] = []
    for path, page in pages(_default_snapshot(template, chrome_v2)).items():
        found: list[str] = []
        for sel in DEFAULT_TEXT + (FOOTER_V2_TEXT + CHROME_CURRENT if chrome_v2 else ()):
            _check_text(page, sel, found, required=sel not in OPTIONAL)
        _check_border(page, ".b-hero__cta.b-button--alt", found)
        failures += [f"{path}: {f}" for f in found]
    return failures


@pytest.mark.parametrize("chrome_v2", [True, False], ids=["chrome-v2", "version-chrome"])
@pytest.mark.parametrize("env", ["fresh", "stage"])
@pytest.mark.parametrize("slug", TEMPLATES)
def test_template_defaults_on_the_latest_version(slug, env, chrome_v2):
    """Text 4.5:1, UI 3:1 with the template's own colours on its latest version (T-60f R1-R3)."""
    assert _default_failures(_latest_template(env, slug), chrome_v2) == []


def test_template_default_failures_are_real_before_t60f():
    """Guard for the test above: on the versions stage stores today (before T-60f), the same checks
    find what the T-60 re-check measured with axe (two decimals, truncated)."""
    def worst(slug: str, version_n: int, chrome_v2: bool = True) -> list[str]:
        from site_chrome import pinned_chrome
        from templates.tokens_v2 import pinned_tokens
        from tests.test_template_contrast import stage_store

        v = stage_store().get_template_version(slug, version_n)
        template = {"slug": slug, "base_renderer": slug, **pinned_tokens(v), **pinned_chrome(v)}
        return _default_failures(template, chrome_v2)

    def measured(failures: list[str], sel: str) -> set[float]:
        return {float(m.group(1)) for f in failures if f.split(": ")[1].startswith(sel + " ")
                for m in [re.search(r"text (\d+\.\d+):1$", f)] if m}

    def found(failures: list[str], sel: str, axe: float) -> bool:
        return any(round(abs(r - axe), 2) <= 0.01 for r in measured(failures, sel))  # axe truncates, we round

    tech = worst("personal-tech", 4)
    assert found(tech, ".b-button", 2.52)
    band = worst("musician-band", 4)
    for sel in (".b-hero__cta.b-button--alt", ".b-linklist__link", ".b-postlist__list a", ".b-richtext p > a"):
        assert found(band, sel, 4.08), sel
    for sel in (".site-footer__heading", ".site-footer__text", ".site-footer__copy", ".site-footer__col a"):
        assert found(band, sel, 2.65), sel
    assert found(worst("musician-band", 4, chrome_v2=False), ".site-footer", 2.65)  # legacy footer markup
    assert found(worst("personal-resume", 5), ".b-hero__cta.b-button--alt", 4.46)


# --- primary_ink_css: when it is emitted ----------------------------------------------------------

@pytest.mark.parametrize("style", [None, {}, {"heading_font": "lora", "body_font": "inter"},
                                   {"radius": "lg", "spacing": "relaxed", "button": "pill"},
                                   {"button": "soft"}, {"secondary": "#0f766e", "accent": "#f59e0b"}])
def test_no_ink_rules_without_a_colour_or_outline(style):
    """Legacy sites and styles that set no primary/bg/text (fonts, enums, secondary/accent only)
    get none of it, so their style.css is unchanged."""
    for slug in TEMPLATES:
        r = get_renderer(slug)
        assert primary_ink_css(clean_style(style), r.DEFAULT_COLORS, r) == ""
        block = site_style_block(r, style, None)
        assert "Primary ink" not in block and "--brand-primary-ink" not in block.replace(
            "color:var(--brand-primary-ink)}\n", "")  # soft buttons read ink already (BUTTONS)


@pytest.mark.parametrize("key", ["primary", "bg", "text"])
def test_any_ink_colour_key_emits_the_rules(key):
    for slug in TEMPLATES:
        r = get_renderer(slug)
        style = {key: r.DEFAULT_COLORS[key]}
        eff = effective_colors(style, None, None, r.DEFAULT_COLORS)
        css = primary_ink_css(style, eff, r)
        assert css == "\n/* Primary ink (T-60a, ADR-0004 §1.2) */\n" + PRIMARY_INK_RULES + r.primary_ink_css(eff)
        assert site_style_block(r, style, None).endswith(css)


def test_outline_alone_only_fixes_the_border():
    r = get_renderer("business-generic")
    assert primary_ink_css({"button": "outline"}, r.DEFAULT_COLORS, r) == (
        "\n/* Primary ink (T-60a, ADR-0004 §1.2) */\n" + OUTLINE_BORDER_RULE)
    both = primary_ink_css({"primary": "#facc15", "button": "outline"}, r.DEFAULT_COLORS, r)
    assert both.endswith(OUTLINE_BORDER_RULE) and PRIMARY_INK_RULES in both


def test_chrome_current_item_reads_primary_ink():
    """The chrome module is emitted with derived_colors_css (§1.2), so it can read the ink directly."""
    assert '.site-nav [aria-current="page"], .site-menu__nav [aria-current="page"] { color: var(--brand-primary-ink); }' in CHROME_CSS
    assert '.site-nav__group:has([aria-current="page"]) > details > summary { color: var(--brand-primary-ink); }' in CHROME_CSS
    assert "var(--brand-primary, var(--template-primary))" not in CHROME_CSS


@pytest.mark.parametrize("palette", sorted(PALETTES))
def test_musician_band_bar_colour_is_derived_from_the_bar(palette):
    r = get_renderer("musician-band")
    eff = effective_colors(PALETTES[palette], None, None, r.DEFAULT_COLORS)
    bar = re.search(r'summary\{color:(#[0-9a-f]{6})\}', r.primary_ink_css(eff)).group(1)
    assert contrast(bar, r.HEADER_BG) >= 4.5
    assert contrast(r.HEADER_LINK, r.HEADER_BG) >= 4.5


# --- TypeScript mirror fixture (P14) --------------------------------------------------------------

INK_FIXTURE = Path(__file__).parent / "fixtures" / "primary_ink_css.json"


def _ink_cases() -> list[dict]:
    cases = []
    for slug in TEMPLATES:
        r = get_renderer(slug)
        styles = [("template-default", template_default_style(slug)), ("fonts-only", {"heading_font": "lora"}),
                  ("outline-only", {"button": "outline"})]
        styles += [(name, PALETTES[name]) for name in sorted(PALETTES)]
        styles.append(("sunflower-outline", {**PALETTES["sunflower"], "button": "outline"}))
        for name, style in styles:
            clean = clean_style(style)
            eff = effective_colors(clean, None, None, r.DEFAULT_COLORS)
            cases.append({"name": f"{slug}/{name}", "template": slug, "style": style, "eff": eff,
                          "css": primary_ink_css(clean, eff, r)})
    return cases


def test_primary_ink_fixture():
    cases = _ink_cases()
    if os.environ.get("UPDATE_PRIMARY_INK_GOLDENS"):
        INK_FIXTURE.write_text(json.dumps(cases, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(INK_FIXTURE.read_text()) == cases


# --- the cascade helper itself ----------------------------------------------------------------------

def test_cascade_helper_basics():
    html = ('<html><body><div class="bar"><nav class="n"><ul><li><a class="x" href="/" aria-current="page">A</a>'
            '</li></ul></nav></div><p class="t">Hi <a href="/b">b</a></p></body></html>')
    css = (":root{--ink:#123456}\nbody{background:#ffffff;color:#111111}\n.bar{background:rgba(0,0,0,0.5)}\n"
           "a{color:red}\n.n a{color:var(--missing, var(--ink))}\n"
           ".n [aria-current=\"page\"]:not(:where(.y)){color:#00ff00}\n.x:hover{color:#ff0000}\n"
           "@media (max-width: 768px){p a{color:#000000}}\n.t a:not(:where(.z)){color:#abcdef}\n")
    page = Page(html, css)
    cur, = page.select('[aria-current="page"]')
    assert page.color(cur) == (0, 255, 0, 1.0)  # (0,2,0) beats (0,1,1); :hover never applies
    assert page.background(cur)[:3] == (127.5, 127.5, 127.5)  # 50% black over white
    link, = page.select(".t a")
    assert page.color(link) == parse_color("#abcdef")  # the narrow @media rule is skipped
    assert page.color(page.select("p")[0]) == parse_color("#111111")
    assert specificity('.a:not(:where(.b)) > b') == (0, 1, 1)
    assert specificity('.g:has([aria-current="page"]) > details > summary') == (0, 2, 2)
    assert round(ratio(parse_color("#aaaaaa"), parse_color("#000000")), 2) == 9.04
