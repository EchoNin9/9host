# Site templates, tokens and blocks

How a tenant site gets its look: the five platform templates, the design tokens, the site style
layered on top, header and footer layouts, the 24 blocks with their props and variants, and how
to add a block, a font, a palette or pairing, a section pattern or a page layout.

This file owns the **CSS custom properties, layouts, block props and the "how to add" recipes**.
Other facts live elsewhere, and this file links to them instead of repeating them:

| For | Read |
|---|---|
| Stored field shapes: site `style`, `nav`, `header`/`footer`, section props and fonts, `page_order`, `home_page`, per-page SEO, template versions and `tokens_schema: 2` | [`docs/SCHEMA.md`](SCHEMA.md) (Site, Site Template, Content Entities) |
| Endpoints (templates, canvas CSS, chrome preview, fonts, page manager, autosave) | [`docs/API.md`](API.md) |
| Design and authoring conventions (style precedence, opt-in-only changes, parity goldens, CSP limits) | [`AGENTS.md`](../AGENTS.md) |
| Terms (token, palette, pairing, primary ink, chrome, golden…) | [`GLOSSARY.md`](../GLOSSARY.md) |
| Fonts, icons, patterns | [`docs/FONTS.md`](FONTS.md), [`docs/ICONS.md`](ICONS.md), [`docs/PATTERNS.md`](PATTERNS.md) |
| Design decisions | [ADR-0003](adr/0003-wysiwyg-templates.md) (block editor), [ADR-0004](adr/0004-site-style-chrome-and-sections.md) (style, chrome, sections) |
| Batch scripts (`seed_templates`, `republish_all_sites`, `golden_sites`) | [`docs/BATCH_JOBS.md`](BATCH_JOBS.md) |

**Python is the truth.** `api/blocks/` and `api/templates/` produce the published HTML and CSS. The
editor's React canvas (`frontend/src/editor/`) mirrors that output, and shared golden fixtures fail
both test suites when the two drift (see "Parity goldens" below).

---

## 1. Templates

| Slug | Name | Tier | Renderer (`api/templates/`) |
|---|---|---|---|
| `business-generic` | Business Generic | PRO | `business_generic.py` |
| `cafe-restaurant` | Café & Restaurant | PRO | `cafe_restaurant.py` |
| `musician-band` | Musician / Band | FREE | `musician_band.py` |
| `personal-resume` | Personal Resume | FREE | `personal_resume.py` |
| `personal-tech` | Personal Tech | FREE | `personal_tech.py` |
| `professional-services` | Professional Services | PRO | `professional_services.py` |
| `writer-journal` | Writer / Journal | FREE | `writer_journal.py` |
| `boutique-studio` | Boutique Studio & Agency | BUSINESS | `boutique_studio.py` |
| `creative-portfolio` | Creative Portfolio | PRO | `creative_portfolio.py` |
| `saas-product` | SaaS & Product Launch | BUSINESS | `saas_product.py` |

All template renderers subclass `TemplateRenderer` (`api/templates/base_layout.py`) and are registered in
`TEMPLATE_RENDERERS` (`api/templates/__init__.py`). They share the block renderer, the chrome, the
CSS modules and the site style; a renderer adds only its own base CSS, `DEFAULT_COLORS`,
`DEFAULT_TOKENS`, `RADIUS_BASE` and a few hooks (`tokens_v2_css`, `palette_css`, `primary_ink_css`,
`muted_token_css`, `module_css`).

**Template versions** are stored data (`TEMPLATE#{slug}` / `V{NNNN}`; shape in SCHEMA): tokens,
presets, `header`/`footer`, and `allowed_blocks`, the explicit list of blocks the editor offers for
sites pinned to that version (the site detail returns it, T-52b). A site is pinned to one version and
keeps it until a superadmin or the owner updates it. `scripts/seed_templates.py` appends platform
versions in this order, each copying the latest version and changing one thing:

| Version (usual number) | Release | Change |
|---|---|---|
| `V0001` | ADR-0003 | presets, the 12 v1 blocks, legacy header and footer |
| `V0002` | T-47 | the renderer's `DEFAULT_TOKENS`, stored with `tokens_schema: 2` |
| `V0003` | T-50 | adds Features, Testimonials, PricingTable, FAQ, Stats, ImageText to `allowed_blocks` |
| `V0004` | T-51 | adds Team, LogoRow, SocialLinks, ButtonGroup, CardGrid, Banner |
| next | T-60b | contrast tokens (`muted`, `on_primary`, a darker `primary`) for the four templates that need them |
| next | T-60f | contrast tokens for `musician-band` and the `personal-resume` primary |

The seed never edits an existing version and never publishes: a superadmin publishes, and sites move
only when updated. Script flags are in `docs/BATCH_JOBS.md`.

**Published versions** (shared table, so the same on stage and app.echo9.net), all owner-approved,
from the T-60 fix list on JIN-58:

