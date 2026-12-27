"""
SiteCompiler — pure static-site compilation (docs/SPEC.md §3 Module 4).

compile_site(snapshot, mode) turns a SiteSnapshot into a CompiledSiteBundle of
UTF-8 files. No boto3, no I/O, no clock or env reads: identical snapshots yield
identical bundles.
The one side effect is the JIN-561 publish guard's warning log line when an emitted
file still held a presigned S3 URL (stripped, never a failure).

- live:  internal links are root-relative (/, /blog/, /posts/{slug}/, /events/, /gallery/),
         plus style.css, 404.html, sitemap.xml, robots.txt.
- draft: links are prefixed with /preview, CSS is inlined (draft assets need the
         preview token), and a small script propagates ?token= to /preview links.
Rich-text bodies are sanitized by the template renderers (Bug #8 stored XSS).

snapshot.template may carry ``base_renderer`` and ``tokens`` (from the site's pinned template
version, loaded by publish_handler); tokens become --template-* CSS for block-editor sites only.
A ``tokens_schema: 2`` version (T-47, ADR-0004 §1.5) adds style.css item 4 (templates.tokens_v2).
It may also carry the version's raw ``header``/``footer`` and ``chrome_v2_version`` (T-43).

Chrome v2 (ADR-0004 §3.2) is used when the site has a ``header``/``footer``/``nav`` attribute, or
(blocks sites) when the pinned version was written by post-T-43 code. Otherwise every page keeps
today's header/footer markup byte for byte and style.css gets no chrome CSS.

snapshot.site may carry ``style`` (ADR-0004 §1): appended to style.css for any editor, and it switches
off the legacy branding colours/font. A site without ``style`` compiles exactly as before.

Block docs (ADR-0003): only when site.editor == "blocks" are page `doc`s rendered through
blocks.render_doc (and a reserved `_home` doc becomes index.html). Otherwise `doc` is ignored and
every page compiles as a one-block legacy RichText doc, byte-identical to the pre-blocks output.

Page manager (T-56, page_manager.py): site ``page_order`` orders the pages (auto-nav, ``auto_add``, the
index list, the sitemap); site ``home_page`` names the page rendered as index.html (it stays at its own
path too, with ``<link rel="canonical">`` to ``/`` there); a demoted ``_home`` is served at its
``public_path``. Page ``seo`` switches that page's
``<head>`` to the SEO head, with absolute URLs on the canonical origin ``https://{slug}.{base_domain}``
(the sitemap's). Sites and pages without them compile exactly as before.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field, replace
from typing import Literal

from blocks import DocValidationError, RenderContext, legacy_doc, load_doc, render_doc
from blocks.core import gallery_media, rows_text_safe
from media_urls import count_presigned_urls, strip_presigned_urls
from fonts.catalog import font_face_css, font_files, site_font_base, used_font_keys
from site_chrome import build_chrome, uses_chrome_v2
from page_manager import arrange_pages, is_noindex, resolve_seo
from reserved_slugs import HOME_PAGE_PATH
from site_nav import menu_entries, stored_nav
from templates import get_renderer
from templates.base_layout import escape_html, media_url, nav_links
from templates.chrome import render_footer, render_header
from templates.site_style import (
    clean_style, derived_colors_css, effective_colors, section_fonts_css, site_style_block, wants_derived_colors,
)
from templates.tokens_v2 import item3_tokens, schema2_token_css

logger = logging.getLogger(__name__)

LIVE_BASE_PATH = ""
DRAFT_BASE_PATH = "/preview"
DEFAULT_TEMPLATE = "business-generic"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}

# Platform script (not user content): carries ?token= across /preview navigation.
_DRAFT_TOKEN_SCRIPT = """<script>
(function(){var t=new URLSearchParams(location.search).get("token");if(t){document.querySelectorAll("a[href]").forEach(function(a){try{var u=new URL(a.href,location.origin);if(u.origin===location.origin&&u.pathname.startsWith("/preview")){u.searchParams.set("token",t);a.href=u.pathname+u.search}}catch(e){}})}})();
</script>
"""


@dataclass(frozen=True)
class SiteSnapshot:
    tenant_slug: str
    site_id: str
    site: dict
    template: dict
    pages: list[dict]
    posts: list[dict]
    events: list[dict]
    media: list[dict]
    # Inputs the handler resolves outside the pure core (clock / env):
    generated_at: str = ""          # ISO timestamp; drives footer year + manifest
    media_base: str = "/media/"     # CLOUDFRONT_MEDIA_URL
    base_domain: str = "echo9.net"  # first of DOMAINS, for sitemap/robots
    gallery: bool = True            # media_gallery module (PRO); media stays usable in blocks/branding


@dataclass(frozen=True)
class CompiledSiteBundle:
    files: dict[str, bytes]        # relative path (e.g. "index.html", "blog/index.html") -> UTF-8 bytes
    content_types: dict[str, str]  # relative path -> MIME type
    manifest: dict = field(default_factory=dict)
    # Catalogue woff2 files the @font-face rules reference (ADR-0004 §2.3). The publisher copies
    # them to {tenant}/_fonts/{version}/ in the media bucket; never part of the manifest.
    font_files: tuple[str, ...] = ()


def content_type_for(path: str) -> str:
    for ext, ctype in CONTENT_TYPES.items():
        if path.endswith(ext):
            return ctype
    return "application/octet-stream"


def renderer_slug(template: dict | None) -> str:
    """Slug of the Python renderer a site on ``template`` (a head row) compiles with.

    base_renderer (T-32a) names the renderer explicitly. forked_from stays as a fallback for
    pre-T-32a tenant fork rows (forks were dropped, their data was not deleted). An unknown name
    falls back to DEFAULT_TEMPLATE."""
    t = template or {}
    slug = (t.get("base_renderer") or t.get("forked_from") or t.get("slug") or "").strip().lower()
    return slug if get_renderer(slug) is not None else DEFAULT_TEMPLATE


def _renderer_for(template: dict):
    slug = renderer_slug(template)
    renderer = get_renderer(slug)
    if renderer is None:
        raise ValueError(f"No renderer for template: {slug}")
    return renderer


def _sitemap(base_url: str, pages: list, posts: list, has_events: bool, has_media: bool, home: bool = True) -> str:
    urls = [base_url + "/"] if home else []
    urls += [f"{base_url}/{p['path']}/" for p in pages]
    if posts:
        urls.append(f"{base_url}/blog/")
        urls += [f"{base_url}/posts/{p['slug']}/" for p in posts]
    if has_events:
        urls.append(f"{base_url}/events/")
    if has_media:
        urls.append(f"{base_url}/gallery/")
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    lines += [f"  <url><loc>{escape_html(u)}</loc></url>" for u in urls]
    lines.append("</urlset>")
    return "\n".join(lines)


def _page_doc(page: dict) -> dict | None:
    """The page's parsed block doc, or None (no doc / unparseable / over the size cap)."""
    if not page.get("doc"):
        return None
    try:
        return load_doc(page["doc"])
    except DocValidationError:
        return None


