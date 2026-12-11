"""Page manager core (T-56): page order, the home pointer and per-page SEO. Pure: no boto3, env or clock.

Site attributes (stored on the site row, written by the site PUT):

- ``page_order``: stored page paths, listed pages first in that order; pages not listed follow in the
  snapshot (sort key) order, so a site without it renders exactly as before and a new page lands last.
  Unknown paths (deleted pages, drafts on live) are skipped.
- ``home_page``: the stored path of the page served at ``/``. No page is renamed: the page stays at
  ``/{path}/`` as well, and ``home`` links (``/``) follow the pointer with no rewrite. Absent, or naming a
  page missing from the snapshot, ``/`` is what it was before (the ``_home`` doc on blocks sites, else
  the index).

A blocks site's reserved ``_home`` page has no public path of its own. When it stops being home it
gets ``public_path`` (on the page row): a slug from its title, unique against the site's other page
paths, assigned once and never recomputed, so ``page`` links to it keep resolving. ``_home`` stays the
row's key, so no page path ever changes and nothing in ``site.nav`` / ``site.footer`` needs rewriting
(ADR-0004 §4).

Page ``seo`` (optional): ``{title?, description?, image?: {media_id}, noindex?}``. Rendered in ``<head>``
by the template layer (``TemplateRenderer.html_head``); a page without it keeps today's ``<head>``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from blocks import DocValidationError, RenderContext
from blocks.core import _PATH_RE, BIDI_C1_RE, media, media_src
from reserved_slugs import HOME_PAGE_PATH, RESERVED_PAGE_PATHS

MAX_PAGE_ORDER = 500
SEO_TITLE_MAX = 70
SEO_DESCRIPTION_MAX = 200
SEO_KEYS = ("title", "description", "image", "noindex")
PUBLIC_SLUG_MAX = 60
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _fail(path: str, message: str):
    raise DocValidationError(path, message)


# --- validation (site PUT, page POST/PUT) ----------------------------------------------------

def validate_page_order(value, page_paths) -> list[str]:
    """A list of existing stored page paths, each at most once (DocValidationError otherwise)."""
    if not isinstance(value, list):
        _fail("page_order", "must be a list")
    if len(value) > MAX_PAGE_ORDER:
        _fail("page_order", f"more than {MAX_PAGE_ORDER} items")
    seen: set[str] = set()
    for i, path in enumerate(value):
        where = f"page_order[{i}]"
        if not isinstance(path, str):
            _fail(where, "must be a string")
        if path not in page_paths:
            _fail(where, "unknown page")
        if path in seen:
            _fail(where, "listed twice")
        seen.add(path)
    return list(value)


def validate_home_page(value, page_paths) -> str | None:
    """An existing stored page path, or None (no pointer). ``_home`` is home by default, so choosing it
    clears the pointer."""
    if value is None:
        return None
    if not isinstance(value, str):
        _fail("home_page", "must be a string")
    if value not in page_paths:
        _fail("home_page", "unknown page")
    return None if value == HOME_PAGE_PATH else value


def _seo_text(value, path: str, max_len: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        _fail(path, "must be a string")
    if _CONTROL_RE.search(value):
        _fail(path, "must not contain control characters")
    text = " ".join(value.split())
    if BIDI_C1_RE.search(text):  # after collapsing: U+0085 is a C1 control but also whitespace (T-59a F-6)
        _fail(path, "must not contain control characters")
    if len(text) > max_len:
        _fail(path, f"longer than {max_len} characters")
    return text


def validate_seo(value, media_ids) -> dict | None:
    """Normalized page ``seo``, or None when nothing is set (the attribute is then removed).

    Title and description are single-line text (spaces collapsed, control characters rejected) of at
    most 70 and 200 characters. ``image`` goes through ``core.media`` and must be one of the site's media
    ids. ``noindex: false`` and empty strings are dropped."""
    if value is None:
        return None
    if not isinstance(value, Mapping):
        _fail("seo", "must be an object")
    for key in value:
        if key not in SEO_KEYS:
            _fail(f"seo.{key}", "unknown field")
    out: dict = {}
    for key, cap in (("title", SEO_TITLE_MAX), ("description", SEO_DESCRIPTION_MAX)):
        text = _seo_text(value.get(key), f"seo.{key}", cap)
        if text:
            out[key] = text
    image = media(value.get("image"), "seo.image")
    if image is not None:
        if image["media_id"] not in media_ids:
            _fail("seo.image.media_id", "unknown media")
        out["image"] = image
    noindex = value.get("noindex")
    if noindex is not None and not isinstance(noindex, bool):
        _fail("seo.noindex", "must be a boolean")
    if noindex:
        out["noindex"] = True
    return out or None


# --- demoted _home slug ----------------------------------------------------------------------

def public_slug(title: str, taken) -> str:
    """A page slug from ``title`` (``[a-z0-9-]``, at most 60 characters, "home" if nothing is left) that
    is not in ``taken`` and not a reserved page path: ``-2``, ``-3``... is appended on a clash."""
    base = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:PUBLIC_SLUG_MAX].strip("-") or "home"
    slug, n = base, 1
    while slug in taken or slug in RESERVED_PAGE_PATHS:
        n += 1
        suffix = f"-{n}"
        slug = base[:PUBLIC_SLUG_MAX - len(suffix)].rstrip("-") + suffix
    return slug


def public_page_paths(rows) -> set[str]:
    """Stored page paths plus a demoted ``_home``'s ``public_path``: the paths own-host links may
    normalize to (``normalize_own_links``) when docs, nav or footer are saved."""
    return {p.get("path") for p in rows} | {p["public_path"] for p in rows if isinstance(p.get("public_path"), str)}


def usable_public_path(value, other_paths) -> str:
    """``value`` if a demoted ``_home`` can be served there now, else "" (render-time guard)."""
    ok = (isinstance(value, str) and _PATH_RE.match(value) and value not in RESERVED_PAGE_PATHS
          and value not in other_paths)
    return value if ok else ""


# --- render ----------------------------------------------------------------------------------

def arrange_pages(rows, site: Mapping | None, use_blocks: bool) -> tuple[dict | None, list[dict]]:
    """(home page or None, public pages in page order) for compile_site and chrome_preview.

    Public pages carry their URL path in ``path``; a demoted ``_home`` is served at its
    ``public_path`` and keeps ``stored_path: "_home"``. With no ``page_order``, no ``home_page`` and no
    ``public_path`` this is exactly the earlier logic: snapshot order, and on blocks sites ``_home``
    becomes ``/`` and is left out of the pages."""
    site = site or {}
    pages = []
    for p in rows:
        path = (p.get("path") or "").strip().strip("/")
        if path:
            pages.append({**p, "path": path})
    by_path = {p["path"]: p for p in pages}

    home = None
    if use_blocks and HOME_PAGE_PATH in by_path:
        others = set(by_path) - {HOME_PAGE_PATH}
        kept = []
        for p in pages:
            if p["path"] != HOME_PAGE_PATH:
                kept.append(p)
                continue
            home = p
            slug = usable_public_path(p.get("public_path"), others)
            if slug:  # demoted (or re-promoted) _home: public at its slug, in its snapshot position
                home = {**p, "path": slug, "stored_path": HOME_PAGE_PATH}
                kept.append(home)
        pages = kept
    pointer = site.get("home_page")
    if isinstance(pointer, str) and pointer in by_path and pointer != HOME_PAGE_PATH:
        home = next(p for p in pages if p["path"] == pointer)

    order = site.get("page_order")
    if isinstance(order, list) and order:
        rank = {path: i for i, path in enumerate(order) if isinstance(path, str)}
        pages.sort(key=lambda p: rank.get(p.get("stored_path", p["path"]), len(rank)))  # stable
    return home, pages


def absolute_url(url: str, base_url: str) -> str:
    """``url`` as an absolute https URL on ``base_url`` (the site's canonical origin) when relative."""
    if not url or url.startswith(("https://", "http://")):
        return url or ""
    if url.startswith("//"):
        return f"https:{url}"
    return f"{base_url.rstrip('/')}/{url.lstrip('/')}"


def resolve_seo(seo, rctx: RenderContext, base_url: str, page_href: str, fallback_image: str = "") -> dict | None:
    """Render-ready SEO for one URL: ``{title, description, image, url, noindex}`` with absolute
    ``image`` and ``url``. The image is the SEO image resolved against the snapshot's media, else
    ``fallback_image`` (the logo that page already uses as ``og:image``), else "". None when the page
    has no ``seo``, so its ``<head>`` is unchanged."""
    if not isinstance(seo, Mapping) or not seo:
        return None
    image, _ = media_src(seo.get("image"), rctx)
    image = image or fallback_image

    def text(key: str) -> str:
        value = seo.get(key)
        return value if isinstance(value, str) else ""

    return {
        "title": text("title"),
        "description": text("description"),
        "image": absolute_url(image, base_url),
        "url": absolute_url(page_href, base_url),
        "noindex": seo.get("noindex") is True,
    }


def is_noindex(page: Mapping | None) -> bool:
    seo = (page or {}).get("seo")
    return isinstance(seo, Mapping) and seo.get("noindex") is True
