"""A small element-level CSS cascade for contrast tests (T-60a; test helper, not product code).

``css_cascade`` resolves values per selector string. Contrast needs more: the colour an actual
element ends up with, and the background behind it. This helper parses the compiled HTML into a tree,
matches the selectors the renderers emit against it, and runs the cascade (specificity, then source
order) for the desktop media context:

- ``@media`` blocks apply when their condition holds at a 1440px-wide screen (``min-width: 769px``
  yes, ``max-width: 768px`` and ``print`` no). ``@font-face`` and other at-rules are skipped.
- Selectors: type, ``*``, ``.class``, ``#id``, ``[attr]``, ``[attr="v"]``, ``[attr*="v"]``,
  ``[attr^="v"]``, ``:not()``, ``:is()``, ``:where()``, ``:has()`` (descendant, ``>`` and ``+``
  relative selectors), ``:root``, ``:first-child``, ``:last-child``, ``:only-child``; descendant,
  ``>``, ``+`` and ``~`` combinators. ``:hover``-like states never match (the page at rest), and a rule whose subject
  is a pseudo-element never applies to the element. Anything else raises, so a new construct can't
  silently match nothing.
- Custom properties cascade and inherit; ``var()`` resolves with fallbacks; ``color`` inherits;
  ``currentColor`` is the element's colour.
- The background behind an element is the first ancestor-or-self with an opaque background colour;
  translucent ones are composited over what is behind them. A gradient or image raises: a contrast
  claim against it would be a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from html.parser import HTMLParser

from templates.colors import contrast  # noqa: F401  (re-exported for the tests)

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
STATES = {"hover", "focus", "focus-visible", "focus-within", "active", "visited", "target", "checked",
          "disabled", "placeholder-shown"}
NAMED = {"white": (255, 255, 255, 1.0), "black": (0, 0, 0, 1.0), "transparent": (0, 0, 0, 0.0)}


# --- HTML ------------------------------------------------------------------------------------

@dataclass(eq=False)
class Element:
    tag: str
    attrs: dict
    parent: "Element | None" = None
    children: list = field(default_factory=list)
    text: str = ""

    @property
    def classes(self) -> set:
        return set(self.attrs.get("class", "").split())

    def element_children(self) -> list:
        return self.children

    def descendants(self):
        for c in self.children:
            yield c
            yield from c.descendants()

    def ancestors(self):
        p = self.parent
        while p is not None:
            yield p
            p = p.parent

    def prev_siblings(self) -> list:
        if self.parent is None:
            return []
        sibs = self.parent.children
        return sibs[:sibs.index(self)][::-1]

    def next_siblings(self) -> list:
        if self.parent is None:
            return []
        sibs = self.parent.children
        return sibs[sibs.index(self) + 1:]

    def __repr__(self):
        cls = ".".join(sorted(self.classes))
        return f"<{self.tag}{'.' + cls if cls else ''}{' ' + repr(self.text[:30]) if self.text else ''}>"


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Element("#document", {})
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        el = Element(tag, {k: (v if v is not None else "") for k, v in attrs}, self.cur)
        self.cur.children.append(el)
        if tag not in VOID:
            self.cur = el

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.cur = self.cur.parent

    def handle_endtag(self, tag):
        node = self.cur
        while node is not self.root and node.tag != tag:
            node = node.parent
        if node is not self.root:
            self.cur = node.parent

    def handle_data(self, data):
        if self.cur is not self.root:
            for node in (self.cur, *self.cur.ancestors()):
                if node is self.root:
                    break
                node.text += data


def parse_html(html: str) -> Element:
    b = _Builder()
    b.feed(html)
    html_el = next(c for c in b.root.children if c.tag == "html")
    html_el.parent = None
    return html_el


# --- CSS parsing -----------------------------------------------------------------------------

def _split_top(value: str, sep: str) -> list[str]:
    out, depth, quote, cur = [], 0, "", ""
    for ch in value:
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif depth == 0 and ch == sep:
            out.append(cur)
            cur = ""
            continue
        cur += ch
    out.append(cur)
    return [p.strip() for p in out if p.strip()]


def _media_applies(cond: str) -> bool:
    cond = cond.strip()
    if m := re.fullmatch(r"\(min-width:\s*(\d+)px\)", cond):
        return 1440 >= int(m.group(1))
    if m := re.fullmatch(r"\(max-width:\s*(\d+)px\)", cond):
        return 1440 <= int(m.group(1))
    if cond in ("print", "(prefers-reduced-motion: reduce)"):
        return False
    if cond == "screen":
        return True
    raise ValueError(f"unknown media condition: {cond!r}")


def parse_rules(css: str) -> list[tuple[str, str, str, int]]:
    """[(selector, property, value, order)] that apply at desktop width, in source order."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out: list = []

    def walk(text: str):
        i = 0
        while (j := text.find("{", i)) >= 0:
            head = text[i:j].strip()
            depth, k = 1, j + 1
            while depth:
                depth += {"{": 1, "}": -1}.get(text[k], 0)
                k += 1
            body = text[j + 1:k - 1]
            i = k
            if head.startswith("@media"):
                if _media_applies(head[len("@media"):]):
                    walk(body)
                continue
            if head.startswith("@"):
                continue  # @font-face, @keyframes, @supports: nothing colour-bearing for these tests
            for decl in _split_top(body, ";"):
                prop, _, value = decl.partition(":")
                for sel in _split_top(head, ","):
                    out.append((" ".join(sel.split()), prop.strip().lower(), value.strip(), len(out)))

    walk(css)
    return out


