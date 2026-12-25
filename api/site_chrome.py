"""Header and footer config: validation, precedence and the chrome v2 trigger (ADR-0004 §3, §7).

Pure: no boto3, clock or env reads. Two shapes share one set of field rules:

- **Template version (dense):** ``validate_version_header`` / ``validate_version_footer`` resolve
  every field. ``layout`` comes from the raw ``layout``, else from the deprecated ``nav_style``
  alias, so its absence is detected before defaults are filled.
- **Site override (sparse):** ``validate_site_header`` / ``validate_site_footer`` keep only the
  keys the client sent (``null`` drops a key). ``nav_style`` is not accepted on a site.

Effective config is defaults, then the pinned version, then the site, key by key
(``effective_header`` / ``effective_footer``), except ``footer.social``, which is site-only: a
template version's ``social`` is sample data for the superadmin template preview and never
renders on a tenant site (JIN-499). ``build_chrome`` resolves it into the render-ready
``templates.chrome.Chrome`` object that ``compile_site`` passes to every ``render_*``. The menu
model (``site.nav``) is ``site_nav`` (T-48).
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from blocks import DocValidationError
from blocks.core import RenderContext, _external_ok, enum, link, resolve_href, text
from site_nav import menu_entries, stored_nav, visible_links
from templates.chrome import Chrome, ChromeLink
from templates.social_icons import SOCIAL_NETWORKS

HEADER_LAYOUTS = ("classic", "centered", "minimal", "split")
FOOTER_LAYOUTS = ("simple", "columns", "social")
NAV_STYLES = ("default", "centered", "minimal")  # deprecated alias, template versions only
NAV_STYLE_LAYOUTS = {"default": "classic", "centered": "centered", "minimal": "minimal"}

HEADER_DEFAULTS = {"layout": "classic", "sticky": False, "show_logo": True, "show_title": True}
FOOTER_DEFAULTS = {"layout": "simple", "text": "", "links": [], "columns": [], "social": [],
                   "show_copyright": True}

# Keys only post-T-43 code writes: their presence in a stored version switches its sites to
# chrome v2 (§3.2). Pre-T-43 fields (show_logo, nav_style, text, links) never do.
V2_VERSION_KEYS = frozenset({"layout", "sticky", "show_title", "columns", "social", "show_copyright"})
SITE_CHROME_KEYS = ("header", "footer", "nav")
SITE_SETTINGS_KEYS = ("style", "header", "footer", "nav")
MAX_SITE_SETTINGS_BYTES = 32 * 1024
MAX_FOOTER_LINKS = 20
MAX_COLUMNS = 4
MAX_COLUMN_LINKS = 8
MAX_SOCIAL = 12


def _fail(path: str, message: str):
    raise DocValidationError(path, message)


def _boolean(value, path):
    if not isinstance(value, bool):
        _fail(path, "must be a boolean")
    return value


def _object(value, path, allowed) -> Mapping:
    if not isinstance(value, Mapping):
        _fail(path, "must be an object")
    for key in value:
        if key not in allowed:
            _fail(f"{path}.{key}" if path else str(key), "unknown field")
    return value


def _list(value, path, max_items) -> list:
    if not isinstance(value, list):
        _fail(path, "must be a list")
    if len(value) > max_items:
        _fail(path, f"more than {max_items} items")
    return value


def _footer_link(value, path) -> dict:
    raw = _object(value, path, ("label", "link"))
    return {"label": text(100)(raw.get("label"), f"{path}.label"), "link": link(raw.get("link"), f"{path}.link")}


def _links(max_items):
    def v(value, path):
        return [_footer_link(x, f"{path}[{i}]") for i, x in enumerate(_list(value, path, max_items))]
    return v


def _column(value, path) -> dict:
    raw = _object(value, path, ("heading", "links"))
    links = raw.get("links")
    return {"heading": text(60)(raw.get("heading"), f"{path}.heading"),
            "links": [] if links is None else _links(MAX_COLUMN_LINKS)(links, f"{path}.links")}


def _columns(value, path) -> list:
    return [_column(x, f"{path}[{i}]") for i, x in enumerate(_list(value, path, MAX_COLUMNS))]


def _social(value, path) -> list:
    out, seen = [], set()
    for i, item in enumerate(_list(value, path, MAX_SOCIAL)):
        p = f"{path}[{i}]"
        raw = _object(item, p, ("network", "url"))
        network = raw.get("network")
        if network not in SOCIAL_NETWORKS:
            _fail(f"{p}.network", f"must be one of {', '.join(SOCIAL_NETWORKS)}")
        if network in seen:
            _fail(f"{p}.network", "each network at most once")
        seen.add(network)
        url = text(2048)(raw.get("url"), f"{p}.url")
        scheme = "mailto:" if network == "email" else "https://"
        if not url.lower().startswith(scheme) or not _external_ok(url):
            _fail(f"{p}.url", f"must be a valid {scheme} URL")
        out.append({"network": network, "url": url})
    return out


_HEADER_FIELDS = {
    "layout": enum(*HEADER_LAYOUTS),
    "sticky": _boolean,
    "show_logo": _boolean,
    "show_title": _boolean,
}
_FOOTER_FIELDS = {
    "layout": enum(*FOOTER_LAYOUTS),
    "text": text(500),
    "links": _links(MAX_FOOTER_LINKS),
    "columns": _columns,
    "social": _social,
    "show_copyright": _boolean,
}


def _check_logo_or_title(raw: Mapping, path: str) -> None:
    if raw.get("show_logo") is False and raw.get("show_title") is False:
        _fail(f"{path}.show_title", "logo or title must be shown")


def _sparse(raw: Mapping, fields: dict, path: str) -> dict:
    return {k: fields[k](v, f"{path}.{k}") for k, v in raw.items() if v is not None}


def validate_site_header(value, path: str = "header") -> dict:
    """Sparse site override: only the keys sent, validated. ``null`` keys are dropped."""
    raw = _object(value, path, _HEADER_FIELDS)
    _check_logo_or_title(raw, path)
    return _sparse(raw, _HEADER_FIELDS, path)


def validate_site_footer(value, path: str = "footer") -> dict:
    return _sparse(_object(value, path, _FOOTER_FIELDS), _FOOTER_FIELDS, path)


def validate_version_header(value, path: str = "header") -> dict:
    """Dense template-version header. ``nav_style`` is a deprecated alias for ``layout``, used
    only when the raw input has no ``layout``; it is never stored."""
    raw = _object({} if value is None else value, path, (*_HEADER_FIELDS, "nav_style"))
    _check_logo_or_title(raw, path)
    out = {**HEADER_DEFAULTS, **_sparse({k: v for k, v in raw.items() if k != "nav_style"}, _HEADER_FIELDS, path)}
    if raw.get("nav_style") is not None:
        style = enum(*NAV_STYLES)(raw["nav_style"], f"{path}.nav_style")
        if raw.get("layout") is None:
            out["layout"] = NAV_STYLE_LAYOUTS[style]
    return out


def validate_version_footer(value, path: str = "footer") -> dict:
    raw = _object({} if value is None else value, path, _FOOTER_FIELDS)
    return {**FOOTER_DEFAULTS, **_sparse(raw, _FOOTER_FIELDS, path)}


def chrome_v2_version(header, footer) -> bool:
    """True when a stored version's raw header/footer has a key only post-T-43 code writes."""
    return any(isinstance(part, Mapping) and V2_VERSION_KEYS & set(part) for part in (header, footer))


