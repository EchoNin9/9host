"""Site style CSS (ADR-0004 §1.1-1.3). Pure.

The closed vocabulary of ``site.style`` lives here (validation in ``api/site_style.py`` imports it),
so the render path can re-check stored values without depending on the API layer: a value that is
not exactly valid is dropped and never reaches CSS.

``style.css`` order (§5.4) ends ``... derived_colors_css, site_style_css, section_fonts_css``.
``site_style_css`` (followed by ``primary_ink_css``, T-60a) is "" for a site without ``style``;
``section_fonts_css`` (slot 9, T-62) is "" when no section sets a font. ``derived_colors_css`` is emitted once by the compiler, only when the
style or a used sections/chrome module reads the derived colours, so existing sites stay byte-identical.
"""

from __future__ import annotations

import re


from .colors import derived_palette, normalize_hex, parse_hex

STYLE_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\Z")  # no alpha: the maths need opaque colours
COLOR_KEYS = ("primary", "secondary", "accent", "bg", "text")
FONT_KEYS = {"heading_font": "heading", "body_font": "body"}  # key -> catalogue role
ENUMS: dict[str, tuple[str, ...]] = {  # first value = default, dropped on normalize
    "radius": ("default", "none", "sm", "md", "lg"),
    "spacing": ("default", "compact", "normal", "relaxed"),
    "button": ("solid", "outline", "pill", "soft"),
}
STYLE_KEYS = COLOR_KEYS + tuple(FONT_KEYS) + tuple(ENUMS)
RADIUS = {"none": "0", "sm": "4px", "md": "8px", "lg": "16px"}
SPACING = {"compact": "0.75rem", "normal": "1rem", "relaxed": "1.375rem"}

_LEGACY_COLOR_KEYS = {"primary": "primary_color", "bg": "background_color", "text": "text_color"}

HEADING_SELECTORS = (
    "h1,h2,h3,h4,h5,h6,.site-title,.page-title,.hero-title,.content h1,.content h2,.content h3,"
    ".content h4,.content h5,.content h6,.b-hero__heading"
)
RADIUS_SELECTORS = ".b-button,.b-cta,.b-hero__image,.b-image img,.b-gallery__img,.b-embed__frame"
_SPACE = "var(--brand-space, var(--template-spacing))"
_RHYTHM = (
    f".b-hero{{padding:calc({_SPACE} * 3) 1.5rem;margin-bottom:calc({_SPACE} * 2)}}\n"
    f".b-cta{{padding:calc({_SPACE} * 2) 1.5rem;margin-bottom:calc({_SPACE} * 1.5)}}\n"
    f".b-richtext,.b-image,.b-gallery,.b-columns,.b-postlist,.b-eventlist,.b-linklist,.b-embed"
    f"{{margin-bottom:calc({_SPACE} * 1.5)}}\n"
    f".b-columns{{gap:calc({_SPACE} * 1.5)}}\n"
    f".b-gallery{{gap:{_SPACE}}}\n"
    f".b-divider{{margin:calc({_SPACE} * 2) 0}}\n"
)
# The rhythm rule set is shared with the token-driven one (templates.tokens_v2, ADR-0004 §1.5): with
# spacing 1rem it reproduces blocks_css() exactly.
RHYTHM_RULES = _RHYTHM
_PRIMARY = "var(--brand-primary, var(--template-primary, #2563eb))"  # as blocks_css .b-button
BUTTONS = {
    "outline": (f".b-button{{background:transparent;color:var(--brand-primary-ink);border:2px solid {_PRIMARY};"
                "padding:calc(0.65rem - 2px) calc(1.4rem - 2px)}\n"),
    "pill": ".b-button{border-radius:999px}\n",
    "soft": ".b-button{background:var(--brand-tint);color:var(--brand-primary-ink)}\n",
}
# blocks_css hard-codes .b-button{color:#fff}; a site primary needs its on-colour instead. The
# transparent .b-button--alt (hero second CTA) keeps its own colour, so it is excluded. :where() keeps
# the specificity at (0,1,0): this rule comes last in style.css, so anything higher would also beat
# the section/CTA-tone .b-button overrides (.b-section--bg-brand .b-button etc., (0,2,0)).
ON_PRIMARY_BUTTON_RULE = ".b-button:not(:where(.b-button--alt)){color:var(--brand-on-primary)}\n"

