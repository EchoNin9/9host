# ADR-0004: Site Style, Fonts, Header/Footer, Navigation and Section Props

- **Status:** Proposed (draft for Kotter and Pixel review; Capper merges)
- **Date:** 2026-12-08
- **Deciders:** Capper (lead), with Kotter (backend) and Pixel (frontend/design). The owner approved the build plan on JIN-36 (revision 2).
- **Tickets:** `T-40` (this ADR). It is the contract for `T-41`–`T-58`. Where a ticket and this ADR differ, this ADR wins.
- **Builds on:** [ADR-0003](0003-wysiwyg-templates.md) (block docs, closed prop types, template versions and tokens).

---

## Context

Tenant sites look cookie-cutter (research on JIN-36, read at `develop` `0a417f0`):

1. All five renderers (`api/templates/*.py`) share one page structure from `TemplateRenderer` in `base_layout.py` and differ only in `render_css()`.
2. Template version `header` / `footer` config (`api/template_schema.py`: `_header`, `_footer`, `NAV_STYLES`) is validated and stored but never rendered. `publish_handler._compile_inputs` copies only `tokens` from the pinned version into the snapshot.
3. Template tokens (`TEMPLATE_TOKENS`, `template_tokens_css`) exist, but all five seeded `V0001` versions have empty tokens. The per-site overrides ADR-0003 §5 promised were never built.
4. `site.branding` stores `logo_s3_key`, `primary_color` and `font_family` (`sites_handler._update_site`). `branding_styles()` emits them as an inline `<style>` in every page `<head>`. `font_family` is free text that is never loaded: there is no `@font-face` anywhere.
5. The 12 blocks in `api/blocks/catalog.py` have almost no style options.
6. Navigation comes from `nav_links()`: every page in snapshot order, then Blog, Events and Gallery. Tenants cannot reorder, rename, hide or nest items, and the site title is an unlinked `<h1>`.

### Facts this design relies on

- **Site hosts already route a same-origin media path.** On the sites distribution, `/media/*` runs `cf-site-content.js`, which rewrites `/media/{tenant}/{rest}` to media-bucket key `{tenant}/{rest}`, but only when the request host maps to `{tenant}` in KVS (SEC-12). This covers `*.echo9.net` and custom domains, because the Cloudflare Worker forwards every path. It is not under `/preview`, so drafts can load it without a token.
- **The app/stage distributions** route `/media/*` to the media bucket with no host check (`cf-media-content.js`). Every other path with a file extension passes through `cf-spa-routing.js` to the SPA bucket, which CI fills with `aws s3 sync frontend/dist/`.
- The API Lambda role already has `PutObject`, `GetObject`, `HeadObject` and `CopyObject` on both the sites and media buckets (`infra/lambda.tf`). The media bucket has no lifecycle rule. `delete_files(tenant)` (SEC-28) removes the whole `{tenant}/` media prefix.
- `CLOUDFRONT_MEDIA_URL` is unset in `lambda.tf`, so `media_base` is `/media/`, which is root-relative.
- Site IDs are `uuid4` (`tenant_store.put_site`), so no site ID can equal `_fonts`.
- Storage quota (SEC-09) is reserved in DynamoDB when an upload URL is issued. It does not list S3, so platform-written font copies don't count against tenant quota.
- Draft compile inlines `style.css` into each page as `<style>` (`compile_site`, draft branch), because `/preview/*` needs the token.

### Invariants carried from ADR-0003 and the build plan

- `compile_site` stays pure: no boto3, clock or env reads.
- The sanitizer allowlist is not widened. Tenants never author `class`, `style` or `id`. Every style choice is a closed enum or a regex-validated token rendered by Python.
- Two-renderer rule: Python output is the truth, the React canvas mirrors it, and shared golden fixtures gate drift.
- **Existing sites render byte-identically until their owner changes a setting.**
- Every DynamoDB key stays under `TENANT#`.

---

## Decision

### 0. Ground rule: gated, additive output

Everything in this ADR follows one rule that makes the byte-identical guarantee mechanical:

> **A new setting adds output only when it is set to a non-default value.** Existing CSS strings (`render_css()`, `blocks_css()`, `rich_text_content_css()`, `template_tokens_css()` for the tokens that exist today) and existing markup (`html_header`, `html_footer`, `nav_links`, every block renderer) are **frozen**. New CSS goes in new, separately appended strings. New markup is emitted only on the new code path that the setting turns on.

Corollaries used below:

- Enum defaults render **no** modifier class.
- A new enum value is **appended** to an existing enum. It never replaces the first (default) choice.
- New CSS is split into **CSS modules** (§5.4). A module is appended to `style.css` only when the site uses it.

### 1. Site `style`

#### 1.1 Schema

A new optional attribute `style` on the site item (the `SITE_META#` row and its legacy `SITE#` mirror, via `put_site` / `_site_rows`, so it stays under `TENANT#{slug}`). It is a DynamoDB map of strings with no numbers, so there is no `Decimal` coercion. The keys deliberately match `TEMPLATE_TOKENS`, so precedence is a key-by-key overlay:

