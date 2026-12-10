"""
Font catalogue: the single source of truth for site fonts (ADR-0004 §2, T-42).

Pure module (no I/O at import, no boto3, clock or env reads). It defines:

- ``FONTS``: catalogue key -> ``Font``. Keys are the closed enum for ``heading_font`` /
  ``body_font`` (site ``style``, and schema-2 template tokens). A key is never reused for a
  different family. ``system-*`` stacks have no files.
- ``font_face_css(keys, font_base)``: ``@font-face`` rules for exactly the web fonts in ``keys``.
- ``font_files(keys)``: the woff2 file names those rules reference, in the same order.
- ``used_font_keys(style, tokens, tokens_schema, section_fonts)``: the catalogue web fonts a site
  actually uses (site style, schema-2 tokens and per-section fonts).
- ``validate_font_key(value, role, path)``: the validator site style (T-41) and schema-2 tokens
  (T-47) use.

Files are static woff2 instances in ``api/fonts/files/`` named ``{key}-{subset}-{weight}-{style}.woff2``
(``latin`` and ``latin-ext`` only). Licences are listed in ``docs/FONTS.md`` and their texts are in
``api/fonts/LICENSES/``. Changing any file means bumping ``FONT_CATALOG_VERSION`` (cache busting:
the version is a URL path segment) and re-running ``scripts/export_font_catalog.py``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from blocks.core import DocValidationError

FONT_CATALOG_VERSION = "v1"

ROLES = ("heading", "body")
HB = ("heading", "body")
H = ("heading",)

SANS_STACK = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
SERIF_STACK = 'Georgia, Cambria, "Times New Roman", Times, serif'
MONO_STACK = 'ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace'
CONDENSED_STACK = '"Arial Narrow", Impact, "Helvetica Neue", Arial, sans-serif'
HANDWRITING_STACK = '"Segoe Print", "Bradley Hand", "Comic Sans MS", cursive'

SUBSETS = ("latin", "latin-ext")
# Google Fonts / Fontsource subset ranges. The browser downloads latin-ext only for pages that
# use those characters.
UNICODE_RANGES = {
    "latin": (
        "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,"
        "U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD"
    ),
    "latin-ext": (
        "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,"
        "U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C4,U+2113,U+2C60-2C7F,"
        "U+A720-A7FF"
    ),
}

# (style, weight) pairs shipped per family (§2.2).
STD = (("normal", 400), ("italic", 400), ("normal", 700))
STD_BI = STD + (("italic", 700),)  # body serifs also ship 700 italic (§2.2 option, within budget)


@dataclass(frozen=True)
class Font:
    family: str                           # CSS family name; "" for system stacks
    category: str                         # sans | serif | display | mono | system
    roles: tuple[str, ...]                # ("heading", "body") or ("heading",)
    stack: str                            # fallback stack (the whole value for system stacks)
    styles: tuple[tuple[str, int], ...] = ()   # (style, weight); () = no files
    subsets: tuple[str, ...] = ()
    licence: str | None = None            # SPDX id: OFL-1.1 or Apache-2.0
    label: str = ""                       # display name in the picker; defaults to family

    @property
    def name(self) -> str:
        return self.label or self.family


def _web(family, category, roles, stack, styles=STD):
    return Font(family, category, roles, stack, styles, SUBSETS, "OFL-1.1")


FONTS: dict[str, Font] = {
    # Sans (heading + body)
    "inter": _web("Inter", "sans", HB, SANS_STACK),
    "open-sans": _web("Open Sans", "sans", HB, SANS_STACK),
    "figtree": _web("Figtree", "sans", HB, SANS_STACK),
    "montserrat": _web("Montserrat", "sans", HB, SANS_STACK),
    "poppins": _web("Poppins", "sans", HB, SANS_STACK),
    "nunito": _web("Nunito", "sans", HB, SANS_STACK),
    "work-sans": _web("Work Sans", "sans", HB, SANS_STACK),
    "dm-sans": _web("DM Sans", "sans", HB, SANS_STACK),
    "source-sans-3": _web("Source Sans 3", "sans", HB, SANS_STACK),
    "ibm-plex-sans": _web("IBM Plex Sans", "sans", HB, SANS_STACK),
    # Serif (heading + body)
    "merriweather": _web("Merriweather", "serif", HB, SERIF_STACK, STD_BI),
    "playfair-display": _web("Playfair Display", "serif", HB, SERIF_STACK),
    "lora": _web("Lora", "serif", HB, SERIF_STACK, STD_BI),
    "libre-baskerville": _web("Libre Baskerville", "serif", HB, SERIF_STACK),
    "eb-garamond": _web("EB Garamond", "serif", HB, SERIF_STACK),
    "source-serif-4": _web("Source Serif 4", "serif", HB, SERIF_STACK, STD_BI),
    "fraunces": _web("Fraunces", "serif", HB, SERIF_STACK),
    # Display (heading only)
    "oswald": _web("Oswald", "display", H, CONDENSED_STACK, (("normal", 400), ("normal", 700))),
    "bebas-neue": _web("Bebas Neue", "display", H, CONDENSED_STACK, (("normal", 400),)),
    "abril-fatface": _web("Abril Fatface", "display", H, SERIF_STACK, (("normal", 400),)),
    "dm-serif-display": _web("DM Serif Display", "display", H, SERIF_STACK, (("normal", 400), ("italic", 400))),
    "caveat": _web("Caveat", "display", H, HANDWRITING_STACK, (("normal", 400), ("normal", 700))),
    # Mono (heading + body)
    "jetbrains-mono": _web("JetBrains Mono", "mono", HB, MONO_STACK),
    "ibm-plex-mono": _web("IBM Plex Mono", "mono", HB, MONO_STACK),
    # System stacks: no files, always available
    "system-sans": Font("", "system", HB, SANS_STACK, label="System sans"),
    "system-serif": Font("", "system", HB, SERIF_STACK, label="System serif"),
    "system-mono": Font("", "system", HB, MONO_STACK, label="System mono"),
}


def _file_entries(key: str) -> list[tuple[str, int, str]]:
    """(subset, weight, style) for every file of ``key``, in emission order."""
    font = FONTS[key]
    return sorted((subset, weight, style) for subset in font.subsets for style, weight in font.styles)


def _file_name(key: str, subset: str, weight: int, style: str) -> str:
    return f"{key}-{subset}-{weight}-{style}.woff2"


ALL_FILES: tuple[str, ...] = tuple(
    _file_name(key, *entry) for key in FONTS for entry in _file_entries(key)
)
_ALL_FILES = frozenset(ALL_FILES)
FILES_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), "files")


def _web_keys(keys) -> list[str]:
    """Sorted, de-duplicated catalogue keys that have files. Anything else adds nothing."""
    return sorted({k for k in keys if isinstance(k, str) and k in FONTS and FONTS[k].styles})


def font_files(keys) -> tuple[str, ...]:
    """File names ``font_face_css(keys, …)`` references, in the same order."""
    return tuple(_file_name(k, *e) for k in _web_keys(keys) for e in _file_entries(k))


def font_face_css(keys, font_base: str) -> str:
    """``@font-face`` rules (one per file) for the catalogue web fonts in ``keys``; "" when none.

    ``font_base`` is a fixed root-relative prefix ending in "/": ``site_font_base(tenant)`` for
    sites and drafts, ``/fonts/{version}/`` in the editor. Sorted by key, subset, weight, style.
    A family that ships one weight declares ``font-weight:100 900`` so bold text uses the real
    glyphs instead of synthesized bold (§2.2)."""
    rules = []
    for key in _web_keys(keys):
        font = FONTS[key]
        single = len({w for _, w in font.styles}) == 1
        for subset, weight, style in _file_entries(key):
            rules.append(
                f'@font-face{{font-family:"{font.family}";font-style:{style};'
                f'font-weight:{"100 900" if single else weight};font-display:swap;'
                f'src:url("{font_base}{_file_name(key, subset, weight, style)}") format("woff2");'
                f"unicode-range:{UNICODE_RANGES[subset]}}}"
            )
    return "\n" + "\n".join(rules) + "\n" if rules else ""


def site_font_base(tenant_slug: str) -> str:
    """Root-relative font prefix for published sites and drafts (§2.3). Never derived from
    media_base: an absolute CLOUDFRONT_MEDIA_URL would make font requests cross-origin."""
    return f"/media/{tenant_slug}/_fonts/{FONT_CATALOG_VERSION}/"


def font_family_css(key: str) -> str | None:
    """CSS ``font-family`` value for a catalogue key (``"Inter", <stack>``), or None."""
    font = FONTS.get(key) if isinstance(key, str) else None
    if font is None:
        return None
    return f'"{font.family}", {font.stack}' if font.family else font.stack


def used_font_keys(style, tokens=None, tokens_schema=None, section_fonts=()) -> tuple[str, ...]:
    """Catalogue web fonts a site uses (§2.4): the effective ``heading_font`` and ``body_font``,
    plus the fonts its rendered sections set.

    Per role, the site ``style`` value wins; otherwise a ``tokens_schema: 2`` template token
    (pre-schema-2 font tokens are free text and are never loaded, §1.5). Pass ``tokens`` only for
    blocks sites. ``section_fonts`` is the ``(role, key)`` set ``render_doc(..., section_fonts=)``
    collected from the docs being compiled (published docs live, draft docs draft; T-62). System
    stacks, free text, unknown keys and wrong roles add nothing."""
    style = style if isinstance(style, dict) else {}
    tokens = tokens if isinstance(tokens, dict) and tokens_schema == 2 else {}
    candidates = [(role, style.get(f"{role}_font") or tokens.get(f"{role}_font")) for role in ROLES]
    candidates += [pair for pair in section_fonts if isinstance(pair, tuple) and len(pair) == 2]
    used = set()
    for role, value in candidates:
        font = FONTS.get(value) if isinstance(value, str) else None
        if font is not None and font.styles and role in font.roles:
            used.add(value)
    return tuple(sorted(used))


def validate_font_key(value, role: str, path: str) -> str:
    """A catalogue key valid for ``role`` ("heading" or "body"), else DocValidationError."""
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if not isinstance(value, str):
        raise DocValidationError(path, "must be a font key")
    font = FONTS.get(value)
    if font is None:
        raise DocValidationError(path, "unknown font")
    if role not in font.roles:
        raise DocValidationError(path, f"{font.name} is a heading-only font")
    return value


def font_file_path(name: str) -> str:
    """Absolute path of a catalogue woff2 file. Only catalogue names are accepted."""
    if name not in _ALL_FILES:
        raise ValueError(f"not a catalogue font file: {name!r}")
    return os.path.join(FILES_DIR, name)


def catalog_json() -> dict:
    """The frontend copy (``frontend/src/editor/font-catalog.json``, §2.1)."""
    return {
        "version": FONT_CATALOG_VERSION,
        "unicode_ranges": UNICODE_RANGES,
        "fonts": [
            {
                "key": key,
                "name": font.name,
                "family": font.family,
                "category": font.category,
                "roles": list(font.roles),
                "stack": font.stack,
                "styles": [[style, weight] for style, weight in font.styles],
                "subsets": list(font.subsets),
                "licence": font.licence,
                "files": list(font_files([key])),
            }
            for key, font in FONTS.items()
        ],
    }
