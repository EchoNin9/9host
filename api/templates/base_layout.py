"""
Base layout and TemplateRenderer (Task 1.112).

Shared HTML structure, branding injection, and utilities.
Template-specific layouts extend TemplateRenderer.
"""

import html
import re
from abc import ABC, abstractmethod

from html_sanitizer import sanitize_html
from media_urls import strip_presigned_urls

from .chrome import Chrome, render_footer, render_header
from .css_modules import CSS_MODULES


def escape_html(s: str) -> str:
    if not s:
        return ""
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def media_url(s3_key: str, media_base: str) -> str:
    """Build media URL: /media/{tenant}/{site}/{filename}."""
    if not s3_key:
        return ""
    base = (media_base or "/media").rstrip("/")
    return f"{base}/{s3_key}"


def rewrite_body_media_urls(body: str, tenant_slug: str, site_id: str, media_base: str) -> str:
    """Rewrite S3 URLs in body to /media/{tenant}/{site}/{filename}, then strip every presigned
    query (JIN-561, media_urls.strip_presigned_urls): a signed own-site URL, absolute or already
    relative, ends as the bare stable URL; any other signed URL loses its query. A non-signed query
    on an own-site URL is kept, as before. When ``media_base`` is not ``/media`` (an absolute
    CLOUDFRONT_MEDIA_URL), the stored stable form ``/media/{tenant}/{site}/...`` (what the save path
    writes) is mapped onto it too."""
    if not body or not isinstance(body, str):
        return body or ""
    pattern = re.compile(
        r"https?://[^\s\"'<>]*?/" + re.escape(f"{tenant_slug}/{site_id}/") + r"([^\s\"'<>?#]+)",
        re.IGNORECASE,
    )
    base = (media_base or "/media").rstrip("/")

    def repl(m: re.Match) -> str:
        return f"{base}/{tenant_slug}/{site_id}/{m.group(1)}"

    body = pattern.sub(repl, body)
    if base != "/media" and tenant_slug and site_id:
        # Only a URL that starts with /media/ (after a quote, =, (, comma, whitespace or the start):
        # never the tail of an absolute URL the line above produced.
        stored = re.compile(r"(?<![^\s\"'=(,])/media/" + re.escape(f"{tenant_slug}/{site_id}/"))
        body = stored.sub(lambda m: f"{base}/{tenant_slug}/{site_id}/", body)
    return strip_presigned_urls(body, tenant_slug, site_id, media_base)


# \Z, not $: "$" also matches before a final "\n" (T-59a F-5). [0-9], not \d: \d is any Unicode digit.
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}\Z")
# 1-100 characters; a quote opens a non-empty quoted name that must be closed (T-59a F-7).
_FONT_RE = re.compile(r"^(?=.{1,100}\Z)(?:[A-Za-z0-9 ,\-]|'[A-Za-z0-9 ,\-]+')+\Z")
_LENGTH_RE = re.compile(r"^[0-9]{1,2}(\.[0-9]{1,2})?(px|rem)\Z")

# Template tokens (ADR-0003 §5): key -> (pattern, CSS custom property). Validated on save
# (template_schema.validate_tokens) and again here before reaching <style>.
TEMPLATE_TOKENS: dict[str, tuple[re.Pattern, str]] = {
    "primary": (_COLOR_RE, "--template-primary"),
    "secondary": (_COLOR_RE, "--template-secondary"),
    "bg": (_COLOR_RE, "--template-bg"),
    "text": (_COLOR_RE, "--template-text"),
    "heading_font": (_FONT_RE, "--template-heading-font"),
    "body_font": (_FONT_RE, "--template-body-font"),
    "radius": (_LENGTH_RE, "--template-radius"),
    "spacing": (_LENGTH_RE, "--template-spacing"),
    # T-47 (ADR-0004 §1.5): schema-2 versions only. Appended last, so the output for every token set
    # stored before T-47 (none has ``accent``: validate_tokens rejected it) is unchanged.
    "accent": (_COLOR_RE, "--template-accent"),
    # T-60b: schema-2 versions only, appended after accent for the same reason. ``muted`` overrides
    # the renderer's --template-muted; ``on_primary`` is the button text colour on the template's
    # primary (templates.tokens_v2.ON_PRIMARY_TOKEN_RULE reads it).
    "muted": (_COLOR_RE, "--template-muted"),
    "on_primary": (_COLOR_RE, "--template-on-primary"),
}
# Tokens validate_tokens accepts only in a ``tokens_schema: 2`` version.
SCHEMA2_ONLY_TOKENS = frozenset({"accent", "muted", "on_primary"})

