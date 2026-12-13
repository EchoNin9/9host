"""Site ``style`` validation and normalization (ADR-0004 §1.1, §7). Pure.

validate_style(value) -> dict | None. None means "remove the attribute" (the site returns to legacy
branding). Raises DocValidationError(path, message) at the first error; the site handler turns that
into 400 {"error", "path"}. The closed vocabulary lives in templates/site_style.py, shared with the
render-time re-check.
"""

from __future__ import annotations

from collections.abc import Mapping

from blocks.core import DocValidationError, enum
from fonts.catalog import validate_font_key
from templates.colors import normalize_hex
from templates.site_style import COLOR_KEYS, ENUMS, FONT_KEYS, STYLE_COLOR_RE, STYLE_KEYS

_ENUM_VALIDATORS = {key: enum(*choices) for key, choices in ENUMS.items()}


def _unset(value) -> bool:
    return value is None or value == ""


def _color(value, path: str) -> str:
    if not isinstance(value, str) or not STYLE_COLOR_RE.match(value):
        raise DocValidationError(path, "must be a #rgb or #rrggbb colour")
    return normalize_hex(value)


def _font(value, path: str, role: str) -> str:
    return validate_font_key(value, role, path)


def validate_style(value, path: str = "style") -> dict | None:
    """Normalized style: lower-case #rrggbb colours, catalogue font keys with the right role, enum
    values; unset ("", None) and default enum values are dropped. ``{}`` is valid ("style is managed
    here; inherit every value")."""
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise DocValidationError(path, "must be an object")
    for key in value:
        if key not in STYLE_KEYS:
            raise DocValidationError(f"{path}.{key}", "unknown field")
    out = {}
    for key in STYLE_KEYS:
        raw, where = value.get(key), f"{path}.{key}"
        if _unset(raw):
            continue
        if key in COLOR_KEYS:
            out[key] = _color(raw, where)
        elif key in FONT_KEYS:
            out[key] = _font(raw, where, FONT_KEYS[key])
        else:
            v = _ENUM_VALIDATORS[key](raw, where)
            if v != ENUMS[key][0]:
                out[key] = v
    return out
