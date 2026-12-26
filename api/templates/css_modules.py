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
# Wide (T-60c): grows up to 72rem but stops short of the page gutter. max(2rem, 2 x spacing unit) is
# never less than any template's .main-content inline padding (2rem / 1.5rem frozen, or the same
# multiples of the spacing unit with tokens schema 2; 1rem or 1 unit at <=768px), so on phones a wide
# section is the page column and at 1440px it is 72rem as before. Its own padding is untouched.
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
.b-section--w-wide {
  margin-inline: min(0px, calc(50% - min(50vw - max(2rem, var(--brand-space, var(--template-spacing, 1rem)) * 2), 36rem)));
}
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
# .site-header / .site-title / .site-nav / .site-footer rules, which this module layers on. The current
# nav item and its group's summary read --brand-primary-ink (T-60a): raw primary fails as text with a
# light primary, and derived_colors_css is always emitted with this module.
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
.site-nav [aria-current="page"], .site-menu__nav [aria-current="page"] { color: var(--brand-primary-ink); }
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
/* Site menu: dropdown groups and the no-JS mobile menu (ADR-0004 §4, T-48) */
.site-nav__group { position: relative; }
.site-nav__group > details > summary { list-style: none; display: inline-flex; align-items: center; gap: 0.4rem;
  cursor: pointer; font: inherit; color: inherit; }
.site-nav__group > details > summary::-webkit-details-marker { display: none; }
.site-nav__group > details > summary::marker { content: ""; }
.site-nav__group > details > summary::after { content: ""; width: 0.35em; height: 0.35em; border: solid currentColor;
  border-width: 0 2px 2px 0; transform: translateY(-25%) rotate(45deg); }