| Template | Published | Contents |
|---|---|---|
| `business-generic` | V5 | V4 (24 blocks, patterns, layouts) + T-60b `muted` |
| `musician-band` | V5 | V4 + T-60f `primary`, `on_primary`, `muted` |
| `personal-resume` | V6 | V5 (T-60b `muted`) + T-60f `primary` |
| `personal-tech` | V5 | V4 + T-60b `on_primary`, written as `tokens_schema: 2` |
| `professional-services` | V5 | V4 + T-60b `primary`, `secondary`, `muted` |
| `boutique-studio`, `cafe-restaurant`, `creative-portfolio`, `saas-product`, `writer-journal` | V1 | 24 blocks, 5 presets, `tokens_schema: 2` (JIN-440 D1) |

V4 of the first five was published on 11 Dec 2026 at 01:15 UTC, the T-60b versions at 06:52 UTC, and the
T-60f versions at 07:53 UTC. V1 of the other five was published on 24 Dec 2026 at 05:13 UTC (JIN-457).
New sites start on these versions. Existing sites keep their pin until the owner accepts the editor's
"Update" offer.

**Release checklist, after publishing a template version:** re-run the demo seed for that template
(`scripts/seed_demo_sites.py --site <slug>`, then with `--apply`; `docs/BATCH_JOBS.md`) so the live demo at
`https://<slug>.echo9.net` moves to the new version (the script runs `template-update`, then publishes).

---

## 2. How the layers stack

Lowest to highest, each layer only overrides what it sets:

1. **Renderer defaults**: the template's own CSS literals and `DEFAULT_COLORS`.
2. **Template tokens**: the pinned version's `tokens` (blocks sites only). Schema-2 tokens re-point
   the renderer's literals at `--template-*` variables (section 4).
3. **Site style**: `site.style`, edited in the Style panel. Sets `--brand-*` variables and fixed rule
   sets. Legacy `branding` colours and font apply only while `style` is absent.
4. **Section props and section fonts**: per block, scoped to that block's wrapper (section 7).

Derived colours (`--brand-on-primary`, `--brand-tint`, `--brand-primary-ink`) are computed in Python
from the *effective* primary, background and text (site style, else legacy branding, else tokens,
else `DEFAULT_COLORS`), so they always match whichever layer won.

### `style.css` order

`TemplateRenderer.render_site_css` is the single concatenation point (ADR-0004 §5.4). The order is
fixed:

| # | Part | Source | Emitted when |
|---|---|---|---|
| 1 | template CSS | `render_css()` | always |
| 2 | block CSS | `blocks_css()` | blocks sites |
| 3 | template tokens | `template_tokens_css(tokens)` | blocks sites with tokens |
| 4 | schema-2 token CSS | `tokens_v2.schema2_token_css` | pinned version has `tokens_schema: 2` and a valid token |
| 5 | CSS modules, sorted by key | `CSS_MODULES` in `api/templates/css_modules.py` | a rendered block uses the module; `chrome` with chrome v2; `a11y` when the site opts in (below) |
| 6 | `@font-face` | `fonts.catalog.font_face_css` | a catalogue web font is used (style, schema-2 tokens, section fonts) |
| 7 | derived colours | `site_style.derived_colors_css` | a used module is in `DERIVED_COLOR_MODULES` (`api/site_compiler.py`), or the style sets a colour or `button: outline\|soft` |
| 8 | site style, then primary ink | `site_style.site_style_block` | the site has `style` (primary ink only when it sets `primary`, `bg` or `text`, or `button: outline`) |
| 9 | section fonts | `site_style.section_fonts_css` | a rendered section sets `heading_font` or `body_font` |

Parts 3–9 are empty when unused, so a site that sets nothing new compiles byte-identically. Existing
CSS strings are frozen (ADR-0004 §0): new shared CSS goes in a new CSS module, and a renderer can
override a module with `module_css(key)`.

### Accessibility on opted-in sites (T-60d)

A site **opts in** when it has a site `style`, renders chrome v2, or uses the `sections` module
(`api/site_compiler.py`). Only opted-in sites get the following, so other sites stay byte-identical:
- the `a11y` CSS module: prose links (`.content a`: RichText, FAQ answers, ImageText text, page and
  post bodies) are underlined (WCAG 1.4.1), and `prefers-reduced-motion` turns off the templates'
  smooth scrolling;
- **one `<h1>` per page.** On chrome v2 the page title is an `<h1>` (the site title is a `<span>`).
  On the home page (`one_h1` in `base_layout.py`), a leading Hero heading becomes the `<h1>`; an
  authored leading `<h1>` is kept; otherwise a visually hidden `<h1>` with the site name goes first.
  The editor canvas still shows the Hero heading as `<h2>`; that difference is expected.

**Editor canvas.** `GET /api/templates/{slug}/css` returns parts 1–3 plus *every* module
(`canvas_css()`); with `?version=N` it also applies that version's tokens (parts 3–4) exactly as a
pinned site compiles them. Site style, primary ink, section fonts and `@font-face` are added by the
editor's TypeScript mirrors (`site-style.ts`, `canvas-colors.ts`, `fonts.ts`, `canvas-css.tsx`),
because that stylesheet is served from the API origin. The canvas also resets the admin app's own
`--brand-*` variables so they never leak into the preview (T-60h).

**Every code path compiles the same way.** Publish, draft publish, `golden_sites.py --from-table`
and `republish_all_sites.py` all build their inputs through `publish_handler._compile_inputs`.

---

## 3. Token list (CSS custom properties)

Tenants never write CSS. Every value below comes from a validated token, a closed enum, or Python
maths on validated colours.