```json
"style": {
  "primary":      "#1d4ed8",
  "secondary":    "#0f766e",
  "accent":       "#f59e0b",
  "bg":           "#ffffff",
  "text":         "#111827",
  "heading_font": "playfair-display",
  "body_font":    "inter",
  "radius":       "md",
  "spacing":      "normal",
  "button":       "solid"
}
```

Every key is optional. An absent key inherits (§1.3). `style: {}` is valid and means "style is managed here; inherit every value". It also switches off legacy branding colours and font (§1.4).

| Key | Validator | Stored as |
|---|---|---|
| `primary`, `secondary`, `accent`, `bg`, `text` | `_STYLE_COLOR_RE = ^#(?:[0-9a-fA-F]{3}\|[0-9a-fA-F]{6})$`. This is a strict subset of `_COLOR_RE`: no alpha, because the on-colour and contrast maths need opaque colours. | Lower-case `#rrggbb` (`#abc` is expanded to `#aabbcc`). |
| `heading_font` | Catalogue key (§2.1) whose roles include `heading`. | Key string. |
| `body_font` | Catalogue key whose roles include `body`. Display faces are heading-only. | Key string. |
| `radius` | `enum("md", "none", "sm", "lg")`. The default comes first, as with every `core.enum`. | Enum string. |
| `spacing` | `enum("normal", "compact", "relaxed")` | Enum string. |
| `button` | `enum("solid", "outline", "pill", "soft")` | Enum string. |

`None` or `""` for a key means "unset" and is dropped when the value is normalized. Any other key fails with `unknown field`. Validation lives in a new pure module, `api/site_style.py` (`validate_style(value) -> dict`). It reuses `DocValidationError` and the `core.enum` / `text` primitives.

Site radius and spacing are **enums** for tenants, mapped to fixed lengths in Python. Template tokens keep their `_LENGTH_RE` lengths, because superadmins author those.

| `radius` | `--brand-radius` | | `spacing` | `--brand-space` |
|---|---|---|---|---|
| `none` | `0` | | `compact` | `0.875rem` |
| `sm` | `4px` | | `normal` | `1rem` |
| `md` | `8px` | | `relaxed` | `1.25rem` |
| `lg` | `16px` | | | |

#### 1.2 CSS variables emitted

`site_style_css(style, tokens) -> str` (pure, in `api/templates/site_style.py`) returns `""` when `style` is `None`. Otherwise it returns a `:root` block plus fixed rule sets, **only for the keys that are set**:

| Key | Variable(s) | Extra rules, emitted only when the key is set |
|---|---|---|
| `primary` | `--brand-primary`, plus the derived `--brand-on-primary` | none |
| `secondary` | `--brand-secondary` | none |
| `accent` | `--brand-accent` | none |
| `bg` | `--brand-bg` | none |
| `text` | `--brand-text` | none |
| `body_font` | `--brand-font: "<Family>", <fallback stack>` | none. Templates already read `var(--brand-font, …)`. |
| `heading_font` | `--brand-heading-font: "<Family>", <fallback stack>` | `h1, h2, h3, h4, h5, h6, .site-title { font-family: var(--brand-heading-font); }` |
| `radius` | `--brand-radius` | Radius rule set: `border-radius: var(--brand-radius)` on `.b-button`, `.b-cta`, `.b-hero__image`, `.b-image img`, `.b-gallery__img`, `.b-embed__frame` and the module classes that round corners. |
| `spacing` | `--brand-space` | Rhythm rule set: block bottom margins and `.b-hero` / `.b-cta` padding as `calc(var(--brand-space) * n)`. |
| `button` | none | One fixed rule set per value for `.b-button`. `solid` keeps today's look, `outline` uses a 2px primary border and primary text, `pill` is solid with `border-radius: 999px`, `soft` uses a `color-mix()` 15% primary tint with primary text. |

- The `--brand-*` names are the variables the five templates **already read** (`var(--brand-primary, var(--template-primary))`, …). So colours and the body font take effect with no change to any `render_css()`. `accent`, `heading-font`, `radius`, `space` and `on-primary` are new and are read only by the gated rule sets above and by CSS modules (§5.4).
- **Heading-font edge case.** The frozen `template_tokens_css` writes `h1–h4 { font-family: var(--brand-font, var(--template-heading-font)); }`, so a site `body_font` would also take over headings. When `body_font` is set, `heading_font` is not, and the template has a `heading_font` token, `site_style_css` re-asserts `h1, h2, h3, h4 { font-family: var(--template-heading-font); }` so the template's heading face is kept. That is why it takes `tokens`.
- `--brand-on-primary` is **derived, never authored**. It is `#ffffff` when white text on the primary colour reaches a WCAG contrast ratio of at least 4.5, and `#111827` otherwise, using sRGB relative luminance. Modules fall back to `var(--brand-on-primary, #fff)`.
- `site_style_css` has a TypeScript mirror (`frontend/src/editor/site-style.ts`) for the instant live preview in the Style panel (`T-46`). Shared golden fixtures (`api/tests/fixtures/site_style/*.json` → `*.css`) are checked by pytest and vitest. The TypeScript mirror only previews; it never writes CSS that gets stored.

#### 1.3 Precedence

Lowest to highest, per variable:

