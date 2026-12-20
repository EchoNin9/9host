"""
Writer / Journal template (JIN-334).

Warm, reading-first editorial template for writers, essayists, indie newsletter
authors, and personal blogs.
"""

from .base_layout import ACCENT, TemplateRenderer, radius_css, space_css

_R = "4px"


def _r(k: str = "1") -> str:
    return radius_css(_R, k)


class WriterJournalRenderer(TemplateRenderer):
    """Editorial journal style with reading-first serif typography and hairline rules."""

    DEFAULT_COLORS = {
        "primary": "#8c2d19",
        "secondary": "#44403c",
        "bg": "#faf7f2",
        "text": "#1c1917",
        "surface": "#ffffff",
        "border": "#e7e0d6",
        "muted": "#57534e",
        "heading": "#1c1917",
    }

    DEFAULT_TOKENS = {
        "primary": "#8c2d19",
        "secondary": "#44403c",
        "accent": "#8c2d19",
        "bg": "#faf7f2",
        "text": "#1c1917",
        "heading_font": "system-serif",
        "body_font": "system-serif",
        "radius": _R,
        "spacing": "1rem",
    }
    RADIUS_BASE = _R
    CONTRAST_TOKENS: dict[str, str] = {}

    def tokens_v2_css(self) -> str:
        """Re-express fonts, corner radii, hero/main padding and accent borders via schema-2 tokens."""
        return (
            ":root{"
            "--template-font-serif:var(--template-heading-font, Georgia, Cambria, \"Times New Roman\", serif);"
            "--template-font-body:var(--template-body-font, Georgia, Cambria, \"Times New Roman\", serif)"
            "}\n"
            f".content img,.events-list li,.media-gallery figure,.page-nav a{{border-radius:{_r()}}}\n"
            f".content blockquote,.events-list li{{border-left-color:{ACCENT}}}\n"
            f".hero{{padding:{space_css('4')} {space_css('2')}}}\n"
            f".main-content{{padding:{space_css('2.5')} {space_css('2')}}}\n"
            "@media print{.main-content{padding:0}.content blockquote,.events-list li{border-left-color:#000}}\n"
            f"@media (max-width: 768px){{.hero{{padding:{space_css('2.5')} {space_css()}}}"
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
/* Writer / Journal template — reading-first editorial journal */
:root {
  --template-primary: #8c2d19;
  --template-secondary: #44403c;
  --template-bg: #faf7f2;
  --template-surface: #ffffff;
  --template-text: #1c1917;
  --template-heading: #1c1917;
  --template-muted: #57534e;
  --template-border: #e7e0d6;
  --template-font-serif: Georgia, Cambria, "Times New Roman", serif;
  --template-font-body: Georgia, Cambria, "Times New Roman", serif;
  --template-font-sans: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}

/* ── Reset & Body ── */
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
html { font-size: 16px; scroll-behavior: smooth; }
body {
  font-family: var(--brand-font, var(--template-font-body));
  background: var(--brand-bg, var(--template-bg));
  color: var(--brand-text, var(--template-text));
  line-height: 1.8;
  min-height: 100vh;
}
img { max-width: 100%; height: auto; display: block; }
a { color: var(--brand-primary, var(--template-primary)); text-decoration: none; }
a:hover { color: var(--template-secondary); text-decoration: underline; }
ul, ol { list-style: none; }

/* ── Site Wrapper ── */
.site-wrapper { min-height: 100vh; display: flex; flex-direction: column; }

/* ── Header — quiet paper masthead ── */
.site-header {
  background: var(--template-surface);
  border-bottom: 1px solid var(--template-border);
  padding: 1.25rem 2rem;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1.5rem;
  flex-wrap: wrap;
}
.site-logo { height: 40px; width: auto; }
.site-title {
  font-family: var(--template-font-serif);
  font-size: 1.45rem;
  font-style: italic;
  font-weight: 700;
  color: var(--template-heading);
  letter-spacing: -0.01em;
}
.site-nav ul { display: flex; gap: 1.25rem; list-style: none; flex-wrap: wrap; }
.site-nav a {
  font-family: var(--template-font-sans);
  color: var(--template-muted);
  text-decoration: none;
  font-size: 0.9rem;
  letter-spacing: 0.03em;
  transition: color 0.15s;
}
.site-nav a:hover {
  color: var(--brand-primary, var(--template-primary));
  text-decoration: none;
}

/* ── Hero — centered editorial masthead ── */
.hero {
  background: var(--template-surface);
  border-top: 1px solid var(--template-border);
  border-bottom: 1px solid var(--template-border);
  padding: 4rem 2rem;
  text-align: center;
}
.hero-title {
  font-family: var(--template-font-serif);
  font-size: 2.5rem;
  font-weight: 700;
  line-height: 1.2;
  color: var(--template-heading);
  margin-bottom: 0.75rem;
}
.hero-subtitle {
  font-family: var(--template-font-serif);
  font-style: italic;
  font-size: 1.125rem;
  color: var(--template-muted);
  max-width: 560px;
  margin: 0 auto;
}

/* ── Main Content ── */
.main-content {
  flex: 1;
  max-width: 780px;
  margin: 0 auto;
  padding: 2.5rem 2rem;
  width: 100%;
}
.page-title {
  font-family: var(--template-font-serif);
  font-size: 2rem;
  font-weight: 700;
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
  gap: 0.75rem;
}
.page-nav a {
  display: block;
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 4px;
  padding: 0.9rem 1.1rem;
  color: var(--template-heading);
  font-family: var(--template-font-serif);
  font-weight: 600;
  text-decoration: none;
  transition: border-color 0.15s;
}
.page-nav a:hover {
  border-color: var(--template-secondary);
  text-decoration: none;
}

/* ── Content — long-form editorial prose ── */
.content { margin-top: 1.25rem; color: var(--template-text); line-height: 1.8; }
.content p { margin-bottom: 1.1rem; }
.content h1, .content h2, .content h3, .content h4 {
  font-family: var(--template-font-serif);
  color: var(--template-heading);
  line-height: 1.3;
  margin: 2rem 0 0.75rem;
}
.content h2 { font-size: 1.5rem; }
.content h3 { font-size: 1.25rem; }
.content a { color: var(--brand-primary, var(--template-primary)); }
.content a:hover { color: var(--template-secondary); }
.content strong { color: var(--template-heading); }
.content img { margin: 1.5rem 0; border-radius: 4px; }
.content ul, .content ol { margin: 0.75rem 0 1.1rem 1.5rem; list-style: revert; }
.content li { margin-bottom: 0.35rem; }
.content blockquote {
  border-left: 3px solid var(--brand-primary, var(--template-primary));
  padding: 0.5rem 0 0.5rem 1.25rem;
  margin: 1.5rem 0;
  font-style: italic;
  color: var(--template-muted);
}

/* ── Blog Posts — chronological editorial list ── */
.posts-list { list-style: none; border-top: 1px solid var(--template-border); }
.posts-list li {
  border-bottom: 1px solid var(--template-border);
  padding: 1rem 0;
}
.posts-list a {
  display: block;
  font-family: var(--template-font-serif);
  font-size: 1.2rem;
  font-weight: 600;
  color: var(--template-heading);
  text-decoration: none;
  transition: color 0.15s;
}
.posts-list a:hover {
  color: var(--brand-primary, var(--template-primary));
  text-decoration: none;
}

/* ── Events — book readings & talks ── */
.events-list { list-style: none; }
.events-list li {
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-left: 3px solid var(--brand-primary, var(--template-primary));
  border-radius: 4px;
  padding: 0.85rem 1.15rem;
  margin-bottom: 0.75rem;
}
.events-list li strong { color: var(--template-heading); }

/* ── Gallery — quiet book-plate grid ── */
.media-gallery {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 1.25rem;
}
.media-gallery figure {
  margin: 0;
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 4px;
  overflow: hidden;
}
.media-gallery img { width: 100%; aspect-ratio: 4/3; object-fit: cover; }
.media-gallery figcaption {
  padding: 0.6rem 0.85rem;
  font-style: italic;
  font-size: 0.875rem;
  color: var(--template-muted);
}

/* ── Footer ── */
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
  .hero { padding: 2.5rem 1rem; }
  .hero-title { font-size: 1.85rem; }
  .main-content { padding: 1.5rem 1rem; }
  .page-nav ul, .media-gallery { grid-template-columns: 1fr; }
}
"""
