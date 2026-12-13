"""Colour maths for site style (ADR-0004 §1.2). Pure.

The TypeScript mirror (frontend/src/editor/site-style.ts) follows exactly these rules; the shared
goldens in api/tests/fixtures/site_style/ gate drift. Keep both in step:

- Contrast: WCAG relative luminance, ratio compared unrounded.
- Mix: linear interpolation in OKLab (Ottosson's reference matrices), back to sRGB, each channel
  clamped to [0, 1] and rounded as floor(c * 255 + 0.5). t <= 0 returns ``a`` and t >= 1 returns
  ``b`` exactly (no round trip).
- Every colour this module returns is lower-case ``#rrggbb``.
"""

from __future__ import annotations

import math
import re

WHITE = "#ffffff"
DARK_TEXT = "#111827"
AA = 4.5

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3,8})\Z")


def parse_hex(value) -> tuple[int, int, int] | None:
    """(r, g, b) from #rgb, #rgba, #rrggbb or #rrggbbaa (alpha digits dropped); None otherwise,
    including 5- and 7-digit values, which _COLOR_RE lets through but are not colours."""
    m = _HEX_RE.match(value) if isinstance(value, str) else None
    if not m:
        return None
    digits = m.group(1)
    if len(digits) in (3, 4):
        return tuple(int(c * 2, 16) for c in digits[:3])
    if len(digits) in (6, 8):
        return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4))
    return None


def normalize_hex(value) -> str | None:
    rgb = parse_hex(value)
    return to_hex(rgb) if rgb else None


def to_hex(rgb) -> str:
    return "#" + "".join(f"{c:02x}" for c in rgb)


def _lin(v: int) -> float:
    c = v / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(color: str) -> float:
    r, g, b = parse_hex(color)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = (la, lb) if la >= lb else (lb, la)
    return (hi + 0.05) / (lo + 0.05)


def _to_oklab(color: str) -> tuple[float, float, float]:
    r, g, b = (_lin(v) for v in parse_hex(color))
    l = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (
        0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
        1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
        0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s,
    )


def _gamma(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _from_oklab(lab: tuple[float, float, float]) -> str:
    L, a, b = lab
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ * l_ * l_, m_ * m_ * m_, s_ * s_ * s_  # plain products: the TS mirror does the same
    rgb = (
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    )
    return to_hex(math.floor(min(1.0, max(0.0, _gamma(c))) * 255 + 0.5) for c in rgb)


def mix(a: str, b: str, t: float) -> str:
    """``a`` moved ``t`` of the way toward ``b`` in OKLab."""
    if t <= 0:
        return normalize_hex(a)
    if t >= 1:
        return normalize_hex(b)
    la, lb = _to_oklab(a), _to_oklab(b)
    return _from_oklab(tuple(x + (y - x) * t for x, y in zip(la, lb)))


def on(primary: str) -> str:
    """Text colour on a ``primary`` background: white when it reaches 4.5:1, else the better of
    white and #111827."""
    white = contrast(WHITE, primary)
    if white >= AA:
        return WHITE
    return WHITE if white >= contrast(DARK_TEXT, primary) else DARK_TEXT


def step(color: str, against: list[str], text: str) -> str:
    """The first mix(color, text, t) for t = 0, 0.1, ..., 1.0 reaching 4.5:1 on every colour in
    ``against``; ``text`` at t = 1.0."""
    for i in range(11):
        candidate = mix(color, text, i / 10)
        if all(contrast(candidate, c) >= AA for c in against):
            return candidate
    return normalize_hex(text)


def tint(bg: str, primary: str) -> str:
    return mix(bg, primary, 0.08 if luminance(bg) > 0.2 else 0.14)


def muted(bg: str, text: str) -> str:
    """mix(bg, text, t) for the first t in 0.70, 0.75, ..., 1.0 reaching 4.5:1 on ``bg``."""
    for k in range(7):
        candidate = mix(bg, text, (70 + 5 * k) / 100)
        if contrast(candidate, bg) >= AA:
            return candidate
    return normalize_hex(text)


def derived_palette(primary: str, bg: str, text: str) -> dict[str, str]:
    """Every derived value of ADR-0004 §1.2 from the effective primary, bg and text."""
    t = tint(bg, primary)
    return {
        "on_primary": on(primary),
        "tint": t,
        "primary_ink": step(primary, [bg, t], text),
        "surface": mix(bg, text, 0.04),
        "border": mix(bg, text, 0.14),
        "muted": muted(bg, text),
        "heading": normalize_hex(text),
    }
