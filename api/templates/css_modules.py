"""Shared CSS modules (ADR-0004 §5.4), appended to style.css only when a site uses them.

``CSS_MODULES`` maps a module key to its CSS. Keys are collected while rendering
(``render_doc(..., css_features=set)``) and emitted sorted by key after the blocks CSS and
template tokens. Existing CSS strings (``render_css()``, ``blocks_css()``, ...) are frozen (ADR §0):
new rules go here.

Module rules read the derived colours ``--brand-tint``, ``--brand-on-primary`` and
``--brand-primary-ink`` with no literal fallback. ``derived_colors_css`` (ADR §1.2) is emitted
whenever ``sections`` is used.
"""

from __future__ import annotations

# ADR-0004 §5.2. Class names come from the closed enums in blocks.catalog.SECTION_FIELDS.
# Contrast: brand sections use --brand-on-primary (on(primary) >= 4.5:1, or the best of
# #fff/#111827). Overlays are sized so their fixed text colour keeps 4.5:1 on a worst-case photo:
# #fff on white + rgba(0,0,0,.55) is 4.74:1, #111827 on black + rgba(255,255,255,.6) is 6.23:1
# (tests/test_sections.py computes both).
SECTIONS_CSS = """
/* Sections (ADR-0004 §5) */
.site-wrapper { overflow-x: clip; }
.b-section { position: relative; margin-bottom: 1.5rem; }
.b-section__inner { position: relative; }
.b-section__inner > :last-child { margin-bottom: 0; }
.b-section--bg-tint, .b-section--bg-brand, .b-section--bg-image {
  padding-block: calc(var(--brand-space, 1rem) * 4);
  padding-inline: 1.5rem;
}
.b-section--bg-tint:not(.b-section--w-full), .b-section--bg-brand:not(.b-section--w-full),
.b-section--bg-image:not(.b-section--w-full) { border-radius: var(--brand-radius, 0); }
.b-section--bg-tint { background: var(--brand-tint); }
.b-section--bg-tint a:not(.b-button) { color: var(--brand-primary-ink); }
.b-section--bg-brand {
  background: var(--brand-primary, var(--template-primary, #2563eb));
  color: var(--brand-on-primary);
  --template-text: var(--brand-on-primary);
  --template-heading: var(--brand-on-primary);
  --template-muted: var(--brand-on-primary);
}
.b-section--bg-brand a:not(.b-button) { color: inherit; text-decoration: underline; }
.b-section--bg-brand .b-button {
  background: var(--brand-on-primary);
  color: var(--brand-primary, var(--template-primary, #2563eb));
}
.b-section--bg-image { overflow: hidden; isolation: isolate; }
.b-section__bg {
  position: absolute; inset: 0; z-index: -2;
  display: block; width: 100%; height: 100%; max-width: none;
  object-fit: cover; border-radius: 0; margin: 0;
}
.b-section--bg-image::before { content: ""; position: absolute; inset: 0; z-index: -1; }
.b-section--overlay-dark::before { background: rgba(0, 0, 0, 0.55); }
.b-section--overlay-dark {
  color: #ffffff;
  --template-text: #ffffff;
  --template-heading: #ffffff;
  --template-muted: #ffffff;
}
.b-section--overlay-dark a:not(.b-button) { color: inherit; text-decoration: underline; }
.b-section--overlay-dark .b-button { background: #ffffff; color: #111827; }
.b-section--overlay-light::before { background: rgba(255, 255, 255, 0.6); }
.b-section--overlay-light {
  color: #111827;
  --template-text: #111827;
  --template-heading: #111827;
  --template-muted: #111827;
}
.b-section--overlay-light a:not(.b-button) { color: inherit; text-decoration: underline; }
.b-section--w-narrow > .b-section__inner { max-width: 42rem; margin-inline: auto; }
.b-section--w-wide { margin-inline: min(0px, calc(50% - min(50vw, 36rem))); }
.b-section--w-full { margin-inline: calc(50% - 50vw); padding-inline: calc(50vw - 50%); }
.b-section--w-full + .b-section--w-full { margin-top: 0; }
.b-section--w-full:has(+ .b-section--w-full) { margin-bottom: 0; }
.b-section--pad-sm { padding-block: calc(var(--brand-space, 1rem) * 2); }
.b-section--pad-md { padding-block: calc(var(--brand-space, 1rem) * 4); }
.b-section--pad-lg { padding-block: calc(var(--brand-space, 1rem) * 6); }
.b-section--pad-xl { padding-block: calc(var(--brand-space, 1rem) * 8); }
.b-section--align-left > .b-section__inner { text-align: left; }
.b-section--align-center > .b-section__inner { text-align: center; }
.b-section--align-right > .b-section__inner { text-align: right; }
@media (max-width: 768px) {
  .b-section--pad-sm { padding-block: calc(var(--brand-space, 1rem) * 1.5); }
  .b-section--pad-md { padding-block: calc(var(--brand-space, 1rem) * 2.5); }
  .b-section--pad-lg { padding-block: calc(var(--brand-space, 1rem) * 3.5); }
  .b-section--pad-xl { padding-block: calc(var(--brand-space, 1rem) * 4.5); }
}
"""

CSS_MODULES: dict[str, str] = {
    "sections": SECTIONS_CSS,
}