# Primary ink (T-60a, fix-list K2). Frozen CSS uses raw --brand-primary as link and alt-button text,
# which fails with a light primary (#facc15 is 1.5:1 on a light page). With a site colour set, every
# shared primary-as-text rule reads --brand-primary-ink instead (ADR-0004 §1.2: primary stepped toward
# text until it reads on bg and tint). Each selector keeps the specificity of the rule it overrides, so
# template rules that give a link another colour (.site-nav a, .site-footer a, .b-button, section and
# CTA-tone overrides) still win. :where() keeps .content a at (0,1,1) and leaves buttons alone.
INK_KEYS = ("primary", "bg", "text")
PRIMARY_INK_RULES = ("a,.content a:not(:where(.b-button)),.b-postlist a,.b-linklist a,.b-button--alt"
                     "{color:var(--brand-primary-ink)}\n")
# ``button: outline`` draws a 2px raw-primary border (BUTTONS): a UI boundary needs 3:1, so it reads ink.
OUTLINE_BORDER_RULE = ".b-button{border-color:var(--brand-primary-ink)}\n"


def clean_value(key: str, value):
    """The normalized stored form of one style value, or None when it is unset, a default, or not
    exactly valid. Strict validation (api/site_style.py) raises instead of returning None."""
    if not isinstance(value, str) or value == "":
        return None
    if key in COLOR_KEYS:
        return normalize_hex(value) if STYLE_COLOR_RE.match(value) else None
    if key in FONT_KEYS:
        from fonts.catalog import FONTS  # lazy: fonts.catalog -> blocks.core -> base_layout -> here

        font = FONTS.get(value)
        return value if font is not None and FONT_KEYS[key] in font.roles else None
    if key in ENUMS:
        return value if value in ENUMS[key][1:] else None
    return None


def clean_style(style) -> dict | None:
    """Render-time re-check of a stored style: None when absent; known, valid, non-default keys only."""
    if not isinstance(style, dict):
        return None
    return {k: v for k in STYLE_KEYS if (v := clean_value(k, style.get(k))) is not None}


def _first_color(*candidates) -> str | None:
    for c in candidates:
        if (h := normalize_hex(c)) is not None:
            return h
    return None


def effective_colors(style: dict | None, legacy_branding: dict | None, tokens: dict | None,
                     defaults: dict) -> dict[str, str]:
    """{"primary", "bg", "text"}: site style, then legacy branding (only when style is absent), then
    the pinned version's token, then the renderer's DEFAULT_COLORS. Alpha digits are dropped; 5- and
    7-digit values are skipped."""
    style = style if isinstance(style, dict) else None
    legacy = legacy_branding if style is None and isinstance(legacy_branding, dict) else {}
    tokens = tokens if isinstance(tokens, dict) else {}
    return {key: _first_color((style or {}).get(key), legacy.get(_LEGACY_COLOR_KEYS[key]), tokens.get(key),
                              defaults[key])
            for key in ("primary", "bg", "text")}


def wants_derived_colors(style: dict | None) -> bool:
    """§1.2 trigger for derived_colors_css from site style (the sections/chrome modules add their own
    trigger). ``button: outline|soft`` reads --brand-primary-ink / --brand-tint, so it triggers too."""
    return bool(style) and (any(k in style for k in COLOR_KEYS) or style.get("button") in ("outline", "soft"))


