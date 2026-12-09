"""Schema-2 template tokens (ADR-0004 §1.5, T-47). Pure.

Template-version data written before T-47 is never reinterpreted (§0). New token behaviour is keyed
on the version-level marker ``tokens_schema: 2``, which only ``template_schema.validate_version``
from T-47 on writes:

- ``heading_font`` / ``body_font`` are catalogue keys. They resolve to family plus stack here
  (``--template-heading-font`` / ``--template-body-font``), and ``fonts.catalog.used_font_keys``
  emits their ``@font-face``. They are therefore kept out of the frozen ``template_tokens_css``
  (style.css item 3), which would print the bare key and add its ``h1–h4`` rule.
- ``accent`` (``--template-accent``) is emitted by item 3 like any other colour token.
- ``radius`` / ``spacing`` turn on the token-driven rule sets, each emitted once: here when the
  site style does not set the same key, otherwise by ``site_style_css`` (item 8).
- The renderer's ``tokens_v2_css()`` re-expresses its hard-coded literals as the token variables.

All of it is style.css item 4, and it is "" unless the version is schema 2 **and** sets at least one
valid token, so a schema-2 version without tokens compiles exactly like a schema-1 one.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

from .base_layout import ACCENT, TEMPLATE_TOKENS, radius_css
from .site_style import FONT_KEYS, RHYTHM_RULES, clean_style

TOKENS_SCHEMA = 2

# blocks_css() corner radii (frozen): the token-driven rule set keeps their proportions, so with a
# template's V0002 radius token every block keeps exactly the radius it has today.
_BLOCK_RADII = (
    (".b-button,.b-image img,.b-gallery__img,.b-embed__frame", 6),
    (".b-cta,.b-hero__image", 8),
)


def is_schema2(tokens_schema) -> bool:
    """True for a version stored with ``tokens_schema: 2`` (int, or a DynamoDB Decimal)."""
    return not isinstance(tokens_schema, (bool, str)) and tokens_schema == 2


def pinned_tokens(version: dict | None) -> dict:
    """The pinned version's tokens for the snapshot template, plus ``tokens_schema: 2`` when the
    version was written with it (blocks sites only; the caller decides)."""
    version = version or {}
    out = {"tokens": dict(version.get("tokens") or {})}
    if is_schema2(version.get("tokens_schema")):
        out["tokens_schema"] = TOKENS_SCHEMA
    return out


def item3_tokens(tokens, tokens_schema):
    """Tokens for the frozen ``template_tokens_css`` (style.css item 3). Schema-2 font tokens are
    catalogue keys, emitted resolved by item 4 instead, so they are left out here."""
    if not is_schema2(tokens_schema) or not isinstance(tokens, dict):
        return tokens
    return {k: v for k, v in tokens.items() if k not in FONT_KEYS}


def ratio(px: int, base: str) -> str:
    """``px / base`` as an exact, minimal decimal string ("0.75", "1", "1.5")."""
    if not base.endswith("px"):
        raise ValueError(f"RADIUS_BASE must be in px: {base!r}")
    f = Fraction(px) / Fraction(base[:-2])
    d = Decimal(f.numerator) / Decimal(f.denominator)
    if Fraction(str(d)) != f:
        raise ValueError(f"{px}px / {base} is not a terminating decimal")
    text = format(d.normalize(), "f")
    return text


def _valid_tokens(tokens) -> dict:
    if not isinstance(tokens, dict):
        return {}
    from fonts.catalog import FONTS  # lazy: fonts.catalog -> blocks.core -> base_layout

    out = {}
    for key, (pattern, _) in TEMPLATE_TOKENS.items():
        v = tokens.get(key)
        if not isinstance(v, str) or not pattern.match(v):
            continue
        if key in FONT_KEYS and (v not in FONTS or FONT_KEYS[key] not in FONTS[v].roles):
            continue  # stored data is re-checked: only a catalogue key with the right role counts
        out[key] = v
    return out


def schema2_token_css(renderer, tokens, tokens_schema, style=None) -> str:
    """style.css item 4 (ADR-0004 §5.4) for a blocks site pinned to a schema-2 version; "" otherwise.

    ``style`` is the site's stored style (re-checked here): a site ``radius`` / ``spacing`` emits
    its own rule set in item 8, so the token-driven one is skipped and each is emitted once."""
    if not is_schema2(tokens_schema):
        return ""
    valid = _valid_tokens(tokens)
    if not valid:
        return ""
    from fonts.catalog import font_family_css

    site = clean_style(style) or {}
    css = "\n/* Template tokens, schema 2 (ADR-0004 §1.5) */\n"
    fonts = [f"{TEMPLATE_TOKENS[k][1]}:{font_family_css(valid[k])}" for k in ("heading_font", "body_font")
             if k in valid]
    if fonts:
        css += ":root{" + ";".join(fonts) + "}\n"
    if "radius" in valid and "radius" not in site:
        base = renderer.RADIUS_BASE
        css += "".join(f"{sel}{{border-radius:{radius_css(base, ratio(px, base))}}}\n" for sel, px in _BLOCK_RADII)
    if "spacing" in valid and "spacing" not in site:
        css += RHYTHM_RULES
    if "accent" in valid:
        # cta-variants reads --brand-accent then the primary; the token sits between them. Higher
        # specificity than the module rule, which is appended after this one (item 5).
        css += f".b-cta.b-cta--tone-accent{{border-top-color:{ACCENT}}}\n"
    return css + renderer.tokens_v2_css()


__all__ = ["TOKENS_SCHEMA", "is_schema2", "item3_tokens", "pinned_tokens", "ratio", "schema2_token_css"]
