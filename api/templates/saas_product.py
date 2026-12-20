"""
SaaS & Product Launch template (JIN-337).

Crisp, high-conversion product marketing template for software startups,
B2B apps, and digital products, with tight-tracked display headings,
3-column changelog cards, developer-friendly code styling, and deep
indigo + ocean sky accents.
"""

from .base_layout import ACCENT, TemplateRenderer, radius_css, space_css

_R = "8px"


def _r(k: str = "1") -> str:
    return radius_css(_R, k)


class SaasProductRenderer(TemplateRenderer):
    """Crisp modern SaaS & product launch style with 8px radius and deep indigo accents."""

    DEFAULT_COLORS = {
        "primary": "#4338ca",
        "secondary": "#0369a1",
        "bg": "#ffffff",
        "text": "#0f172a",
        "surface": "#f8fafc",
        "border": "#e2e8f0",
        "muted": "#475569",
        "heading": "#0f172a",
    }

    DEFAULT_TOKENS = {
        "primary": "#4338ca",
        "secondary": "#0369a1",
        "accent": "#4338ca",
        "bg": "#ffffff",
        "text": "#0f172a",
        "heading_font": "system-sans",
        "body_font": "system-sans",
        "radius": _R,
        "spacing": "1rem",
    }
    RADIUS_BASE = _R
    CONTRAST_TOKENS = {}

    def tokens_v2_css(self) -> str:
        """Re-express fonts, corner radii, hero/main padding and accent borders via schema-2 tokens."""
        return (
            ":root{"
            "--template-font-heading:var(--template-heading-font, system-ui, -apple-system, \"Segoe UI\", Roboto, \"Helvetica Neue\", Arial, sans-serif);"
            "--template-font-body:var(--template-body-font, system-ui, -apple-system, \"Segoe UI\", Roboto, \"Helvetica Neue\", Arial, sans-serif)"
            "}\n"
            f".site-nav a,.content code{{border-radius:{_r('0.75')}}}\n"
            f".page-nav a,.content img,.content pre,.events-list li{{border-radius:{_r()}}}\n"
            f".posts-list li,.media-gallery figure{{border-radius:{_r('1.25')}}}\n"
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
/* SaaS & Product Launch template — crisp modern product marketing */
:root {
  --template-primary: #4338ca;
  --template-secondary: #0369a1;
  --template-bg: #ffffff;
  --template-surface: #f8fafc;
  --template-text: #0f172a;
  --template-heading: #0f172a;
  --template-muted: #475569;
  --template-border: #e2e8f0;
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
  line-height: 1.65;
  min-height: 100vh;
}
img { max-width: 100%; height: auto; display: block; }
a { color: var(--brand-primary, var(--template-primary)); text-decoration: none; }
a:hover { color: var(--template-secondary); text-decoration: underline; }
ul, ol { list-style: none; }

/* ── Site Wrapper ── */
.site-wrapper { min-height: 100vh; display: flex; flex-direction: column; }

/* ── Header — clean sticky-ready product bar ── */
.site-header {
  background: var(--template-bg);
  border-bottom: 1px solid var(--template-border);
  padding: 1rem 2rem;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1.5rem;
  flex-wrap: wrap;
}
.site-logo { height: 34px; width: auto; }
.site-title {
  font-family: var(--template-font-heading);
  font-size: 1.25rem;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--template-heading);
}
.site-nav ul { display: flex; gap: 1.25rem; list-style: none; flex-wrap: wrap; }
.site-nav a {
  color: var(--template-muted);
  text-decoration: none;
  font-size: 0.9375rem;
  font-weight: 500;
  padding: 0.3rem 0.55rem;
  border-radius: 6px;
  transition: color 0.15s;
}
.site-nav a:hover {
  color: var(--brand-primary, var(--template-primary));
  text-decoration: none;
}

/* ── Hero — modern product masthead ── */
.hero {
  background: var(--template-surface);
  border-bottom: 1px solid var(--template-border);
  padding: 5rem 2rem;
}
.hero-title {
  font-family: var(--template-font-heading);
  font-size: 3rem;
  font-weight: 800;
  line-height: 1.1;
  letter-spacing: -0.03em;
  color: var(--template-heading);
  max-width: 1100px;
  margin: 0 auto 0.9rem;
}
.hero-subtitle {
  font-size: 1.15rem;
  color: var(--template-muted);
  max-width: 1100px;
  margin: 0 auto;
}

