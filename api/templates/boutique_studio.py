"""
Boutique Studio & Agency template (JIN-338).

Refined, editorial architectural template for architecture practices, design
studios, luxury agencies, hospitality groups, and flagship brands.
"""

from .base_layout import ACCENT, TemplateRenderer, radius_css, space_css

_R = "4px"


def _r(k: str = "1") -> str:
    return radius_css(_R, k)


class BoutiqueStudioRenderer(TemplateRenderer):
    """Architectural & agency studio template with crisp gallery framing and serif display."""

    DEFAULT_COLORS = {
        "primary": "#14532d",
        "secondary": "#1f2937",
        "bg": "#f7f6f2",
        "text": "#141815",
        "surface": "#ffffff",
        "border": "#dfddd5",
        "muted": "#4b5550",
        "heading": "#141815",
    }

    DEFAULT_TOKENS = {
        "primary": "#14532d",
        "secondary": "#1f2937",
        "accent": "#14532d",
        "bg": "#f7f6f2",
        "text": "#141815",
        "heading_font": "system-serif",
        "body_font": "system-sans",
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
            "--template-font-sans:var(--template-body-font, system-ui, -apple-system, \"Segoe UI\", Roboto, \"Helvetica Neue\", Arial, sans-serif)"
            "}\n"
            f".content img,.posts-list li,.events-list li,.media-gallery figure,.page-nav a{{border-radius:{_r()}}}\n"
            f".hero{{border-bottom-color:{ACCENT};padding:{space_css('5.5')} {space_css('2')}}}\n"
            f".content blockquote,.events-list li{{border-left-color:{ACCENT}}}\n"
            f".main-content{{padding:{space_css('3')} {space_css('2')}}}\n"
            "@media print{.main-content{padding:0}"
            ".content blockquote,.events-list li{border-left-color:#000}}\n"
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
/* Boutique Studio & Agency template — refined architectural & editorial studio */
:root {
  --template-primary: #14532d;
  --template-secondary: #1f2937;
  --template-bg: #f7f6f2;
  --template-surface: #ffffff;
  --template-text: #141815;
  --template-heading: #141815;
  --template-muted: #4b5550;
  --template-border: #dfddd5;
  --template-font-serif: Georgia, Cambria, "Times New Roman", serif;
  --template-font-sans: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
}

/* ── Reset & Body ── */
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
html { font-size: 16px; scroll-behavior: smooth; }
body {
  font-family: var(--brand-font, var(--template-font-sans));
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

/* ── Header — architectural strip ── */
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
  font-size: 1.35rem;
  font-weight: 400;
  color: var(--template-heading);
  letter-spacing: 0.02em;
}
.site-nav ul { display: flex; gap: 1.5rem; list-style: none; flex-wrap: wrap; }
.site-nav a {
  font-family: var(--template-font-sans);
  color: var(--template-muted);
  text-decoration: none;
  font-size: 0.8rem;
  text-transform: uppercase;
  letter-spacing: 0.1em;
  transition: color 0.15s;
}
.site-nav a:hover {
  color: var(--brand-primary, var(--template-primary));
  text-decoration: none;
}

/* ── Hero — asymmetric architectural masthead ── */
.hero {
  background: var(--template-surface);
  border-bottom: 2px solid var(--brand-primary, var(--template-primary));
  padding: 5.5rem 2rem;
  text-align: left;
}
.hero-title {
  font-family: var(--template-font-serif);
  font-size: 3rem;
  font-weight: 400;
  line-height: 1.15;
  color: var(--template-heading);
  max-width: 1080px;
  margin: 0 auto 1rem;
}
.hero-subtitle {
  font-family: var(--template-font-sans);
  font-size: 1.125rem;
  color: var(--template-muted);
  max-width: 640px;
  margin: 0 auto;
}

/* ── Main Content ── */
.main-content {
  flex: 1;
  max-width: 1080px;
  margin: 0 auto;
  padding: 3rem 2rem;
  width: 100%;
}
.page-title {
  font-family: var(--template-font-serif);
  font-size: 2.25rem;
  font-weight: 400;
  color: var(--template-heading);
  margin-bottom: 1.5rem;
  padding-bottom: 0.75rem;
  border-bottom: 1px solid var(--template-border);
}

/* ── Page Nav (index links) ── */
.page-nav ul {
  list-style: none;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr));
  gap: 1rem;
}
.page-nav a {
  display: block;
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 4px;
  padding: 1rem 1.25rem;
  color: var(--template-heading);
  font-family: var(--template-font-serif);
  font-weight: 400;
  text-decoration: none;
  transition: border-color 0.15s;
}
.page-nav a:hover {
  border-color: var(--template-secondary);
  text-decoration: none;
}

/* ── Content — editorial prose ── */
.content { margin-top: 1.25rem; color: var(--template-text); line-height: 1.75; }
.content p { margin-bottom: 1.15rem; }
.content h1, .content h2, .content h3, .content h4 {
  font-family: var(--template-font-serif);
  font-weight: 400;
  color: var(--template-heading);
  line-height: 1.25;
  margin: 2rem 0 0.75rem;
}
.content h2 { font-size: 1.65rem; }
.content h3 { font-size: 1.3rem; }
.content a { color: var(--brand-primary, var(--template-primary)); }
.content a:hover { color: var(--template-secondary); }
.content strong { color: var(--template-heading); }
.content img { margin: 1.5rem 0; border-radius: 4px; }
.content ul, .content ol { margin: 0.75rem 0 1.15rem 1.5rem; list-style: revert; }
.content li { margin-bottom: 0.35rem; }
.content blockquote {
  border-left: 2px solid var(--brand-primary, var(--template-primary));
  padding: 0.5rem 0 0.5rem 1.5rem;
  margin: 1.75rem 0;
  font-family: var(--template-font-serif);
  font-style: italic;
  font-size: 1.2rem;
  color: var(--template-muted);
}

/* ── Blog Posts — two-column monograph cards ── */
.posts-list {
  list-style: none;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 1.25rem;
}
.posts-list li {
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-radius: 4px;
  padding: 1.25rem 1.5rem;
}
.posts-list a {
  display: block;
  font-family: var(--template-font-serif);
  font-size: 1.25rem;
  font-weight: 400;
  color: var(--template-heading);
  text-decoration: none;
  transition: color 0.15s;
}
.posts-list a:hover {
  color: var(--brand-primary, var(--template-primary));
  text-decoration: none;
}

/* ── Events — lectures, exhibitions & press briefings ── */
.events-list { list-style: none; }
.events-list li {
  background: var(--template-surface);
  border: 1px solid var(--template-border);
  border-left: 3px solid var(--brand-primary, var(--template-primary));
  border-radius: 4px;
  padding: 0.9rem 1.25rem;
  margin-bottom: 0.75rem;
}
.events-list li strong { color: var(--template-heading); }

/* ── Gallery — architectural portfolio plates ── */
.media-gallery {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 1.5rem;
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
  padding: 0.65rem 0.9rem;
  font-size: 0.875rem;
  color: var(--template-muted);
}

/* ── Footer ── */
.site-footer {
  background: var(--template-surface);
  border-top: 1px solid var(--template-border);
  padding: 1.75rem 2rem;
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
  .page-nav ul, .posts-list, .media-gallery { grid-template-columns: 1fr; }
}
"""