# CSS modules whose rules read the derived colours (--brand-tint, --brand-on-primary,
# --brand-primary-ink); derived_colors_css is emitted whenever one is used (ADR-0004 §1.2).
DERIVED_COLOR_MODULES = frozenset({"sections", "chrome", "cta-variants", "features", "pricing", "stats",
                                   "team", "button-group", "card-grid", "banner"})


def _derived_colors(snapshot: SiteSnapshot, renderer, tokens, css_features: set) -> str:
    """style.css item 7 (ADR-0004 §5.4): ``derived_colors_css`` of the site's effective colours, when
    a used CSS module reads them (``css_features & DERIVED_COLOR_MODULES``) or ``site.style`` does
    (``wants_derived_colors``). Otherwise "", so output is unchanged for every existing site.

    Effective colours: site style, else legacy branding (8-digit hex loses its alpha), then the
    pinned version's tokens, then ``renderer.DEFAULT_COLORS``.
    """
    site = snapshot.site or {}
    style = clean_style(site.get("style"))
    if not (css_features & DERIVED_COLOR_MODULES or wants_derived_colors(style)):
        return ""
    branding = site.get("branding") if isinstance(site.get("branding"), dict) else None
    return derived_colors_css(effective_colors(style, branding, tokens, renderer.DEFAULT_COLORS))


def _version_css_link(pages_html: dict[str, str], css: str) -> dict[str, str]:
    """Sites with any of §5.4 slots 4 and 6-9 (schema-2 token CSS, catalogue fonts, derived colours,
    site style, section fonts) link
    ``style.css?v=<12-hex>`` (sha256 of the stylesheet). style.css keeps its path while its content
    changes when the owner picks fonts or colours, so returning visitors must fetch a new URL.
    Sites using none of them keep the plain link (golden corpus).

    The href cannot be passed into the renderer: style.css includes the CSS modules collected
    while the pages render (``css_features``), so its hash is only known afterwards. The swap
    is therefore a string replace, and it fails loudly if a page lacks the plain link (changed
    link markup) instead of silently leaving an unversioned stylesheet.
    """
    plain = f'<link rel="stylesheet" href="{LIVE_BASE_PATH}/style.css">'
    version = hashlib.sha256(css.encode("utf-8")).hexdigest()[:12]
    versioned = f'<link rel="stylesheet" href="{LIVE_BASE_PATH}/style.css?v={version}">'
    out = {}
    for path, html in pages_html.items():
        if plain not in html:
            raise RuntimeError(f"{path}: stylesheet link not found; cannot version style.css")
        out[path] = html.replace(plain, versioned, 1)
    return out