# --- selectors -------------------------------------------------------------------------------

_ATTR_RE = re.compile(r'\[\s*([\w-]+)\s*(?:([*^$~|]?=)\s*(?:"([^"]*)"|\'([^\']*)\'|([^\]\s]+)))?\s*\]')


@lru_cache(maxsize=None)
def _split_compound(sel: str) -> tuple:
    """[(combinator, compound)] left to right; the first combinator is ''."""
    parts, cur, depth, comb = [], "", 0, ""
    i = 0
    while i < len(sel):
        ch = sel[i]
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if depth == 0 and ch in " >+~":
            if cur:
                parts.append((comb, cur))
                cur = ""
                comb = " "
            if ch != " ":
                comb = ch
            i += 1
            continue
        cur += ch
        i += 1
    if cur:
        parts.append((comb, cur))
    return tuple(parts)


@lru_cache(maxsize=None)
def _simple_parts(compound: str) -> list[str]:
    """``a.b[c]:not(.d)`` -> ['a', '.b', '[c]', ':not(.d)']."""
    out, i = [], 0
    while i < len(compound):
        ch = compound[i]
        j = i + 1
        if ch == "[":
            depth = 1
            while depth:
                depth += {"[": 1, "]": -1}.get(compound[j], 0)
                j += 1
        elif ch == ":":
            if j < len(compound) and compound[j] == ":":
                j += 1
            while j < len(compound) and (compound[j].isalnum() or compound[j] in "-_"):
                j += 1
            if j < len(compound) and compound[j] == "(":
                depth = 1
                j += 1
                while depth:
                    depth += {"(": 1, ")": -1}.get(compound[j], 0)
                    j += 1
        else:
            while j < len(compound) and compound[j] not in ".#[:":
                j += 1
        out.append(compound[i:j])
        i = j
    return tuple(out)


def _pseudo(part: str) -> tuple[str, str]:
    name, _, arg = part.lstrip(":").partition("(")
    return name, arg[:-1] if arg else ""


@lru_cache(maxsize=None)
def specificity(sel: str) -> tuple[int, int, int]:
    a = b = c = 0
    for _, compound in _split_compound(sel):
        for part in _simple_parts(compound):
            if part.startswith("#"):
                a += 1
            elif part.startswith(".") or part.startswith("["):
                b += 1
            elif part.startswith("::"):
                c += 1
            elif part.startswith(":"):
                name, arg = _pseudo(part)
                if name == "where":
                    continue
                if name in ("not", "is", "has"):
                    sub = max((specificity(s.lstrip("+> ~")) for s in _split_top(arg, ",")), default=(0, 0, 0))
                    a, b, c = a + sub[0], b + sub[1], c + sub[2]
                else:
                    b += 1
            elif part != "*":
                c += 1
    return a, b, c