# Schema-2 helpers for TemplateRenderer.tokens_v2_css() (ADR-0004 §1.5). A site style value wins,
# then the version's token, then the renderer's own literal. ACCENT falls back to the site primary
# before the template accent, so a site that only sets ``primary`` recolours accents exactly as on
# a V0001 version, where those rules read the primary colour.
ACCENT = "var(--brand-accent, var(--brand-primary, var(--template-accent, var(--template-primary))))"


def _times(base: str, k: str) -> str:
    return base if k == "1" else f"calc({base} * {k})"


def radius_css(base: str, k: str = "1") -> str:
    """``k`` times the effective radius. ``base`` is the renderer's RADIUS_BASE (its V0002 token)."""
    return _times(f"var(--brand-radius, var(--template-radius, {base}))", k)


def space_css(k: str = "1") -> str:
    """``k`` times the effective spacing unit (1rem: every template's V0002 spacing token)."""
    return _times("var(--brand-space, var(--template-spacing, 1rem))", k)


def template_tokens_css(tokens: dict | None) -> str:
    """Template tokens as --template-* overrides (appended after the renderer's own :root).
    Site branding still wins: template CSS reads var(--brand-*, var(--template-*))."""
    if not isinstance(tokens, dict):
        return ""
    props = [f"  {prop}: {v};" for key, (pattern, prop) in TEMPLATE_TOKENS.items()
             if isinstance(v := tokens.get(key), str) and pattern.match(v)]
    if not props:
        return ""
    css = "\n/* Template tokens (ADR-0003 §5) */\n:root {\n" + "\n".join(props) + "\n}\n"
    if any(p.startswith("  --template-body-font") for p in props):
        css += "body { font-family: var(--brand-font, var(--template-body-font)); }\n"
    if any(p.startswith("  --template-heading-font") for p in props):
        css += "h1, h2, h3, h4 { font-family: var(--brand-font, var(--template-heading-font)); }\n"
    return css


def branding_styles(branding: dict) -> str:
    """Generate CSS custom properties from site.branding.

    Values are interpolated into <style>, where HTML escaping does not help, so only strictly
    matching colours (#hex) and font names are emitted; anything else falls back to the template default.
    """
    if not branding or not isinstance(branding, dict):
        return ""

    def ok(key: str, pattern: re.Pattern) -> str | None:
        v = branding.get(key)
        return v if isinstance(v, str) and pattern.match(v) else None

    parts = []
    for key, prop in (("primary_color", "--brand-primary"), ("secondary_color", "--brand-secondary")):
        if (v := ok(key, _COLOR_RE)):
            parts.append(f"  {prop}: {v};")
    if (v := ok("font_family", _FONT_RE)):
        parts.append(f"  --brand-font: {v}, sans-serif;")
    for key, prop in (("background_color", "--brand-bg"), ("text_color", "--brand-text")):
        if (v := ok(key, _COLOR_RE)):
            parts.append(f"  {prop}: {v};")
    if not parts:
        return ""
    return "<style>\n:root {\n" + "\n".join(parts) + "\n}\n</style>\n  "


def nav_links(pages: list, has_posts: bool, has_events: bool, has_media: bool = False, base_path: str = "") -> str:
    """Build nav links from pages + blog + events + gallery.

    base_path: URL prefix for internal links — "" (live: root-relative /, /blog/, ...)
    or "/preview" (draft).
    """
    base = base_path.rstrip("/")
    links = []
    for p in pages:
        path = (p.get("path") or "").strip().strip("/")
        if path:
            links.append(f'<li><a href="{base}/{escape_html(path)}/">{escape_html(p.get("title") or path)}</a></li>')
    if has_posts:
        links.append(f'<li><a href="{base}/blog/">Blog</a></li>')
    if has_events:
        links.append(f'<li><a href="{base}/events/">Events</a></li>')
    if has_media:
        links.append(f'<li><a href="{base}/gallery/">Gallery</a></li>')
    return "\n      ".join(links) if links else ""


def legacy_content_html(body: str, tenant_slug: str, site_id: str, media_base: str) -> str:
    """Legacy page body: media URLs rewritten, sanitized, in .content (the legacy RichText block)."""
    body_rewritten = (
        rewrite_body_media_urls(body, tenant_slug, site_id, media_base)
        if tenant_slug and site_id
        else strip_presigned_urls(body or "")
    )
    return f'<div class="content">{sanitize_html(body_rewritten)}</div>'