### Template layer: `--template-*`

| Variable | Set by | Notes |
|---|---|---|
| `--template-primary`, `--template-secondary`, `--template-bg`, `--template-text` | version token (part 3); renderer CSS | `#hex` |
| `--template-accent` | schema-2 token `accent` | accent decorations fall back to it |
| `--template-muted`, `--template-on-primary` | schema-2 tokens `muted`, `on_primary` (T-60b) | `muted` re-points the renderer's muted text (`muted_token_css`); `on_primary` is button text on the template primary, ignored while legacy `branding.primary_color` applies |
| `--template-heading-font`, `--template-body-font` | schema-2 font tokens (part 4) | family plus fallback stack, resolved from the font catalogue |
| `--template-radius`, `--template-spacing` | tokens `radius`, `spacing` | `px` or `rem` lengths |
| `--template-surface`, `--template-border`, `--template-heading` | renderer CSS; site style `bg`/`text` re-derives them | surfaces, rules, headings |
| `--template-surface-hover`, `--template-accent-light`, `--template-mono`, `--template-font-sans`, `--template-font-serif` | renderer CSS only | template-specific; not tokens |

### Site layer: `--brand-*`

| Variable | Set by | Notes |
|---|---|---|
| `--brand-primary`, `--brand-secondary`, `--brand-accent`, `--brand-bg`, `--brand-text` | site style colours (part 8); legacy `branding_styles` sets primary, secondary, bg, text | site style `secondary` also sets `--template-secondary`; `bg`/`text` also set `--template-bg`/`--template-text` and the derived surface, border, muted and heading |
| `--brand-font`, `--brand-heading-font` | site style `body_font`, `heading_font` (legacy `branding.font_family` sets `--brand-font`) | |
| `--brand-radius` | site style `radius`: `none` 0, `sm` 4px, `md` 8px, `lg` 16px | |
| `--brand-space` | site style `spacing`: `compact` 0.75rem, `normal` 1rem, `relaxed` 1.375rem | drives the rhythm rule set |
| `--brand-on-primary` | derived (part 7) | white when it reaches 4.5:1 on the primary, else the better of white and `#111827` |
| `--brand-tint` | derived | background mixed 8% toward primary (14% on dark backgrounds), in OKLab |
| `--brand-primary-ink` | derived | **primary ink**: the primary stepped toward the text colour until it reaches 4.5:1 on both background and tint |

The colour maths are in `api/templates/colors.py`, mirrored in `frontend/src/editor/site-style.ts`.

### Section layer

| Variable / class | Set by |
|---|---|
| `--section-heading-font` | `.b-section--hf-{key}` (section `heading_font`); read by every heading inside that section |
| `.b-section--bf-{key}` | section `body_font`; sets `font-family` directly, body text inherits |

### Site style rule sets