@lru_cache(maxsize=None)
def pseudo_element(sel: str) -> str | None:
    last = _split_compound(sel)[-1][1]
    for part in _simple_parts(last):
        if part.startswith("::") or part in (":before", ":after"):
            return part.lstrip(":")
    return None


def _match_simple(el: Element, part: str) -> bool:
    if part == "*":
        return True
    if part.startswith("."):
        return part[1:] in el.classes
    if part.startswith("#"):
        return el.attrs.get("id") == part[1:]
    if part.startswith("["):
        m = _ATTR_RE.fullmatch(part)
        if not m:
            raise ValueError(f"unsupported attribute selector: {part}")
        name, op, *vals = m.groups()
        if name not in el.attrs:
            return False
        if not op:
            return True
        want, have = next(v for v in vals if v is not None), el.attrs[name]
        return {"=": have == want, "*=": want in have, "^=": have.startswith(want),
                "$=": have.endswith(want), "~=": want in have.split()}.get(op, False)
    if part.startswith("::"):
        return True  # the subject check happens in pseudo_element(); match the originating element
    if part.startswith(":"):
        name, arg = _pseudo(part)
        if name in STATES:
            return False
        if name in ("before", "after"):
            return True
        if name in ("not",):
            return not any(matches(el, s) for s in _split_top(arg, ","))
        if name in ("is", "where"):
            return any(matches(el, s) for s in _split_top(arg, ","))
        if name == "has":
            return any(_has(el, s) for s in _split_top(arg, ","))
        if name == "root":
            return el.parent is None
        if name == "first-child":
            return not el.prev_siblings()
        if name == "last-child":
            return not el.next_siblings()
        if name == "only-child":
            return not el.prev_siblings() and not el.next_siblings()
        raise ValueError(f"unsupported pseudo-class: {part}")
    return el.tag == part.lower()


def _match_compound(el: Element, compound: str) -> bool:
    return all(_match_simple(el, p) for p in _simple_parts(compound))


def _match_from(el: Element, parts: list, idx: int) -> bool:
    comb, compound = parts[idx]
    if not _match_compound(el, compound):
        return False
    if idx == 0:
        return True
    if comb == " ":
        return any(_match_from(a, parts, idx - 1) for a in el.ancestors())
    if comb == ">":
        return el.parent is not None and _match_from(el.parent, parts, idx - 1)
    if comb == "+":
        prev = el.prev_siblings()
        return bool(prev) and _match_from(prev[0], parts, idx - 1)
    if comb == "~":
        return any(_match_from(s, parts, idx - 1) for s in el.prev_siblings())
    raise ValueError(comb)


def matches(el: Element, sel: str) -> bool:
    parts = _split_compound(sel.strip())
    return _match_from(el, parts, len(parts) - 1)


def _has(el: Element, rel: str) -> bool:
    rel = rel.strip()
    if rel.startswith(">"):
        return any(matches(c, rel[1:].strip()) and _anchored(c, el, rel[1:].strip()) for c in el.children)
    if rel.startswith("+"):
        nxt = el.next_siblings()
        return bool(nxt) and matches(nxt[0], rel[1:].strip())
    return any(matches(d, rel) for d in el.descendants())


def _anchored(child: Element, scope: Element, sel: str) -> bool:
    return child.parent is scope


# --- cascade ---------------------------------------------------------------------------------

def parse_color(value: str):
    v = value.strip().lower()
    if v in NAMED:
        return NAMED[v]
    if m := re.fullmatch(r"#([0-9a-f]{3,8})", v):
        d = m.group(1)
        if len(d) in (3, 4):
            d = "".join(ch * 2 for ch in d)
        if len(d) not in (6, 8):
            return None
        a = int(d[6:8], 16) / 255 if len(d) == 8 else 1.0
        return int(d[0:2], 16), int(d[2:4], 16), int(d[4:6], 16), a
    if m := re.fullmatch(r"rgba?\(([^)]*)\)", v):
        nums = [x for x in re.split(r"[\s,/]+", m.group(1)) if x]
        r, g, b = (int(float(x)) for x in nums[:3])
        a = float(nums[3]) if len(nums) > 3 else 1.0
        return r, g, b, a
    return None


def to_hex(rgba) -> str:
    return "#" + "".join(f"{int(round(c)):02x}" for c in rgba[:3])