def blocks_css() -> str:
    """Shared default CSS for block markup (ADR-0003 §2); appended only for block-editor sites."""
    return """
/* Blocks (ADR-0003) */
.b-hero { padding: 3rem 1.5rem; margin-bottom: 2rem; text-align: center; }
.b-hero--left { text-align: left; }
.b-hero__image { display: block; max-width: 100%; height: auto; margin: 0 auto 1.5rem; border-radius: 8px; }
.b-hero--left .b-hero__image { margin-left: 0; }
.b-hero__heading { font-size: 2.25rem; font-weight: 700; margin: 0 0 0.75rem; }
.b-hero__subheading { font-size: 1.15rem; color: var(--template-muted, #6b7280); margin: 0 0 1.5rem; }
.b-button {
  display: inline-block;
  padding: 0.65rem 1.4rem;
  border-radius: 6px;
  background: var(--brand-primary, var(--template-primary, #2563eb));
  color: #fff;
  text-decoration: none;
  font-weight: 600;
}
.b-button:hover { opacity: 0.9; }
.b-richtext { margin-bottom: 1.5rem; }
.b-image { margin: 0 auto 1.5rem; }
.b-image img { display: block; max-width: 100%; height: auto; border-radius: 6px; }
.b-image--medium { max-width: 640px; }
.b-image--small { max-width: 320px; }
.b-image figcaption { font-size: 0.875rem; color: var(--template-muted, #6b7280); margin-top: 0.5rem; }
.b-gallery { display: grid; gap: 1rem; margin-bottom: 1.5rem; }
.b-gallery--2 { grid-template-columns: repeat(2, 1fr); }
.b-gallery--3 { grid-template-columns: repeat(3, 1fr); }
.b-gallery--4 { grid-template-columns: repeat(4, 1fr); }
.b-gallery figure { margin: 0; }
.b-gallery__img { display: block; width: 100%; height: auto; border-radius: 6px; }
.b-columns { display: grid; gap: 1.5rem; margin-bottom: 1.5rem; }
.b-columns--2 { grid-template-columns: repeat(2, 1fr); }
.b-columns--3 { grid-template-columns: repeat(3, 1fr); }
.b-cta { padding: 2rem 1.5rem; margin-bottom: 1.5rem; border-radius: 8px; text-align: center;
  background: rgba(0,0,0,0.04); }
.b-cta--secondary { background: transparent; border: 1px solid rgba(0,0,0,0.12); }
.b-cta__heading { font-size: 1.5rem; font-weight: 700; margin: 0 0 0.5rem; }
.b-cta__text { margin: 0 0 1.25rem; }
.b-divider { border: 0; border-top: 1px solid rgba(0,0,0,0.12); margin: 2rem 0; }
.b-spacer--sm { height: 1rem; }
.b-spacer--md { height: 2.5rem; }
.b-spacer--lg { height: 5rem; }
.b-postlist, .b-eventlist, .b-linklist { margin-bottom: 1.5rem; }
.b-postlist__heading, .b-eventlist__heading, .b-linklist__heading { font-size: 1.4rem; font-weight: 600; margin: 0 0 0.75rem; }
.b-postlist__list, .b-eventlist__list, .b-linklist ul { list-style: none; margin: 0; padding: 0; }
.b-postlist__list li, .b-eventlist__list li, .b-linklist li { padding: 0.5rem 0; border-bottom: 1px solid rgba(0,0,0,0.08); }
.b-postlist__excerpt { margin: 0.25rem 0 0; color: var(--template-muted, #6b7280); }
.b-eventlist__date, .b-eventlist__venue { color: var(--template-muted, #6b7280); }
.b-postlist a, .b-linklist a { color: var(--brand-primary, var(--template-primary, #2563eb)); }
.b-embed { position: relative; padding-top: 56.25%; margin-bottom: 1.5rem; }
.b-embed__frame { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; border-radius: 6px; }
@media (max-width: 768px) {
  .b-columns--2, .b-columns--3, .b-gallery--3, .b-gallery--4 { grid-template-columns: 1fr; }
  .b-hero__heading { font-size: 1.75rem; }
}
"""


# JIN-515: wide code wraps inside the content column instead of scrolling sideways. The sanitizer
# strips tabindex, so a scrolling <pre> could never take keyboard focus (axe
# scrollable-region-focusable, WCAG 2.1.1), and templates that don't style <pre> at all pushed the
# whole page wider than a phone. Owner-approved in-place change to every site's style.css.
CONTENT_PRE_WRAP_CSS = "\n.content pre { white-space: pre-wrap; overflow-wrap: anywhere; }\n"