/* ── Main Content ── */
.main-content {
  flex: 1;
  max-width: 1100px;
  margin: 0 auto;
  padding: 2.5rem 2rem;
  width: 100%;
}
.page-title {
  font-family: var(--template-font-heading);
  font-size: 2rem;
  font-weight: 800;
  letter-spacing: -0.02em;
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
  border-radius: 8px;
  padding: 1rem 1.2rem;
  color: var(--template-heading);
  font-family: var(--template-font-heading);
  font-weight: 600;
  text-decoration: none;
  transition: border-color 0.15s;
}
.page-nav a:hover {
  border-color: var(--template-secondary);
  text-decoration: none;
}

/* ── Content — product docs, release notes & marketing prose ── */
.content { margin-top: 1.25rem; color: var(--template-text); line-height: 1.7; }
.content p { margin-bottom: 1.1rem; }
.content h1, .content h2, .content h3, .content h4 {
  font-family: var(--template-font-heading);
  color: var(--template-heading);
  line-height: 1.25;
  letter-spacing: -0.015em;
  margin: 2rem 0 0.75rem;
  font-weight: 700;
}
.content h2 { font-size: 1.55rem; }
.content h3 { font-size: 1.25rem; }
.content a { color: var(--brand-primary, var(--template-primary)); }
.content a:hover { color: var(--template-secondary); }
.content strong { color: var(--template-heading); }
.content img { margin: 1.5rem 0; border-radius: 8px; }
.content ul, .content ol { margin: 0.75rem 0 1.1rem 1.5rem; list-style: revert; }
.content li { margin-bottom: 0.35rem; }
.content blockquote {
  border-left: 4px solid var(--brand-primary, var(--template-primary));
  background: var(--template-surface);
  border-radius: 0 8px 8px 0;
  padding: 0.9rem 1.25rem;
  margin: 1.5rem 0;
  color: var(--template-muted);
}
.content code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.875em;
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 6px;
  padding: 0.15em 0.4em;
  color: var(--template-text);
}
.content pre {
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 8px;
  padding: 1rem 1.25rem;
  margin: 1.5rem 0;
  overflow-x: auto;
  font-size: 0.9rem;
  line-height: 1.55;
}
.content pre code {
  background: none;
  border: none;
  padding: 0;
  font-size: inherit;
}

/* ── Blog Posts — 3-column changelog & product blog cards ── */
.posts-list {
  list-style: none;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 1.25rem;
}
.posts-list li {
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 10px;
  padding: 1.25rem 1.35rem;
  transition: border-color 0.15s, transform 0.15s;
}
.posts-list li:hover {
  border-color: var(--template-secondary);
  transform: translateY(-2px);
}
.posts-list a {
  display: block;
  font-family: var(--template-font-heading);
  font-size: 1.1rem;
  font-weight: 700;
  color: var(--template-heading);
  text-decoration: none;
  transition: color 0.15s;
}
.posts-list a:hover {
  color: var(--brand-primary, var(--template-primary));
  text-decoration: none;
}

/* ── Events — webinars & release events ── */
.events-list { list-style: none; }
.events-list li {
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-left: 4px solid var(--brand-primary, var(--template-primary));
  border-radius: 8px;
  padding: 1rem 1.25rem;
  margin-bottom: 0.9rem;
}
.events-list li strong { color: var(--template-heading); }
.events-list li:hover { border-color: var(--template-secondary); }

/* ── Gallery — product screenshot cards ── */
.media-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 1.25rem;
}
.media-gallery figure {
  margin: 0;
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 10px;
  overflow: hidden;
  transition: border-color 0.15s;
}
.media-gallery figure:hover {
  border-color: var(--template-secondary);
}
.media-gallery img { width: 100%; aspect-ratio: 16/10; object-fit: cover; }
.media-gallery figcaption {
  padding: 0.7rem 0.95rem;
  background: var(--template-surface);
  font-size: 0.875rem;
  color: var(--template-muted);
}

/* ── Footer — structured product footer ── */
.site-footer {
  background: var(--template-surface);
  border-top: 1px solid var(--template-border);
  padding: 1.75rem 2rem;
  text-align: center;
  font-size: 0.875rem;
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
  .hero-title { font-size: 2.1rem; }
  .main-content { padding: 1.5rem 1rem; }
  .page-nav ul, .posts-list, .media-gallery { grid-template-columns: 1fr; }
}
"""
