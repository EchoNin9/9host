# Site Templates

> **Task 1.30–1.33.** Platform-level site templates. Same backend components, different configs. Tier-gated.

---

## Template Slugs

| Slug | Name | Tier Required | Description |
|------|------|---------------|-------------|
| musician-band | Musician / Band | FREE | Band/artist site: bio, discography, tour dates, media |
| personal-tech | Personal Tech | FREE | Developer/tech portfolio: projects, blog, links |
| personal-resume | Personal Resume | FREE | Resume/CV: experience, skills, contact |
| professional-services | Professional Services | PRO | Consultant/agency: services, case studies, contact |
| business-generic | Business Generic | PRO | Generic business: about, services, team, contact |

---

## Components Structure

Templates use the same backend components. The `components` map defines which pages/sections to include and their default config.

```json
{
  "pages": ["home", "about", "contact"],
  "sections": {
    "home": ["hero", "features", "cta"],
    "about": ["bio", "team"]
  },
  "defaults": {
    "theme": "default",
    "layout": "single-column"
  }
}
```

**Backend components:** Shared across all templates. Template defines composition, not implementation.

---

## API

- **GET /api/templates** — List templates available to tenant (filtered by tenant.tier >= template.tier_required). Requires tenant_slug, Cognito auth.
- **GET /api/admin/templates** — List all templates (superadmin).
- **POST /api/admin/templates** — Create template (superadmin).
- **PUT /api/admin/templates/{slug}** — Update template (superadmin).
- **DELETE /api/admin/templates/{slug}** — Remove template (superadmin).

---

## Header and footer (T-43, ADR-0004 §3)

All five renderers share `TemplateRenderer._chrome()`, so every template supports every layout.
A `Chrome` object (`api/templates/chrome.py`, built by `api/site_chrome.py`) is passed to every
`render_*`. With `chrome=None` the legacy header/footer markup is unchanged.

| Header `layout` | Markup |
|---|---|
| `classic` (default) | brand left, nav right |
| `centered` | brand centred above the nav |
| `minimal` | brand plus a `<details class="site-menu">` menu (no JavaScript) |
| `split` | nav split either side of a centred brand; falls back to `centered` with fewer than two nav items |

`sticky: true` adds `site-header--sticky`. The `chrome` CSS module sets `scroll-padding-top`, so
in-page anchors are not hidden under the header.

| Footer `layout` | Markup |
|---|---|
| `simple` (default) | text, a row of links, copyright |
| `columns` | up to 4 headed link columns |
| `social` | icon links for the closed list of 14 networks (`api/templates/social_icons.py`, CC0 SVGs) |

Markup contract (§3.2):
- a skip link to `#main` and `<main id="main">`;
- `a.site-brand` with `span.site-title`; a logo's `alt` names the link when the title is hidden;
- `aria-current="page"` on the current nav item;
- `MENU_ICON` for the menu toggle.

There are no inline `style` attributes or scripts. The CSS is the `chrome` module in
`api/templates/css_modules.py`, appended to `style.css` only when chrome v2 is active.
`scripts/export_social_icons.py` writes `frontend/src/editor/social-icons.json`, and a test fails if
that file drifts. The nav items are still the auto list from `nav_links()`; the custom menu is T-48.
For the settings schema and the v2 trigger, see `docs/SCHEMA.md` (Site Template). For the endpoints,
see `docs/API.md` (Sites API).

---

## Site Creation

POST /api/tenant/sites accepts optional `template_id`. If provided:

1. Validate template exists.
2. Validate tenant.tier >= template.tier_required.
3. Store template_id on site.
4. Site inherits template's components structure (frontend applies).

---

## Site CSS (`style.css`) and CSS modules (ADR-0004 §5.4)

`TemplateRenderer.render_site_css` is the single concatenation point. The order is fixed:

1. `render_css()` (the template)
2. `blocks_css()` and 3. `template_tokens_css(tokens)` (block-editor sites)
4. schema-2 token CSS (`T-47`, `templates/tokens_v2.schema2_token_css`; see "Design tokens" below)
5. used **CSS modules**, sorted by key
6. `font_face_css` (`T-42`)
7. `derived_colors_css` (`T-41`; emitted once, whenever `sections`, `chrome` or `cta-variants` is used or site style
   sets a colour or `button: outline|soft`. Effective colours: site style, else legacy branding
   with any alpha dropped, then the pinned version's tokens, then the renderer's `DEFAULT_COLORS`)
8. `site_style_css` (`T-41`; any editor, "" without `site.style`)

Items 4–8 are empty when unused, so existing sites are byte-identical. Existing CSS strings are
frozen (ADR-0004 §0); new shared CSS goes in `api/templates/css_modules.py` (`CSS_MODULES`).
`render_doc(doc, rctx, css_features=set)` collects the modules a page uses (`BlockSpec.css`, plus
`sections` for every wrapped block). A renderer may override a module with `module_css(key)`.
`GET /api/templates/{slug}/css` (editor canvas) returns items 1–3 plus every module (`canvas_css()`).
With `?version=N` it also applies that template version's tokens (items 3–4), exactly as a site
pinned to it compiles them. The page editor passes the site's pinned `template_version` when it
is above 1. Site style and `@font-face` are added by the editor's TypeScript mirrors (ADR-0004
§1.2, §2.4), because this stylesheet is served from the API origin.

