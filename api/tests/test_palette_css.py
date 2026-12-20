"""palette_css() audit (ADR-0004 §1.2, T-41 part 2).

Each renderer's frozen render_css() is scanned for colour literals and for literal-valued colour
variables. Every finding must be either re-pointed by that renderer's palette_css() (same selector
and property) or listed in KEPT with the reason it stays. A new literal, or a palette rule that no
longer matches the frozen CSS, fails here instead of reaching a styled site unnoticed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from site_compiler import compile_site
from templates import TEMPLATE_RENDERERS
from templates.colors import contrast
from tests.test_golden_sites import FIXTURES

COLOR_LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|\b(?:white|black)\b")
# Variables that paint a background with what site style turns into a foreground colour.
FG_AS_BG = re.compile(r"var\(--template-(?:heading|text|muted)\)")
# Colour variables site_style_css sets in its bg/text block (or the secondary block), or that are read
# behind --brand-primary everywhere, so they need no palette_css re-point.
SITE_STYLE_VARS = {"--template-bg", "--template-text", "--template-surface", "--template-border",
                   "--template-muted", "--template-heading", "--template-secondary", "--template-primary"}

# (selector, property) pairs that keep their literal, per renderer, with the reason.
KEPT: dict[str, dict[tuple[str, str], str]] = {
    "musician-band": {
        (":root", "--template-surface-hover"): "defined but never read by render_css()",
        (".site-header", "background"): "self-contained dark header bar",
        (".site-title", "color"): "on the fixed #000 header bar",
        (".site-nav a", "color"): "on the fixed #000 header bar",
        (".hero", "background"): "self-contained hero gradient",
        (".hero", "color"): "on the fixed hero gradient",
        (".hero-subtitle", "color"): "on the fixed hero gradient",
    },
    "personal-tech": {},
    "personal-resume": {},
    "professional-services": {
        (".hero", "color"): "on the hero gradient palette_css pins",
        (".hero-subtitle", "color"): "on the hero gradient palette_css pins",
        ('.content a[href*="contact"], .content a[href*="consult"], .content a[href*="book"]', "color"):
            "#fff on primary: a primary concern, not bg/text",
    },
    "business-generic": {
        ("a:hover", "color"): "darker primary: a primary concern, not bg/text",
        (".hero", "background"): "self-contained hero gradient (primary/secondary)",
        (".hero", "color"): "on the fixed hero gradient",
        (".page-nav a:hover", "color"): "#fff on primary: a primary concern, not bg/text",
    },
    "writer-journal": {},
    "boutique-studio": {},
    "cafe-restaurant": {},
    "creative-portfolio": {},
    "saas-product": {},
}
IGNORED_PROPS = {"box-shadow", "white-space"}  # translucent shadows read on any background


def _strip_print(css: str) -> str:
    """Drop @media print blocks: print output is black on white by design."""
    out, i = [], 0
    while (j := css.find("@media print", i)) != -1:
        out.append(css[i:j])
        depth, k = 0, css.index("{", j)
        while True:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
            if depth == 0:
                break
        i = k
    out.append(css[i:])
    return "".join(out)


def _rules(css: str):
    """(selector, property, value) for every declaration, @media wrappers flattened."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@media[^{]*\{", "", css)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel = " ".join(m.group(1).split())
        for decl in m.group(2).split(";"):
            if ":" in decl:
                prop, value = decl.split(":", 1)
                yield sel, prop.strip(), " ".join(value.split())


def _norm(sel: str) -> str:
    return ",".join(s.strip() for s in sel.split(","))


def _findings(renderer) -> set[tuple[str, str]]:
    found = set()
    for sel, prop, value in _rules(_strip_print(renderer.render_css())):
        if prop in IGNORED_PROPS:
            continue
        if sel == ":root":
            if prop.startswith("--") and prop not in SITE_STYLE_VARS and COLOR_LITERAL.search(value):
                found.add((":root", prop))
        elif COLOR_LITERAL.search(value) or (prop.startswith("background") and FG_AS_BG.search(value)):
            found.add((_norm(sel), prop))
    return found