def rich_text_content_css() -> str:
    """Shared CSS for rich text (TipTap) HTML output in .content blocks (Task 3.5)."""
    return """
/* Rich text content styles (Task 3.5) */
.content h1 { font-size: 1.75rem; font-weight: 700; margin: 1.5rem 0 0.75rem; }
.content h2 { font-size: 1.4rem; font-weight: 600; margin: 1.25rem 0 0.5rem; }
.content h3 { font-size: 1.15rem; font-weight: 600; margin: 1rem 0 0.5rem; }
.content ul { list-style: disc; margin-left: 1.5rem; margin-bottom: 1rem; }
.content ol { list-style: decimal; margin-left: 1.5rem; margin-bottom: 1rem; }
.content li { margin-bottom: 0.25rem; }
.content blockquote {
  border-left: 3px solid var(--brand-primary, var(--template-primary, #6b7280));
  padding-left: 1rem;
  margin: 1rem 0;
  color: var(--template-muted, #6b7280);
  font-style: italic;
}
.content pre {
  background: #1e1e2e;
  color: #cdd6f4;
  border-radius: 6px;
  padding: 1rem;
  overflow-x: auto;
  margin-bottom: 1rem;
  font-family: 'Courier New', monospace;
  font-size: 0.875rem;
  line-height: 1.5;
}
.content code {
  background: rgba(0,0,0,0.06);
  border-radius: 3px;
  padding: 0.125rem 0.375rem;
  font-family: 'Courier New', monospace;
  font-size: 0.875em;
}
.content pre code { background: none; padding: 0; border-radius: 0; }
.content a { color: var(--brand-primary, var(--template-primary, #2563eb)); text-decoration: underline; }
.content a:hover { opacity: 0.8; }
.content u { text-decoration: underline; }
"""