1. The renderer's own `:root` defaults (`--template-*` in `render_css()`).
2. Template tokens from the site's pinned template version (`--template-*`, `template_tokens_css`, blocks sites only, unchanged).
3. **Site style** (`--brand-*`, `site_style_css`), when `site.style` is present.
4. Legacy `branding` colour and font (`--brand-*`, `branding_styles`, inline in `<head>`), **only when `site.style` is absent**.

Template CSS reads `var(--brand-X, var(--template-X, <literal>))`, so a set site value beats a token, which beats the renderer default. Site style applies to every site whatever its `editor`. Today all sites are `blocks` (T-31f), and a site without `style` is unaffected either way.

#### 1.4 Mapping the existing `branding` fields

- **`style` absent:** nothing changes. `branding_styles(branding)` keeps writing the inline `<style>` exactly as today, and `style.css` gets nothing new. This is the byte-identical path.
- **`style` present:** the compiler **does not** emit `branding_styles()`. The colour and font keys `primary_color`, `secondary_color`, `background_color`, `text_color` and `font_family` are ignored at render. Site style is the single source.
- **`logo_s3_key` stays in `branding`.** It is identity, not style. The header (§3) and `og:image` keep reading it from there.
- **On every successful write of `style`**, `sites_handler` removes those five legacy keys from `branding`, so a stale value can never resurface. The Style panel (`T-46`) pre-fills its form from `branding` before the first save:
  - `primary_color` → `primary`, `secondary_color` → `secondary`, `background_color` → `bg`, `text_color` → `text`.
  - `font_family` → `body_font` when it matches a catalogue family name, ignoring case, or a system stack (`Georgia` → `system-serif`, `Arial`/`Helvetica` → `system-sans`).
  - Otherwise the panel leaves `body_font` unset and says so ("Your current font 'X' isn't in the font list").
  - Saving is the owner's change, so output may change from that point.
- **The legacy branding card:** until `T-46` replaces it, a `branding.primary_color` or `font_family` write to a site that has `style` returns `400 {"error": "This site uses Site style; edit colours and fonts there.", "path": "branding.primary_color"}`.

#### 1.5 Template token additions (`T-47`)

- `TEMPLATE_TOKENS` gains `accent` (`_COLOR_RE`, `--template-accent`).
- `heading_font` and `body_font` tokens accept a **catalogue key** (resolved to family plus stack, and `@font-face` emitted) **or** today's `_FONT_RE` free text (emitted as today, never loaded). A catalogue key is checked first.
- Tokens apply to blocks sites only, as today.
- Real token values for the five templates ship as **new template versions** (`V0002`). Sites pinned to `V0001` stay byte-identical until the owner chooses "Update to v2" (ADR-0003 §5).
- Any rule that consumes a token not consumed today (radius, spacing, accent) goes in the same gated rule sets as §1.2, emitted when the token or the site value is set. `render_css()` text does not change.

### 2. Font catalogue and delivery

#### 2.1 Catalogue

The single source of truth is the pure Python module `api/fonts/catalog.py`:

```python
FONT_CATALOG_VERSION = "v1"          # path segment; bump when any file changes
FONTS: dict[str, Font] = {           # key -> Font(family, category, roles, stack, styles, subsets, licence)
    "inter": Font("Inter", "sans", ("heading", "body"), SANS_STACK, (("normal", 400), ("italic", 400), ("normal", 700)), ("latin", "latin-ext"), "OFL-1.1"),
    ...
}
```

- **Keys** are lower-case slugs (`^[a-z0-9-]{2,40}$`) and are the closed enum for `heading_font` / `body_font`. A key is never reused for a different family.
- **System stacks** have no files and are always available: `system-sans`, `system-serif`, `system-mono`.
- **Licences** are SIL OFL 1.1 or Apache 2.0 only. The licence table is `docs/FONTS.md`: key, family, licence, source, version. The licence texts are in `api/fonts/LICENSES/`.
- **Frontend copy:** `scripts/export_font_catalog.py` writes `frontend/src/editor/font-catalog.json`. A pytest test fails if the committed JSON differs from the export.

The initial list has 23 web fonts and 3 system stacks. `T-42` may swap individual families with Pixel's agreement. It must stay between 20 and 30 web fonts and keep at least 2 mono and 4 display families.

| Category | Keys (roles: H = heading, B = body) |
|---|---|
| Sans (H, B) | `inter`, `open-sans`, `lato`, `montserrat`, `poppins`, `nunito`, `work-sans`, `dm-sans`, `source-sans-3`, `ibm-plex-sans` |
| Serif (H, B) | `merriweather`, `playfair-display`, `lora`, `libre-baskerville`, `eb-garamond`, `source-serif-4`, `fraunces` |
| Display (H only) | `oswald`, `bebas-neue`, `abril-fatface`, `archivo-black` |
| Mono (H, B) | `jetbrains-mono`, `ibm-plex-mono` |
| System (H, B, no files) | `system-sans`, `system-serif`, `system-mono` |

#### 2.2 Files

