"""
Creative Portfolio template (JIN-336).

Gallery-first dark studio template for photographers, visual artists,
illustrators, filmmakers, and art directors, with quiet chrome, sharp
gallery framing, and high-contrast warm gold accents.
"""

from .base_layout import ACCENT, TemplateRenderer, radius_css, space_css

_R = "2px"


def _r(k: str = "1") -> str:
    return radius_css(_R, k)


class CreativePortfolioRenderer(TemplateRenderer):
    """Gallery-first dark studio style with sharp 2px framing and warm gold accents."""

    DEFAULT_COLORS = {
        "primary": "#e5a93c",
        "secondary": "#94a3b8",
        "bg": "#111214",
        "text": "#f3f4f6",
        "surface": "#1a1c20",
        "border": "#2e3138",
        "muted": "#9ca3af",
        "heading": "#ffffff",
    }

    DEFAULT_TOKENS = {
        "primary": "#e5a93c",
        "secondary": "#94a3b8",
        "accent": "#e5a93c",
        "bg": "#111214",
        "text": "#f3f4f6",
        "heading_font": "system-sans",
        "body_font": "system-sans",
        "radius": _R,
        "spacing": "1rem",
    }
    RADIUS_BASE = _R
    # Dark-theme primary (#e5a93c) needs dark button text (#111214 -> 8.99:1; white would be 2.08:1).
    CONTRAST_TOKENS = {"on_primary": "#111214"}

    def tokens_v2_css(self) -> str:
        """Re-express fonts, corner radii, hero/main padding and accent borders via schema-2 tokens."""
        return (
            ":root{"
            "--template-font-heading:var(--template-heading-font, system-ui, -apple-system, \"Segoe UI\", Roboto, \"Helvetica Neue\", Arial, sans-serif);"
            "--template-font-body:var(--template-body-font, system-ui, -apple-system, \"Segoe UI\", Roboto, \"Helvetica Neue\", Arial, sans-serif)"
            "}\n"
            f".site-nav a,.page-nav a,.content img,.events-list li,.posts-list li,.media-gallery figure{{border-radius:{_r()}}}\n"
            f".content blockquote{{border-radius:0 {_r()} {_r()} 0;border-left-color:{ACCENT}}}\n"
            f".hero{{padding:{space_css('5')} {space_css('2')}}}\n"
            f".events-list li{{border-left-color:{ACCENT}}}\n"
            f".main-content{{padding:{space_css('2.5')} {space_css('2')}}}\n"
            "@media print{.main-content{padding:0}.content blockquote,.events-list li{border-left-color:#000}}\n"
            f"@media (max-width: 768px){{.hero{{padding:{space_css('3')} {space_css()}}}"
            f".main-content{{padding:{space_css('1.5')} {space_css()}}}}}\n"
        )

    def primary_ink_css(self, eff: dict) -> str:
        """Re-point primary-as-text hover rules to --brand-primary-ink."""
        return ".site-nav a:hover,.posts-list a:hover{color:var(--brand-primary-ink)}\n"

    def palette_css(self) -> str:
        """All rules in render_css() read --template-* variables; no literal re-pointing needed."""
        return ""

    def render_css(self) -> str:
        return """
/* Creative Portfolio template — gallery-first dark studio */
:root {
  --template-primary: #e5a93c;
  --template-secondary: #94a3b8;
  --template-bg: #111214;
  --template-surface: #1a1c20;
  --template-text: #f3f4f6;
  --template-heading: #ffffff;
  --template-muted: #9ca3af;
  --template-border: #2e3138;
  --template-font-heading: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  --template-font-body: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
}

/* ── Reset & Body ── */
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
html { font-size: 16px; scroll-behavior: smooth; }
body {
  font-family: var(--brand-font, var(--template-font-body));
  background: var(--brand-bg, var(--template-bg));
  color: var(--brand-text, var(--template-text));
  line-height: 1.7;
  min-height: 100vh;
}
img { max-width: 100%; height: auto; display: block; }
a { color: var(--brand-primary, var(--template-primary)); text-decoration: none; }
a:hover { color: var(--template-secondary); text-decoration: underline; }
ul, ol { list-style: none; }

/* ── Site Wrapper ── */
.site-wrapper { min-height: 100vh; display: flex; flex-direction: column; }

/* ── Header — ultra-quiet gallery bar ── */
.site-header {
  background: var(--template-bg);
  border-bottom: 1px solid var(--template-border);
  padding: 1.25rem 2rem;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1.5rem;
  flex-wrap: wrap;
}
.site-logo { height: 36px; width: auto; }
.site-title {
  font-family: var(--template-font-heading);
  font-size: 1.05rem;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--template-heading);
}
.site-nav ul { display: flex; gap: 1.5rem; list-style: none; flex-wrap: wrap; }
.site-nav a {
  color: var(--template-muted);
  text-decoration: none;
  font-size: 0.875rem;
  font-weight: 500;
  letter-spacing: 0.04em;
  padding: 0.25rem 0.45rem;
  border-radius: 2px;
  transition: color 0.15s;
}
.site-nav a:hover {
  color: var(--brand-primary, var(--template-primary));
  text-decoration: none;
}

/* ── Hero — minimal dark studio opening ── */
.hero {
  background: var(--template-surface);
  border-bottom: 1px solid var(--template-border);
  padding: 5rem 2rem;
}
.hero-title {
  font-family: var(--template-font-heading);
  font-size: 2.75rem;
  font-weight: 300;
  line-height: 1.15;
  letter-spacing: -0.02em;
  color: var(--template-heading);
  max-width: 1080px;
  margin: 0 auto 0.85rem;
}
.hero-subtitle {
  font-size: 1.1rem;
  color: var(--template-muted);
  max-width: 1080px;
  margin: 0 auto;
}

/* ── Main Content ── */
.main-content {
  flex: 1;
  max-width: 1080px;
  margin: 0 auto;
  padding: 2.5rem 2rem;
  width: 100%;
}
.page-title {
  font-family: var(--template-font-heading);
  font-size: 1.85rem;
  font-weight: 400;
  letter-spacing: -0.01em;
  color: var(--template-heading);
  margin-bottom: 1.5rem;
  padding-bottom: 0.75rem;
  border-bottom: 1px solid var(--template-border);
}

/* ── Page Nav (index links) ── */
.page-nav ul {
  list-style: none;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr));
  gap: 1rem;
}
.page-nav a {
  display: block;
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 2px;
  padding: 1rem 1.2rem;
  color: var(--template-heading);
  font-family: var(--template-font-heading);
  font-weight: 500;
  text-decoration: none;
  transition: border-color 0.15s;
}
.page-nav a:hover {
  border-color: var(--template-secondary);
  text-decoration: none;
}

/* ── Content — studio prose & monograph notes ── */
.content { margin-top: 1.25rem; color: var(--template-text); line-height: 1.7; }
.content p { margin-bottom: 1.1rem; }
.content h1, .content h2, .content h3, .content h4 {
  font-family: var(--template-font-heading);
  color: var(--template-heading);
  line-height: 1.3;
  margin: 2rem 0 0.75rem;
  font-weight: 500;
}
.content h2 { font-size: 1.5rem; }
.content h3 { font-size: 1.2rem; }
.content a { color: var(--brand-primary, var(--template-primary)); }
.content a:hover { color: var(--template-secondary); }
.content strong { color: var(--template-heading); }
.content img { margin: 1.5rem 0; border-radius: 2px; }
.content ul, .content ol { margin: 0.75rem 0 1.1rem 1.5rem; list-style: revert; }
.content li { margin-bottom: 0.35rem; }
.content blockquote {
  border-left: 2px solid var(--brand-primary, var(--template-primary));
  background: var(--template-surface);
  border-radius: 0 2px 2px 0;
  padding: 0.85rem 1.25rem;
  margin: 1.5rem 0;
  font-style: italic;
  color: var(--template-muted);
}

/* ── Blog Posts — editorial project & journal cards ── */
.posts-list { list-style: none; display: grid; gap: 1rem; }
.posts-list li {
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 2px;
  padding: 1.1rem 1.3rem;
  transition: border-color 0.15s;
}
.posts-list li:hover {
  border-color: var(--template-secondary);
}
.posts-list a {
  display: block;
  font-family: var(--template-font-heading);
  font-size: 1.15rem;
  font-weight: 500;
  color: var(--template-heading);
  text-decoration: none;
  transition: color 0.15s;
}
.posts-list a:hover {
  color: var(--brand-primary, var(--template-primary));
  text-decoration: none;
}

/* ── Events — exhibition dates & screenings ── */
.events-list { list-style: none; }
.events-list li {
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-left: 2px solid var(--brand-primary, var(--template-primary));
  border-radius: 2px;
  padding: 0.95rem 1.2rem;
  margin-bottom: 0.85rem;
}
.events-list li strong { color: var(--template-heading); }
.events-list li:hover { border-color: var(--template-secondary); }

/* ── Gallery — sharp gallery-first grid ── */
.media-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 1rem;
}
.media-gallery figure {
  margin: 0;
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 2px;
  overflow: hidden;
  transition: border-color 0.15s;
}
.media-gallery figure:hover {
  border-color: var(--template-secondary);
}
.media-gallery img { width: 100%; aspect-ratio: 3/2; object-fit: cover; }
.media-gallery figcaption {
  padding: 0.65rem 0.9rem;
  background: var(--template-surface);
  font-size: 0.85rem;
  color: var(--template-muted);
}

/* ── Footer — quiet gallery bar ── */
.site-footer {
  background: var(--template-surface);
  border-top: 1px solid var(--template-border);
  padding: 1.5rem 2rem;
  text-align: center;
  font-size: 0.85rem;
  color: var(--template-muted);
}
.site-footer a { color: var(--template-muted); }
.site-footer a:hover { color: var(--template-secondary); }

/* ── Print Styles ── */
@media print {
  .site-nav, .site-footer { display: none; }
  .site-header { border-bottom: 1px solid #000; position: static; }
  .hero { display: none; }
  body { background: #fff; color: #000; font-size: 11pt; line-height: 1.6; }
  .main-content { padding: 0; max-width: none; }
  .page-title { border-color: #000; }
  .content blockquote, .events-list li { border-left-color: #000; }
  a { color: #000; text-decoration: underline; }
}

/* ── Responsive ── */
@media (max-width: 768px) {
  .site-header { flex-direction: column; align-items: flex-start; padding: 1rem; }
  .hero { padding: 3rem 1rem; }
  .hero-title { font-size: 2rem; }
  .main-content { padding: 1.5rem 1rem; }
  .page-nav ul, .media-gallery { grid-template-columns: 1fr; }
}
"""
