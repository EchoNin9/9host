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

# Chrome v2 (T-43): layout only. Colours, fonts and sizes still come from each template's own
# .site-header / .site-title / .site-nav / .site-footer rules, which this module layers on.
CHROME_CSS = """
/* Chrome v2: header and footer (ADR-0004 §3) */
.skip-link { position: absolute; left: 1rem; top: -100px; z-index: 100; padding: 0.5rem 1rem;
  background: var(--brand-bg, var(--template-bg, #fff)); color: var(--brand-text, var(--template-text, #111));
  border: 2px solid currentColor; border-radius: 4px; text-decoration: none; }
.skip-link:focus { top: 1rem; }
.site-brand { display: inline-flex; align-items: center; gap: 0.75rem; color: inherit; text-decoration: none; min-width: 0; }
.site-brand:hover { text-decoration: none; }
.site-header .site-title { margin: 0; }
.site-nav ul { margin: 0; padding: 0; list-style: none; }
.site-nav [aria-current="page"], .site-menu__nav [aria-current="page"] { color: var(--brand-primary, var(--template-primary)); }
.site-header--classic { justify-content: space-between; }
.site-header--centered { flex-direction: column; justify-content: center; text-align: center; }
.site-header--centered .site-nav ul { justify-content: center; }
.site-header--minimal { justify-content: space-between; flex-wrap: nowrap; }
.site-header--split { justify-content: center; }
.site-nav--split { display: flex; align-items: center; justify-content: center; gap: 1.5rem; width: 100%; }
.site-nav--split .site-nav__start, .site-nav--split .site-nav__end { flex: 1 1 0; }
.site-nav--split .site-nav__start { justify-content: flex-end; }
.site-nav--split .site-nav__end { justify-content: flex-start; }
.site-header--sticky { position: sticky; top: 0; z-index: 50; }
html:has(.site-header--sticky) { scroll-padding-top: 5rem; }
.site-menu { position: relative; margin-left: auto; }
.site-menu__toggle { list-style: none; display: inline-flex; align-items: center; gap: 0.5rem; cursor: pointer;
  padding: 0.4rem 0.75rem; border: 1px solid currentColor; border-radius: 6px; font-size: 0.9rem; }
.site-menu__toggle::-webkit-details-marker { display: none; }
.site-menu__toggle::marker { content: ""; }
.site-menu__toggle svg { width: 1.25rem; height: 1.25rem; }
.site-menu__nav { position: absolute; right: 0; top: calc(100% + 0.5rem); z-index: 60; min-width: 12rem;
  padding: 0.75rem 1rem; background: var(--brand-bg, var(--template-surface, var(--template-bg, #fff)));
  border: 1px solid var(--template-border, rgba(127,127,127,0.3)); border-radius: 8px;
  box-shadow: 0 8px 24px rgba(0,0,0,0.12); }
.site-menu__nav ul { display: flex; flex-direction: column; gap: 0.5rem; list-style: none; margin: 0; padding: 0; }
.site-footer__columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr)); gap: 1.5rem;
  text-align: left; margin: 0 0 1.25rem; }
.site-footer__heading { font-size: 0.8rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; margin: 0 0 0.5rem; }
.site-footer__col ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.35rem; }
.site-footer__links { display: flex; flex-wrap: wrap; justify-content: center; gap: 0.5rem 1.25rem; list-style: none; margin: 0 0 0.75rem; padding: 0; }
.site-footer__social { display: flex; flex-wrap: wrap; justify-content: center; gap: 0.75rem; list-style: none; margin: 0 0 0.75rem; padding: 0; }
.site-footer__social-link { display: inline-flex; padding: 0.25rem; color: inherit; }
.site-footer__social-link svg { width: 1.25rem; height: 1.25rem; }
.site-footer__text { margin: 0 0 0.5rem; white-space: pre-line; }
.site-footer__copy { margin: 0; }
.site-footer--columns .site-footer__columns { padding-bottom: 1.25rem; border-bottom: 1px solid var(--template-border, rgba(127,127,127,0.3)); }
.site-footer--social .site-footer__social { gap: 1.25rem; margin-bottom: 1.25rem; }
.site-footer--social .site-footer__social-link svg { width: 1.75rem; height: 1.75rem; }
@media (max-width: 768px) {
  .site-header--centered, .site-header--split { flex-direction: column; align-items: center; text-align: center; }
  .site-header--minimal { flex-direction: row; align-items: center; }
  .site-nav--split { flex-wrap: wrap; gap: 0.75rem 1.5rem; }
  .site-nav--split .site-brand { order: -1; flex-basis: 100%; justify-content: center; }
  .site-nav--split .site-nav__start, .site-nav--split .site-nav__end { flex: 0 1 auto; justify-content: center; }
  .site-footer__columns { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 480px) {
  .site-footer__columns { grid-template-columns: 1fr; }
}
"""

CSS_MODULES: dict[str, str] = {
    "chrome": CHROME_CSS,  # T-43: chrome v2 header/footer, added when the site renders chrome v2
    "sections": SECTIONS_CSS,
}
