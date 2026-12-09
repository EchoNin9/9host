"""A tiny CSS cascade resolver for the T-47 equivalence tests (test helper, not product code).

It understands exactly the CSS the renderers emit: flat rule sets, ``@media`` blocks whose
condition is ``(max-width: 768px)`` or ``print``, ``var()`` with fallbacks, ``calc(<length> * <n>)``
and the box/border shorthands. For a media context it returns, per selector (selector lists are
split), the final longhand values in source order after ``var()`` and ``calc()`` are resolved. Two
stylesheets that resolve to the same values for every selector render the same for elements those
selectors match.
"""

from __future__ import annotations

import re
from decimal import Decimal

MEDIA = {"(max-width: 768px)": "narrow", "print": "print"}
CONTEXTS = (frozenset(), frozenset({"narrow"}), frozenset({"print"}), frozenset({"print", "narrow"}))
_SIDES = ("top", "right", "bottom", "left")
_CORNERS = ("top-left", "top-right", "bottom-right", "bottom-left")
_BORDER_STYLES = {"none", "hidden", "solid", "dashed", "dotted", "double", "groove", "ridge", "inset", "outset"}
_LEN = re.compile(r"^-?\d*\.?\d+(px|rem|em|%)?$|^(thin|medium|thick)$")


def _split_top(value: str, sep: str) -> list[str]:
    """Split on ``sep`` outside parentheses and quotes."""
    out, depth, quote, cur = [], 0, "", ""
    for ch in value:
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and (ch == sep or (sep == " " and ch.isspace())):
            out.append(cur)
            cur = ""
            continue
        cur += ch
    out.append(cur)
    return [p.strip() for p in out if p.strip()]


def parse(css: str, media: tuple = ()) -> list[tuple[tuple, str, str, str]]:
    """[(media conditions, selector, property, raw value)] in source order."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, i = [], 0
    while (j := css.find("{", i)) >= 0:
        head = css[i:j].strip()
        if head.startswith("@media"):
            cond = head[len("@media"):].strip()
            if cond not in MEDIA:
                raise ValueError(f"unknown media condition: {cond!r}")
            depth, k = 1, j + 1
            while depth:
                depth += {"{": 1, "}": -1}.get(css[k], 0)
                k += 1
            out += parse(css[j + 1:k - 1], media + (MEDIA[cond],))
            i = k
            continue
        k = css.index("}", j)
        for decl in _split_top(css[j + 1:k], ";"):
            prop, _, value = decl.partition(":")
            for sel in _split_top(head, ","):
                out.append((media, " ".join(sel.split()), prop.strip().lower(), value.strip()))
        i = k + 1
    return out


def _resolve(value: str, root: dict, depth: int = 0) -> str:
    if depth > 20:
        raise ValueError("var() cycle")
    while (m := re.search(r"var\(", value)):
        start, k, level = m.start(), m.end(), 1
        while level:
            level += {"(": 1, ")": -1}.get(value[k], 0)
            k += 1
        inner = value[m.end():k - 1]
        name, _, fallback = inner.partition(",")
        name = name.strip()
        if name in root:
            sub = _resolve(root[name], root, depth + 1)
        elif fallback.strip():
            sub = _resolve(fallback.strip(), root, depth + 1)
        else:
            sub = "<unset>"
        value = value[:start] + sub + value[k:]
    return value


def _num(text: str) -> str:
    d = Decimal(text).normalize()
    return format(d, "f")


def _calc(value: str) -> str:
    def repl(m):
        return _num(str(Decimal(m.group(1)) * Decimal(m.group(3)))) + m.group(2)

    value = re.sub(r"calc\(\s*(-?\d*\.?\d+)(px|rem)\s*\*\s*(\d*\.?\d+)\s*\)", repl, value)
    value = re.sub(r"(?<![\w#.-])(\d*\.\d+|\d+)(px|rem)\b", lambda m: _num(m.group(1)) + m.group(2), value)
    return " ".join(value.split())


def _box(values: list[str]) -> list[str]:
    if not 1 <= len(values) <= 4:
        raise ValueError(f"bad box value: {values}")
    t = values[0]
    r = values[1] if len(values) > 1 else t
    b = values[2] if len(values) > 2 else t
    lft = values[3] if len(values) > 3 else r
    return [t, r, b, lft]


def _border_parts(value: str) -> dict:
    parts = {"width": "medium", "style": "none", "color": "currentcolor"}
    if value.strip() in ("0", "none"):
        return {**parts, "width": "0" if value.strip() == "0" else "medium"}
    for tok in _split_top(value, " "):
        if tok in _BORDER_STYLES:
            parts["style"] = tok
        elif _LEN.match(tok) or tok == "0":
            parts["width"] = tok
        else:
            parts["color"] = tok
    return parts


def expand(prop: str, value: str) -> dict:
    """Longhands for one resolved declaration."""
    if prop in ("padding", "margin"):
        return {f"{prop}-{s}": v for s, v in zip(_SIDES, _box(_split_top(value, " ")))}
    if prop == "border-radius" and "/" not in value:
        return {f"border-{c}-radius": v for c, v in zip(_CORNERS, _box(_split_top(value, " ")))}
    if prop == "border":
        parts = _border_parts(value)
        return {f"border-{s}-{k}": v for s in _SIDES for k, v in parts.items()}
    if prop in (f"border-{s}" for s in _SIDES):
        return {f"{prop}-{k}": v for k, v in _border_parts(value).items()}
    if prop in ("border-color", "border-width", "border-style"):
        kind = prop.split("-")[1]
        return {f"border-{s}-{kind}": v for s, v in zip(_SIDES, _box(_split_top(value, " ")))}
    return {prop: value}


def resolve(css: str, context: frozenset) -> dict[str, dict[str, str]]:
    """{selector: {longhand: resolved value}} for one media context."""
    rules = [r for r in parse(css) if set(r[0]) <= context]
    root: dict[str, str] = {}
    for _, sel, prop, value in rules:
        if sel == ":root" and prop.startswith("--"):
            root[prop] = value
    out: dict[str, dict[str, str]] = {}
    for _, sel, prop, value in rules:
        if sel == ":root" and prop.startswith("--"):
            continue
        if "!important" in value:
            raise ValueError("!important is not modelled")
        resolved = _calc(_resolve(value, root))
        out.setdefault(sel, {}).update(expand(prop, resolved))
    return out


def font_stack(value: str) -> tuple[str, ...]:
    return tuple(f.strip().strip("'\"").lower() for f in value.split(","))