def derived_colors_css(eff: dict) -> str:
    p = derived_palette(eff["primary"], eff["bg"], eff["text"])
    return ("\n/* Derived colours (ADR-0004 §1.2) */\n"
            f":root{{--brand-on-primary:{p['on_primary']};--brand-tint:{p['tint']};"
            f"--brand-primary-ink:{p['primary_ink']}}}\n")


def _token_heading_font(tokens) -> bool:
    from .base_layout import TEMPLATE_TOKENS

    pattern = TEMPLATE_TOKENS["heading_font"][0]
    v = tokens.get("heading_font") if isinstance(tokens, dict) else None
    return isinstance(v, str) and bool(pattern.match(v))


def site_style_css(style: dict | None, eff: dict, tokens: dict | None, palette_css: str = "") -> str:
    """Variables and fixed rule sets for the keys ``style`` sets; "" for None or {}. ``style`` must
    already be clean (clean_style). ``palette_css`` is the renderer's re-pointing of its colour
    literals, emitted with the bg/text block."""
    if not style:
        return ""
    from fonts.catalog import font_family_css  # lazy, see clean_value

    v = []
    if "primary" in style:
        v.append(f"--brand-primary:{style['primary']}")
    if "secondary" in style:
        v += [f"--brand-secondary:{style['secondary']}", "--template-secondary:var(--brand-secondary)"]
    if "accent" in style:
        v.append(f"--brand-accent:{style['accent']}")
    bg_text = "bg" in style or "text" in style
    if bg_text:
        v += [f"--brand-{k}:{style[k]}" for k in ("bg", "text") if k in style]
        # --template-bg/--template-text too: frozen template rules (and palette_css) read them
        # directly, and section modules override them locally on .b-section--bg-brand / overlays.
        v += [f"--template-bg:{eff['bg']}", f"--template-text:{eff['text']}"]
        p = derived_palette(eff["primary"], eff["bg"], eff["text"])
        v += [f"--template-{k}:{p[k]}" for k in ("surface", "border", "muted", "heading")]
    if "body_font" in style:
        v.append(f"--brand-font:{font_family_css(style['body_font'])}")
    if "heading_font" in style:
        v.append(f"--brand-heading-font:{font_family_css(style['heading_font'])}")
    if "radius" in style:
        v.append(f"--brand-radius:{RADIUS[style['radius']]}")
    if "spacing" in style:
        v.append(f"--brand-space:{SPACING[style['spacing']]}")

    css = "\n/* Site style (ADR-0004 §1.2) */\n"
    if v:
        css += ":root{" + ";".join(v) + "}\n"
    if "primary" in style:
        css += ON_PRIMARY_BUTTON_RULE
    if bg_text:
        css += palette_css
    if "heading_font" in style:
        css += HEADING_SELECTORS + "{font-family:var(--brand-heading-font)}\n"
    elif "body_font" in style and _token_heading_font(tokens):
        # The frozen token rule gives h1-h4 var(--brand-font, ...): put the template's heading face back.
        css += "h1,h2,h3,h4{font-family:var(--template-heading-font)}\n"
    if "radius" in style:
        css += RADIUS_SELECTORS + "{border-radius:var(--brand-radius, var(--template-radius))}\n"
    if "spacing" in style:
        css += _RHYTHM
    if style.get("button") in BUTTONS:
        css += BUTTONS[style["button"]]
    return css


# Per-section fonts (ADR-0004 §5.4 slot 9, T-62). The heading face is a custom property set on the
# section and read by one shared rule, so nested sections resolve to the nearest ancestor (inner wins)
# whatever the rule order. Each heading selector is scoped under a section that sets a heading font:
# (0,2,x) or more, which beats site style's HEADING_SELECTORS rule, template ``.content h2`` rules and
# the frozen h1-h4 token rule. An explicit list, not :is(), to keep the specificity per selector.
SECTION_HEADING_SCOPE = '.b-section[class*="b-section--hf-"] '
SECTION_HEADING_SELECTORS = ",".join(SECTION_HEADING_SCOPE + sel for sel in HEADING_SELECTORS.split(","))