class Page:
    """One compiled page (HTML + its style.css) for computed-colour queries."""

    def __init__(self, html: str, css: str):
        self.root = parse_html(html)
        self.rules = [r for r in parse_rules(css)]
        self._decl_cache: dict = {}
        self._custom_cache: dict = {}
        self._color_cache: dict = {}

    def select(self, sel: str) -> list[Element]:
        return [e for e in (self.root, *self.root.descendants()) if matches(e, sel)]

    def _declarations(self, el: Element) -> dict:
        """{property: (specificity, order, value)} of the winning declaration on ``el`` itself."""
        if id(el) in self._decl_cache:
            return self._decl_cache[id(el)]
        won: dict = {}
        hit: dict = {}
        for sel, prop, value, order in self.rules:
            if sel not in hit:
                hit[sel] = not pseudo_element(sel) and _could_match(el, sel) and matches(el, sel)
            if not hit[sel]:
                continue
            important = value.endswith("!important")
            value = value.removesuffix("!important").strip()
            for p, v in _expand(prop, value):
                key = (important, specificity(sel), order)
                if p not in won or key >= won[p][0]:
                    won[p] = (key, v)
        self._decl_cache[id(el)] = won
        return won

    def custom(self, el: Element | None) -> dict:
        """Computed custom properties on ``el`` (inherited, var() substituted)."""
        if el is None:
            return {}
        if id(el) in self._custom_cache:
            return self._custom_cache[id(el)]
        props = dict(self.custom(el.parent))
        for p, (_, v) in self._declarations(el).items():
            if p.startswith("--"):
                resolved = self.resolve(v, props)
                if resolved is None:
                    props.pop(p, None)
                else:
                    props[p] = resolved
        self._custom_cache[id(el)] = props
        return props

    def resolve(self, value: str, props: dict) -> str | None:
        """``value`` with every var() substituted; None when it is invalid at computed-value time."""
        while (m := re.search(r"var\(", value)):
            k, level = m.end(), 1
            while level:
                level += {"(": 1, ")": -1}.get(value[k], 0)
                k += 1
            name, _, fallback = value[m.end():k - 1].partition(",")
            name = name.strip()
            if name in props:
                sub = props[name]
            elif fallback.strip():
                sub = self.resolve(fallback.strip(), props)
                if sub is None:
                    return None
            else:
                return None
            value = value[:m.start()] + sub + value[k:]
        return value

    def _value(self, el: Element, prop: str) -> str | None:
        d = self._declarations(el).get(prop)
        if d is None:
            return None
        return self.resolve(d[1], self.custom(el))

    def color(self, el: Element | None):
        """Computed ``color`` (r, g, b, a)."""
        if el is None:
            return (0, 0, 0, 1.0)  # UA default
        if id(el) in self._color_cache:
            return self._color_cache[id(el)]
        v = self._value(el, "color")
        if v is None or v.strip().lower() in ("inherit", "currentcolor"):
            c = self.color(el.parent)
        else:
            c = parse_color(v)
            if c is None:
                raise ValueError(f"cannot parse color {v!r} on {el!r}")
        self._color_cache[id(el)] = c
        return c

    def _own_bg(self, el: Element):
        v = self._value(el, "background")  # background and background-color share one slot here
        if v is None or v.strip().lower() in ("inherit", "none"):
            return NAMED["transparent"]
        if re.search(r"gradient\(|url\(", v):
            raise ValueError(f"{el!r} has a background image/gradient ({v}); contrast is undefined")
        toks = split_ws(v)
        if toks and toks[-1].lower() == "currentcolor":
            return self.color(el)
        for tok in reversed(toks):
            if (c := parse_color(tok)) is not None:
                return c
        if all(t in ("none", "no-repeat", "center", "cover") for t in toks):
            return NAMED["transparent"]
        raise ValueError(f"cannot parse background {v!r} on {el!r}")

    def background(self, el: Element):
        """The opaque colour painted behind ``el``'s text (ancestor-or-self backgrounds, composited)."""
        layers = []
        for node in (el, *el.ancestors()):
            c = self._own_bg(node)
            if c[3] > 0:
                layers.append(c)
                if c[3] >= 1:
                    break
        base = (255, 255, 255, 1.0) if not layers or layers[-1][3] < 1 else layers.pop()
        for c in reversed(layers):
            a = c[3]
            base = tuple(c[i] * a + base[i] * (1 - a) for i in range(3)) + (1.0,)
        return base

    def border_color(self, el: Element, side: str = "top"):
        v = self._value(el, f"border-{side}-color")
        if v is None or v.strip().lower() == "currentcolor":
            return self.color(el)
        c = parse_color(v)
        if c is None:
            raise ValueError(f"cannot parse border colour {v!r} on {el!r}")
        return c

    def has_border(self, el: Element, side: str = "top") -> bool:
        w = self._value(el, f"border-{side}-width")
        s = self._value(el, f"border-{side}-style")
        return bool(w and s) and s.strip() not in ("none", "hidden") and not re.fullmatch(r"0(px)?", w.strip())

    def inset_ring_color(self, el: Element):
        """The colour of a ``box-shadow: inset 0 0 0 <w> <color>`` ring, if any."""
        v = self._value(el, "box-shadow")
        if not v or "inset" not in v:
            return None
        color = v.split()[-1]
        return self.color(el) if color.lower() == "currentcolor" else parse_color(color)