## Design tokens (T-47, ADR-0004 §1.5)

A template version's `tokens` are the template's design values. Superadmins author them as data
(`api/template_schema.validate_tokens`). Every version written from T-47 on is stored with
`tokens_schema: 2`. Versions stored before that (every `V0001`) are never reinterpreted.

| Token | Value (schema 2) | CSS variable |
|---|---|---|
| `primary`, `secondary`, `bg`, `text` | `#hex` (3–8 digits) | `--template-primary` … `--template-text` |
| `accent` | `#hex` (schema 2 only) | `--template-accent` |
| `heading_font`, `body_font` | font-catalogue key with that role (`api/fonts/catalog.py`) | `--template-heading-font`, `--template-body-font` (family plus stack) |
| `radius` | length, `px`/`rem` | `--template-radius` |
| `spacing` | length, `px`/`rem` | `--template-spacing` |

**How a template consumes them.** For a blocks site pinned to a schema-2 version that sets
tokens, `style.css` gets:

- item 3, `template_tokens_css`: the colour, length and `accent` tokens, as before;
- item 4, `schema2_token_css`:
  - `:root` with the resolved font tokens. Their `@font-face` is emitted in item 6 when they are
    web fonts; system stacks load nothing.
  - The token-driven block radius rule set. It keeps `blocks_css()` proportions: 6px and 8px
    corners at a renderer `RADIUS_BASE` of 8px.
  - The rhythm rule set (`spacing`).
  - The CTA accent rule.
  - The renderer's `tokens_v2_css()`.

The radius and rhythm rule sets are skipped here when the site style sets the same key, because
item 8 then emits them.

`tokens_v2_css()` re-expresses the template's own hard-coded values as variables, each with the
template's literal as the last fallback:

- body and heading fonts;
- every corner radius, as a multiple of `var(--brand-radius, var(--template-radius))`;
- the hero and main-content padding, as multiples of `var(--brand-space, var(--template-spacing))`,
  including their `@media` overrides;
- the template's accent decorations, which read `var(--brand-accent, var(--brand-primary,
  var(--template-accent)))`.

Print rules that a re-expressed rule would override are re-asserted after it.

**Seeded values.** Each renderer's `DEFAULT_TOKENS` is seeded by `scripts/seed_templates.py` as
the template's `V0002`. It uses V0001's presets and its legacy header and footer, so updating a
site to it changes only the token CSS. The seed writes V0002 only while the head is at V0001. It
sets `latest_version` to 2 and never changes `published_version`: publishing V0002 and updating
sites to it are superadmin actions.

| Template | Colours (`primary`, `secondary`, `accent`, `bg`, `text`) | Fonts (heading / body) | `radius` | `spacing` |
|---|---|---|---|---|
| `business-generic` | `#2563eb` `#3b82f6` `#2563eb` `#fafbfc` `#1f2937` | `system-serif` / `system-sans` | 8px | 1rem |
| `musician-band` | `#e11d48` `#7c3aed` `#e11d48` `#0f0f0f` `#f5f5f5` | `system-serif` / — | 8px | 1rem |
| `personal-resume` | `#2563eb` `#0c4a6e` `#2563eb` `#fafafa` `#334155` | `system-serif` / `system-sans` | 4px | 1rem |
| `personal-tech` | `#58a6ff` `#3fb950` `#58a6ff` `#0e1117` `#c9d1d9` | — / `system-sans` | 8px | 1rem |
| `professional-services` | `#0d9488` `#0f766e` `#0d9488` `#f8fafc` `#475569` | — / `system-sans` | 8px | 1rem |

A dash means the template's own stack has no catalogue equivalent, or its headings use the body
face, so `tokens_v2_css()` keeps the template's literal as the fallback.
`api/tests/test_tokens_v2.py` resolves the full cascade for screen, narrow, print and narrow
print. It proves that with these tokens every selector gets the same value as on V0001. The only
exceptions are the font stacks listed in `FONT_EQUIVALENTS`, which render the same face.

**Every code path uses the same tokens.** Publish, draft publish, `golden_sites.py --from-table`
and `republish_all_sites.py` all build their inputs through `publish_handler._compile_inputs`:
pinned tokens with `tokens_schema`, header and footer, and the site row with `style`, `header`,
`footer` and `nav`. The republish dry run compiles through the same `_compile_live` as a publish,
and writes nothing.

## Section props (`sections` module, T-44)

A block with a non-default `section` (see `docs/SCHEMA.md`) is wrapped by Python, with no inline style:

```html
<div class="b-section b-section--bg-image b-section--overlay-dark b-section--w-full b-section--pad-lg b-section--align-center">
  <img class="b-section__bg" src="/media/acme/site/m9.jpg" alt="" loading="lazy">
  <div class="b-section__inner">…block HTML, unchanged…</div>
</div>
```