- **Format:** woff2 only, static instances (not variable fonts), so sizes are predictable.
- **Styles:** heading-and-body families ship 400 normal, 400 italic and 700 normal, where the family has them. Display families ship their single weight.
- **Subsets:** `latin` and `latin-ext`, each with its `unicode-range`. Browsers download `latin-ext` only when a page uses those characters.
- **Name:** `{key}-{subset}-{weight}-{style}.woff2`, for example `inter-latin-400-normal.woff2`.
- **Location:** `api/fonts/files/`, committed. That is about 140 files and roughly 3–4 MB. `T-42` reports the measured size. Sources are the upstream OFL releases, or the `@fontsource/*` packages, which repackage them unchanged. They are fetched once by `T-42` (Aggie may collect them), **never at runtime**.
- **Packaging:** `scripts/build-lambda-package.sh` adds `cp -R api/fonts`. This is a build-script change, not infrastructure. The frontend build copies `api/fonts/files/` to `dist/fonts/v1/` with a small Vite plugin, and the dev server serves the same files. No duplicate binaries are committed.

#### 2.3 Delivery paths (no infrastructure change)

| Consumer | URL | Why it works |
|---|---|---|
| Published site, any host (subdomain or custom domain) | `/media/{tenant}/_fonts/v1/{file}` | Existing `/media/*` behaviour plus `cf-site-content.js`: same origin, tenant-checked (SEC-12), served from media-bucket key `{tenant}/_fonts/v1/{file}`. |
| Draft preview (`/preview/…` on the tenant host) | Same URL | `/media/*` is outside `/preview*`, so no token is needed. The CSS inlined in draft pages uses the same root-relative URL. |
| Editor canvas, Style panel and font picker (`app.` / `stage.` hosts) | `/fonts/v1/{file}` | SPA bucket asset from `frontend/dist/fonts/v1/`, deployed by the existing `aws s3 sync`. It is same-origin with the canvas iframe, so no CORS is needed. |

- **Font copies per tenant.** `compile_site` only emits URLs; it does no I/O. A new `ensure_fonts(tenant_slug, keys)` in `site_storage` writes the woff2 files the site uses from the Lambda package to `{tenant}/_fonts/v1/{file}` in the media bucket, using `HeadObject` and then `PutObject` if missing. Objects get `ContentType: font/woff2` and `CacheControl: public, max-age=31536000, immutable`.
  - It is called by `publish_handler` (publish and draft-publish) and by `scripts/republish_all_sites.py`, **before** the bundle is written. If a font write fails, publishing fails with `502 {"error": "Font upload failed; try again."}` and no bundle is written.
  - Copies are never deleted on their own. Site delete leaves them, because they are tenant-wide. Tenant delete (SEC-28) removes them with the `{tenant}/` prefix.
  - Rollback needs nothing: files are immutable and the versioned path never changes in place.
- **Caching:** the version segment (`v1`) busts caches. Changing any file means bumping `FONT_CATALOG_VERSION`, so republishing writes and points to `v2`. CloudFront `/media/*` honours the origin `Cache-Control` up to its `max_ttl` of one year.
- **No third-party requests.** No compiled output, draft or canvas CSS may contain an absolute font URL. A test greps compiled output for `fonts.googleapis.com`, `fonts.gstatic.com` and `@import`.
- **Known limitation:** sandboxed `srcdoc` previews without `allow-same-origin` (the superadmin template preview) have an opaque origin. Font requests from them are cross-origin and blocked, so they show the fallback stack. That is acceptable: the canvas and "Preview draft" are where fonts are checked.

#### 2.4 `@font-face` emission

`font_face_css(keys, font_base) -> str` is pure (in `api/fonts/catalog.py`) and has a TypeScript mirror:

- `keys` is the set of **catalogue web-font keys the site actually uses**: the effective `heading_font` and `body_font` after precedence, including catalogue-key tokens. System stacks and legacy free text add nothing. An empty set returns `""`.
- It emits one rule per file, sorted by key, then subset, weight and style:

  ```css
  @font-face{font-family:"Inter";font-style:normal;font-weight:400;font-display:swap;src:url("/media/acme/_fonts/v1/inter-latin-400-normal.woff2") format("woff2");unicode-range:U+0000-00FF,…}
  ```

  `family` and `unicode-range` are catalogue constants. `font_base` is `f"{media_base.rstrip('/')}/{tenant}/_fonts/{FONT_CATALOG_VERSION}/"` for sites, and `/fonts/v1/` for the canvas. The tenant slug is already constrained to `[a-z0-9-]`.
- It is placed in `style.css` (§5.4 order), so draft pages get it inlined automatically.

### 3. Header and footer

#### 3.1 Schema: template version **and** per-site override

The template version `header` and `footer` objects (`template_schema._header` / `_footer`) are extended additively. The same validators are used for new optional site attributes `header` and `footer` on the site item.

```json
"header": {
  "layout":    "classic",
  "sticky":    false,
  "show_logo": true,
  "show_title": true
},
"footer": {
  "layout":  "simple",
  "text":    "Made in Vancouver",
  "links":   [{"label": "Privacy", "link": {"kind": "page", "path": "privacy"}}],
  "columns": [{"heading": "Company", "links": [{"label": "About", "link": {"kind": "page", "path": "about"}}]}],
  "social":  [{"network": "instagram", "url": "https://instagram.com/acme"}],
  "show_copyright": true
}
```