def _meta_description(doc: dict | None) -> str:
    props = ((doc or {}).get("root") or {}).get("props")
    value = props.get("meta_description") if isinstance(props, dict) else ""
    return value if isinstance(value, str) else ""


def compile_site(snapshot: SiteSnapshot, mode: Literal["live", "draft"] = "live") -> CompiledSiteBundle:
    if mode not in ("live", "draft"):
        raise ValueError(f"mode must be 'live' or 'draft', got {mode!r}")
    # T-59a F-4: a stored non-string title/caption/body/... renders as "". Legacy template code reads
    # these rows directly (not through RenderContext), so guard the snapshot itself.
    snapshot = replace(snapshot, pages=rows_text_safe(snapshot.pages), posts=rows_text_safe(snapshot.posts),
                       events=rows_text_safe(snapshot.events), media=rows_text_safe(snapshot.media))
    live = mode == "live"
    base_path = LIVE_BASE_PATH if live else DRAFT_BASE_PATH

    renderer = _renderer_for(snapshot.template)
    renderer.footer_year = (snapshot.generated_at or "")[:4]

    site = snapshot.site or {}
    site_name = site.get("name") or "Site"
    branding = site.get("branding") if isinstance(site.get("branding"), dict) else {}
    # Site style (ADR-0004 §1.4): when present it is the single source of colours and fonts, so the
    # renderer gets only the logo from branding and branding_styles() emits nothing.
    style = site.get("style") if isinstance(site.get("style"), dict) else None
    if style is not None:
        branding = {"logo_s3_key": branding["logo_s3_key"]} if branding.get("logo_s3_key") else {}
    media_base = snapshot.media_base
    tenant, site_id = snapshot.tenant_slug, snapshot.site_id

    posts = [{**p, "slug": (p.get("slug") or "").strip()} for p in snapshot.posts if (p.get("slug") or "").strip()]
    events = list(snapshot.events)
    media = list(snapshot.media)
    shown = gallery_media(media)  # JIN-550: rows with in_gallery: false stay out of /gallery/
    has_gallery = bool(shown) and snapshot.gallery  # SEC-08

    use_blocks = site.get("editor") == "blocks"
    # Template tokens (pinned version, resolved by the caller) apply to block-editor sites only:
    # legacy sites stay byte-identical.
    tokens = (snapshot.template or {}).get("tokens") if use_blocks else None
    # T-56: page order, the home pointer and a demoted _home's public path. Without them: snapshot
    # order, and on blocks sites the _home doc is / and not a page (byte-identical).
    home, pages = arrange_pages(snapshot.pages, site, use_blocks)
    site_slug = (site.get("slug") or "").strip() or "site"
    base_url = f"https://{site_slug}.{snapshot.base_domain}"  # canonical origin (sitemap, SEO URLs)
    rctx = RenderContext.build(
        base_path=base_path, media_base=media_base, tenant_slug=tenant, site_id=site_id,
        media=media, pages=pages, posts=posts, events=events, tokens=tokens, gallery=has_gallery,
    )

    nav = nav_links(pages, bool(posts), bool(events), has_gallery, base_path=base_path)
    chrome = None
    if uses_chrome_v2(site, snapshot.template or {}, use_blocks):
        chrome = build_chrome(site, snapshot.template or {}, blocks=use_blocks, rctx=rctx, pages=pages)

    def at(href: str = ""):
        """The chrome for one page (aria-current on its nav item); None on legacy chrome."""
        return replace(chrome, current_href=href) if chrome else None

    pages_html: dict[str, str] = {}
    css_features: set[str] = set()  # CSS modules used anywhere on the site (ADR-0004 §5.4)
    # (role, key) of every section.heading_font / body_font rendered on the site (T-62): loaded as
    # fonts (§2.4) and styled by section_fonts_css (§5.4 slot 9). Draft compiles walk draft docs.
    section_fonts: set[tuple[str, str]] = set()

    meta_image = media_url(branding.get("logo_s3_key", ""), media_base) if branding.get("logo_s3_key") else ""
    pointer_home = home is not None and home.get("stored_path", home["path"]) != HOME_PAGE_PATH
    home_doc = _page_doc(home) if home and (use_blocks or not pointer_home) else None
    if not (home_doc or pointer_home):
        home = None  # / is the index (an unparseable _home doc falls back, as before)
    if home is not None:
        # The _home doc (only when it parses, as before), or the page home_page names (T-56), which
        # renders like that page does: its doc on blocks sites, else its rich-text body.
        main_html = render_doc(home_doc or legacy_doc(home.get("body", "")), rctx, css_features=css_features,
                               section_fonts=section_fonts)
        pages_html["index.html"] = renderer.render_home(
            site_name, main_html, branding, media_base, nav, base_path=base_path,
            meta_description=_meta_description(home_doc) or site_name, meta_image=meta_image,
            chrome=at(f"{base_path}/"), seo=resolve_seo(home.get("seo"), rctx, base_url, "/", meta_image),
        )
    else:
        pages_html["index.html"] = renderer.render_index(
            site_name, pages, posts, events, branding, media_base, has_gallery, base_path=base_path,
            meta_description=site_name, meta_image=meta_image, chrome=at(f"{base_path}/"),
        )
    for p in pages:
        doc = _page_doc(p) if use_blocks else None
        pages_html[f"{p['path']}/index.html"] = renderer.render_page(
            p["path"], p.get("title", ""), p.get("body", ""), site_name, branding, media_base, nav,
            tenant, site_id, base_path=base_path, meta_description=_meta_description(doc),
            main_html=render_doc(doc or legacy_doc(p.get("body", "")), rctx, css_features=css_features,
                                 section_fonts=section_fonts),
            chrome=at(f"{base_path}/{p['path']}/"), seo=resolve_seo(p.get("seo"), rctx, base_url, f"/{p['path']}/"),
            # The home page is also served at its own path: that copy names / as canonical (T-56).
            canonical=f"{base_url}/" if home is not None and p["path"] == home["path"] else "",
        )
    if posts:
        pages_html["blog/index.html"] = renderer.render_blog_index(
            site_name, posts, branding, media_base, nav, base_path=base_path, chrome=at(f"{base_path}/blog/"),
        )
    for post in posts:
        pages_html[f"posts/{post['slug']}/index.html"] = renderer.render_post_detail(
            post, site_name, branding, media_base, nav, tenant, site_id, base_path=base_path,
            chrome=at(f"{base_path}/posts/{post['slug']}/"),
        )
    if events:
        pages_html["events/index.html"] = renderer.render_events(
            site_name, events, branding, media_base, nav, base_path=base_path, chrome=at(f"{base_path}/events/"),
        )
    if has_gallery:
        pages_html["gallery/index.html"] = renderer.render_gallery(
            site_name, shown, branding, media_base, nav, base_path=base_path, chrome=at(f"{base_path}/gallery/"),
        )
    pages_html["404.html"] = renderer.render_404(site_name, branding, media_base, nav, base_path=base_path,
                                                 chrome=at())

    # Fonts (ADR-0004 §2.4): only catalogue web fonts the site uses get @font-face: site style /
    # schema-2 tokens, plus section fonts (T-62) from the docs just rendered. Legacy free-text
    # branding.font_family and pre-schema-2 font tokens are never loaded; system stacks add nothing.
    template = snapshot.template or {}
    font_keys = used_font_keys(
        site.get("style"), tokens, template.get("tokens_schema") if use_blocks else None, section_fonts,
    )
    font_faces = font_face_css(font_keys, site_font_base(tenant))
    section_css = section_fonts_css([k for role, k in section_fonts if role == "heading"],
                                    [k for role, k in section_fonts if role == "body"])

    text_files: dict[str, str] = {}
    if chrome:
        css_features.add("chrome")
    # T-60d (K3, K9, and K4's visually-hidden h1): only behind the ADR-0004 opt-in triggers, so a site
    # that has not opted in stays byte-identical. Legacy chrome already has its <h1 class="site-title">.
    if style is not None or chrome or "sections" in css_features:
        css_features.add("a11y")
    # Schema-2 tokens (ADR-0004 §1.5, T-47): catalogue-key font tokens leave item 3 for item 4,
    # which also carries the token-driven rule sets and the renderer's tokens_v2_css().
    tokens_schema = template.get("tokens_schema") if use_blocks else None
    tokens3 = item3_tokens(tokens, tokens_schema)
    token_css = schema2_token_css(renderer, tokens, tokens_schema, site.get("style"),
                                  site.get("branding")) if use_blocks else ""
    derived = _derived_colors(snapshot, renderer, tokens, css_features)
    style_css = site_style_block(renderer, style, tokens3)
    css = renderer.render_site_css(
        blocks=use_blocks, tokens=tokens3, token_css=token_css, css_features=css_features,
        font_faces=font_faces, derived_colors_css=derived, site_style_css=style_css,
        section_fonts_css=section_css,
    )
    if live:
        text_files["style.css"] = css
        if token_css or font_faces or derived or style_css or section_css:  # §5.4 slots 4, 6-9
            pages_html = _version_css_link(pages_html, css)
        text_files.update(pages_html)
        # noindex pages (T-56) are left out of the sitemap; so is / when the home page is noindex.
        text_files["sitemap.xml"] = _sitemap(base_url, [p for p in pages if not is_noindex(p)], posts,
                                             bool(events), has_gallery, home=not is_noindex(home))
        text_files["robots.txt"] = f"User-agent: *\nAllow: /\nSitemap: {base_url}/sitemap.xml\n"
    else:
        # /preview/style.css can't load without a token, so inline it; append token script.
        css_link = f'<link rel="stylesheet" href="{DRAFT_BASE_PATH}/style.css">'
        style_block = f"<style>\n{css}\n</style>"
        for path, html in pages_html.items():
            html = html.replace(css_link, style_block, 1)
            i = html.rfind("</body>")
            text_files[path] = html[:i] + _DRAFT_TOKEN_SCRIPT + html[i:]

    text_files = _guard_presigned(text_files, tenant, site_id, media_base)
    files = {path: text.encode("utf-8") for path, text in text_files.items()}
    manifest = {
        "mode": mode,
        "generated_at": snapshot.generated_at,
        "files": [
            {"path": path, "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)}
            for path, body in files.items()
        ],
    }
    return CompiledSiteBundle(
        files=files,
        content_types={path: content_type_for(path) for path in files},
        manifest=manifest,
        font_files=font_files(font_keys),
    )


def _guard_presigned(text_files: dict[str, str], tenant: str, site_id: str, media_base: str) -> dict[str, str]:
    """Publish guard (JIN-561): no emitted file may carry a presigned S3 URL. The render paths already
    strip rich text; this covers everything else (meta descriptions, link props, plain-text fields).
    A URL-shaped token whose query names a signing parameter is made stable (own-site media) or
    loses its query, and a warning names the file and count (never the URL). Never fails the publish."""
    out = {}
    for path, text in text_files.items():
        found = count_presigned_urls(text)
        if found:
            logger.warning("presigned_url_stripped tenant=%s site=%s file=%s count=%d", tenant, site_id, path, found)
            text = strip_presigned_urls(text, tenant, site_id, media_base)
        out[path] = text
    return out


def chrome_preview(snapshot: SiteSnapshot) -> dict:
    """Chrome v2 header/footer for the editor canvas (POST .../chrome-preview, ADR-0004 §3.2):
    the same effective config, link resolution and markup as compile_site, with live links. Pure.

    ``nav`` lists every menu entry: the listed items in request order (index-aligned with
    ``site.nav.items`` and their ``children``, hidden and unresolved ones included, so the editor can
    flag "Page deleted"), then the entries ``auto_add`` contributes (``source: "auto"``)."""
    site = snapshot.site or {}
    site_name = site.get("name") or "Site"
    branding = site.get("branding") if isinstance(site.get("branding"), dict) else {}
    use_blocks = site.get("editor") == "blocks"
    _, pages = arrange_pages(snapshot.pages, site, use_blocks)  # T-56: the menu follows page order
    posts = [{**p, "slug": (p.get("slug") or "").strip()} for p in snapshot.posts if (p.get("slug") or "").strip()]
    rctx = RenderContext.build(
        base_path=LIVE_BASE_PATH, media_base=snapshot.media_base, tenant_slug=snapshot.tenant_slug,
        site_id=snapshot.site_id, media=snapshot.media, pages=pages, posts=posts, events=snapshot.events,
        gallery=bool(gallery_media(snapshot.media)) and snapshot.gallery,  # same rule as compile_site
    )
    chrome = build_chrome(site, snapshot.template or {}, blocks=use_blocks, rctx=rctx, pages=pages)
    logo_key = branding.get("logo_s3_key")
    logo_url = media_url(logo_key, snapshot.media_base) if logo_key else ""
    return {
        "header_html": render_header(chrome, site_name, logo_url, LIVE_BASE_PATH),
        "footer_html": render_footer(chrome, site_name, (snapshot.generated_at or "")[:4]),
        "nav": [e.preview() for e in menu_entries(stored_nav(site.get("nav")), rctx, pages)],
    }