.site-nav__group > details[open] > summary::after { transform: translateY(25%) rotate(-135deg); }
.site-nav__group:has([aria-current="page"]) > details > summary { color: var(--brand-primary-ink); }
.site-nav .site-nav__group ul { position: absolute; left: 0; top: calc(100% + 0.5rem); z-index: 60; min-width: 12rem;
  display: flex; flex-direction: column; flex-wrap: nowrap; gap: 0.5rem; margin: 0; padding: 0.75rem 1rem;
  list-style: none; text-align: left; background: var(--brand-bg, var(--template-surface, var(--template-bg, #fff)));
  border: 1px solid var(--template-border, rgba(127,127,127,0.3)); border-radius: 8px;
  box-shadow: 0 8px 24px rgba(0,0,0,0.12); }
.site-nav .site-nav__group:last-child ul { left: auto; right: 0; }
.site-menu__nav .site-nav__group ul { margin: 0.5rem 0 0; padding: 0 0 0 1rem; }
@media (min-width: 769px) {
  .site-header:not(.site-header--minimal) .site-menu { display: none; }
}
@media (max-width: 768px) {
  .site-header .site-nav:not(.site-nav--split), .site-nav--split .site-nav__start, .site-nav--split .site-nav__end { display: none; }
  .site-header--centered .site-menu, .site-header--split .site-menu { margin: 0 auto; }
}
"""

# T-53 block variants. Each family is declared by its BlockSpec.css only for non-default props, so a
# block on defaults pulls in none of it. Class names come from the closed enums in blocks.catalog.
HERO_VARIANTS_CSS = """
/* Hero variants (T-53) */
.b-hero--right { text-align: right; }
.b-hero--right .b-hero__image { margin-right: 0; }
.b-hero--split-left, .b-hero--split-right {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); align-items: center; gap: 2rem;
}
.b-hero--split-left .b-hero__image, .b-hero--split-right .b-hero__image { width: 100%; margin: 0; }
.b-hero--split-right .b-hero__image { order: 2; }
.b-hero--h-medium, .b-hero--h-tall, .b-hero--h-full {
  display: flex; flex-direction: column; justify-content: center;
}
.b-hero--h-medium { min-height: 50vh; }
.b-hero--h-tall { min-height: 75vh; }
.b-hero--h-full { min-height: 100vh; min-height: 100svh; }
.b-hero--h-medium.b-hero--split-left, .b-hero--h-medium.b-hero--split-right,
.b-hero--h-tall.b-hero--split-left, .b-hero--h-tall.b-hero--split-right,
.b-hero--h-full.b-hero--split-left, .b-hero--h-full.b-hero--split-right { display: grid; }
.b-button--alt {
  background: transparent;
  color: var(--brand-primary, var(--template-primary, #2563eb));
  box-shadow: inset 0 0 0 2px currentColor;
}
.b-hero__cta + .b-hero__cta { margin-left: 0.75rem; }
.b-section--bg-brand .b-hero__cta.b-button--alt, .b-section--overlay-dark .b-hero__cta.b-button--alt,
.b-section--overlay-light .b-hero__cta.b-button--alt { background: transparent; color: inherit; }
@media (max-width: 768px) {
  .b-hero--split-left, .b-hero--split-right { grid-template-columns: 1fr; }
  .b-hero--split-right .b-hero__image { order: 0; }
}
"""

GALLERY_VARIANTS_CSS = """
/* Gallery variants (T-53) */
.b-gallery--5 { grid-template-columns: repeat(5, 1fr); }
.b-gallery figcaption { font-size: 0.875rem; color: var(--template-muted, #6b7280); margin-top: 0.5rem; }
.b-gallery--masonry { display: block; columns: 3; column-gap: 1rem; }
.b-gallery--masonry.b-gallery--2 { columns: 2; }
.b-gallery--masonry.b-gallery--4 { columns: 4; }
.b-gallery--masonry.b-gallery--5 { columns: 5; }
.b-gallery--masonry figure { break-inside: avoid; margin: 0 0 1rem; }
.b-gallery--aspect-square .b-gallery__img,
.b-gallery--aspect-landscape .b-gallery__img,
.b-gallery--aspect-portrait .b-gallery__img { object-fit: cover; }
.b-gallery--aspect-square .b-gallery__img { aspect-ratio: 1 / 1; }
.b-gallery--aspect-landscape .b-gallery__img { aspect-ratio: 4 / 3; }
.b-gallery--aspect-portrait .b-gallery__img { aspect-ratio: 3 / 4; }
@media (max-width: 768px) {
  .b-gallery--5 { grid-template-columns: repeat(2, 1fr); }
  .b-gallery--masonry, .b-gallery--masonry.b-gallery--4, .b-gallery--masonry.b-gallery--5 { columns: 2; }
}
"""

# Tones read the derived colours, so site_compiler.DERIVED_COLOR_MODULES includes this module.
# accent is used as a 4px rule on the tinted box only, so text contrast never depends on it.
CTA_VARIANTS_CSS = """
/* Call to action variants (T-53) */
.b-cta--split {
  display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 1.5rem;
  text-align: left;
}
.b-cta--split .b-cta__body > :last-child { margin-bottom: 0; }
.b-cta--boxed {
  max-width: 42rem; margin-inline: auto; padding: 2.5rem 2rem;
  border: 1px solid var(--template-border, rgba(127,127,127,0.25));
  border-radius: var(--brand-radius, 8px);
  box-shadow: 0 8px 24px rgba(0,0,0,0.08);
}
.b-cta--tone-plain { background: transparent; border-color: transparent; box-shadow: none; }
.b-cta--tone-brand {
  background: var(--brand-primary, var(--template-primary, #2563eb));
  border-color: transparent;
  color: var(--brand-on-primary);
  --template-text: var(--brand-on-primary);
  --template-heading: var(--brand-on-primary);
  --template-muted: var(--brand-on-primary);
}
.b-cta--tone-brand .b-cta__heading, .b-cta--tone-brand .b-cta__text { color: inherit; }
.b-cta--tone-brand .b-button {
  background: var(--brand-on-primary);
  color: var(--brand-primary, var(--template-primary, #2563eb));
}
.b-cta--tone-accent {
  background: var(--brand-tint);
  border: 0;
  border-top: 4px solid var(--brand-accent, var(--brand-primary, var(--template-primary, #2563eb)));
}
@media (max-width: 768px) {
  .b-cta--split { grid-template-columns: 1fr; }
}
"""

LIST_VARIANTS_CSS = """
/* Post and event list variants (T-53) */
.b-postlist--cards .b-postlist__list, .b-eventlist--cards .b-eventlist__list {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1rem;
}
.b-postlist--cols-2 .b-postlist__list, .b-eventlist--cols-2 .b-eventlist__list { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.b-postlist--cols-4 .b-postlist__list, .b-eventlist--cols-4 .b-eventlist__list { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.b-postlist--cards .b-postlist__list li, .b-eventlist--cards .b-eventlist__list li {
  display: flex; flex-direction: column; align-items: flex-start; gap: 0.4rem; padding: 1rem;
  border: 1px solid var(--template-border, rgba(127,127,127,0.25));
  border-radius: var(--brand-radius, 8px);
  background: var(--template-surface, transparent);
}
.b-postlist__image { display: block; width: 100%; height: auto; aspect-ratio: 16 / 9; object-fit: cover;
  border-radius: var(--brand-radius, 6px); }
.b-postlist:not(.b-postlist--cards) .b-postlist__image { max-width: 12rem; margin-bottom: 0.5rem; }
.b-postlist__date { display: block; font-size: 0.875rem; color: var(--template-muted, #6b7280); }
.b-postlist--cards .b-postlist__excerpt { margin: 0; }
@media (max-width: 768px) {
  .b-postlist--cards .b-postlist__list, .b-eventlist--cards .b-eventlist__list { grid-template-columns: 1fr; }
}
"""

# T-50 new blocks A. One module per block, always declared when the block renders. Colours come
# from the site/template variables only. Features icons, Stats values and the highlighted Pricing
# plan read the derived colours (--brand-tint / --brand-primary-ink), so those three modules are in
# site_compiler.DERIVED_COLOR_MODULES. Inside a brand or overlay section the text switches to the
# on-colour (sections module), so these blocks drop their own tints there and inherit the colour.
# accent (ADR-0004 §1.1) is used for the testimonial quote mark only.
_ON_COLOUR = ".b-section--bg-brand, .b-section--overlay-dark, .b-section--overlay-light"

FEATURES_CSS = f"""
/* Features (T-50) */
.b-features {{ margin-bottom: 1.5rem; }}
.b-features__heading {{ font-size: 1.75rem; font-weight: 700; margin: 0 0 0.5rem; }}
.b-features__intro {{ color: var(--template-muted, #6b7280); margin: 0 0 1.5rem; max-width: 42rem; }}
.b-features__list {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1.5rem 2rem;
  list-style: none; margin: 0; padding: 0; }}
.b-features--cols-2 .b-features__list {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.b-features--cols-4 .b-features__list {{ grid-template-columns: repeat(4, minmax(0, 1fr)); }}
.b-features__item {{ display: flex; flex-direction: column; align-items: flex-start; gap: 0.5rem; }}
.b-features__icon {{ display: inline-flex; align-items: center; justify-content: center; width: 3rem; height: 3rem;
  border-radius: var(--brand-radius, 12px); background: var(--brand-tint); color: var(--brand-primary-ink); }}
.b-features__icon svg {{ width: 1.5rem; height: 1.5rem; }}
.b-features__title {{ font-size: 1.15rem; font-weight: 600; margin: 0.25rem 0 0; }}
.b-features__text {{ margin: 0; color: var(--template-muted, #6b7280); }}
.b-features__link {{ color: var(--brand-primary-ink); font-weight: 600; }}
.b-section--align-center .b-features__item {{ align-items: center; }}
.b-section--align-center .b-features__intro {{ margin-inline: auto; }}
:is({_ON_COLOUR}) .b-features__icon {{ background: transparent; color: inherit; box-shadow: inset 0 0 0 2px currentColor; }}
:is({_ON_COLOUR}) .b-features__link {{ color: inherit; }}
@media (max-width: 1024px) {{
  .b-features--cols-4 .b-features__list {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
}}
@media (max-width: 768px) {{
  .b-features__list, .b-features--cols-2 .b-features__list, .b-features--cols-4 .b-features__list {{
    grid-template-columns: 1fr; }}
}}
"""

TESTIMONIALS_CSS = f"""
/* Testimonials (T-50) */
.b-testimonials {{ margin-bottom: 1.5rem; }}
.b-testimonials__heading {{ font-size: 1.75rem; font-weight: 700; margin: 0 0 1.25rem; }}
.b-testimonials__list {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr)); gap: 1.5rem;
  list-style: none; margin: 0; padding: 0; }}
.b-testimonials__figure {{ display: flex; flex-direction: column; justify-content: space-between; gap: 1rem;
  height: 100%; margin: 0; padding: 1.5rem; border: 1px solid var(--template-border, rgba(127,127,127,0.25));
  border-radius: var(--brand-radius, 8px); }}
.b-testimonials__quote {{ margin: 0; padding: 0; border: 0; font-style: normal; }}
.b-testimonials__quote::before {{ content: "\\201C"; display: block; height: 2rem; font-size: 3rem; line-height: 1;
  font-family: Georgia, serif;
  color: var(--brand-accent, var(--template-accent, var(--brand-primary, var(--template-primary, #2563eb)))); }}
.b-testimonials__quote p {{ margin: 0; white-space: pre-line; }}
.b-testimonials__cite {{ display: grid; grid-template-columns: auto 1fr; align-items: center; column-gap: 0.75rem;
  font-style: normal; }}
.b-testimonials__avatar {{ grid-row: span 2; width: 3rem; height: 3rem; border-radius: 50%; object-fit: cover; }}
.b-testimonials__name {{ grid-column: 2; font-weight: 600; }}
.b-testimonials__role {{ grid-column: 2; font-size: 0.875rem; color: var(--template-muted, #6b7280); }}
.b-testimonials--single .b-testimonials__list {{ grid-template-columns: 1fr; max-width: 48rem; margin-inline: auto; }}
.b-testimonials--single .b-testimonials__figure {{ border: 0; padding: 1rem 0; text-align: center; align-items: center; }}
.b-testimonials--single .b-testimonials__quote {{ font-size: 1.5rem; line-height: 1.45; }}
.b-testimonials--single .b-testimonials__quote::before {{ height: 2.5rem; font-size: 4rem; }}
.b-testimonials--single .b-testimonials__cite {{ text-align: left; }}
:is({_ON_COLOUR}) .b-testimonials__figure {{ border-color: currentColor; }}
:is({_ON_COLOUR}) .b-testimonials__quote::before {{ color: inherit; }}
@media (max-width: 768px) {{
  .b-testimonials--single .b-testimonials__quote {{ font-size: 1.2rem; }}
}}
"""

PRICING_CSS = f"""
/* Pricing table (T-50) */
.b-pricing {{ margin-bottom: 1.5rem; }}
.b-pricing__heading {{ font-size: 1.75rem; font-weight: 700; margin: 0 0 1.25rem; }}
.b-pricing__plans {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1.5rem; align-items: stretch;
  list-style: none; margin: 0; padding: 0; }}
.b-pricing--n-1 .b-pricing__plans {{ grid-template-columns: minmax(0, 24rem); justify-content: center; }}
.b-pricing--n-2 .b-pricing__plans {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.b-pricing--n-4 .b-pricing__plans {{ grid-template-columns: repeat(4, minmax(0, 1fr)); }}
.b-pricing__plan {{ display: flex; flex-direction: column; gap: 0.75rem; padding: 1.75rem 1.5rem;
  border: 1px solid var(--template-border, rgba(127,127,127,0.25)); border-radius: var(--brand-radius, 8px); }}
.b-pricing__plan--highlighted {{ border: 2px solid var(--brand-primary, var(--template-primary, #2563eb));
  background: var(--brand-tint); }}
.b-pricing__name {{ font-size: 1.15rem; font-weight: 600; margin: 0; }}
.b-pricing__price {{ margin: 0; }}
.b-pricing__amount {{ font-size: 2.25rem; font-weight: 700; line-height: 1.1; }}
.b-pricing__period {{ color: var(--template-muted, #6b7280); }}
.b-pricing__features {{ flex: 1; list-style: none; margin: 0; padding: 0; }}
.b-pricing__features li {{ padding: 0.35rem 0; border-bottom: 1px solid var(--template-border, rgba(127,127,127,0.2)); }}
.b-pricing__features li:last-child {{ border-bottom: 0; }}
.b-pricing__cta {{ align-self: stretch; text-align: center; margin-top: 0.5rem; }}
:is({_ON_COLOUR}) .b-pricing__plan {{ border-color: currentColor; }}
:is({_ON_COLOUR}) .b-pricing__plan--highlighted {{ background: transparent; border-width: 3px; }}
:is({_ON_COLOUR}) .b-pricing__features li {{ border-color: currentColor; }}
@media (max-width: 1024px) {{
  .b-pricing__plans, .b-pricing--n-4 .b-pricing__plans {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
}}
@media (max-width: 768px) {{
  .b-pricing__plans, .b-pricing--n-2 .b-pricing__plans, .b-pricing--n-4 .b-pricing__plans {{
    grid-template-columns: 1fr; }}
}}
"""

FAQ_CSS = """
/* FAQ (T-50): native details/summary, no JavaScript */
.b-faq { margin-bottom: 1.5rem; }
.b-faq__heading { font-size: 1.75rem; font-weight: 700; margin: 0 0 1rem; }
.b-faq__list { border-top: 1px solid var(--template-border, rgba(127,127,127,0.25)); }
.b-faq__item { border-bottom: 1px solid var(--template-border, rgba(127,127,127,0.25)); }
.b-faq__question { display: flex; justify-content: space-between; align-items: center; gap: 1rem;
  padding: 1rem 0; font-weight: 600; cursor: pointer; list-style: none; }
.b-faq__question::-webkit-details-marker { display: none; }
.b-faq__question::marker { content: ""; }
.b-faq__question::after { content: "+"; flex: none; font-size: 1.25rem; line-height: 1; }
.b-faq__item[open] > .b-faq__question::after { content: "\\2212"; }
.b-faq__question:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.b-faq__answer { padding: 0 0 1rem; }
.b-faq__answer > :first-child { margin-top: 0; }
.b-faq__answer > :last-child { margin-bottom: 0; }
"""

STATS_CSS = f"""
/* Stats (T-50) */
.b-stats {{ margin-bottom: 1.5rem; }}
.b-stats__heading {{ font-size: 1.75rem; font-weight: 700; margin: 0 0 1.25rem; }}
.b-stats__list {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr)); gap: 1.5rem; margin: 0; }}
.b-stats__item {{ display: flex; flex-direction: column-reverse; gap: 0.25rem; }}
.b-stats__value {{ margin: 0; font-size: 2.5rem; font-weight: 700; line-height: 1.1; color: var(--brand-primary-ink); }}
.b-stats__label {{ color: var(--template-muted, #6b7280); }}
.b-section--align-center .b-stats__item {{ align-items: center; }}
:is({_ON_COLOUR}) .b-stats__value {{ color: inherit; }}
@media (max-width: 768px) {{
  .b-stats__list {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .b-stats__value {{ font-size: 2rem; }}
}}
"""

IMAGE_TEXT_CSS = """
/* Image + text split (T-50) */
.b-imagetext { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 2rem; align-items: center;
  margin-bottom: 1.5rem; }
.b-imagetext--valign-top { align-items: start; }
.b-imagetext--valign-bottom { align-items: end; }
.b-imagetext--right .b-imagetext__media { order: 2; }
.b-imagetext__body:only-child { grid-column: 1 / -1; }
.b-imagetext__img { display: block; width: 100%; height: auto; border-radius: var(--brand-radius, 8px); }
.b-imagetext__heading { font-size: 1.75rem; font-weight: 700; margin: 0 0 0.75rem; }
.b-imagetext__text { margin-bottom: 1.25rem; }
.b-imagetext__text > :last-child { margin-bottom: 0; }
@media (max-width: 768px) {
  .b-imagetext { grid-template-columns: 1fr; gap: 1.25rem; }
  .b-imagetext--right .b-imagetext__media { order: 0; }
}
"""

# T-51 new blocks B. Same rules as T-50: one module per block, always declared when the block renders,
# colours from the site/template variables only, on-colour sections inherit. Button group secondary
# and outline buttons, card and team links and the banner tones read the derived colours, so those
# modules are in site_compiler.DERIVED_COLOR_MODULES. accent (ADR-0004 §1.1) is the banner's accent
# tone rule only. Button group modifiers use two classes, (0,2,0), so they beat the site style
# .b-button rule sets (one class, emitted last) but keep the site's button radius.
# On a coloured section (brand, overlays) the secondary button is see-through with a thin ring, so
# its text has exactly the section's contrast (on(primary) >= 4.5:1, the overlays' 4.74:1 / 6.23:1).
# A tinted background there always lowers it: T-60 K7 measured 3.8:1 (Coastal) and 3.97:1
# (Terracotta) with the earlier 18% currentColor mix. The 2px solid ring stays the outline's.
TEAM_CSS = f"""
/* Team (T-51) */
.b-team {{ margin-bottom: 1.5rem; }}
.b-team__heading {{ font-size: 1.75rem; font-weight: 700; margin: 0 0 1.25rem; }}
.b-team__list {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr)); gap: 2rem 1.5rem;
  list-style: none; margin: 0; padding: 0; }}
.b-team__member {{ display: flex; flex-direction: column; align-items: flex-start; gap: 0.35rem; }}
.b-team__photo {{ display: block; width: 100%; height: auto; aspect-ratio: 1 / 1; object-fit: cover;
  border-radius: var(--brand-radius, 8px); margin-bottom: 0.5rem; }}
.b-team__name {{ font-size: 1.15rem; font-weight: 600; margin: 0; }}
.b-team__role {{ margin: 0; font-size: 0.9rem; font-weight: 600; color: var(--brand-primary-ink); }}
.b-team__bio {{ margin: 0; color: var(--template-muted, #6b7280); }}
.b-team__social {{ display: flex; flex-wrap: wrap; gap: 0.25rem; list-style: none; margin: 0.25rem 0 0; padding: 0; }}
.b-team__social-link {{ display: inline-flex; padding: 0.35rem; color: inherit; border-radius: 6px; }}
.b-team__social-link:hover {{ color: var(--brand-primary-ink); }}
.b-team__social-link svg {{ width: 1.25rem; height: 1.25rem; }}
.b-section--align-center .b-team__member {{ align-items: center; }}
.b-section--align-center .b-team__social {{ justify-content: center; }}
:is({_ON_COLOUR}) .b-team__role, :is({_ON_COLOUR}) .b-team__social-link:hover {{ color: inherit; }}
@media (max-width: 480px) {{
  .b-team__list {{ grid-template-columns: 1fr; }}
}}
"""

LOGO_ROW_CSS = """
/* Logo row (T-51) */
.b-logos { margin-bottom: 1.5rem; }
.b-logos__heading { font-size: 1.25rem; font-weight: 600; margin: 0 0 1rem; color: var(--template-muted, #6b7280); }
.b-logos__list { display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: 1.5rem 2.5rem;
  list-style: none; margin: 0; padding: 0; }
.b-logos__item { display: flex; align-items: center; }
.b-logos__link { display: inline-flex; border-radius: 4px; }
.b-logos__img { display: block; width: auto; max-width: 10rem; max-height: 3.5rem; height: auto; object-fit: contain; }
.b-logos--greyscale .b-logos__img { filter: grayscale(1); opacity: 0.75; transition: filter 0.2s, opacity 0.2s; }
.b-logos--greyscale .b-logos__link:hover .b-logos__img,
.b-logos--greyscale .b-logos__link:focus-visible .b-logos__img { filter: none; opacity: 1; }
.b-section--align-left .b-logos__list { justify-content: flex-start; }
.b-section--align-right .b-logos__list { justify-content: flex-end; }
@media (max-width: 768px) {
  .b-logos__list { gap: 1rem 1.5rem; }
  .b-logos__img { max-width: 7rem; max-height: 2.5rem; }
}
"""

SOCIAL_LINKS_CSS = """
/* Social links (T-51) */
.b-social { margin-bottom: 1.5rem; }
.b-social__list { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 0.75rem; list-style: none;
  margin: 0; padding: 0; }
.b-social__link { display: inline-flex; align-items: center; gap: 0.5rem; padding: 0.4rem; color: inherit;
  text-decoration: none; border-radius: 6px; }
.b-social__link svg { flex: none; width: 1.5rem; height: 1.5rem; }
.b-social__link:hover { opacity: 0.8; }
.b-social--icons_labels .b-social__list { gap: 0.5rem 1.25rem; }
.b-social__label { font-weight: 600; }
.b-section--align-center .b-social__list { justify-content: center; }
.b-section--align-right .b-social__list { justify-content: flex-end; }
"""

BUTTON_GROUP_CSS = f"""
/* Button group (T-51) */
.b-buttons {{ display: flex; flex-wrap: wrap; align-items: center; gap: 0.75rem; margin-bottom: 1.5rem; }}
.b-buttons--left {{ justify-content: flex-start; }}
.b-buttons--center, .b-section--align-center .b-buttons:not(.b-buttons--left, .b-buttons--right) {{
  justify-content: center; }}
.b-buttons--right, .b-section--align-right .b-buttons:not(.b-buttons--left, .b-buttons--center) {{
  justify-content: flex-end; }}
.b-buttons .b-buttons__button--secondary {{ background: var(--brand-tint); color: var(--brand-primary-ink);
  border: 0; padding: 0.65rem 1.4rem; }}
.b-buttons .b-buttons__button--outline {{ background: transparent; color: var(--brand-primary-ink);
  border: 0; padding: 0.65rem 1.4rem; box-shadow: inset 0 0 0 2px currentColor; }}
:is({_ON_COLOUR}) .b-buttons .b-buttons__button--secondary {{
  background: transparent; color: inherit;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor 45%, transparent); }}
:is({_ON_COLOUR}) .b-buttons .b-buttons__button--outline {{ background: transparent; color: inherit; }}
@media (max-width: 480px) {{
  .b-buttons {{ flex-direction: column; align-items: stretch; }}
  .b-buttons .b-buttons__button {{ text-align: center; }}
}}
"""

CARD_GRID_CSS = f"""
/* Card grid (T-51) */
.b-cards {{ margin-bottom: 1.5rem; }}
.b-cards__heading {{ font-size: 1.75rem; font-weight: 700; margin: 0 0 1.25rem; }}
.b-cards__list {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1.5rem; list-style: none;
  margin: 0; padding: 0; }}
.b-cards--cols-2 .b-cards__list {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.b-cards--cols-4 .b-cards__list {{ grid-template-columns: repeat(4, minmax(0, 1fr)); }}
.b-cards__card {{ display: flex; flex-direction: column; overflow: hidden; text-align: left;
  border: 1px solid var(--template-border, rgba(127,127,127,0.25)); border-radius: var(--brand-radius, 8px);
  background: var(--template-surface, transparent); }}
.b-cards__img {{ display: block; width: 100%; height: auto; aspect-ratio: 16 / 10; object-fit: cover; }}
.b-cards__body {{ display: flex; flex: 1; flex-direction: column; align-items: flex-start; gap: 0.5rem;
  padding: 1.25rem; }}
.b-cards__title {{ font-size: 1.15rem; font-weight: 600; margin: 0; }}
.b-cards__title-link {{ color: inherit; text-decoration: none; }}
.b-cards__title-link:hover {{ text-decoration: underline; }}
.b-cards__text {{ margin: 0; color: var(--template-muted, #6b7280); }}
.b-cards__link {{ margin-top: auto; padding-top: 0.25rem; font-weight: 600; color: var(--brand-primary-ink); }}
:is({_ON_COLOUR}) .b-cards__card {{ border-color: currentColor; background: transparent; }}
:is({_ON_COLOUR}) .b-cards__link {{ color: inherit; }}
@media (max-width: 1024px) {{
  .b-cards__list, .b-cards--cols-4 .b-cards__list {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
}}
@media (max-width: 768px) {{
  .b-cards__list, .b-cards--cols-2 .b-cards__list, .b-cards--cols-4 .b-cards__list {{ grid-template-columns: 1fr; }}
}}
"""

# Banner tones: info is a neutral box (text keeps the page colours), brand is the primary colour with
# its on-colour (>= 4.5:1, ADR-0004 §1.2), accent is the tint with a 4px accent rule (text contrast
# never depends on the accent colour).
BANNER_CSS = f"""
/* Banner (T-51): static, no dismiss, no JavaScript */
.b-banner {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.75rem 1.5rem;
  margin-bottom: 1.5rem; padding: 1rem 1.25rem; border-radius: var(--brand-radius, 8px); }}
.b-banner__text {{ flex: 1 1 16rem; margin: 0; font-weight: 600; }}
.b-banner__button {{ flex: none; }}
.b-banner--info {{ background: rgba(127, 127, 127, 0.1); border: 1px solid var(--template-border, rgba(127,127,127,0.3)); }}
.b-banner--brand {{ background: var(--brand-primary, var(--template-primary, #2563eb)); color: var(--brand-on-primary); }}
.b-banner--brand .b-button {{ background: var(--brand-on-primary); color: var(--brand-primary, var(--template-primary, #2563eb)); }}
.b-banner--accent {{ background: var(--brand-tint);
  border-left: 4px solid var(--brand-accent, var(--brand-primary, var(--template-primary, #2563eb))); }}
.b-section--align-center .b-banner {{ justify-content: center; text-align: center; }}
:is({_ON_COLOUR}) .b-banner {{ background: transparent; color: inherit; border: 2px solid currentColor; }}
@media (max-width: 480px) {{
  .b-banner {{ flex-direction: column; align-items: stretch; text-align: center; }}
  .b-banner__text {{ flex: 0 1 auto; }}
}}
"""

# T-60d (T-60 fix list K3, K4, K9). Added by compile_site only behind the ADR-0004 opt-in triggers (site
# ``style`` present, chrome v2, or the ``sections`` module in use), so sites that have not opted in stay
# byte-identical (ADR-0004 §0). Static: no tenant input, no variables.
# K3 (WCAG 1.4.1): links in prose (``.content``: RichText, FAQ answers, ImageText text, legacy page and
# post bodies) are underlined, not told apart by colour alone. (0,1,1) after render_css() beats every
# template's ``a { text-decoration: none }``; button-styled links keep their own higher-specificity rules.
A11Y_PROSE_LINKS_CSS = ".content a { text-decoration: underline; }\n"
A11Y_CSS = (
    "\n/* Accessibility (T-60d): opted-in sites only */\n"
    + A11Y_PROSE_LINKS_CSS
    # K9: every template's frozen render_css() sets html { scroll-behavior: smooth; }.
    + "@media (prefers-reduced-motion: reduce) {\n  html { scroll-behavior: auto; }\n}\n"
    # K4: the chrome v2 home page's h1 when it does not start with a Hero heading (the site name).
    + ".visually-hidden { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;"
    " overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }\n"
)

CSS_MODULES: dict[str, str] = {
    "a11y": A11Y_CSS,  # T-60d: K3, K4, K9; added when a site opts in (style, chrome v2 or sections)
    "chrome": CHROME_CSS,  # T-43: chrome v2 header/footer, added when the site renders chrome v2
    "cta-variants": CTA_VARIANTS_CSS,  # T-53
    "gallery-variants": GALLERY_VARIANTS_CSS,  # T-53
    "hero-variants": HERO_VARIANTS_CSS,  # T-53
    "list-variants": LIST_VARIANTS_CSS,  # T-53: PostList and EventList
    "sections": SECTIONS_CSS,
    # T-50 new blocks A, one module per block type
    "faq": FAQ_CSS,
    "features": FEATURES_CSS,
    "image-text": IMAGE_TEXT_CSS,
    "pricing": PRICING_CSS,
    "stats": STATS_CSS,
    "testimonials": TESTIMONIALS_CSS,
    # T-51 new blocks B, one module per block type
    "banner": BANNER_CSS,
    "button-group": BUTTON_GROUP_CSS,
    "card-grid": CARD_GRID_CSS,
    "logo-row": LOGO_ROW_CSS,
    "social-links": SOCIAL_LINKS_CSS,
    "team": TEAM_CSS,
}