Besides variables, site style emits fixed rule sets for the keys it sets (`api/templates/site_style.py`):
headings (`HEADING_SELECTORS`), corners (`RADIUS_SELECTORS`), the rhythm rule set, button styles
(`outline`, `pill`, `soft`), button text on the primary (`ON_PRIMARY_BUTTON_RULE`) and the primary-ink
rules (`PRIMARY_INK_RULES` plus the renderer's `primary_ink_css`). Key list and stored form: SCHEMA
"Site".

---

## 4. Template tokens, schema 2 (T-47, ADR-0004 §1.5)

A template version's `tokens` are the template's design values, authored as data by superadmins
(`api/template_schema.validate_tokens`). Every version written from T-47 on is stored with
`tokens_schema: 2`; versions stored before that are never reinterpreted.

| Token | Value | Variable |
|---|---|---|
| `primary`, `secondary`, `bg`, `text` | `#hex` (3–8 digits) | `--template-primary` … `--template-text` |
| `accent`, `muted`, `on_primary` | `#hex`, schema 2 only | `--template-accent`, `--template-muted`, `--template-on-primary` |
| `heading_font`, `body_font` | font-catalogue key with that role | `--template-heading-font`, `--template-body-font` |
| `radius`, `spacing` | `px`/`rem` length | `--template-radius`, `--template-spacing` |

For a blocks site pinned to a schema-2 version, part 4 of `style.css` holds: `:root` with the
resolved font tokens; the token-driven corner rules (keeping `blocks_css()` proportions at the
renderer's `RADIUS_BASE`) unless site style sets `radius`; the rhythm rule set unless site style sets
`spacing`; the CTA accent rule; the muted and on-primary rules; and the renderer's `tokens_v2_css()`.

`tokens_v2_css()` re-expresses the template's hard-coded values as variables, with the template's
literal as the last fallback: body and heading fonts, every corner radius (multiples of
`var(--brand-radius, var(--template-radius))`), hero and main padding (multiples of
`var(--brand-space, var(--template-spacing))`, `@media` overrides included), and accent decorations
(`var(--brand-accent, var(--brand-primary, var(--template-accent)))`). Print rules a re-expressed
rule would override are re-asserted after it.

**V0002 seed values** (`DEFAULT_TOKENS` on each renderer):

| Template | `primary` `secondary` `accent` `bg` `text` | Fonts (heading / body) | `radius` | `spacing` |
|---|---|---|---|---|
| `business-generic` | `#2563eb` `#3b82f6` `#2563eb` `#fafbfc` `#1f2937` | `system-serif` / `system-sans` | 8px | 1rem |
| `cafe-restaurant` | `#9a3412` `#166534` `#9a3412` `#fdf8f3` `#292018` | `system-serif` / `system-sans` | 8px | 1rem |
| `musician-band` | `#e11d48` `#7c3aed` `#e11d48` `#0f0f0f` `#f5f5f5` | `system-serif` / — | 8px | 1rem |
| `personal-resume` | `#2563eb` `#0c4a6e` `#2563eb` `#fafafa` `#334155` | `system-serif` / `system-sans` | 4px | 1rem |
| `personal-tech` | `#58a6ff` `#3fb950` `#58a6ff` `#0e1117` `#c9d1d9` | — / `system-sans` | 8px | 1rem |
| `professional-services` | `#0d9488` `#0f766e` `#0d9488` `#f8fafc` `#475569` | — / `system-sans` | 8px | 1rem |
| `writer-journal` | `#8c2d19` `#44403c` `#8c2d19` `#faf7f2` `#1c1917` | `system-serif` / `system-serif` | 4px | 1rem |
| `boutique-studio` | `#14532d` `#1f2937` `#14532d` `#f7f6f2` `#141815` | `system-serif` / `system-sans` | 4px | 1rem |
| `creative-portfolio` | `#e5a93c` `#94a3b8` `#e5a93c` `#111214` `#f3f4f6` | `system-sans` / `system-sans` | 2px | 1rem |
| `saas-product` | `#4338ca` `#0369a1` `#4338ca` `#ffffff` `#0f172a` | `system-sans` / `system-sans` | 8px | 1rem |

A dash means the template's own stack has no catalogue equivalent (or its headings use the body
face), so the literal stays. `api/tests/test_tokens_v2.py` proves V0002 renders every selector as
V0001 did, for screen, narrow, print and narrow print.

**Contrast releases** (`TOKEN_RELEASES` in `scripts/seed_templates.py`, values from each renderer's
`CONTRAST_TOKENS`) layer WCAG AA fixes on top:

| Release | Template | Tokens |
|---|---|---|
| T-60b | `business-generic` | `muted #4b5563` |
| T-60b | `personal-resume` | `muted #566375` |
| T-60b | `personal-tech` | `on_primary #0e1117` |
| T-60b | `professional-services` | `primary #0f766e`, `secondary #115e59`, `muted #566375` |
| T-60f | `musician-band` | `primary #f43f5e`, `on_primary #0f0f0f`, `muted #a3a3a3` |
| T-60f | `personal-resume` | `primary #1d4ed8` |

---

## 5. Header and footer (chrome v2, T-43 / T-48, ADR-0004 §3–§4)

All five renderers share `TemplateRenderer._chrome()`, so every template supports every layout. A
`Chrome` object (`api/templates/chrome.py`, built by `api/site_chrome.py`) is passed to every
`render_*`. A site renders chrome v2 only when it has `header`, `footer` or `nav`, or its pinned
version has a post-T-43 key; otherwise its legacy header and footer are byte-identical. Trigger,
precedence and field shapes: SCHEMA "Site" and "Site Template".

| Header `layout` | Markup |
|---|---|
| `classic` (default) | brand left, nav right |
| `centered` | brand centred above the nav |
| `minimal` | brand plus a `<details class="site-menu">` menu (no JavaScript) |
| `split` | nav split either side of a centred brand; falls back to `centered` with fewer than two nav items |

`sticky: true` adds `site-header--sticky`; the `chrome` module sets `scroll-padding-top`, so in-page
anchors aren't hidden under the header. `show_logo` and `show_title` toggle the brand parts.

| Footer `layout` | Markup |
|---|---|
| `simple` (default) | text, a row of links, copyright |
| `columns` | up to 4 headed link columns, 8 links each |
| `social` | icon links for the 14 networks in `api/templates/social_icons.py` (docs/ICONS.md) |

**Menu (nav model, `api/site_nav.py`).** Without `site.nav` the menu is the auto-nav: every page (in
`page_order`), then Blog, Events, Gallery. With `nav`, listed items come first (links, or group
parents with one dropdown level), hidden and unresolvable items are dropped, and `auto_add` appends
every auto-nav entry not already listed. Group parents render as a `<details>` dropdown. The editor
mirror is `frontend/src/editor/site-nav.ts`; limits and shape are in SCHEMA.

Markup contract (§3.2): a skip link to `#main` and `<main id="main">`; `a.site-brand` with
`span.site-title` (a logo's `alt` names the link when the title is hidden); `aria-current="page"` on
the current item; `MENU_ICON` for the menu toggle. No inline `style` attributes, no scripts. CSS is
the `chrome` module. `scripts/export_social_icons.py` writes `frontend/src/editor/social-icons.json`;
a test fails if it drifts. Chrome goldens: `api/tests/fixtures/chrome/` (`UPDATE_CHROME_GOLDENS=1`).
The editor has no React copy of the chrome markup: it previews header and footer from Python.

---

## 6. Section props and section fonts (T-44, T-62, ADR-0004 §5)

Every block takes one optional `section` prop (validated once in `api/blocks/catalog.py`, not per
block). Values are closed enums, first one the default; stored form in SCHEMA.

| Prop | Values | Effect |
|---|---|---|
| `bg` | `none`, `tint`, `brand`, `image` | `tint`: `--brand-tint`; `brand`: `--brand-primary` with `--brand-on-primary` text and an inverted `.b-button`; `image`: `bg_image` (snapshot media) as a cover image |
| `overlay` | `dark`, `light`, `none` | image only. Dark `rgba(0,0,0,.55)` with white text (≥ 4.7:1 on a white photo); light `rgba(255,255,255,.6)` with `#111827` (≥ 6.2:1 on a black photo); `none` guarantees nothing (the editor warns) |
| `width` | `default`, `narrow`, `wide`, `full` | 42rem cap; breakout to 72rem; full-bleed background with main-column content. Not allowed inside `Columns` |
| `padding` | `default`, `sm`, `md`, `lg`, `xl` | 2/4/6/8 × `--brand-space` (1.5/2.5/3.5/4.5 below 768px); background sections default to 4× |
| `align` | `default`, `left`, `center`, `right` | text alignment |
| `heading_font`, `body_font` | catalogue key with that role, or absent | `b-section--hf-{key}` / `b-section--bf-{key}`; the font is loaded only for sites that use it (part 9) |

```html
<div class="b-section b-section--bg-image b-section--overlay-dark b-section--w-full b-section--pad-lg b-section--align-center b-section--hf-playfair-display">
  <img class="b-section__bg" src="/media/acme/site/m9.jpg" alt="" loading="lazy">
  <div class="b-section__inner">…block HTML, unchanged…</div>
</div>
```

Class order: `bg-*`, `overlay-*` (always with an image), `w-*`, `pad-*`, `align-*`, `hf-*`, `bf-*`.
A block with no section, an all-default one, an invalid one (rendered unwrapped, never dropped) or an
empty render gets no wrapper. An image that doesn't resolve renders as `bg: none`. Breakout relies on
`overflow-x: clip` on `.site-wrapper`, which the `sections` module sets. Nested sections resolve
fonts to the nearest wrapper. Inside a `brand` or overlay section, blocks drop their tints and inherit
the on-colour. Editor: `section-field.tsx` (visual pickers), mirror `section.ts`.

---

## 7. Blocks

24 block types in `BLOCKS` (`api/blocks/catalog.py`): 12 v1 blocks, 6 from T-50, 6 from T-51.
Document limits: `SCHEMA_VERSION` 1, at most 200 blocks, nesting depth 3 (`Columns` only), 256 KB
serialized. Doc and page shape: SCHEMA "Content Entities".

**Rules every block follows:**
- Props are closed: unknown props fail with `"unknown prop"`; enums list the default first; new enum
  values are appended, never inserted (ADR-0004 §6). Required props fail with `"required"`; lists
  fail with `"needs at least N items"` / `"more than N items"`.
- Text is escaped. Rich text goes through `sanitize_html` on save and on render (the allowlist is
  never widened). Links use the `link` validator (`home`, `page`, `post`, `blog`, `events`,
  `gallery`, `external`; external `http`, `https`, `mailto` only) and resolve against the snapshot.
  Media resolves only against the site's snapshot media.
- At compile, unknown blocks and blocks with invalid stored props are skipped; an invalid `section`
  renders the block unwrapped.
- No block emits JavaScript, inline `style`, or tenant-authored `class`/`id`. Icons are Python SVG
  constants chosen by key.
- Every `<img>` has `alt`. Block headings are `<h2>`; item titles are `<h3>` under a heading and
  `<h2>` without one (a heading of only spaces counts as none) in the T-50/T-51 blocks.
- A block that uses new CSS declares a CSS module (`BlockSpec.css`), appended only for sites that use
  it.

### v1 blocks (ADR-0003)

| Block | Props (limits; enum default first) | Markup |
|---|---|---|
| `Hero` | `heading` (200), `subheading` (500), `image`, `cta` {`label`, `link`}, + variants below | `<section class="b-hero b-hero--{align}">` |
| `RichText` | `html` (rich text), `legacy` (bool) | `<div class="b-richtext content">`; `legacy: true` is a pre-blocks page body, byte-identical |
| `Image` | `image`, `alt` (300; falls back to caption), `caption` (500), `size`: `full`, `medium`, `small` | `<figure class="b-image b-image--{size}">` |
| `Gallery` | `source`: `selected`, `all`; `items` ≤ 100 media, + variants below | `<div class="b-gallery b-gallery--{columns}">` of `<figure>` |
| `Columns` | `count` 2–3 (default 2); slots `col_0`–`col_2` hold child blocks | `<div class="b-columns b-columns--{count}">` |
| `CallToAction` | `heading` (200), `text` (1000), `button`, `variant`: `primary`, `secondary`, + variants below | `<section class="b-cta b-cta--{variant}">` |
| `Divider` | none | `<hr class="b-divider">` |
| `Spacer` | `size`: `md`, `sm`, `lg` | `<div class="b-spacer b-spacer--{size}" aria-hidden="true">` |
| `PostList` | `heading` (200), `count` 1–20 (default 5), + variants below | `<section class="b-postlist">`; "No posts yet." when empty |
| `EventList` | `heading` (200), `count` 1–20 (default 5), + variants below | `<section class="b-eventlist">`; "No events yet." when empty |
| `LinkList` | `heading` (200), `items` ≤ 50 of {`label` (100), `link`} | `<nav class="b-linklist">`; nothing when no link resolves |
| `Embed` | `provider`: `youtube`, `vimeo`, `google_maps`; `embed_id` (200, per-provider pattern); `title` (200) | sandboxed `<iframe>` from a fixed URL template (`youtube-nocookie.com`, `player.vimeo.com`, `google.com/maps`), never tenant HTML |

### Variants on existing blocks (T-53)

Every variant prop is a closed enum, boolean or bounded integer whose **default renders the old
markup exactly**: no modifier class, no wrapper, no CSS module.

| Block | Prop (default first) | Markup when non-default | Module |
|---|---|---|---|
| Hero | `align`: `center`, `left`, `right` | `b-hero--right` | `hero-variants` (right only) |
| Hero | `layout`: `stacked`, `split-left`, `split-right` | `b-hero--split-*`, text in `b-hero__body`; needs a resolved `image` | `hero-variants` |
| Hero | `height`: `auto`, `medium`, `tall`, `full` | `b-hero--h-*` (50vh / 75vh / 100svh) | `hero-variants` |
| Hero | `cta2`: `{label, link}` or absent | second `<a class="b-button b-button--alt b-hero__cta">` | `hero-variants` |
| Gallery | `columns`: 2–5 (default 3) | `b-gallery--5` | `gallery-variants` (5 only) |
| Gallery | `layout`: `grid`, `masonry` | `b-gallery--masonry` (CSS columns; `aspect` reset to `auto`) | `gallery-variants` |
| Gallery | `captions`: false | `<figcaption>` with the media caption | `gallery-variants` |
| Gallery | `aspect`: `auto`, `square`, `landscape`, `portrait` | `b-gallery--aspect-*` | `gallery-variants` |
| CallToAction | `layout`: `centered`, `split`, `boxed` | `b-cta--split` (text in `b-cta__body`), `b-cta--boxed` | `cta-variants` |
| CallToAction | `tone`: `default`, `plain`, `brand`, `accent` | `b-cta--tone-*`; `brand` is primary with on-primary text; `accent` is a tint box with a 4px accent rule | `cta-variants` |
| PostList / EventList | `display`: `list`, `cards`; `per_row` 2–4 (default 3, cards only) | `b-{postlist,eventlist}--cards b-…--cols-{per_row}` | `list-variants` |
| PostList | `show_image`: false | featured image, only if it is snapshot media | `list-variants` |
| PostList | `show_date`: false | `<time class="b-postlist__date">` | `list-variants` |
| PostList | `show_excerpt`: true | `false` omits the excerpt | none |
| EventList | `show_date`, `show_venue`: true | `false` omits date / venue | none |

The Hero background image and overlay are the common `section` prop, not a Hero prop.

### New blocks A (T-50)

| Block | Props (limits; **required**; enum default first) | Markup | Module |
|---|---|---|---|
| `Features` | `heading` (200), `intro` (1000), **`items`** 2–12 of {`icon` (`none` or a feature-icon key), **`title`** (100), `text` (500), `link` + `link_label` (60)}, `columns` 2–4 (default 3) | `<section class="b-features b-features--cols-N">`, `<ul class="b-features__list">`; icon in `b-features__icon` | `features` |
| `Testimonials` | `heading` (200), **`items`** 1–12 of {**`quote`** (1000), **`name`** (100), `role` (150), `avatar`}, `layout`: `grid`, `single` | `<figure>` with `<blockquote>` and `<figcaption>` | `testimonials` |
| `PricingTable` | `heading` (200), **`plans`** 1–4 of {**`name`** (80), **`price`** (40, free text), `period` (40), `features` ≤ 20 × 150, `button`, `highlighted`} | `<section class="b-pricing b-pricing--n-{plans}">`; `b-pricing__plan--highlighted` | `pricing` |
| `FAQ` | `heading` (200), **`items`** 1–30 of {**`question`** (300), `answer` (rich text, 5000)} | `<details class="b-faq__item"><summary>`; no JavaScript | `faq` |
| `Stats` | `heading` (200), **`items`** 2–6 of {**`value`** (20), **`label`** (100)} | `<dl class="b-stats__list">`; CSS shows the value first | `stats` |
| `ImageText` | **`image`**, `alt` (300), `heading` (200), `html` (rich text, 20000), `button`, `side`: `left`, `right`, `valign`: `center`, `top`, `bottom` | `b-imagetext--{side} b-imagetext--valign-{valign}`; an unresolved image drops the media column | `image-text` |

### New blocks B (T-51)

| Block | Props (limits; **required**; enum default first) | Markup | Module |
|---|---|---|---|
| `Team` | `heading` (200), **`members`** 1–24 of {`photo`, **`name`** (100), `role` (150), `bio` (500), `links` ≤ 4 social links} | `<ul class="b-team__list">`; member links labelled `"{Network}: {name}"` | `team` |
| `LogoRow` | `heading` (200), **`logos`** 2–16 of {**`image`**, **`alt`** (200), `link`}, `greyscale` | `<section class="b-logos">` (+ `b-logos--greyscale`); unresolved logos dropped | `logo-row` |
| `SocialLinks` | **`links`** 1–10 social links, `style`: `icons`, `icons_labels` | `<div class="b-social b-social--{style}">` | `social-links` |
| `ButtonGroup` | **`buttons`** 1–4 of {**`label`** (100), **`link`**, `style`: `primary`, `secondary`, `outline`}, `align`: `default`, `left`, `center`, `right` | `<div class="b-buttons">` of `b-button b-buttons__button` (+ `--{style}`) | `button-group` |
| `CardGrid` | `heading` (200), **`cards`** 1–12 of {`image`, `alt` (300), **`title`** (150), `text` (1000), `link`, `link_label` (60)}, `columns` 2–4 (default 3) | `<section class="b-cards b-cards--cols-N">`; without a label the title links | `card-grid` |
| `Banner` | **`text`** (300), `button`, `tone`: `info`, `brand`, `accent` | `<div class="b-banner b-banner--{tone}">`; static, no dismiss | `banner` |

A social link is `{network, url}`: `network` from `SOCIAL_NETWORKS`, `url` `mailto:` for `email` and
`https://` for every other network, each network at most once per list (the same rule as the footer).

**Colours.** The modules in `DERIVED_COLOR_MODULES` (`sections`, `chrome`, `cta-variants`,
`features`, `pricing`, `stats`, `team`, `button-group`, `card-grid`, `banner`) read the derived
colours and so trigger part 7. `accent` only ever colours decorations (quote mark, a 4px rule), so
text contrast never depends on it. `primary` buttons are the site's own `.b-button`, so site style
`button` applies; `secondary`/`outline` use two-class selectors and keep their look.

**Responsive.** Grids collapse to one column below 768px (`Stats` to two); 4-column `Features`,
4-plan `PricingTable` and `CardGrid` go to two columns below 1024px; `ImageText` stacks image first;
button groups and banners stack below 480px.

### Parity goldens

| Fixtures | Python gate | React gate | Regenerate |
|---|---|---|---|
| `api/tests/fixtures/blocks/*.json` → `.html` (every block live and draft, `section_*`, `variant_*`, new-block variants) | `test_blocks.py` | `blocks-golden.test.tsx` | `UPDATE_BLOCK_GOLDENS=1` |
| `api/tests/fixtures/site_style/` | `test_site_style.py` | `site-style-golden.test.ts` | `UPDATE_SITE_STYLE_GOLDENS=1` |
| `api/tests/fixtures/primary_ink_css.json` | `test_contrast_matrix.py` | `primary-ink-golden.test.ts` | `UPDATE_PRIMARY_INK_GOLDENS=1` |
| `api/tests/fixtures/section_fonts_css.json` | `test_section_fonts.py` | `section-fonts.test.tsx` | edit the JSON by hand |
| `api/tests/fixtures/chrome/` | `test_chrome.py` | none: the editor previews chrome from Python (chrome-preview endpoint); `site-chrome-python.test.ts` checks the editor's payloads against the Python validators | `UPDATE_CHROME_GOLDENS=1` |
| `frontend/src/__tests__/fixtures/patterns/` | `test_patterns.py` | `patterns.test.tsx` | `UPDATE_PATTERN_GOLDENS=1` |

Run the `UPDATE_*` command only for an intended markup change, and review the diff it writes. The
React test compares DOM after normalising attribute order and whitespace; nothing is skipped.

---

## 8. How to add things

Each recipe keeps existing sites byte-identical: a new thing is opt-in until a tenant uses it.

### A block

1. **Python spec** (`api/blocks/catalog.py`). Write a render function and add a `BlockSpec` to
   `BLOCKS`: `fields` from the validators in `api/blocks/core.py` (`text(n)`, `enum(...)`,
   `integer(lo, hi, default)`, `boolean`, `flag(default)`, `link`, `media`, `required(...)`,
   `list_of(item, max, min)`, `obj({...})`, `bounded_richtext(n)`), an optional `post` for
   cross-prop checks or sanitising, and `css=lambda p: ("my-block",)`. Escape all text, use
   `anchor`/`resolve_href` for links and `media_src` for images. Do not add a `section` field: it
   is handled for every block.
2. **CSS module** (`api/templates/css_modules.py`): add the CSS and a key in `CSS_MODULES`. If it
   reads `--brand-tint`, `--brand-on-primary` or `--brand-primary-ink`, add the key to
   `DERIVED_COLOR_MODULES` in `api/site_compiler.py`. Collapse to one column below 768px.
3. **Templates**: add the type to a release tuple (like `T51_BLOCKS`) and a `BLOCK_RELEASES` entry in
   `scripts/seed_templates.py`, so each template gets a new unpublished version that allows it.
4. **Golden fixtures**: add `api/tests/fixtures/blocks/{name}.live.json` and `.draft.json` (plus one
   per meaningful variant), run `UPDATE_BLOCK_GOLDENS=1 ../.venv/bin/pytest tests/test_blocks.py`
   from `api/`, and read the `.html`. Add validation tests next to `test_new_blocks_b.py`.
5. **React mirror** (`frontend/src/editor/`):
   - `new-block-spec.ts`: the validator mirror in `NEW_BLOCK_FIELDS`, `LIST_LIMITS`,
     `NEW_BLOCK_EMPTY`, `NEW_ITEM`, `NEW_BLOCK_SAMPLES`; messages must match Python's.
   - `new-blocks.tsx`: a `case` in `renderNewBlock` producing exactly the Python markup.
   - `puck-config.tsx` / `new-block-fields.tsx`: the editor fields (visual pickers over raw
     dropdowns), and the `section` field via `sectionFields`.
   - `block-labels.ts` (label), `block-picker.tsx` (category, search keywords, thumbnail).
6. **Parity test**: add the fixture prefix to `NEW_BLOCK_FIXTURES` in `blocks-golden.test.tsx`; it
   must pass with no skips.
7. Document the block in section 7 of this file.

**A variant on an existing block** follows the same path, but the default must render today's markup
exactly with no module: add a `variant_defaults_explicit` case, emit the module only for non-default
values (`_hero_css` is the pattern), and mirror it in `variants.ts` / `variant-fields.tsx`.

### A font

1. Add the woff2 files (`latin` and `latin-ext`, `{key}-{subset}-{weight}-{style}.woff2`) to
   `api/fonts/files/`, copied unchanged from the Fontsource package, and the licence text to
   `api/fonts/LICENSES/{key}.txt`. OFL-1.1 or Apache-2.0 only.
2. Add a `Font` entry to `FONTS` in `api/fonts/catalog.py` (category, roles, fallback stack, styles).
   Never reuse a key for a different family. Display faces are heading-only.
3. Bump `FONT_CATALOG_VERSION` if any existing file changed (it is a URL path segment).
4. Run `python3 scripts/export_font_catalog.py` (writes `frontend/src/editor/font-catalog.json`;
   pytest fails if stale), then update the table in `docs/FONTS.md`.

### A palette or font pairing

Append an entry to `PALETTES` or `PAIRINGS` in `frontend/src/editor/style-presets.ts`. A preset only
writes site style keys; no preset id is stored. `style-presets.test.ts` checks every palette passes
WCAG AA (text on background, button text on primary) and every pairing uses catalogue fonts with the
right roles. No Python change: the values are ordinary site style. Today: 12 palettes, 10 pairings.

### A section pattern or page layout

Add a JSON file to `frontend/src/patterns/sections/` or `frontend/src/patterns/layouts/`, then
generate its golden. Rules, file shape and commands: [`docs/PATTERNS.md`](PATTERNS.md).

### A template token or a site style key

These change stored shapes, so they need an ADR-0004 amendment and a SCHEMA change first. Append new
keys after the existing ones (output for stored data must not change), gate them on
`tokens_schema: 2` for tokens, and extend the site-style goldens.

---

## 9. Reference sites and known gaps

### Stage reference sites (T-60)

Six sites on stage (tenant `t60-check`) cover every template, header and footer layout, sticky
header, custom menu with a dropdown and an external link, and every block on their `/showcase/` and
`/blocks/` pages. Leave them in place: use them to check a change at 360, 768, 1024 and 1440 px,
with axe, and to compare the editor canvas with the published page.

| Site | Template · version | Palette · pairing | Header / footer |
|---|---|---|---|
| https://t60-business.echo9.net | `business-generic` · V4 | Harbour · Clean | classic, sticky / columns; custom menu with dropdown and external link; `/showcase/`, `/blocks/` |
| https://t60-band.echo9.net | `musician-band` · V4 | Midnight · Poster | centered / social; custom menu; `/showcase/`, `/blocks/` |
| https://t60-cv.echo9.net | `personal-resume` · V4 | Evergreen · Literary | minimal / simple |
| https://t60-dev.echo9.net | `personal-tech` · V4 | Ink & coral · Technical | split, sticky / columns + social; `/showcase/`, `/blocks/` |
| https://t60-firm.echo9.net | `professional-services` · V4 | Terracotta · Editorial | classic / social; custom menu |
| https://t60-co.echo9.net | `business-generic` · V5 | template defaults | centered, sticky / simple |

The five styled sites stay on V4 on purpose: they are the "existing site with an Update offer" case.
`t60-co` is the template-defaults case. At the T-60 sign-off (develop `1bec5b3`), all 136
page × width checks were axe-clean with no sideways scroll, and the 65-combination palette × template
matrix had 0 violations.

### Known gaps (deferred from T-60)

Status and owners are tracked in [`TASKS.md`](../TASKS.md). Listed here so the next change to these
areas knows about them.

| ID | Area | Gap |
|---|---|---|
| K10 | chrome | a custom menu can show a duplicate "Main" navigation label |
| K11 | `LogoRow` | lazy-loaded logo `<img>` has no width or height, so before it loads it is a 0×0 focus target (still on t60-band) |
| K12 | pattern `hero-announcement` | extra gap between the banner and the hero on mobile |
| P9 | guided new-site flow | no resume after the flow is interrupted |
| P10 | page editor | Puck's own panels are cramped at 360 px |
| P11 | admin | layout polish in the admin screens |
| P12 | `Embed` (google_maps) | the contact-page map makes third-party requests; **kept by owner decision** |

P13 (admin Google Fonts) was fixed by self-hosting (T-59b, #64), and P15 (canvas inherited the admin's
`--brand-primary`) by T-60h (#73).
