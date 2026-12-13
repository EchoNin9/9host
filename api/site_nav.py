"""Site navigation menu (ADR-0004 §4): validation, ``auto_add`` and link resolution. Pure.

A site's optional ``nav`` is ``{auto_add, items[]}``. Each item is a link (``{label?, link, hidden?}``)
or a group parent (``{label, children[], hidden?}``) whose children are links: one dropdown level.
When ``nav`` is absent the menu is today's auto-nav (every page, then Blog, Events, Gallery).

``menu_entries`` resolves a menu against one page's ``RenderContext``: listed items first (each link
through ``resolve_href``; one that doesn't resolve is kept with ``resolved=False`` so the editor can flag
it), then, with ``auto_add``, every auto-nav entry no item or child references. ``visible_links`` turns
that into the render-ready ``ChromeLink`` tuple: hidden and unresolved items are dropped, and so is a
group with no child left.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

from blocks import DocValidationError
from blocks.core import BIDI_C1_RE, RenderContext, link, resolve_href
from templates.chrome import ChromeLink

MAX_NAV_ITEMS = 12
MAX_NAV_CHILDREN = 8
MAX_NAV_TOTAL = 60
MAX_NAV_BYTES = 16 * 1024
MAX_NAV_LABEL = 60
NAV_KEYS = ("auto_add", "items")
# Links that may omit a label: they render the page title or the auto-nav label (§4).
AUTO_LABELS = {"home": "Home", "blog": "Blog", "events": "Events", "gallery": "Gallery"}
LABEL_OPTIONAL = ("home", "page", *AUTO_LABELS)
# Rejected (not stripped, unlike core.text) in labels and link strings: a menu entry is short,
# single-line text, and a URL carrying one is never what the owner meant.
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _fail(path: str, message: str):
    raise DocValidationError(path, message)


def nav_label(value, path: str) -> str:
    """1-60 characters after stripping and collapsing spaces; control characters are rejected."""
    if not isinstance(value, str):
        _fail(path, "must be a string")
    if _CONTROL_RE.search(value):
        _fail(path, "must not contain control characters")
    label = " ".join(value.split())
    if not label:
        _fail(path, "must not be empty")
    if len(label) > MAX_NAV_LABEL:
        _fail(path, f"longer than {MAX_NAV_LABEL} characters")
    return label


def _link(value, path: str) -> dict:
    """``core.link`` (kinds, ``_external_ok`` URLs, ``new_tab``), with the site-attribute wording."""
    if isinstance(value, Mapping):
        for key, v in value.items():
            if isinstance(v, str) and _CONTROL_RE.search(v):
                _fail(f"{path}.{key}", "must not contain control characters")
    try:
        out = link(value, path)
    except DocValidationError as e:
        if e.message == "unknown prop":
            raise DocValidationError(e.path, "unknown field") from None
        raise
    if out is None:
        _fail(path, "required")
    return out


def _list(value, path: str, max_items: int) -> list:
    if not isinstance(value, list):
        _fail(path, "must be a list")
    if len(value) > max_items:
        _fail(path, f"more than {max_items} items")
    return value


def _item(value, path: str, child: bool) -> dict:
    allowed = ("label", "link", "hidden") if child else ("label", "link", "hidden", "children")
    if not isinstance(value, Mapping):
        _fail(path, "must be an object")
    for key in value:
        if key not in allowed:
            _fail(f"{path}.{key}", "only one dropdown level" if key == "children" else "unknown field")
    out: dict = {}
    if value.get("children") is not None:  # group parent: a label only
        if value.get("link") is not None:
            _fail(f"{path}.link", "a group has no link of its own")
        if value.get("label") is None:
            _fail(f"{path}.label", "required for a group")
        out["label"] = nav_label(value["label"], f"{path}.label")
        kids = _list(value["children"], f"{path}.children", MAX_NAV_CHILDREN)
        out["children"] = [_item(c, f"{path}.children[{i}]", True) for i, c in enumerate(kids)]
    else:
        if value.get("link") is None:
            _fail(f"{path}.link", "required")
        lk = _link(value["link"], f"{path}.link")
        if value.get("label") is not None:
            out["label"] = nav_label(value["label"], f"{path}.label")
        elif lk["kind"] not in LABEL_OPTIONAL:
            _fail(f"{path}.label", f"required for {lk['kind']} links")
        out["link"] = lk
    hidden = value.get("hidden")
    if hidden is not None and not isinstance(hidden, bool):
        _fail(f"{path}.hidden", "must be a boolean")
    if hidden:
        out["hidden"] = True
    return out


def nav_size(value) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def validate_nav(value, path: str = "nav") -> dict:
    """Normalized ``{auto_add, items}`` (DocValidationError on bad input, first error wins).

    ``hidden: false`` is dropped (the default); links are stored in ``core.link``'s normalized form.
    """
    if not isinstance(value, Mapping):
        _fail(path, "must be an object")
    for key in value:
        if key not in NAV_KEYS:
            _fail(f"{path}.{key}", "unknown field")
    auto_add = value.get("auto_add")
    if auto_add is None:
        auto_add = True
    elif not isinstance(auto_add, bool):
        _fail(f"{path}.auto_add", "must be a boolean")
    raw = value.get("items")
    raw = [] if raw is None else _list(raw, f"{path}.items", MAX_NAV_ITEMS)
    items = [_item(x, f"{path}.items[{i}]", False) for i, x in enumerate(raw)]
    if len(items) + sum(len(i.get("children", ())) for i in items) > MAX_NAV_TOTAL:
        _fail(f"{path}.items", f"more than {MAX_NAV_TOTAL} items in total")
    out = {"auto_add": auto_add, "items": items}
    if nav_size(out) > MAX_NAV_BYTES:
        _fail(path, "larger than 16 KB")
    return out


def reject_save_controls(value, path: str = "nav") -> None:
    """Save-only check (T-59a F-6), run on the request value once ``validate_nav`` has accepted it:
    a label (after collapsing spaces, since U+0085 is also whitespace) or link string carrying a C1
    or bidi control (``core.BIDI_C1``) raises DocValidationError. ``validate_nav`` does not reject
    these, because it runs again at render (``stored_nav``) and a stored menu must not turn into the
    auto-nav; ``core.link`` strips them from link strings, so they are checked here on the raw value."""
    for i, item in enumerate(value.get("items") or ()):
        _reject_item_controls(item, f"{path}.items[{i}]")


def _reject_item_controls(item: Mapping, path: str) -> None:
    def label(v, p):
        if isinstance(v, str) and BIDI_C1_RE.search(" ".join(v.split())):
            _fail(p, "must not contain control characters")

    if item.get("children") is not None:  # same order as validate_nav: label, then children
        label(item.get("label"), f"{path}.label")
        for i, child in enumerate(item["children"]):
            _reject_item_controls(child, f"{path}.children[{i}]")
        return
    lk = item.get("link")
    for key, v in (lk.items() if isinstance(lk, Mapping) else ()):
        if isinstance(v, str) and BIDI_C1_RE.search(v):
            _fail(f"{path}.link.{key}", "must not contain control characters")
    label(item.get("label"), f"{path}.label")


# --- resolution ------------------------------------------------------------------------------


@dataclass(frozen=True)
class NavEntry:
    label: str
    href: str               # "" for a group or an unresolved link
    source: str             # "listed" | "auto"
    resolved: bool          # link: it resolves; group: at least one child does
    hidden: bool = False
    new_tab: bool = False
    children: tuple = ()    # NavEntry (groups only)
    group: bool = False     # a group parent (label only, children may be empty)

    def preview(self) -> dict:
        """The chrome-preview ``nav[]`` shape (ADR-0004 §3.2)."""
        return {"label": self.label, "href": self.href, "source": self.source, "resolved": self.resolved,
                "hidden": self.hidden, "children": [c.preview() for c in self.children]}


def _ref(lk: Mapping) -> tuple | None:
    """The auto-nav entry a link refers to (page path, blog, events, gallery), if any."""
    kind = lk.get("kind")
    if kind == "page":
        return ("page", lk.get("path"))
    return (kind,) if kind in ("blog", "events", "gallery") else None


def _auto(pages: list, rctx: RenderContext) -> list[tuple[tuple, str, str]]:
    """(ref, label, href) for today's auto-nav, in nav_links order: every page, then Blog, Events,
    Gallery. Gallery only when compile_site writes the gallery page (``rctx.gallery``)."""
    base = rctx.base_path.rstrip("/")
    out = []
    for p in pages:
        path = (p.get("path") or "").strip().strip("/")
        if path:
            out.append((("page", path), p.get("title") or path, f"{base}/{path}/"))
    for kind, on in (("blog", bool(rctx.posts)), ("events", bool(rctx.events)), ("gallery", rctx.gallery)):
        if on:
            out.append(((kind,), AUTO_LABELS[kind], f"{base}/{kind}/"))
    return out


def _listed(item: Mapping, rctx: RenderContext) -> NavEntry:
    hidden = bool(item.get("hidden"))
    if "children" in item:
        kids = tuple(_listed(c, rctx) for c in item["children"])
        return NavEntry(item["label"], "", "listed", any(k.resolved for k in kids), hidden, children=kids, group=True)
    lk = item["link"]
    kind = lk.get("kind")
    href = "" if kind == "gallery" and not rctx.gallery else resolve_href(lk, rctx)
    label = item.get("label")
    if not label:
        if kind == "page":
            page = rctx.pages.get(lk.get("path")) or {}
            label = page.get("title") or lk.get("path") or ""
        else:
            label = AUTO_LABELS.get(kind, "")
    return NavEntry(label, href, "listed", bool(href), hidden, bool(lk.get("new_tab")))


def _refs(items) -> set:
    refs = set()
    for item in items:
        if isinstance(item.get("link"), Mapping):
            refs.add(_ref(item["link"]))
        refs |= _refs(item.get("children") or ())
    return refs


def menu_entries(nav: Mapping | None, rctx: RenderContext, pages: list) -> list[NavEntry]:
    """Every menu entry for one page: listed items in order (hidden and unresolved included), then
    the auto-nav entries ``auto_add`` contributes. ``nav=None`` is today's auto-nav."""
    nav = nav or {"auto_add": True, "items": []}
    items = nav.get("items") or []
    entries = [_listed(i, rctx) for i in items]
    if nav.get("auto_add", True):
        refs = _refs(items)
        entries += [NavEntry(label, href, "auto", True) for ref, label, href in _auto(pages, rctx) if ref not in refs]
    return entries


def visible_links(entries) -> tuple:
    """Render-ready ``ChromeLink``s: hidden and unresolved entries dropped, empty groups dropped."""
    out = []
    for e in entries:
        if e.hidden:
            continue
        if e.group:
            kids = visible_links(e.children)
            if kids:
                out.append(ChromeLink(e.label, "", children=kids))
        elif e.resolved:
            out.append(ChromeLink(e.label, e.href, e.new_tab))
    return tuple(out)


def stored_nav(value) -> dict | None:
    """A stored ``site.nav`` re-read at render: validated, or None (auto-nav) if it no longer validates."""
    if not isinstance(value, Mapping):
        return None
    try:
        return validate_nav(value)
    except DocValidationError:
        return None
