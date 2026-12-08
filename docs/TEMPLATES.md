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
4. schema-2 token CSS (`T-47`)
5. used **CSS modules**, sorted by key
6. `font_face_css` (`T-42`)
7. `derived_colors_css` (`T-41`; emitted once, whenever `sections` or `chrome` is used or site style
   sets a colour or `button: outline|soft`. Effective colours: site style, else legacy branding
   with any alpha dropped, then the pinned version's tokens, then the renderer's `DEFAULT_COLORS`)
8. `site_style_css` (`T-41`; any editor, "" without `site.style`)

Items 4–8 are empty when unused, so existing sites are byte-identical. Existing CSS strings are
frozen (ADR-0004 §0); new shared CSS goes in `api/templates/css_modules.py` (`CSS_MODULES`).
`render_doc(doc, rctx, css_features=set)` collects the modules a page uses (`BlockSpec.css`, plus
`sections` for every wrapped block). A renderer may override a module with `module_css(key)`.
`GET /api/templates/{slug}/css` (editor canvas) returns items 1–3 plus every module (`canvas_css()`).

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