def _section_font_keys(keys, role: str) -> list[str]:
    """Sorted, de-duplicated catalogue keys valid for ``role``; anything else is dropped (render-time
    re-check, as clean_value: only catalogue constants reach CSS)."""
    from fonts.catalog import FONTS  # lazy, see clean_value

    return sorted({k for k in keys or () if isinstance(k, str) and k in FONTS and role in FONTS[k].roles})


def section_fonts_css(heading_keys, body_keys) -> str:
    """Slot 9 of style.css: rules for the fonts set on ``section.heading_font`` / ``section.body_font``
    anywhere on the site; "" when no section sets a font, so existing output is unchanged.

    - per heading key, sorted: ``.b-section--hf-{k}{--section-heading-font:<family>}``
    - once, if any heading key: every HEADING_SELECTORS entry scoped under
      ``.b-section[class*="b-section--hf-"]`` set to ``var(--section-heading-font)``
    - per body key, sorted: ``.b-section--bf-{k}{font-family:<family>}`` (body text inherits it)
    """
    from fonts.catalog import font_family_css  # lazy, see clean_value

    heading, body = _section_font_keys(heading_keys, "heading"), _section_font_keys(body_keys, "body")
    if not heading and not body:
        return ""
    css = "\n/* Section fonts (ADR-0004 §5.4) */\n"
    css += "".join(f".b-section--hf-{k}{{--section-heading-font:{font_family_css(k)}}}\n" for k in heading)
    if heading:
        css += SECTION_HEADING_SELECTORS + "{font-family:var(--section-heading-font)}\n"
    css += "".join(f".b-section--bf-{k}{{font-family:{font_family_css(k)}}}\n" for k in body)
    return css


def primary_ink_css(style: dict | None, eff: dict, renderer=None) -> str:
    """Item 8, after site_style_css (T-60a): primary-as-text rules re-pointed to --brand-primary-ink.

    "" unless the clean ``style`` sets ``primary``, ``bg`` or ``text`` (the colours the ink is derived
    from) or ``button: outline``, so legacy sites, and sites whose style sets only fonts or enums, stay
    byte-identical. With a colour key: PRIMARY_INK_RULES plus the renderer's own primary_ink_css(eff)
    for its template-specific selectors. With ``button: outline``: OUTLINE_BORDER_RULE. Each case
    triggers derived_colors_css (wants_derived_colors), so the variable is always defined.
    """
    if not style:
        return ""
    css = ""
    if any(k in style for k in INK_KEYS):
        css += PRIMARY_INK_RULES + (renderer.primary_ink_css(eff) if renderer is not None else "")
    if style.get("button") == "outline":
        css += OUTLINE_BORDER_RULE
    return "\n/* Primary ink (T-60a, ADR-0004 §1.2) */\n" + css if css else ""


def site_style_block(renderer, style, tokens: dict | None) -> str:
    """Item 8 of the §5.4 style.css order: site_style_css of the cleaned ``style``, then
    primary_ink_css; "" when the site has no style. Item 7 (derived_colors_css) is emitted separately by
    the compiler, once, when the style or a sections/chrome module triggers it."""
    style = clean_style(style)
    if style is None:
        return ""
    eff = effective_colors(style, None, tokens, renderer.DEFAULT_COLORS)
    return site_style_css(style, eff, tokens, renderer.palette_css()) + primary_ink_css(style, eff, renderer)


__all__ = [
    "COLOR_KEYS", "ENUMS", "FONT_KEYS", "STYLE_COLOR_RE", "STYLE_KEYS", "clean_style", "clean_value",
    "derived_colors_css", "effective_colors", "parse_hex", "primary_ink_css", "section_fonts_css",
    "site_style_block",
    "site_style_css", "wants_derived_colors",
]