| Field | Values (first = default) | Notes |
|---|---|---|
| `header.layout` | `classic`, `centered`, `minimal`, `split` | `classic`: brand left, nav right. `centered`: brand centred, nav centred below. `minimal`: brand left, menu toggle at every width. `split`: nav split either side of a centred brand. |
| `header.sticky` | `false`, `true` | `position: sticky; top: 0`. |
| `header.show_logo` | `true`, `false` | Existing field. |
| `header.show_title` | `true`, `false` | Lets a wordmark logo stand alone. |
| `header.nav_style` | `default`, `centered`, `minimal` | **Deprecated alias**, still accepted so stored versions stay valid. When `layout` is absent, it maps `default` → `classic`, `centered` → `centered`, `minimal` → `minimal`. New writes store `layout` only. `NAV_STYLES` stays as the alias table. |
| `footer.layout` | `simple`, `columns`, `social` | `simple`: one centred block. `columns`: a grid of link columns above a bottom bar. `social`: a prominent social-icon row. Every layout renders whichever of `text`, `links`, `columns` and `social` are set. The layout decides the arrangement. |
| `footer.text` | text, at most 500 characters | Existing field. |
| `footer.links` | at most 20 `{label ≤ 100, link}` | Existing field. The `link` validator is `core.link`. |
| `footer.columns` | at most 4 `{heading ≤ 60, links: at most 8 {label ≤ 100, link}}` | |
| `footer.social` | at most 12 `{network, url}`, each network at most once | `network` ∈ `SOCIAL_NETWORKS` (§3.3). `url` must pass `_external_ok` and be `https://`, except `email`, which must be `mailto:`. |
| `footer.show_copyright` | `true`, `false` | The `© {year} {site name}` line. |

- **Effective config:** built-in defaults, then the pinned template version's `header`/`footer`, then `site.header` / `site.footer`, field by field. Lists replace whole lists.
- **Site API:** a `PUT` of `header`/`footer` with an object replaces that object, and `null` removes it, so the site inherits again.
- **Snapshot:** `publish_handler._compile_inputs` adds `header` and `footer` from the pinned version to the snapshot `template`, next to `tokens`.

#### 3.2 Legacy chrome vs chrome v2

`compile_site` picks the chrome path once per site:

- **Legacy chrome** (today's `html_header` / `html_footer` / `nav_links`, byte-identical) is used when **all** of these hold:
  - `site.header`, `site.footer` and `site.nav` are absent.
  - The effective template header and footer equal the defaults: `classic`, not sticky, logo and title shown, `simple`, no text, links, columns or social, copyright shown.

  This is true for every site today: the five `V0001` versions were seeded with no `header`/`footer`, so they normalize to the defaults. `T-43` reads every template version's `header`/`footer` on stage and prod (read-only) and reports any non-default version before merging.
- **Chrome v2** is used otherwise. It is new methods on `TemplateRenderer` (`html_header_v2`, `html_footer_v2`), rendered per page so the current item gets `aria-current="page"`, and it adds the `chrome` CSS module. Markup contract (class names are fixed; exact whitespace is set by `T-43` goldens):

```html
<div class="site-wrapper">
  <header class="site-header site-header--classic site-header--sticky">
    <a class="site-brand" href="/"><img class="site-logo" src="…" alt=""><span class="site-title">Acme</span></a>
    <nav class="site-nav" aria-label="Main"><ul>…items…</ul></nav>
    <details class="site-menu"><summary class="site-menu__toggle">Menu</summary>
      <nav class="site-menu__nav" aria-label="Main"><ul>…same items…</ul></nav></details>
  </header>
  …
  <footer class="site-footer site-footer--columns">
    <div class="site-footer__columns"><div class="site-footer__col"><h2 class="site-footer__heading">…</h2><ul>…</ul></div></div>
    <ul class="site-footer__social"><li><a class="site-footer__social-link" href="…" aria-label="Instagram">{svg}</a></li></ul>
    <ul class="site-footer__links">…</ul>
    <p class="site-footer__text">…</p>
    <p class="site-footer__copy">&copy; 2026 Acme</p>
  </footer>
</div>
```

- The site title becomes a `<span class="site-title">` inside a home link. Template CSS targets the class, not the tag. This fixes the unlinked `<h1>` on every page in v2 only.
- In `split` layout the single `<nav>` holds `ul.site-nav__start`, the `a.site-brand` and `ul.site-nav__end`. The first ⌈n/2⌉ visible top-level items go in the start list.
- Legacy chrome stays untouched for sites that have not opted in, including today's flex-wrap nav on phones.

#### 3.3 Social networks

`SOCIAL_NETWORKS = ("facebook", "instagram", "x", "threads", "bluesky", "mastodon", "linkedin", "youtube", "tiktok", "github", "spotify", "soundcloud", "bandcamp", "email")` lives in a new import-free module, `api/templates/social_icons.py`. It holds each network's display name and an inline SVG constant: Simple Icons paths (CC0), plus one generic envelope icon, with `aria-hidden="true" focusable="false" fill="currentColor"`. `T-43` creates it. The `SocialLinks` block (`T-51`) reuses it, and its React mirror imports the same exported JSON.

### 4. Site `nav` model

A new optional attribute `nav` on the site item. **When `nav` is absent, auto-nav (today's `nav_links`) stays the default**, as does the legacy chrome path (§3.2).

```json
"nav": {
  "auto_add": true,
  "items": [
    {"label": "About",    "link": {"kind": "page", "path": "about"}},
    {"label": "Services", "children": [
      {"label": "Design", "link": {"kind": "page", "path": "design"}},
      {"label": "Shop",   "link": {"kind": "external", "url": "https://shop.example.com", "new_tab": true}}
    ]},
    {"label": "Old page", "link": {"kind": "page", "path": "old"}, "hidden": true}
  ]
}
```

| Field | Rule |
|---|---|
| `items` | Ordered list of top-level items, at most 12. |
| item `label` | `text(60)`, non-empty after stripping. |
| item `link` | `core.link`: every kind in `LINK_KINDS`, external URLs per `_external_ok` (http(s) or mailto, no dangerous schemes or control characters, at most 2048 characters), optional `new_tab`. Own-host external links are normalized on save with `normalize_own_links`, as for docs. **Required** unless the item has `children`. **Must be absent** when it has `children`: a group parent is a label only. |
| item `children` | Optional, at most 8 per item. Each child is `{label, link, hidden?}` with the same rules and no `children`, so there is **one dropdown level**. |
| item `hidden` | `boolean`, default `false`. Hidden items stay in the menu editor and don't render. |
| `auto_add` | `boolean`, default `true`. After the listed items, any auto-nav entry (each page, Blog, Events, Gallery) **not referenced** by any item or child appears in auto-nav order. Hidden items count as referenced, so hiding a page keeps it out. With `false`, the menu is exactly the listed items. |
| Totals | At most 60 items counting children. Serialized `nav` at most 16 KB. |

- **Render:** each link goes through `core.resolve_href` with the page's `RenderContext`. A link that doesn't resolve (deleted page, empty blog) is **omitted**, and so is a group whose children all fail. Draft links get `/preview` from `rctx.base_path`, as blocks do.
- **Markup:**
  - Link items: `<li><a href="…">Label</a></li>`, with `target="_blank" rel="noopener noreferrer"` for `new_tab`.
  - Groups: `<li class="site-nav__group"><details name="site-nav"><summary>Label</summary><ul>…</ul></details></li>`. The `name` attribute keeps one group open at a time. It works with no JavaScript, with the keyboard, and on touch screens.
  - The current page's link carries `aria-current="page"`.
- **No-JS mobile menu:** chrome v2 renders the list twice. One copy is `nav.site-nav`, visible from 769px up. The other is inside `<details class="site-menu">`, visible up to 768px. The hidden copy is `display: none`, so screen readers announce one menu. This avoids depending on `::details-content`. The `minimal` layout shows only the `<details>` copy at every width.
- **Page order:** auto-nav order is today's snapshot page order until `T-56` adds page ordering. `T-56` defines that order, and `auto_add` follows it.

### 5. Common section props on every block

#### 5.1 Schema

Every block, current and new, accepts one optional common prop, `section`, handled once in `BlockSpec.validate`, not per block:

```json
{"type": "Hero", "props": {"id": "b1", "heading": "…",
  "section": {"bg": "image", "bg_image": {"media_id": "m9"}, "overlay": "dark",
              "width": "full", "padding": "lg", "align": "center"}}}
```

| Field | Values (first = default) | Rule |
|---|---|---|
| `bg` | `none`, `tint`, `brand`, `image` | `tint` is a light wash of the primary colour. `brand` is a primary background with `--brand-on-primary` text. |
| `bg_image` | `core.media` (`{media_id}`) | Required when `bg = image` (`section.bg_image: required for image background`), ignored otherwise. Resolves only against snapshot media. If it doesn't resolve, the section renders as `bg = none`. |
| `overlay` | `dark`, `light`, `none` | Only applies with `bg = image`. |
| `width` | `default`, `narrow`, `wide`, `full` | `default`: today's main column. `narrow`: content at most 42rem. `wide`: breaks out to at most 72rem. `full`: full-bleed background, content stays at the main-column width. **Must be `default` for blocks inside `Columns`** (depth > 1): `section.width: must be default inside Columns`. |
| `padding` | `default`, `sm`, `md`, `lg`, `xl` | Vertical padding of 2, 4, 6 or 8 × `var(--brand-space, 1rem)`. `default` adds none (today). |
| `align` | `default`, `left`, `center`, `right` | `text-align` of the section content. A block's own `align` (Hero) still applies inside. |

**Normalized form:** `section` is stored as `null` when absent **or when every field is the default**. This keeps docs small and makes "no section" a single representation.

#### 5.2 Rendering and class names

`_render_list` wraps a block's HTML **only when its normalized `section` is not `null`** and the block rendered something:

```html
<div class="b-section b-section--bg-image b-section--overlay-dark b-section--w-full b-section--pad-lg b-section--align-center">
  <img class="b-section__bg" src="/media/acme/site/m9.jpg" alt="" loading="lazy">
  <div class="b-section__inner">…block HTML, unchanged…</div>
</div>
```

- **Class set:** `b-section` always. Then, only for non-default values and in this order, `b-section--bg-{tint|brand|image}`, `b-section--overlay-{dark|light|none}` (image only), `b-section--w-{narrow|wide|full}`, `b-section--pad-{sm|md|lg|xl}`, `b-section--align-{left|center|right}`. Children are `b-section__bg` (image only) and `b-section__inner` (always).
- **No inline `style`, ever.** The background image is a decorative `<img>` (`alt=""`) laid out with `object-fit: cover`, and the overlay is a `::before` on the wrapper. The image URL comes from `media_src`, as for every other image.
- **Contrast:** inside `bg-brand` and `bg-image` + `overlay-dark`, text, links and `.b-button` switch to the on-colour with fixed module rules. `T-60` checks contrast.
- **Full and wide breakout** uses `margin-inline: calc(50% - 50vw)`, or the clamped wide equivalent, under `overflow-x: clip` on `.main-content`. All of it is in the `sections` module.

#### 5.3 Editor (`T-45`)

The Puck `section` field is an object field with visual pickers: swatches for `bg`, width and padding diagrams, alignment icons, and the existing media picker for `bg_image`. It is never a raw dropdown. The React wrapper mirrors §5.2 exactly. One golden parity fixture per field value lives in `api/tests/fixtures/blocks/section_*.json` → `.html`.

#### 5.4 CSS modules

New shared CSS lives in `api/templates/css_modules.py` as `CSS_MODULES: dict[str, str]`. The keys are `chrome`, `sections`, and one per new block type or variant family that needs CSS (`Features`, `Testimonials`, …, `hero-variants`, …), named by the ticket that adds it.

- `render_doc` records the modules a doc used in a collector on `RenderContext` (`css_features: set`, mutated during render, never read for output by blocks). `compile_site` adds `chrome` when chrome v2 is active.
- Renderers may override a module with `TemplateRenderer.module_css(key)`, which defaults to the shared string.
- **`style.css` order is fixed:**
  1. `render_css()`
  2. `blocks_css()` (blocks sites)
  3. `template_tokens_css(tokens)` (blocks sites)
  4. Used modules, sorted by key
  5. `font_face_css`
  6. `site_style_css`

  Items 4–6 are each `""` when unused, so a site using none of them is byte-identical. Site style comes last so its button and radius rule sets win over module defaults.
- **Canvas:** `GET /api/templates/{slug}/css` returns items 1–3 plus **all** modules. Byte-identity is not promised for that endpoint. The editor adds the TypeScript `fontFaceCss(keys, "/fonts/v1/")` and `siteStyleCss(style)` mirrors for live preview (`T-46`, `T-47`).

### 6. Doc `schema` versioning and back-compat

- **`SCHEMA_VERSION` stays `1`.** Everything in this ADR is additive:
  - A new optional common prop (`section`).
  - New block types (`T-50`, `T-51`).
  - New enum values appended after the existing default (`T-53` variants).
  - New optional props with defaults equal to today's behaviour.

  A v1 doc written before this build is a valid doc after it, with no migration. Bump the version only for a breaking change (renamed or removed prop, or changed meaning). A bump would need its own ADR and a loader that upgrades old docs.
- **Rules for every ticket that touches blocks:**
  - A new prop's default renders exactly today's markup.
  - Never reorder an existing `enum(...)`: its first value is the default.
  - Never change an existing block's markup or CSS for default props.
- **Old docs load:** `render_doc` already filters props to `spec.fields`. With `section` added to the common fields, a missing `section` is `null`, so there is no wrapper. On re-save, `validate_doc` normalizes and stores `section: null` only when the client sent one. Clients that never send it are unchanged.
- **Rollback safety:** older code ignores `section` (filtered as an unknown prop at render), skips unknown block types at compile, and rejects both at save. That is the existing ADR-0003 behaviour.
- **The byte-identical guarantee is enforced by a golden corpus:**
  - `api/tests/golden/sites/*.json` holds about 20 `SiteSnapshot` fixtures: each template × {blocks site using all 12 v1 blocks plus `_home`; legacy richtext site; branding with all fields; no branding; with tokens}.
  - `api/tests/golden/sites.sha256.json` records the sha256 of **every file** of `compile_site` live **and** draft for each fixture.
  - `api/tests/test_golden_sites.py` recompiles the fixtures and compares the hashes.
  - The manifest is generated **once**, by `scripts/golden_sites.py --write` run on `develop` at this ADR's merge commit, and committed in the **first Wave 1 PR** (`T-41`, part 0). Capper merges it before any other Wave 1 PR.
  - During this build, no PR may change an existing hash. A PR that needs to change one is a design change and comes back to this ADR.
  - New behaviour is covered by **new** fixtures that set the new settings.
  - The existing T-31b legacy hash test stays.

### 7. Limits and validation error shape

**Error shape** (same as page docs, `content_handler`): `400 {"error": "<message>", "path": "<location>"}`.

- Validation stops at the first error.
- Paths are rooted at the request field: `style.primary`, `nav.items[2].children[0].link.url`, `footer.columns[1].links[3].label`, `header.layout`, `content[0].props.section.bg_image`.
- Unknown keys fail with `unknown field` (site attributes) or `unknown prop` (block props).
- All validators raise `DocValidationError(path, message)`. Handlers convert it to the response above.

| Input | Limit |
|---|---|
| `style` | At most 10 known keys. Colours `#rgb`/`#rrggbb`. Font keys at most 40 characters and in the catalogue with the right role. Enums as in §1.1. |
| `header` | Enums and booleans only (§3.1). |
| `footer.text` | At most 500 characters. |
| `footer.links` | At most 20. Label at most 100. URL at most 2048. |
| `footer.columns` | At most 4. Heading at most 60. At most 8 links each. Label at most 100. |
| `footer.social` | At most 12, one per network. URL at most 2048, `https://` (or `mailto:` for `email`). |
| `nav.items` | At most 12 top-level. At most 8 children each. At most 60 in total. Label 1–60. Serialized at most 16 KB. |
| `section` | Enums only, plus `bg_image` media ID of at most 64 characters (existing `media`). |
| Site item | `style` + `header` + `footer` + `nav` serialized at most 32 KB (the DynamoDB item limit is 400 KB). Checked in `sites_handler` before the write: `400 {"error": "Site settings larger than 32 KB", "path": ""}`. |
| Page doc | Unchanged: 256 KB, 200 blocks, depth 3. A `section` counts toward the size. |
| Font files | Only catalogue files are ever written, by the platform. No tenant upload path. |

Text fields go through `core.text` (control characters stripped) and are HTML-escaped at render, never placed in CSS. The only values that reach `<style>` or `style.css` are regex-checked colours, enum-mapped lengths, and catalogue constants.

---

## Infrastructure

**No `.tf`, CloudFront Function, Cloudflare Worker or other AWS change is needed.** Fonts use the existing `/media/*` behaviours and the SPA bucket (§2.3). The Lambda role already has the S3 actions. Packaging changes are build scripts only (`build-lambda-package.sh`, the Vite config). `node --test infra/tests/*.test.mjs` should stay green without edits. If any ticket finds otherwise, it stops and Capper posts the `tofu plan` output on JIN-37 for the owner before that part merges.

---

## Implementation map (tickets)

| Ticket | Owner | Contract from this ADR |
|---|---|---|
| `T-41` | Kotter | **Part 0:** golden corpus and manifest (§6), merged first. **Then:** `api/site_style.py` validation, `site.style` storage and API (§1.1, §7), `site_style_css` and the on-primary colour (§1.2), precedence and branding handling (§1.3–1.4), TypeScript mirror fixtures. |
| `T-42` | Kotter (Aggie: files and licence table) | `api/fonts/` catalogue, files and licences, `docs/FONTS.md`, `font_face_css`, `ensure_fonts`, frontend JSON export, Vite copy to `/fonts/v1/`, packaging (§2). |
| `T-43` | Kotter | Header/footer schema on versions and sites, chrome v2 markup, `chrome` module, `social_icons.py`, snapshot carries `header`/`footer`, stage and prod version audit (§3). |
| `T-44` | Kotter | `section` common prop, wrapper, `sections` module, `css_features` collector and `CSS_MODULES` plumbing, goldens per value (§5, §5.4). |
| `T-45` | Pixel | Puck `section` field with visual pickers, React wrapper, parity tests (§5.3). |
| `T-46` | Pixel | Style panel: pre-fill from branding (§1.4), live preview through the TypeScript mirrors, palettes and pairings drawn only from the catalogue. |
| `T-47` | Kotter | `accent` token, catalogue-key font tokens, `V0002` token versions, gated token rule sets (§1.5). Canvas CSS endpoint returns all modules (§5.4). The republish script loads pinned tokens, header/footer and site style. |
| `T-48` | Kotter | `site.nav` validation, storage and render, `auto_add`, dropdowns, mobile menu (§4). |
| `T-49` | Pixel | Menu editor and header/footer settings page, writing exactly the §3.1 and §4 shapes. |
| `T-50`–`T-53` | Kotter, then Pixel | New blocks and variants follow §0 and §6, get `section` for free, and add their CSS as modules. |
| `T-54`–`T-57` | per ticket | Patterns and guided flow write only validated docs and the §1 `style` shape. |
| `T-59` | Capper | Security corpus through every §7 input, including CSS-breaking strings in colours and fonts, `javascript:` in nav, footer and social, and an oversized `nav`. |

---

## Consequences

- **Positive:**
  - Tenants get real control over colours, fonts, header, footer, menu and per-section backgrounds, and chosen fonts finally load.
  - Every choice is a closed value rendered by Python, so the security model of ADR-0003 is unchanged.
  - No infrastructure change.
  - Existing sites are provably unchanged by the hash corpus until their owner acts.
- **Negative / trade-offs:**
  - Gated append means some CSS is duplicated: override rule sets instead of editing template CSS in place. A later cleanup can fold it in once every site has republished, but only behind an explicit owner-approved hash reset.
  - Each tenant holds its own copy of the font files it uses (about 100–300 KB per tenant).
  - The menu markup is duplicated for the no-JS mobile menu.
  - Sandboxed `srcdoc` previews fall back to system fonts.
  - The legacy chrome path remains alongside chrome v2 until every site has opted in.

## Open questions for review

1. **Pixel:** font list (§2.1). Keep, or swap families for better pairings?
2. **Pixel:** header layouts and the duplicated-list mobile menu (§3.2, §4). Acceptable for the `T-60` accessibility pass?
3. **Pixel:** section values (§5.1), especially `tint` as an 8% `color-mix` of the primary colour, and breakout widths.
4. **Kotter:** `css_features` collector on a frozen `RenderContext` vs returning features from `render_doc` (signature change touches `sites_handler`).
5. **Kotter:** `ensure_fonts` placement in `site_storage` (media adapter) and the fail-closed 502.