- Class order: `bg-*` (non-default), `overlay-*` (always with an image, including `dark`), then
  `w-*`, `pad-*`, `align-*` for non-default values. Blocks with no section, an all-default one, an
  invalid one (rendered unwrapped, never dropped) or an empty render get no wrapper.
- Nested blocks inside `Columns` take every prop except `width`.
- `tint` uses `--brand-tint`; `brand` uses `--brand-primary` with `--brand-on-primary` text, links
  and an inverted `.b-button`; links on `tint` use `--brand-primary-ink`. A dark overlay is
  `rgba(0,0,0,.55)` with white text (≥ 4.7:1 even on a white photo); a light overlay is
  `rgba(255,255,255,.6)` with `#111827` text (≥ 6.2:1 even on a black photo); `none` guarantees
  nothing (the editor warns).
- Background sections get `calc(var(--brand-space,1rem)*4)` vertical padding by default;
  `pad-sm|md|lg|xl` are 2/4/6/8 × `--brand-space` (1.5/2.5/3.5/4.5 below 768px).
- `narrow` caps content at 42rem; `wide` breaks out to at most 72rem; `full` is a full-bleed
  background with content at the main-column width. Breakout relies on `overflow-x: clip` on
  `.site-wrapper`, which the module sets.
- Golden parity fixtures: `api/tests/fixtures/blocks/section_*.json` → `.html` (mirrored in React by `T-45`).

## Block variants (`*-variants` modules, T-53)

Layout choices on existing blocks. Every new prop is a closed enum, boolean or bounded integer whose
**default renders today's markup exactly**: no modifier class, no wrapper, no CSS module. Existing
enums keep their order; new values are appended (ADR-0004 §6). `SCHEMA_VERSION` stays 1.

| Block | Prop (default first) | Markup when non-default | Module |
|---|---|---|---|
| Hero | `align`: `center`, `left`, **`right`** | `b-hero--right` | `hero-variants` (right only) |
| Hero | `layout`: `stacked`, `split-left`, `split-right` | `b-hero--split-*`, text in `b-hero__body`. Needs a resolved `image`, else stacked markup | `hero-variants` |
| Hero | `height`: `auto`, `medium`, `tall`, `full` | `b-hero--h-*` (min-height 50vh / 75vh / 100svh) | `hero-variants` |
| Hero | `cta2`: `{label, link}` or absent | second `<a class="b-button b-button--alt b-hero__cta">` | `hero-variants` |
| Gallery | `columns`: 2–**5** (default 3) | `b-gallery--5` | `gallery-variants` (5 only) |
| Gallery | `layout`: `grid`, `masonry` | `b-gallery--masonry` (CSS columns, no JavaScript; `aspect` is reset to `auto`) | `gallery-variants` |
| Gallery | `captions`: false | `<figcaption>` with the media caption, when it has one | `gallery-variants` |
| Gallery | `aspect`: `auto`, `square`, `landscape` (4:3), `portrait` (3:4) | `b-gallery--aspect-*` (`object-fit: cover`) | `gallery-variants` |
| CallToAction | `layout`: `centered`, `split`, `boxed` | `b-cta--split` (heading and text in `b-cta__body`), `b-cta--boxed` | `cta-variants` |
| CallToAction | `tone`: `default`, `plain`, `brand`, `accent` | `b-cta--tone-*`. `default` keeps today's `variant` styling | `cta-variants` |
| PostList / EventList | `display`: `list`, `cards` | `b-{postlist,eventlist}--cards b-…--cols-{per_row}` on the same `<ul>`/`<li>` | `list-variants` |
| PostList / EventList | `per_row`: 2–4 (default 3) | only with `cards`; reset to 3 otherwise | `list-variants` |
| PostList | `show_image`: false | `<img class="b-postlist__image" alt="">` from the post's featured image, **only if it is one of the site's snapshot media** | `list-variants` |
| PostList | `show_date`: false | `<time class="b-postlist__date" datetime="YYYY-MM-DD">` from an ISO date on the post | `list-variants` |
| PostList | `show_excerpt`: true | `false` omits `b-postlist__excerpt` | none |
| EventList | `show_date`, `show_venue`: true | `false` omits `b-eventlist__date` / `b-eventlist__venue` | none |

- The item limit is the existing `count` (1–20, default 5).
- The Hero background image and overlay are the common `section` prop (`bg: image`, `bg_image`,
  `overlay`), so they go through the `media` validator and resolve only against snapshot media.
- `tone: brand` uses `--brand-primary` with `--brand-on-primary` text and an inverted button.
  `tone: accent` is a `--brand-tint` box with a 4px top rule in `--brand-accent` (falling back to
  the primary colour), so text contrast never depends on the accent colour. `cta-variants` therefore
  triggers `derived_colors_css`.
- Golden parity fixtures: `api/tests/fixtures/blocks/variant_*.json` → `.html`, one per non-default
  value, plus `variant_defaults_explicit` (every new prop set to its default, same HTML as without
  them). T-53 Part 2 mirrors them in React; until then the React parity test lists them as skipped.