def _palette_pairs(renderer) -> set[tuple[str, str]]:
    """(single selector, property) for every palette_css declaration."""
    return {(one.strip(), prop) for sel, prop, _ in _rules(renderer.palette_css()) for one in sel.split(",")}


def _covered(finding: tuple[str, str], pairs) -> bool:
    sel, prop = finding
    props = {prop, prop + "-color"} if prop in ("border", "border-top", "border-bottom") else {prop}
    return all(any((one, p) in pairs for p in props) for one in sel.split(","))


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_every_colour_literal_is_repointed_or_kept(slug):
    r = TEMPLATE_RENDERERS[slug]()
    kept = {(_norm(s), p) for s, p in KEPT[slug]}
    pairs = _palette_pairs(r)
    missing = {f for f in _findings(r) if f not in kept and not _covered(f, pairs)}
    assert not missing, f"{slug}: colour literals neither re-pointed nor kept: {sorted(missing)}"
    stale = kept - _findings(r)
    assert not stale, f"{slug}: KEPT entries that no longer match render_css(): {sorted(stale)}"


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_palette_rules_target_frozen_selectors(slug):
    r = TEMPLATE_RENDERERS[slug]()
    frozen = {s.strip() for sel, _, _ in _rules(r.render_css()) for s in sel.split(",")}
    root_vars = {p for sel, p, _ in _rules(r.render_css()) if sel == ":root"}
    for sel, prop, value in _rules(r.palette_css()):
        if sel == ":root":
            assert prop in root_vars, f"{slug}: palette re-points {prop}, which render_css() never defines"
            continue
        for one in sel.split(","):
            assert one.strip() in frozen, f"{slug}: palette selector {one!r} is not in render_css()"
        assert "!important" not in value


def test_palette_literals_are_the_templates_own_pinned_values():
    # Only professional-services pins: its hero and footer paint var(--template-heading), which site
    # style re-points to the text colour. They keep the frozen default values and stay readable.
    for slug, cls in TEMPLATE_RENDERERS.items():
        literals = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", cls().palette_css()))
        if slug != "professional-services":
            assert not literals, slug
            continue
        frozen = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", cls().render_css()))
        assert literals <= frozen
        assert contrast("#94a3b8", "#0f172a") >= 4.5 and contrast("#cbd5e1", "#1e3a5f") >= 4.5


def test_shared_template_json_matches_renderers():
    path = Path(__file__).parent / "fixtures" / "site_style_templates.json"
    shared = json.loads(path.read_text())
    assert shared == {slug: {"defaults": cls.DEFAULT_COLORS, "palette_css": cls().palette_css()}
                      for slug, cls in TEMPLATE_RENDERERS.items()}


def _style_css(name, style):
    snap = FIXTURES[name]
    snap = type(snap)(**{**snap.__dict__, "site": {**snap.site, "style": style}})
    return compile_site(snap).files["style.css"].decode()


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_palette_emitted_only_with_bg_or_text(slug):
    palette = TEMPLATE_RENDERERS[slug]().palette_css()
    if not palette:
        return
    fixture = f"{slug}--blocks"
    for style in ({"primary": "#0f766e"}, {"body_font": "inter"}, {}):
        assert palette not in _style_css(fixture, style)
    for style in ({"bg": "#ffffff"}, {"text": "#111827"}, {"bg": "#0b0b0f", "text": "#f4f4f5"}):
        css = _style_css(fixture, style)
        assert css.count(palette) == 1
        # last-in-file ordering: derived block, then the site-style :root (with --template-text), then palette
        assert css.index("--brand-tint:") < css.index("--template-text:", css.index("/* Site style")) \
            < css.index(palette)