def _document(head: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
{head}
</head>
<body>
{body}
</body>
</html>"""


def _plain_text(html_fragment: str) -> str:
    """Tags stripped, entities decoded, whitespace collapsed (for meta descriptions)."""
    text = re.sub(r"<[^>]*>", " ", html_fragment or "")
    return " ".join(html.unescape(text).split())


def _list_or(items: str, empty: str) -> str:
    """Return items, or an empty-state line (kept out of f-string expressions: Python 3.11)."""
    return items or empty


def _page_title(text: str, chrome) -> str:
    """The page title: ``<h2>`` under legacy chrome's ``<h1 class="site-title">`` (frozen), ``<h1>`` on
    chrome v2, whose site title is a ``<span>`` (ADR-0004 §3.2; T-60d K4: one h1 per page)."""
    tag = "h2" if chrome is None else "h1"
    return f'<{tag} class="page-title">{escape_html(text)}</{tag}>'


_FIRST_HEADING_RE = re.compile(r"<h([1-6])\b[^>]*>")
_HERO_H2 = '<h2 class="b-hero__heading">'


def one_h1(main_html: str, site_name: str) -> str:
    """A chrome v2 home page's main content with exactly one leading ``<h1>`` (T-60d K4). Home pages have
    no page title, so the first heading becomes the h1 when it is a Hero heading (escaped text, so its
    ``</h2>`` is the next one); an authored leading ``<h1>`` is kept; otherwise a visually hidden h1
    with the site name comes first (``.visually-hidden``, ``a11y`` CSS module). Headings that follow
    keep their levels, so none is skipped."""
    m = _FIRST_HEADING_RE.search(main_html)
    if m and m.group(1) == "1":
        return main_html
    if m and m.group(0) == _HERO_H2:
        end = main_html.index("</h2>", m.end())
        return (main_html[:m.start()] + '<h1 class="b-hero__heading">' + main_html[m.end():end] + "</h1>"
                + main_html[end + len("</h2>"):])
    return f'<h1 class="visually-hidden">{escape_html(site_name)}</h1>\n    {main_html}'


class TemplateRenderer(ABC):
    """
    Base class for template-specific HTML/CSS rendering.
    Each template implements its own layout and theme (render_css).

    base_path is the URL prefix for every internal link: "" in live mode (root-relative
    /, /blog/, /posts/{slug}/, /events/, /gallery/) and "/preview" in draft mode.
    Rich-text bodies pass through sanitize_html(); all plain-text fields are escaped.
    Rendering is pure: the footer year comes from ``footer_year`` (set by the caller),
    never from the clock.
    """

    footer_year: str = ""
    # The renderer's own :root colours (ADR-0004 §1.2), mirrored from render_css(); a test keeps
    # them equal. Keys: primary, secondary, bg, text, surface, border, muted, heading.
    DEFAULT_COLORS: dict[str, str] = {}
    # The template's real design tokens (ADR-0004 §1.5, T-47): seeded as its V0002 (tokens_schema 2)
    # by scripts/seed_templates.py. Colours equal the render_css() :root literals; fonts are
    # catalogue keys; radius and spacing are the bases tokens_v2_css() scales from. Tests keep
    # them in step with render_css() and with the RADIUS_BASE below.
    DEFAULT_TOKENS: dict[str, str] = {}
    # The length tokens_v2_css() multiplies (radius_css): the V0002 radius token.
    RADIUS_BASE: str = "8px"
    # T-60b, T-60f (JIN-58 fix list K5, K6; JIN-125): the token values the contrast releases together
    # layer over the latest version's tokens, each as a new unpublished version (scripts/
    # seed_templates.py TOKEN_RELEASES, which freezes each release's own values), so the template
    # defaults reach WCAG AA. {} = nothing to fix. tests/test_template_contrast.py.
    CONTRAST_TOKENS: dict[str, str] = {}

    def html_head(
        self,
        title: str,
        site_name: str,
        branding: dict,
        media_base: str,
        base_path: str = "",
        meta_description: str = "",
        meta_image: str = "",
        seo: dict | None = None,
        canonical: str = "",
    ) -> str:
        """Generate <head> with meta, title, stylesheet link, branding overrides (Task 1.128 SEO).

        ``seo`` (T-56, ``page_manager.resolve_seo``) switches to the per-page SEO head; None keeps
        today's head byte for byte. ``canonical`` (T-56, an absolute URL) adds
        ``<link rel="canonical">`` before the stylesheet link; "" adds nothing."""
        styles = branding_styles(branding)
        css_link = f'  <link rel="stylesheet" href="{base_path.rstrip("/")}/style.css">'
        if canonical:
            css_link = f'  <link rel="canonical" href="{escape_html(canonical)}">\n{css_link}'
        if seo is not None:
            return self._seo_head(seo, title, site_name, meta_description) + f"{css_link}\n{styles}"
        page_title = f"{escape_html(title or site_name)} — {escape_html(site_name)}"
        meta_parts = []
        if meta_description:
            meta_parts.append(f'  <meta name="description" content="{escape_html(meta_description[:160])}">')
        if meta_image:
            meta_parts.append(f'  <meta property="og:image" content="{escape_html(meta_image)}">')
        meta_parts.append(f'  <meta property="og:title" content="{page_title}">')
        meta_block = "\n".join(meta_parts) + "\n"
        return f"""  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{page_title}</title>
{meta_block}{css_link}
{styles}"""

    @staticmethod
    def _seo_head(seo: dict, title: str, site_name: str, meta_description: str) -> str:
        """Per-page SEO head (T-56) up to the stylesheet link: the page's SEO title (else today's
        "Title — Site"), description (else today's meta description), robots ``noindex``, Open Graph
        and Twitter card tags. ``seo`` holds absolute ``url``/``image`` URLs. Every value is escaped
        as an attribute or text; nothing tenant-authored reaches the head unescaped."""
        page_title = escape_html(seo.get("title") or "") or f"{escape_html(title or site_name)} — {escape_html(site_name)}"
        description = escape_html(seo.get("description") or meta_description[:160])
        url, image = escape_html(seo.get("url") or ""), escape_html(seo.get("image") or "")
        lines = ['  <meta charset="UTF-8">',
                 '  <meta name="viewport" content="width=device-width, initial-scale=1">',
                 f"  <title>{page_title}</title>"]
        if description:
            lines.append(f'  <meta name="description" content="{description}">')
        if seo.get("noindex"):
            lines.append('  <meta name="robots" content="noindex">')
        lines += ['  <meta property="og:type" content="website">',
                  f'  <meta property="og:site_name" content="{escape_html(site_name)}">']
        if url:
            lines.append(f'  <meta property="og:url" content="{url}">')
        lines.append(f'  <meta property="og:title" content="{page_title}">')
        if description:
            lines.append(f'  <meta property="og:description" content="{description}">')
        if image:
            lines.append(f'  <meta property="og:image" content="{image}">')
        lines += [f'  <meta name="twitter:card" content="{"summary_large_image" if image else "summary"}">',
                  f'  <meta name="twitter:title" content="{page_title}">']
        if description:
            lines.append(f'  <meta name="twitter:description" content="{description}">')
        if image:
            lines.append(f'  <meta name="twitter:image" content="{image}">')
        return "\n".join(lines) + "\n"

    def html_header(
        self,
        site_name: str,
        branding: dict,
        media_base: str,
        nav_links_html: str,
    ) -> str:
        """Generate header with logo and nav."""
        logo_html = ""
        if branding and isinstance(branding, dict) and branding.get("logo_s3_key"):
            logo_url = media_url(branding["logo_s3_key"], media_base)
            logo_html = f'<img src="{escape_html(logo_url)}" alt="" class="site-logo"> '
        return f"""<div class="site-wrapper">
  <header class="site-header">
    {logo_html}<h1 class="site-title">{escape_html(site_name)}</h1>
    <nav class="site-nav"><ul>{nav_links_html}</ul></nav>
  </header>"""

    def html_footer(self, site_name: str) -> str:
        """Generate shared footer (year from self.footer_year — no clock reads)."""
        year = f"{escape_html(self.footer_year)} " if self.footer_year else ""
        return f"""  <footer class="site-footer">&copy; {year}{escape_html(site_name)}</footer>
</div>"""

    def html_hero(self, site_name: str, tag: str = "h2") -> str:
        """Generate hero section for index page (``tag``: h1 on chrome v2, T-60d)."""
        return f"""  <section class="hero">
    <{tag} class="hero-title">{escape_html(site_name)}</{tag}>
    <p class="hero-subtitle">Welcome to {escape_html(site_name)}</p>
  </section>"""

    @abstractmethod
    def render_css(self) -> str:
        """Generate complete CSS for this template. Includes reset, typography, components."""
        pass

    def html_header_v2(self, chrome: Chrome, site_name: str, branding: dict, media_base: str,
                       base_path: str = "") -> str:
        """Chrome v2 (ADR-0004 §3.2): skip link + layout-driven header. Opens .site-wrapper."""
        logo_key = branding.get("logo_s3_key") if isinstance(branding, dict) else ""
        logo_url = media_url(logo_key, media_base) if logo_key else ""
        return (f'<div class="site-wrapper">\n  <a class="skip-link" href="#main">Skip to content</a>\n  '
                + render_header(chrome, site_name, logo_url, base_path))

    def html_footer_v2(self, chrome: Chrome, site_name: str) -> str:
        """Chrome v2 footer (year from self.footer_year). Closes .site-wrapper."""
        return f"  {render_footer(chrome, site_name, self.footer_year)}\n</div>"

    def _chrome(self, title, site_name, branding, media_base, nav, base_path, main,
                meta_description="", meta_image="", hero=False, chrome: Chrome | None = None,
                seo: dict | None = None, canonical: str = "") -> str:
        head = self.html_head(title, site_name, branding, media_base, base_path,
                              meta_description=meta_description, meta_image=meta_image, seo=seo,
                              canonical=canonical)
        if chrome is not None:  # chrome v2; None keeps the legacy markup byte-identical
            parts = [self.html_header_v2(chrome, site_name, branding, media_base, base_path)]
            if hero:
                parts.append(self.html_hero(site_name, "h1"))
            parts.append(f'  <main class="main-content" id="main">\n{main}\n  </main>')
            parts.append(self.html_footer_v2(chrome, site_name))
            return _document(head, "\n".join(parts))
        parts = [self.html_header(site_name, branding, media_base, nav)]
        if hero:
            parts.append(self.html_hero(site_name))
        parts.append(f'  <main class="main-content">\n{main}\n  </main>')
        parts.append(self.html_footer(site_name))
        return _document(head, "\n".join(parts))

    def render_index(
        self,
        site_name: str,
        pages: list,
        posts: list,
        events: list,
        branding: dict,
        media_base: str,
        has_media: bool = False,
        base_path: str = "",
        meta_description: str = "",
        meta_image: str = "",
        chrome: Chrome | None = None,
    ) -> str:
        """Render index.html."""
        sb = base_path.rstrip("/")
        nav = nav_links(pages, bool(posts), bool(events), has_media, base_path=base_path)
        links = ""
        for p in pages:
            path = (p.get("path") or "").strip().strip("/")
            if path:
                links += f'    <li><a href="{sb}/{escape_html(path)}/">{escape_html(p.get("title") or path)}</a></li>\n'
        if posts:
            links += f'    <li><a href="{sb}/blog/">Blog</a></li>\n'
        if events:
            links += f'    <li><a href="{sb}/events/">Events</a></li>\n'
        if has_media:
            links += f'    <li><a href="{sb}/gallery/">Gallery</a></li>\n'
        items = _list_or(links, "    <li>No pages yet.</li>\n")
        main = f'    <nav class="page-nav"><ul>\n{items}    </ul></nav>'
        return self._chrome(site_name, site_name, branding, media_base, nav, base_path, main,
                            meta_description, meta_image, hero=True, chrome=chrome)

    def render_page(
        self,
        path: str,
        title: str,
        body: str,
        site_name: str,
        branding: dict,
        media_base: str,
        nav: str,
        tenant_slug: str = "",
        site_id: str = "",
        base_path: str = "",
        meta_description: str = "",
        meta_image: str = "",
        main_html: str | None = None,
        chrome: Chrome | None = None,
        seo: dict | None = None,
        canonical: str = "",
    ) -> str:
        """Render a single page. main_html (from blocks.render_doc) replaces the legacy
        rich-text body (sanitized) under the page title. ``seo``, ``canonical``: see html_head."""
        if main_html is None:
            main_html = legacy_content_html(body, tenant_slug, site_id, media_base)
        main = f'    {_page_title(title or path, chrome)}\n    {main_html}'
        return self._chrome(title or path, site_name, branding, media_base, nav, base_path, main,
                            meta_description, meta_image, chrome=chrome, seo=seo, canonical=canonical)

    def render_home(
        self,
        site_name: str,
        main_html: str,
        branding: dict,
        media_base: str,
        nav: str,
        base_path: str = "",
        meta_description: str = "",
        meta_image: str = "",
        chrome: Chrome | None = None,
        seo: dict | None = None,
    ) -> str:
        """Render index.html from the home page: the reserved `_home` block doc or the page the site's
        ``home_page`` names (T-56); replaces render_index's hero + nav list. ``seo``: see html_head."""
        if chrome is not None:
            main_html = one_h1(main_html, site_name)
        return self._chrome(site_name, site_name, branding, media_base, nav, base_path, f"    {main_html}",
                            meta_description, meta_image, chrome=chrome, seo=seo)

    def palette_css(self) -> str:
        """Rule sets re-pointing colour literals in the frozen render_css() to --template-* variables
        (ADR-0004 §1.2). Emitted only when site style sets ``bg`` or ``text``."""
        return ""

    def primary_ink_css(self, eff: dict) -> str:
        """This template's own primary-as-text rules re-pointed to --brand-primary-ink (T-60a, ADR-0004
        §1.2), plus anything on a fixed background the template keeps (``eff``: the effective primary,
        bg and text). Emitted after the shared PRIMARY_INK_RULES only when site style sets a colour."""
        return ""

    def tokens_v2_css(self) -> str:
        """Rule sets re-expressing this template's hard-coded fonts, radii, spacing and accent
        decorations as the token variables (ADR-0004 §1.5), each with the renderer's own literal as
        the last fallback. Emitted only for a ``tokens_schema: 2`` version that sets tokens
        (``templates.tokens_v2``); render_css() text never changes. With the renderer's
        DEFAULT_TOKENS every declaration resolves to exactly what render_css() gives."""
        return ""

    def muted_token_css(self) -> str:
        """Rule sets keeping a ``muted`` token (T-60b) off surfaces it was not chosen for: emitted
        after it (style.css item 4) only for a schema-2 version that sets ``muted``. Default ""."""
        return ""

    def render_site_css(self, blocks: bool = False, tokens: dict | None = None, *,
                        token_css: str = "", css_features=(), font_faces: str = "",
                        derived_colors_css: str = "", site_style_css: str = "",
                        section_fonts_css: str = "") -> str:
        """The site's style.css, in the fixed ADR-0004 §5.4 order. This is its single
        concatenation point:

        1. ``render_css()``  2. ``blocks_css()`` and 3. ``template_tokens_css`` (block-editor sites)
        4. ``token_css``: schema-2 token CSS (``templates.tokens_v2.schema2_token_css``, T-47)
        5. used CSS modules, sorted by key  6. ``font_faces``
        (``fonts.catalog.font_face_css`` for the catalogue fonts the site uses, §2.4)
        7. ``derived_colors_css``  8. ``site_style_css`` (T-41, any editor)
        9. ``section_fonts_css``: per-section heading/body fonts (``templates.site_style``, T-62).

        Items 4-9 are "" when unused, so a site using none of them is byte-identical.
        Item 1 is followed by ``CONTENT_PRE_WRAP_CSS`` on every site (JIN-515).
        """
        css = self.render_css() + CONTENT_PRE_WRAP_CSS
        if blocks:
            css += blocks_css() + template_tokens_css(tokens) + token_css
        css += "".join(self.module_css(key) for key in sorted(css_features))
        return css + font_faces + derived_colors_css + site_style_css + section_fonts_css

    def module_css(self, key: str) -> str:
        """A shared CSS module (``templates.css_modules.CSS_MODULES``); renderers may override one."""
        return CSS_MODULES[key]

    def canvas_css(self, tokens: dict | None = None, tokens_schema=None) -> str:
        """Editor canvas CSS (``GET /api/templates/{slug}/css``): items 1-3 plus every module
        (ADR-0004 §5.4; not byte-identity-promised). With a template version's ``tokens`` it also
        carries that version's token CSS (item 3 and, for ``tokens_schema: 2``, item 4). Site style
        and ``@font-face`` are layered on by the editor's TypeScript mirrors (§1.2, §2.4): this
        stylesheet is served from the API origin, where root-relative font URLs would not resolve."""
        from .tokens_v2 import item3_tokens, schema2_token_css  # lazy: tokens_v2 imports this module

        return self.render_site_css(blocks=True, tokens=item3_tokens(tokens, tokens_schema),
                                    token_css=schema2_token_css(self, tokens, tokens_schema),
                                    css_features=CSS_MODULES)

    def render_blog_index(
        self,
        site_name: str,
        posts: list,
        branding: dict,
        media_base: str,
        nav: str,
        base_path: str = "",
        chrome: Chrome | None = None,
    ) -> str:
        """Render /blog/ index."""
        sb = base_path.rstrip("/")
        items = "".join(
            f'    <li><a href="{sb}/posts/{escape_html(p.get("slug", ""))}/">'
            f'{escape_html(p.get("title") or p.get("slug", ""))}</a></li>\n'
            for p in posts
        )
        items = _list_or(items, "    <li>No posts yet.</li>\n")
        main = f'    {_page_title("Blog", chrome)}\n    <ul class="posts-list">\n{items}    </ul>'
        return self._chrome("Blog", site_name, branding, media_base, nav, base_path, main, chrome=chrome)

    def render_post_detail(
        self,
        post: dict,
        site_name: str,
        branding: dict,
        media_base: str,
        nav: str,
        tenant_slug: str = "",
        site_id: str = "",
        base_path: str = "",
        chrome: Chrome | None = None,
    ) -> str:
        """Render /posts/{slug}/ detail (body is rich text → sanitized)."""
        body = post.get("body", "") or ""
        body_rewritten = (
            rewrite_body_media_urls(body, tenant_slug, site_id, media_base)
            if tenant_slug and site_id
            else strip_presigned_urls(body)
        )
        meta_desc = post.get("excerpt") or _plain_text(sanitize_html(strip_presigned_urls(body)))
        meta_img = media_url(post.get("featured_image_s3_key", ""), media_base) if post.get("featured_image_s3_key") else ""
        main = (
            f'    {_page_title(post.get("title", ""), chrome)}\n'
            f'    <div class="content post-body">{sanitize_html(body_rewritten)}</div>'
        )
        return self._chrome(post.get("title", ""), site_name, branding, media_base, nav, base_path, main,
                            meta_desc, meta_img, chrome=chrome)

    def render_events(
        self,
        site_name: str,
        events: list,
        branding: dict,
        media_base: str,
        nav: str,
        base_path: str = "",
        chrome: Chrome | None = None,
    ) -> str:
        """Render /events/ page."""
        items = "".join(
            f'    <li><strong>{escape_html(e.get("title", ""))}</strong> — {escape_html(e.get("event_date", ""))}'
            + (f' @ {escape_html(e.get("venue", ""))}' if e.get("venue") else "")
            + "</li>\n"
            for e in events
        )
        items = _list_or(items, "    <li>No events yet.</li>\n")
        main = f'    {_page_title("Events", chrome)}\n    <ul class="events-list">\n{items}    </ul>'
        return self._chrome("Events", site_name, branding, media_base, nav, base_path, main, chrome=chrome)

    def render_gallery(
        self,
        site_name: str,
        media: list,
        branding: dict,
        media_base: str,
        nav: str,
        base_path: str = "",
        chrome: Chrome | None = None,
    ) -> str:
        """Render /gallery/ page."""
        items = "".join(
            f'    <figure><img src="{escape_html(media_url(m.get("s3_key", ""), media_base))}" '
            f'alt="{escape_html(m.get("caption", ""))}"><figcaption>{escape_html(m.get("caption", ""))}</figcaption></figure>\n'
            for m in media
        )
        items = _list_or(items, "    <p>No media yet.</p>\n")
        main = f'    {_page_title("Gallery", chrome)}\n    <div class="media-gallery">\n{items}    </div>'
        return self._chrome("Gallery", site_name, branding, media_base, nav, base_path, main, chrome=chrome)

    def render_404(
        self,
        site_name: str,
        branding: dict,
        media_base: str,
        nav: str,
        base_path: str = "",
        chrome: Chrome | None = None,
    ) -> str:
        """Render template-aware 404 page (Task 1.127)."""
        sb = base_path.rstrip("/")
        main = (
            f'    {_page_title("Page not found", chrome)}\n'
            '    <p>The page you requested could not be found.</p>\n'
            f'    <p><a href="{sb}/">Return to home</a></p>'
        )
        return self._chrome("Page not found", site_name, branding, media_base, nav, base_path, main, chrome=chrome)