def uses_chrome_v2(site: Mapping, template: Mapping, blocks: bool) -> bool:
    """§3.2 trigger: a site header/footer/nav attribute, or (blocks sites) a post-T-43 version."""
    if any(site.get(k) is not None for k in SITE_CHROME_KEYS):
        return True
    return blocks and bool((template or {}).get("chrome_v2_version"))


def _stored(validate, value, path) -> dict:
    """Stored data re-read at render: validated, or {} if it no longer validates (never fails)."""
    try:
        return validate(value, path) if isinstance(value, Mapping) else {}
    except DocValidationError:
        return {}


def effective_header(version_header, site_header) -> dict:
    """Defaults, then the pinned version (dense, alias applied), then the sparse site override."""
    version = _stored(validate_version_header, version_header, "header") if version_header else {}
    return {**HEADER_DEFAULTS, **version, **_stored(_sparse_stored(_HEADER_FIELDS), site_header, "header")}


def effective_footer(version_footer, site_footer) -> dict:
    """Like ``effective_header``, except ``social``: the site's own list, else ``[]`` (JIN-499).
    The version's ``social`` is dropped before the merge; it is preview-only sample data."""
    version = _stored(validate_version_footer, version_footer, "footer") if version_footer else {}
    version.pop("social", None)
    return {**FOOTER_DEFAULTS, **version, **_stored(_sparse_stored(_FOOTER_FIELDS), site_footer, "footer")}


def _sparse_stored(fields):
    return lambda value, path: _sparse(_object(value, path, fields), fields, path)


def settings_size(site: Mapping) -> int:
    """Serialized size of the site's style + header + footer + nav (§7: at most 32 KB)."""
    settings = {k: site[k] for k in SITE_SETTINGS_KEYS if site.get(k) is not None}
    return len(json.dumps(settings, separators=(",", ":"), ensure_ascii=False, default=str).encode())


def _resolve(item: Mapping, rctx: RenderContext) -> ChromeLink | None:
    lk = item.get("link")
    label = (item.get("label") or "").strip()
    if not label or not isinstance(lk, Mapping) or (lk.get("kind") == "gallery" and not rctx.gallery):
        return None
    href = resolve_href(lk, rctx)
    return ChromeLink(label, href, bool(lk.get("new_tab"))) if href else None


def build_chrome(site: Mapping, template: Mapping, *, blocks: bool, rctx: RenderContext, pages: list) -> Chrome:
    """Render-ready chrome v2 for one site: effective header/footer with every link resolved
    against the snapshot (unresolvable links are omitted) and the site menu (``site.nav``, or
    today's auto-nav when it is absent). ``rctx.gallery`` gates every gallery link (SEC-08)."""
    template = template or {}
    header = effective_header(template.get("header") if blocks else None, site.get("header"))
    footer = effective_footer(template.get("footer") if blocks else None, site.get("footer"))

    def links(items):
        return tuple(x for x in (_resolve(i, rctx) for i in items) if x)

    columns = tuple((c["heading"], links(c["links"])) for c in footer["columns"])
    return Chrome(
        header=header,
        footer_layout=footer["layout"],
        footer_text=footer["text"],
        footer_links=links(footer["links"]),
        footer_columns=tuple(c for c in columns if c[0] or c[1]),
        footer_social=tuple((s["network"], s["url"]) for s in footer["social"]),
        show_copyright=footer["show_copyright"],
        nav=visible_links(menu_entries(stored_nav(site.get("nav")), rctx, pages)),
    )


def pinned_chrome(version: dict | None) -> dict:
    """The pinned version's raw header/footer for the snapshot template, plus the §3.2 trigger
    computed from that raw stored data (ADR-0004 §3.1). Blocks sites only (caller)."""
    header, footer = (version or {}).get("header"), (version or {}).get("footer")
    return {
        "header": dict(header) if isinstance(header, dict) else {},
        "footer": dict(footer) if isinstance(footer, dict) else {},
        "chrome_v2_version": chrome_v2_version(header, footer),
    }