def _expand(prop: str, value: str) -> list[tuple[str, str]]:
    """The longhands this test reads, from a declaration."""
    if prop in ("background", "background-color"):
        return [("background", value)]
    if prop == "border":
        return [(f"border-{s}-{k}", v) for s in ("top", "right", "bottom", "left")
                for k, v in _border_parts(value).items()]
    m = re.fullmatch(r"border-(top|right|bottom|left)", prop)
    if m:
        return [(f"border-{m.group(1)}-{k}", v) for k, v in _border_parts(value).items()]
    if prop in ("border-color", "border-width", "border-style"):
        kind = prop.split("-")[1]
        vals = split_ws(value)
        if len(vals) == 1:
            sides = vals * 4
        elif len(vals) == 2:
            sides = [vals[0], vals[1], vals[0], vals[1]]
        elif len(vals) == 3:
            sides = [vals[0], vals[1], vals[2], vals[1]]
        else:
            sides = vals[:4]
        return [(f"border-{s}-{kind}", v) for s, v in zip(("top", "right", "bottom", "left"), sides)]
    return [(prop, value)]


def _border_parts(value: str) -> dict:
    if value.strip() in ("0", "none"):
        return {"width": "0", "style": "none", "color": "currentColor"}
    out = {"width": "medium", "style": "none", "color": "currentColor"}
    for tok in split_ws(value):
        if re.fullmatch(r"-?\d*\.?\d+(px|rem|em)?|thin|medium|thick|calc\(.*\)", tok):
            out["width"] = tok
        elif tok in ("none", "hidden", "solid", "dashed", "dotted", "double", "groove", "ridge", "inset", "outset"):
            out["style"] = tok
        else:
            out["color"] = tok
    return out


def split_ws(value: str) -> list[str]:
    """Top-level whitespace-separated tokens (parentheses kept whole)."""
    out, depth, cur = [], 0, ""
    for ch in value:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth == 0 and ch.isspace():
            if cur:
                out.append(cur)
            cur = ""
            continue
        cur += ch
    if cur:
        out.append(cur)
    return out


@lru_cache(maxsize=None)
def _subject_needs(sel: str) -> tuple:
    """(tag or None, required classes) of the subject compound, ignoring functional pseudos."""
    last = _split_compound(sel.strip())[-1][1]
    tag, classes = None, []
    for part in _simple_parts(last):
        if part.startswith("."):
            classes.append(part[1:])
        elif part[0].isalpha():
            tag = part.lower()
    return tag, tuple(classes)


def _could_match(el: Element, sel: str) -> bool:
    tag, classes = _subject_needs(sel)
    return (tag is None or tag == el.tag) and all(c in el.classes for c in classes)


def ratio(fg, bg) -> float:
    """WCAG contrast of ``fg`` (alpha composited over ``bg``) on opaque ``bg``."""
    a = fg[3]
    fg = tuple(fg[i] * a + bg[i] * (1 - a) for i in range(3))
    return contrast(to_hex(fg), to_hex(bg))
