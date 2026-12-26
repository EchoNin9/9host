# ADR-0004: Site Style, Fonts, Header/Footer, Navigation and Section Props

- **Status:** Accepted (Capper, 2026-12-08), revision 3. Kotter's backend review (JIN-60, 17 points) and Pixel's frontend/design review (JIN-61, 23 points) are folded in. See "Review resolution" and "Lead decisions" at the end.
- **Amended:** 2026-12-10 (`T-62`, per-section heading/body fonts): §2.4, §5.1, §5.2, §5.4 and §6. See "Lead decisions (Capper, 2026-12-10)".
- **Amended:** 2026-12-11 (`T-60d`, accessibility fixes for opted-in sites: `a11y` CSS module, one `<h1>` per chrome v2 page). See "Amendment: T-60d" at the end.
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
- The API Lambda role already has `PutObject`, `GetObject`, `CopyObject` and `ListBucket` on the media bucket (`infra/lambda.tf`), so a missing key returns 404, not 403. The media bucket has no lifecycle rule. `delete_files(tenant)` (SEC-28) removes the whole `{tenant}/` media prefix and is the only code that lists it.
- The SEC-26 `media` response-headers CSP (`sandbox; default-src 'none'`) applies only when a `/media/*` response is opened as a document. It does not affect fonts loaded as subresources.
- Template versions are immutable (`TEMPLATE#{slug}#V#{n}`, ADR-0003), and `scripts/seed_templates.py` writes `V0001` with a conditional put and never overwrites it.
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

- Enum defaults render **no** modifier class and no rule set.
- A new enum value is **appended** to an existing enum. It never replaces the first (default) choice.
- New CSS is split into **CSS modules** (§5.4). A module is appended to `style.css` only when the site uses it.
- **Stored data is never reinterpreted.** Template-version data written before this build means exactly what it means today. Any new behaviour driven by template-version data is keyed on a field that only post-build code writes: `tokens_schema: 2` for tokens (§1.5) and the v2 header/footer keys (§3.2). Data that is valid and stored today, but not rendered today, stays unrendered.
  - **Exception (JIN-499, see the amendment at the end):** a template version's `footer.social` is sample data for the superadmin template preview only. It never renders on a tenant site.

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
  "button":       "outline"
}
```

Every key is optional. An absent key inherits (§1.3). `style: {}` is valid and means "style is managed here; inherit every value". It also switches off legacy branding colours and font (§1.4).

| Key | Validator | Stored as |
|---|---|---|
| `primary`, `secondary`, `accent`, `bg`, `text` | `_STYLE_COLOR_RE = ^#(?:[0-9a-fA-F]{3}\|[0-9a-fA-F]{6})$`. This is a strict subset of `_COLOR_RE`: no alpha, because the colour maths (§1.2) need opaque colours. | Lower-case `#rrggbb` (`#abc` is expanded to `#aabbcc`). |
| `heading_font` | Catalogue key (§2.1) whose roles include `heading`. | Key string. |
| `body_font` | Catalogue key whose roles include `body`. Display faces are heading-only. | Key string. |
| `radius` | `enum("default", "none", "sm", "md", "lg")` | Enum string. `default` is dropped. |
| `spacing` | `enum("default", "compact", "normal", "relaxed")` | Enum string. `default` is dropped. |
| `button` | `enum("solid", "outline", "pill", "soft")` | Enum string. `solid` (today's `.b-button`) is dropped. |

- **Normalization.** `None`, `""` and each enum's default mean "unset" and are dropped when the value is normalized, so they emit nothing. The Style panel labels `default` "Template default". Selecting it never changes a template's own radius or rhythm.
- Any other key fails with `unknown field`. Validation lives in a new pure module, `api/site_style.py` (`validate_style(value) -> dict`). It reuses `DocValidationError` and the `core.enum` primitive, with its own `unknown field` wrapper (§7).
- **API.** A `PUT` with `style: {...}` replaces the whole object. `style: null` removes the attribute, so the site returns to legacy branding (§1.4). Single-site `GET` and `PUT` responses (`_site_to_response`) return the raw `style`, `header`, `footer` and `nav`. The site list endpoint does not.
- **Tier gating.** `style` is gated with `branding`: `publish_handler._build_snapshot` blanks `style` whenever it blanks `branding` (the `branding` content module is off). `branding` is FREE on every tier (`tier_config.py`), so this only matters for `module_overrides`. `header`, `footer` and `nav` are site structure and are not gated.

Site radius and spacing are **enums** for tenants, mapped to fixed lengths in Python. Template tokens keep their `_LENGTH_RE` lengths, because superadmins author those.

| `radius` | `--brand-radius` | | `spacing` | `--brand-space` |
|---|---|---|---|---|
| `none` | `0` | | `compact` | `0.75rem` |
| `sm` | `4px` | | `normal` | `1rem` |
| `md` | `8px` | | `relaxed` | `1.375rem` |
| `lg` | `16px` | | | |

`accent` is consumed only by new module CSS. It is used for section eyebrow text, testimonial quote marks and the `.b-button` focus/hover ring (defined by `T-44` and `T-50`). Setting it has no visible effect on a site that uses none of those.

#### 1.2 Colours, derived values and CSS emitted

Python owns all colour maths, so the TypeScript mirror and the goldens can pin exact hex output.

**Effective colours.** `effective_colors(style, legacy_branding, tokens, defaults) -> {"primary", "bg", "text"}` resolves each key in this order:

1. Site `style`.
2. Legacy `branding.primary_color` / `background_color` / `text_color`, **only when `style` is absent**.
3. The pinned version's token.
4. `TemplateRenderer.DEFAULT_COLORS`.

`DEFAULT_COLORS` is new Python data on each renderer (`primary`, `secondary`, `bg`, `text`, `surface`, `border`, `muted`, `heading`). A test asserts that it equals the `:root` literals in that renderer's frozen `render_css()`. Legacy and token values pass `_COLOR_RE`, which allows 4- and 8-digit hex: for derivation only, the alpha digits are dropped. A 5- or 7-digit value is skipped, and the next source is used.

**Colour maths** (`api/templates/colors.py`, pure. The TypeScript mirror in `frontend/src/editor/site-style.ts` follows exactly the same rules):

- **Contrast:** channel `c = v/255`. `lin = c/12.92` when `c <= 0.04045`, else `((c + 0.055)/1.055) ** 2.4`. `L = 0.2126 R + 0.7152 G + 0.0722 B`. `ratio = (L1 + 0.05)/(L2 + 0.05)` with `L1 ≥ L2`, compared **unrounded**.
- **Mix:** `mix(a, b, t)` interpolates linearly in OKLab (Ottosson's reference matrices), converts back to sRGB, clamps each channel to `[0, 1]`, rounds as `floor(c * 255 + 0.5)`, and emits lower-case `#rrggbb`.
- **On-colour:** `on(p)` is `#ffffff` if `ratio(#ffffff, p) ≥ 4.5`. Otherwise it is whichever of `#ffffff` and `#111827` has the higher ratio.
- **Step toward text:** `step(c, against, text)` returns the first `mix(c, text, t)` for `t = 0, 0.1, …, 1.0` whose ratio against every colour in `against` is at least 4.5. At `t = 1.0` it returns `text`.

Derived values:

| Variable | Value |
|---|---|
| `--brand-on-primary` | `on(primary)` |
| `--brand-tint` | `mix(bg, primary, 0.08)` when `L(bg) > 0.2`, else `mix(bg, primary, 0.14)` |
| `--brand-primary-ink` | `step(primary, [bg, tint], text)`. Used for `outline`/`soft` button text and module links, so a light primary such as `#facc15` stays readable. |
| `--template-surface` | `mix(bg, text, 0.04)` |
| `--template-border` | `mix(bg, text, 0.14)` |
| `--template-muted` | `mix(bg, text, t)` for the first `t` in `0.70, 0.75, …, 1.0` with a ratio on `bg` of at least 4.5 |
| `--template-heading` | `text` |

**Output.** There are two pure functions in `api/templates/site_style.py`:

- **`derived_colors_css(eff) -> str`** emits `:root{--brand-on-primary:…;--brand-tint:…;--brand-primary-ink:…}` from the **effective** colours.
  - It is emitted when `site.style` sets any colour key, **or** when the `sections` or `chrome` module is used (§5.4). Then a site without `style` (legacy branding or template default) that uses a `brand` section still gets a correct on-colour.
  - It is gated by those triggers, so a site using none of them is byte-identical.
  - Module rules read `var(--brand-tint)`, `var(--brand-on-primary)` and `var(--brand-primary-ink)` with **no** literal fallback.
- **`site_style_css(style, eff, tokens, renderer) -> str`** returns `""` when `style` is `None` **or** `{}`. Otherwise it returns one `:root` block plus fixed rule sets, **only for the keys that are set**:

| Key set | Output |
|---|---|
| `primary` | `--brand-primary`. Plus `.b-button:not(:where(.b-button--alt)){color:var(--brand-on-primary)}`, because `blocks_css` hard-codes `#fff`. The transparent `.b-button--alt` (hero second CTA) keeps its own colour; `:where()` keeps the specificity at one class so the section and CTA-tone `.b-button` overrides still win (T-46b). |
| `secondary` | `--brand-secondary`, plus `--template-secondary:var(--brand-secondary)`, because templates read `--template-secondary` directly. |
| `accent` | `--brand-accent` |
| `bg` or `text` | `--brand-bg` / `--brand-text` for the keys set, plus `--template-bg` / `--template-text` set to the effective `bg` and `text`, plus the derived `--template-surface`, `--template-border`, `--template-muted` and `--template-heading` from the effective `bg` and `text`. Also the renderer's `palette_css()` (below). `--template-bg` / `--template-text` are set because frozen `render_css()` rules read `var(--template-bg)` and `var(--template-text)` directly, and the sections module overrides `--template-text/heading/muted` locally on `.b-section--bg-brand` and overlays, so text inside a section keeps its on-colour. |
| `body_font` | `--brand-font: "<Family>", <fallback stack>`. Templates already read `var(--brand-font, …)`. |
| `heading_font` | `--brand-heading-font: "<Family>", <stack>`, plus the **heading rule set** `h1,h2,h3,h4,h5,h6,.site-title,.page-title,.hero-title,.content h1,.content h2,.content h3,.content h4,.content h5,.content h6,.b-hero__heading{font-family:var(--brand-heading-font)}` |
| `radius` | `--brand-radius`, plus the **radius rule set**: `border-radius:var(--brand-radius)` on `.b-button`, `.b-cta`, `.b-hero__image`, `.b-image img`, `.b-gallery__img`, `.b-embed__frame` and the module classes that round corners. |
| `spacing` | `--brand-space`, plus the **rhythm rule set**: block bottom margins and `.b-hero` / `.b-cta` padding as `calc(var(--brand-space) * n)`. |
| `button` | One fixed rule set per value for `.b-button`. `outline` uses a 2px `--brand-primary` border (painted `--brand-primary-ink` by `primary_ink_css`, T-60a) and `--brand-primary-ink` text. `pill` is solid with `border-radius:999px`. `soft` uses a `--brand-tint` background and `--brand-primary-ink` text. |

- **Why the heading rule set lists classes.** The templates set faces on `.page-title` and `.hero-title` (0,1,0), and on `.content h1…` (0,1,1). `business_generic` hard-codes `'Georgia'`. A bare `h1…h6` rule loses to all of these. The listed selectors are equal or higher specificity, and `site_style_css` is last in `style.css` (§5.4), so they win. `T-41` adds one golden per template asserting the computed heading family (vitest + jsdom `getComputedStyle`).
- **`TemplateRenderer.palette_css()`** (default `""`) re-points colour **literals** in a frozen `render_css()` to variables, for example `musician_band` `.content h1–h4{color:#fff}` → `var(--template-heading)`. It is emitted only with the `bg`/`text` block. `T-41` audits all five renderers for hard-coded colour literals and fills `palette_css()` where needed. One exception: `professional_services` paints its hero and footer with `var(--template-heading)` as a background, which site style re-points to `text`, so its `palette_css()` pins them to the template's own dark values instead. `T-60` checks the light and dark palette × template matrix.
- **Primary ink for primary-as-text (T-60a, fix-list K1/K2).** Frozen CSS uses raw `--brand-primary` as link and alt-button text, which fails with a light primary (`#facc15` is 1.5:1). `site_style_block` appends **`primary_ink_css(style, eff, renderer)`** after `site_style_css`. It is `""` unless `style` sets `primary`, `bg` or `text`, or `button: outline`. Every one of those triggers `derived_colors_css`, so sites whose style sets none of them stay byte-identical, and so do legacy sites.
  - **Colour key:** `a,.content a:not(:where(.b-button)),.b-postlist a,.b-linklist a,.b-button--alt{color:var(--brand-primary-ink)}`. Each selector keeps the specificity of the rule it overrides, so template rules that give a link another colour still win. That covers `.site-nav a`, `.site-footer a`, `.b-button`, and the section and CTA-tone overrides. After it comes the renderer's **`primary_ink_css(eff)`** (default `""`) for its own primary-as-text selectors: page title, `.posts-list` links, nav hover and prefixes.
  - **`musician_band`** keeps its `#000` header bar, so its hook derives the bar's colours from the bar, not from the page. Resting summary and Menu toggle are `#aaa`, like `.site-nav a`. The current item, current group summary and hover are `step(primary, [#000], #fff)`. Dropdown panel links take `--template-text`, and the current one takes the page ink.
  - **`button: outline`:** `.b-button{border-color:var(--brand-primary-ink)}`, which gives a 3:1 UI boundary.
  - **Chrome module:** the current nav item and current group summary read `var(--brand-primary-ink)` directly. The module is always emitted with `derived_colors_css`.
  - `tests/test_contrast_matrix.py` checks the 12 bundled palettes and the template defaults on all five templates with an element-level cascade: 4.5:1 for text, 3:1 for borders. The TypeScript mirror fixture is `api/tests/fixtures/primary_ink_css.json`.
- **Heading-font edge case.** The frozen `template_tokens_css` writes `h1–h4 { font-family: var(--brand-font, var(--template-heading-font)); }`, so a site `body_font` would also take over headings. When `body_font` is set, `heading_font` is not, and the template has a `heading_font` token, `site_style_css` re-asserts `h1,h2,h3,h4{font-family:var(--template-heading-font)}`. That is why it takes `tokens`. The re-assert deliberately uses only `h1–h4`. It undoes exactly what the frozen token rule does and does not move class-level template faces that `body_font` never touched.
- **TypeScript mirror** (`frontend/src/editor/site-style.ts`) exports `derivePalette()`, `onColor()`, `derivedColorsCss(eff)` and `siteStyleCss(style, eff, tokens, defaults)` for the instant Style-panel preview (`T-46`).
  - Shared goldens `api/tests/fixtures/site_style/*.json` → `*.css` are checked by pytest and vitest.
  - They cover light and dark templates, a mid-luminance primary (about 4.3:1, where neither text colour reaches 4.5), a light primary (`#facc15`), legacy 8-digit hex, and the heading edge case.
  - The mirror only previews. It never writes CSS that gets stored.

#### 1.3 Precedence

Lowest to highest, per variable:

1. The renderer's own `:root` defaults (`--template-*` in `render_css()`, mirrored by `DEFAULT_COLORS`).
2. Template tokens from the site's pinned template version (`--template-*`, `template_tokens_css`, blocks sites only, unchanged).
3. **Site style** (`--brand-*` and the re-pointed `--template-*`, `site_style_css`), when `site.style` is present.
4. Legacy `branding` colour and font (`--brand-*`, `branding_styles`, inline in `<head>`), **only when `site.style` is absent**.

Template CSS reads `var(--brand-X, var(--template-X, <literal>))`, so a set site value beats a token, which beats the renderer default. Site style applies to every site whatever its `editor`. Today all sites are `blocks` (T-31f), and a site without `style` is unaffected either way.

#### 1.4 Mapping the existing `branding` fields

- **`style` absent:** nothing changes. `branding_styles(branding)` keeps writing the inline `<style>` exactly as today, and `style.css` gets nothing new from §1. This is the byte-identical path.
- **`style` present:** the compiler passes the renderer only `{"logo_s3_key": …}` from `branding`, so `branding_styles()` returns `""` without any renderer signature change. The colour and font keys `primary_color`, `secondary_color`, `background_color`, `text_color` and `font_family` are ignored at render. Site style is the single source.
- **`logo_s3_key` stays in `branding`.** It is identity, not style. The header (§3) and `og:image` keep reading it from there.
- **On every successful write of `style`**, `sites_handler` removes those five legacy keys from `branding`, so a stale value can never resurface. The legacy writer only accepts `logo_s3_key`, `primary_color` and `font_family`, so the other three can only come from older data. The Style panel (`T-46`) pre-fills its form from `branding` before the first save:
  - `primary_color` → `primary`, `secondary_color` → `secondary`, `background_color` → `bg`, `text_color` → `text`. Alpha digits are dropped.
  - `font_family` → `body_font` when it matches a catalogue family name, ignoring case, or a system stack (`Georgia` → `system-serif`, `Arial`/`Helvetica` → `system-sans`).
  - Otherwise the panel leaves `body_font` unset and says so ("Your current font 'X' isn't in the font list").
  - Saving is the owner's change, so output may change from that point.
- **The legacy branding card:** until `T-46` replaces it, a **non-empty** `branding.primary_color` or `branding.font_family` on a site that has `style` **after the request is applied** returns `400 {"error": "This site uses Site style; edit colours and fonts there.", "path": "branding.primary_color"}`.
  - One `PUT` carrying both `style` and `branding.primary_color` therefore fails. It does not strip the key and then re-add it.
  - A logo-only save keeps working, because the card omits empty values.

#### 1.5 Template token additions (`T-47`)

Template tokens stored today are never reinterpreted (§0). New token behaviour is keyed on a version-level marker:

- From `T-47` on, `validate_version` writes **`tokens_schema: 2`** on every new version. Versions stored without it (every version today) behave exactly as now:
  - Font tokens stay `_FONT_RE` free text, emitted as today and never loaded, even if the text happens to equal a catalogue key such as `lato`.
  - `radius` and `spacing` stay variables only, and no rule set reads them.
- **In a `tokens_schema: 2` version:**
  - `heading_font` / `body_font` tokens must be **catalogue keys** with the right role. They resolve to family plus stack, and `@font-face` is emitted.
  - `TEMPLATE_TOKENS` gains `accent` (`_COLOR_RE`, `--template-accent`).
  - `radius` / `spacing` tokens turn on the §1.2 radius and rhythm rule sets, which read `var(--brand-radius, var(--template-radius))` and the same pattern for spacing. The radius and rhythm rule sets are each emitted **once** when the site value or a schema-2 token is set.
  - The renderer's `tokens_v2_css()` (default `""`) re-expresses that template's hard-coded literals as the token variables, so the tokens reach every part of the page. It is emitted only for schema-2 versions. `render_css()` text never changes.
- Tokens apply to blocks sites only, as today.
- Real token values for the five templates ship as **new template versions** (`V0002`, schema 2). Sites pinned to `V0001` stay byte-identical until the owner chooses "Update to v2" (ADR-0003 §5).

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
- **Frontend copy:** `scripts/export_font_catalog.py` writes `frontend/src/editor/font-catalog.json`, **including `"version"`**. A pytest test fails if the committed JSON differs from the export.

The initial list has **24 web fonts** (2 mono, 5 display) and 3 system stacks. Compared with draft 1, `lato` became `figtree` and `archivo-black` became `dm-serif-display`, and `caveat` was added (Pixel; agreed for `T-42`). `T-42` may swap individual families with Pixel's agreement. The list must stay between 20 and 30 web fonts, with at least 2 mono and at least 4 display families.

| Category | Keys (roles: H = heading, B = body) |
|---|---|
| Sans (H, B) | `inter`, `open-sans`, `figtree`, `montserrat`, `poppins`, `nunito`, `work-sans`, `dm-sans`, `source-sans-3`, `ibm-plex-sans` |
| Serif (H, B) | `merriweather`, `playfair-display`, `lora`, `libre-baskerville`, `eb-garamond`, `source-serif-4`, `fraunces` |
| Display (H only) | `oswald`, `bebas-neue`, `abril-fatface`, `dm-serif-display`, `caveat` |
| Mono (H, B) | `jetbrains-mono`, `ibm-plex-mono` |
| System (H, B, no files) | `system-sans`, `system-serif`, `system-mono` |

Pairings and palettes (`T-46`) are frontend data in `frontend/src/editor/style-presets.ts`. They write only §1.1 keys. No `preset_id` is stored: the panel shows a preset as selected when the values match. The list supports at least 10 distinct pairings (JIN-61 item 12 lists 11).

#### 2.2 Files

- **Format:** woff2 only, static instances (not variable fonts), so sizes are predictable.
- **Styles:**
  - Heading-and-body families ship 400 normal, 400 italic and 700 normal, where the family has them.
  - `oswald` ships 400 and 700 normal, `caveat` 400 and 700, and `dm-serif-display` 400 normal and italic.
  - `bebas-neue` and `abril-fatface` ship their single weight.
  - `T-42` may add 700 italic for the body serifs (`lora`, `merriweather`, `source-serif-4`), about 12 files, if the total stays under 4.5 MB.
- **No faux bold:** for a family that ships exactly **one weight** per style, `font_face_css` declares `font-weight:100 900` on that file, so a template's `h1` at 700 or 800 uses the real glyphs and is not synthesized. Multi-weight families declare exact weights, and an 800 request resolves to 700.
- **Subsets:** `latin` and `latin-ext`, each with its `unicode-range`. Browsers download `latin-ext` only when a page uses those characters.
- **Name:** `{key}-{subset}-{weight}-{style}.woff2`, for example `inter-latin-400-normal.woff2`.
- **Location:** `api/fonts/files/`, committed. That is about 140 files and roughly 3–4 MB. `T-42` reports the measured size. Sources are the upstream OFL releases, or the `@fontsource/*` packages, which repackage them unchanged. They are fetched once by `T-42` (Aggie may collect them), **never at runtime**.
- **Lambda packaging:** `scripts/build-lambda-package.sh` adds `cp -R "$ROOT/api/fonts" "$OUT/fonts"` and includes `"$OUT/fonts"` in its `__pycache__` cleanup `find`. Woff2 is already compressed, so the zip grows by roughly the full size. That is well under the 50 MB limit.
- **Frontend packaging:** a small Vite plugin reads `version` from `font-catalog.json`, **never a hard-coded `v1`**.
  - `configureServer` serves `../api/fonts/files` as `font/woff2` under `/fonts/{version}/`.
  - `writeBundle` copies the files to `dist/fonts/{version}/`.
  - No duplicate binaries are committed.
- **MIME type in CI:** `T-42` checks that `aws s3 sync` uploads `*.woff2` as `font/woff2`. If the runner's `mimetypes` doesn't map it, it adds `--content-type font/woff2` for that prefix in `main.yml`. That is a CI change, not infrastructure.

#### 2.3 Delivery paths (no infrastructure change)

| Consumer | URL | Why it works |
|---|---|---|
| Published site, any host (subdomain or custom domain) | `/media/{tenant}/_fonts/{version}/{file}` | Existing `/media/*` behaviour plus `cf-site-content.js`: same origin, tenant-checked (SEC-12), served from media-bucket key `{tenant}/_fonts/{version}/{file}`. |
| Draft preview (`/preview/…` on the tenant host) | Same URL | `/media/*` is outside `/preview*`, so no token is needed. The CSS inlined in draft pages uses the same root-relative URL. |
| Editor canvas iframe, Style panel and font picker (`app.` / `stage.` hosts) | `/fonts/{version}/{file}` | SPA bucket asset from `frontend/dist/fonts/{version}/`, deployed by the existing `aws s3 sync`. The Puck iframe is same-origin with the app, so no CORS is needed. |

- **Font copies per tenant:** `compile_site` only emits URLs and does no I/O.
  - It records the files it referenced in a new `CompiledSiteBundle.font_files: tuple[str, ...]`, filled by the same code that emits `@font-face`. That field is not in `manifest`, so it is never written to `manifest.json`.
  - `ensure_fonts(tenant_slug, files)` in `site_storage` writes each listed woff2 from the Lambda package to `{tenant}/_fonts/{version}/{file}` in the media bucket. It writes with `PutObject` when `HeadObject` reports the file missing.
  - Objects get `ContentType: font/woff2` and `CacheControl: public, max-age=31536000, immutable`.
  - `_exists` treats any `HeadObject` failure as missing. That is safe here, because a spurious `PutObject` writes identical bytes.
- **Call site:** `_publish_site` and `_draft_publish_site` in `publish_handler` call it **between `compile_site` and `storage.publish(...)`**. `scripts/republish_all_sites.py` goes through `_publish_site`, so it needs no separate call, and its dry run never reaches it.
  - The font writer is injected like `storage=`: a `fonts=` port, with an in-memory fake for tests, so publish tests need no S3.
  - If a font write fails, it raises `HttpError(502, "Font upload failed; try again.")` and no bundle is written.
- **Copies are never deleted on their own.** Site delete leaves them, because they are tenant-wide. Tenant delete (SEC-28) removes them with the `{tenant}/` prefix. Rollback needs nothing: files are immutable, and a versioned path never changes in place.
- **Caching:** the version segment busts caches. Changing any file means bumping `FONT_CATALOG_VERSION`, so republishing writes and points to the new version. CloudFront `/media/*` honours the origin `Cache-Control` up to its `max_ttl` of one year.
- **No third-party requests.** No compiled output, draft or canvas CSS may contain an absolute font URL. A test greps compiled output for `fonts.googleapis.com`, `fonts.gstatic.com`, `@import` and `url("http`.
- **Known limitation:** sandboxed `srcdoc` previews without `allow-same-origin` (the superadmin template preview) have an opaque origin. Font requests from them are cross-origin and blocked, so they show the fallback stack. That is acceptable: the canvas and "Preview draft" are where fonts are checked.

#### 2.4 `@font-face` emission

`font_face_css(keys, font_base) -> str` is pure (in `api/fonts/catalog.py`) and has a TypeScript mirror (`fontFaceCss`):

- `keys` is the set of **catalogue web-font keys the site actually uses**: the effective `heading_font` and `body_font` after precedence, including schema-2 catalogue-key tokens (§1.5). System stacks and free text add nothing. An empty set returns `""`.
- **Section fonts (`T-62`):** the same set, and therefore `CompiledSiteBundle.font_files`, also includes every web-font key set on a rendered `section.heading_font` / `section.body_font` (§5.1) in the docs being compiled. Live compiles published docs and draft compiles draft docs, so `ensure_fonts` copies exactly what each bundle references. The keys are collected by the render walk itself: `render_doc(doc, rctx, *, css_features=None, section_fonts=None)` takes a second keyword-only out-parameter, a set of `(role, key)` pairs, filled when a block is actually wrapped (any depth). `compile_site` passes one set per site to `used_font_keys(style, tokens, tokens_schema, section_fonts)`, and the same set feeds `section_fonts_css` (§5.4 slot 9).
- It emits one rule per file, sorted by key, then subset, weight and style:

  ```css
  @font-face{font-family:"Inter";font-style:normal;font-weight:400;font-display:swap;src:url("/media/acme/_fonts/v1/inter-latin-400-normal.woff2") format("woff2");unicode-range:U+0000-00FF,…}
  ```

- `family` and `unicode-range` are catalogue constants.
- **`font_base` is fixed and root-relative**: `f"/media/{tenant}/_fonts/{FONT_CATALOG_VERSION}/"` for sites, independent of `media_base`. If `CLOUDFRONT_MEDIA_URL` were ever set, deriving it from `media_base` would make font URLs cross-origin, needing CORS the media bucket doesn't serve. The tenant slug is already constrained to `[a-z0-9-]`.
- The canvas uses `/fonts/{version}/` from the JSON.
- It is placed in `style.css` (§5.4 order), so draft pages get it inlined automatically.
- **Editor loading:** `@font-face` in the parent document is not visible inside the Puck iframe, and the reverse is also true. The editor injects `fontFaceCss` into **both** places:
  - the canvas iframe's `<style>`, after the template CSS `<link>`, as `template-preset-editor.tsx` does today
  - the parent document, for the Style panel and picker
- **Font picker:** it loads only `{key}-latin-400-normal.woff2` per family, lazily when it opens (about 24 × 20 KB). It never loads the full set.

### 3. Header and footer

#### 3.1 Schema: template version **and** per-site override

The template version `header` and `footer` objects (`template_schema._header` / `_footer`) are extended additively. New optional site attributes `header` and `footer` use the same field rules, but a **different shape**:

- **Template version (stored) and effective config: dense.** `validate_version` resolves every field.
  - `layout` comes from the raw input's `layout`. When the raw input has no `layout`, it comes from `nav_style` via the alias table. Then `nav_style` is dropped.
  - `_header` therefore **cannot** be a plain `obj(...)` with an `enum` default for `layout`: absence must be detectable before defaults are filled.
- **Site override: sparse.** `site.header` / `site.footer` store only the keys the client sent, after validation. An omitted key inherits. A key sent as `null` is dropped. No defaults are filled in, so `{"sticky": true}` is stored as exactly that.
- **Effective config:** built-in defaults, then the pinned version's dense `header`/`footer`, then the sparse `site.header` / `site.footer`, key by key. Lists replace whole lists, but only when the site sent that list.
  - **Exception: `footer.social` is site-only (JIN-499).** The effective `social` is the site's own list, else `[]`; the version's list is never inherited. The superadmin template preview shows the version's list as the sample site's own. The version's `social` key still counts for the chrome v2 trigger (§3.2).
- **Scope:** the pinned version's `header`/`footer` reach the snapshot only for `editor == "blocks"` sites, like tokens. `_compile_inputs` fetches the version only for those. `site.header`, `site.footer` and `site.nav` apply to every site. In practice every site is `blocks` now.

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
| `header.layout` | `classic`, `centered`, `minimal`, `split` | `classic`: brand left, nav right. `centered`: brand centred, nav centred below. `minimal`: brand left, menu toggle at every width. `split`: nav split either side of a centred brand. With fewer than 2 visible top-level items, `split` renders as `centered`. |
| `header.sticky` | `false`, `true` | `position: sticky; top: 0`. |
| `header.show_logo` | `true`, `false` | Existing field. |
| `header.show_title` | `true`, `false` | Lets a wordmark logo stand alone. One object that sets both `show_logo` and `show_title` to `false` fails: `400 header.show_title: logo or title must be shown`. At render, the title is always shown when no logo is rendered (`show_logo` false, or no `logo_s3_key`). |
| `header.nav_style` | `default`, `centered`, `minimal` | **Deprecated alias**, still accepted so stored versions stay valid. Maps `default` → `classic`, `centered` → `centered`, `minimal` → `minimal` when the raw input has no `layout`. New writes store `layout` only. `NAV_STYLES` stays as the alias table. Not accepted on `site.header`. |
| `footer.layout` | `simple`, `columns`, `social` | `simple`: one centred block. `columns`: a grid of link columns above a bottom bar. `social`: a prominent social-icon row. Every layout renders whichever of `text`, `links`, `columns` and `social` are set. The layout decides the arrangement. |
| `footer.text` | text, at most 500 characters | Existing field. |
| `footer.links` | at most 20 `{label ≤ 100, link}` | Existing field. The `link` validator is `core.link`. |
| `footer.columns` | at most 4 `{heading ≤ 60, links: at most 8 {label ≤ 100, link}}` | |
| `footer.social` | at most 12 `{network, url}`, each network at most once | `network` ∈ `SOCIAL_NETWORKS` (§3.3). `url` must pass `_external_ok` and be `https://`, except `email`, which must be `mailto:`. |
| `footer.show_copyright` | `true`, `false` | The `© {year} {site name}` line. |

- **Site API:** a `PUT` of `header`/`footer` with an object replaces the stored sparse object. `null` removes it, so the site inherits again.
- **Own-host links:** footer `links` and `columns` links go through `normalize_own_links` on save, as nav does (§4).
- **Snapshot:** `publish_handler._compile_inputs` adds the pinned version's `header` and `footer` to the snapshot `template`, next to `tokens`. It **also** carries a `chrome_v2_version: bool` computed from the **raw stored** version (§3.2).

#### 3.2 Legacy chrome vs chrome v2

`compile_site` picks the chrome path once per site. The trigger is **mechanical and never depends on old stored data**:

- **Chrome v2** is used when **either** of these holds:
  - (a) `site.header`, `site.footer` or `site.nav` is present. Only post-T-43 code can write these.
  - (b) The pinned version's raw stored `header`/`footer` contains a key that only post-T-43 code writes: `layout`, `sticky`, `show_title`, `columns`, `social` or `show_copyright`.
- **Legacy chrome** (today's `html_header` / `html_footer` / `nav_links`, byte-identical) is used otherwise.
  - Pre-T-43 fields on their own (`show_logo`, `nav_style`, `text`, `links`) **never** switch a site to v2, and they stay unrendered on legacy chrome, as today.
  - Every version created after T-43 is stored dense and contains `layout`, so new sites pinned to new versions get v2. Existing versions are immutable, so no existing site changes until its owner acts.
  - `T-43` still reads every template version's `header`/`footer` on stage and prod (read-only), but only to inform. It is not a gate.

**Chrome v2 plumbing.**
- `_chrome()` takes a `chrome` object (effective header, footer and resolved nav items, plus `current_href`). Every `render_*` method passes it, **including `render_index`**, which today calls `nav_links()` itself. Legacy chrome ignores the object, so it stays byte-identical.
- v2 renders per page, so the current item gets `aria-current="page"`.
- v2 adds the `chrome` CSS module.
- `T-43` adds a test that the home page nav equals the inner pages' nav.

Markup contract (class names are fixed; exact whitespace is set by `T-43` goldens):

```html
<div class="site-wrapper">
  <a class="skip-link" href="#main">Skip to content</a>
  <header class="site-header site-header--classic site-header--sticky">
    <a class="site-brand" href="/"><img class="site-logo" src="…" alt=""><span class="site-title">Acme</span></a>
    <nav class="site-nav" aria-label="Main"><ul>…items…</ul></nav>
    <details class="site-menu"><summary class="site-menu__toggle"><svg aria-hidden="true" focusable="false">…</svg><span>Menu</span></summary>
      <nav class="site-menu__nav" aria-label="Main"><ul>…same items…</ul></nav></details>
  </header>
  <main class="main-content" id="main">…</main>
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
- **Brand link name:**
  - When the title is hidden, the logo `img` gets `alt="{escaped site name}"`, so the home link has an accessible name.
  - Otherwise `alt=""`, because the visible title names the link.
- **Skip link and `id="main"`** are platform-authored and appear on the v2 path only. The `chrome` module hides the skip link until it is focused.
- **Menu toggle:** a `MENU_ICON` SVG constant lives in `social_icons.py`. The visible "Menu" text is kept. The `chrome` module sets `list-style:none` and resets `::-webkit-details-marker` on the summary.
- **Sticky:** the `chrome` module adds `html:has(.site-header--sticky){scroll-padding-top:5rem}`, so anchor targets aren't hidden under the header.
- In `split` layout the single `<nav>` holds `ul.site-nav__start`, the `a.site-brand` and `ul.site-nav__end`. The first ⌈n/2⌉ visible top-level items go in the start list.
- Legacy chrome stays untouched for sites that have not opted in, including today's flex-wrap nav on phones.

**Chrome preview endpoint (no TypeScript chrome mirror).** Chrome v2 is the largest drift surface in the build, so it is **not** mirrored in React. `T-43` adds `POST /api/tenant/sites/{id}/chrome-preview`, and `T-48` adds the nav part.
- **Request body:** `{header, footer, nav}`. These are unsaved values, checked with the same validators.
- **Response:**

  ```json
  {"header_html": "…", "footer_html": "…",
   "nav": [{"label": "…", "href": "…", "source": "listed" | "auto", "resolved": true, "children": [...]}]}
  ```

- **Errors** use the §7 shape.
- **Auth and tenancy** are the same as `PUT /api/tenant/sites/{id}`.
- **Use in the editor:** `T-49` renders the result in the canvas iframe above and below the page, debounced at 300 ms. It uses `nav[]` to list auto-added entries and to flag broken links ("Page deleted"). The returned HTML is platform output for the editor only and is never stored.

#### 3.3 Social networks

`SOCIAL_NETWORKS = ("facebook", "instagram", "x", "threads", "bluesky", "mastodon", "linkedin", "youtube", "tiktok", "github", "spotify", "soundcloud", "bandcamp", "email")` lives in a new import-free module, `api/templates/social_icons.py`.
- It holds each network's display name and an inline SVG constant: Simple Icons paths (CC0), plus one generic envelope icon, each with `aria-hidden="true" focusable="false" fill="currentColor"`. It also holds `MENU_ICON`.
- `T-43` creates it.
- `scripts/export_social_icons.py` writes `frontend/src/editor/social-icons.json`, with the same pytest drift check as `font-catalog.json`.
- The `SocialLinks` block (`T-51`) reuses it, and its React mirror imports the exported JSON.

### 4. Site `nav` model

A new optional attribute `nav` on the site item. **When `nav` is absent, auto-nav (today's `nav_links`) stays the default**, and so does the legacy chrome path (§3.2).

```json
"nav": {
  "auto_add": true,
  "items": [
    {"link": {"kind": "page", "path": "about"}},
    {"label": "Services", "children": [
      {"label": "Design", "link": {"kind": "page", "path": "design"}},
      {"label": "Shop",   "link": {"kind": "external", "url": "https://shop.example.com", "new_tab": true}}
    ]},
    {"link": {"kind": "page", "path": "old"}, "hidden": true}
  ]
}
```

| Field | Rule |
|---|---|
| `items` | Ordered list of top-level items, at most 12. |
| item `label` | At most 60 characters, non-empty after stripping (a `nav_label` validator; `core.text` alone does not strip). **Optional** for `home`, `page`, `blog`, `events` and `gallery` links: it then renders the page title, or the auto-nav label ("Home", "Blog", "Events", "Gallery"), so renaming a page updates the menu. A set label is an override. **Required** for `post` and `external` links and for group parents. |
| item `link` | `core.link`: every kind in `LINK_KINDS`, external URLs per `_external_ok` (http(s) or mailto, no dangerous schemes or control characters, at most 2048 characters), optional `new_tab`. Own-host external links are normalized on save with `normalize_own_links`, as for docs. **Required** unless the item has `children`. **Must be absent** when it has `children`: a group parent is a label only. |
| item `children` | Optional, at most 8 per item. Each child is `{label?, link, hidden?}` with the same rules and no `children`, so there is **one dropdown level**. |
| item `hidden` | `boolean`, default `false`. Hidden items stay in the menu editor and don't render. |
| `auto_add` | `boolean`, default `true`. After the listed items, any auto-nav entry (each page, Blog, Events, Gallery) **not referenced** by any item or child appears in auto-nav order. Hidden items count as referenced, so hiding a page keeps it out. With `false`, the menu is exactly the listed items. |
| Totals | At most 60 items counting children. Serialized `nav` at most 16 KB. Unknown keys, including client-side `id`, fail with `unknown field`. The editor strips its drag-and-drop ids before `PUT`. |

- **Render:** each link goes through `core.resolve_href` with the page's `RenderContext`.
  - A link that doesn't resolve (deleted page, empty blog) is **omitted**, and so is a group whose children all fail.
  - Draft links get `/preview` from `rctx.base_path`, as blocks do.
- **Gallery gate:** `RenderContext.build` gains `gallery: bool`, set from the same `has_gallery` that decides whether `compile_site` writes `gallery/index.html` (`media and snapshot.gallery`, SEC-08).
  - Nav resolution and `auto_add` use it, so a menu never links to a missing gallery.
  - Block links (`LinkList`, `CTA`) keep today's behaviour under §0. That is a pre-existing broken-link bug, tracked separately as an owner-visible exception because fixing it changes bytes.
  - **Amendment (JIN-550, owner decision on JIN-510, 2026-12-26):** a MEDIA row can be left out of the gallery with `in_gallery: false` (stored only when false), so wide wordmark logos are not cropped into `/gallery/` tiles. `has_gallery` is now "any media with `in_gallery` not false (`blocks.core.gallery_media`), and the module on". The gallery page lists only those rows, and Gallery `source: all` skips excluded rows (the canvas mirrors both). A Gallery with an explicit `items` list, LogoRow, Image, backgrounds and the SEO image still resolve any row by id. Block links to the gallery check `gallery_media(rctx.media)` instead of `rctx.media`; they still ignore the module (lead decision 4 is unchanged). A site with no `in_gallery: false` row compiles byte-identically.
- **Page path renames:** a page's `path` is its sort key today, and `content_handler` cannot change it (only `title`, `body` and `status` are updatable). So there is nothing to rewrite in `T-48`. **Any ticket that introduces a path change** must, in the same write, rewrite matching `page` links in `site.nav` and `site.footer`, so the item keeps its place, and must add the test. That includes `T-56`'s page manager, for example "set as home" if it moves a page. Until then, a menu link to a deleted page is simply omitted (see Render above).
- **Markup:**
  - Link items: `<li><a href="…">Label</a></li>`, with `target="_blank" rel="noopener noreferrer"` for `new_tab`.
  - Groups: `<li class="site-nav__group"><details name="site-nav"><summary>Label</summary><ul>…</ul></details></li>`. The `name` attribute keeps one group open at a time. It works with no JavaScript, with the keyboard, and on touch screens. Dropdown panels are `position:absolute`, so opening one doesn't shift the layout.
  - The current page's link carries `aria-current="page"`. Its parent group's summary is highlighted with `.site-nav__group:has([aria-current="page"])>details>summary`, so no extra class is needed.
- **No-JS mobile menu:** chrome v2 renders the list twice.
  - One copy is `nav.site-nav`, visible from 769px up.
  - The other is inside `<details class="site-menu">`, visible up to 768px.
  - The hidden copy is `display: none`, so screen readers announce one menu.
  - This avoids depending on `::details-content`.
  - The `minimal` layout shows only the `<details>` copy at every width.
- **Accepted no-JS limitation** (`T-60` records it as known and doesn't fail on it): an open dropdown doesn't close on Escape or an outside click.
- **Editor nesting:** when the editor nests an item under a link item, it moves the parent's link into a first child with the same label, so no link is lost.
- **Page order:** auto-nav order is today's snapshot page order until `T-56` adds page ordering. `T-56` defines that order, and `auto_add` follows it.

### 5. Common section props on every block

#### 5.1 Schema

Every block, current and new, accepts one optional common prop, `section`, handled once and not per block.

```json
{"type": "Hero", "props": {"id": "b1", "heading": "…",
  "section": {"bg": "image", "bg_image": {"media_id": "m9"}, "overlay": "dark",
              "width": "full", "padding": "lg", "align": "center"}}}
```

| Field | Values (first = default) | Rule |
|---|---|---|
| `bg` | `none`, `tint`, `brand`, `image` | `tint` is `--brand-tint` (§1.2): primary mixed into the page background, so it works on dark templates. `brand` is a `--brand-primary` background with `--brand-on-primary` text. |
| `bg_image` | `core.media` (`{media_id}`) | Required when `bg = image` (`section.bg_image: required for image background`). Dropped otherwise. Resolves only against snapshot media. If it doesn't resolve, the section renders as `bg = none`. |
| `overlay` | `dark`, `light`, `none` | Only kept with `bg = image`. Dropped otherwise. |
| `width` | `default`, `narrow`, `wide`, `full` | `default`: today's main column. `narrow`: content at most 42rem. `wide`: breaks out to at most 72rem. `full`: full-bleed background, content stays at the main-column width. **Must be `default` for blocks inside `Columns`**: `section.width: must be default inside Columns`. |
| `padding` | `default`, `sm`, `md`, `lg`, `xl` | Vertical padding of 2, 4, 6 or 8 × `var(--brand-space, 1rem)`. `default` adds none, except with a background (§5.2). |
| `align` | `default`, `left`, `center`, `right` | `text-align` of the section content. A block's own `align` (Hero) still applies inside. |
| `heading_font` | Font-catalogue key whose roles include `heading` (`T-62`) | Absent or `null` = the site default (Site style, then template). Validated with `fonts.catalog.validate_font_key(value, "heading", f"{path}.heading_font")`. System stacks are allowed and emit no `@font-face`. |
| `body_font` | Catalogue key whose roles include `body` (`T-62`) | Same, role `body`: a display face fails with `<Name> is a heading-only font`. |

**Plumbing in `catalog.py`:**

- **Validation:** `BlockSpec.validate` accepts `section` in addition to `spec.fields`, so the unknown-prop check allows it. It runs `validate_section`.
- **Columns width rule:** this check needs nesting depth. It runs in `validate_doc`'s `blocks()` walk, where depth is known, not in `BlockSpec.validate`. At render, `width` is coerced to `default` when depth > 1, rather than failing.
- **Normalized form:** dependent fields are reset first: `bg_image` and `overlay` are dropped when `bg != image`. Then every default field is dropped. If nothing is left, **the `section` key is removed**. `section: null` is accepted on input and normalizes to absent. Stored docs therefore have exactly one form of "no section": no key.
- **Section fonts (`T-62`):** like `bg_image`, `heading_font` and `body_font` are not in `SECTION_FIELDS` (they have no enum default), so normalization keeps them when set and drops `null`. A section with only a font set is a valid, present section. They are allowed at any depth, including inside `Columns`.

#### 5.2 Rendering and class names

`_render_list` keeps `section` when it filters props (today it keeps only `id` and `spec.fields`).

- It validates `section` **separately** from the block's own props.
- An invalid `section` (for example, an enum value a later build added, after a rollback) renders the block **unwrapped**. It never drops the block.
- It wraps a block's HTML only when the normalized `section` is present and the block rendered something:

```html
<div class="b-section b-section--bg-image b-section--overlay-dark b-section--w-full b-section--pad-lg b-section--align-center">
  <img class="b-section__bg" src="/media/acme/site/m9.jpg" alt="" loading="lazy">
  <div class="b-section__inner">…block HTML, unchanged…</div>
</div>
```

- **Class set:** `b-section` always, then these, in this order:
  - `b-section--bg-{tint|brand|image}` for a non-default `bg`.
  - `b-section--overlay-{dark|light|none}`, **always** when `bg = image`, including the default `dark`.
  - `b-section--w-{narrow|wide|full}`, `b-section--pad-{sm|md|lg|xl}` and `b-section--align-{left|center|right}`, for non-default values only.
  - `b-section--hf-{key}` when `heading_font` is set, then `b-section--bf-{key}` when `body_font` is set (`T-62`). Catalogue keys match `^[a-z0-9-]{2,40}$`, so they are safe in class names. Still no inline `style`.

  Children are `b-section__bg` (image only) and `b-section__inner` (always).
- **No inline `style`, ever.** The background image is a decorative `<img>` (`alt=""`) laid out with `object-fit: cover`, and the overlay is a `::before` on the wrapper. The image URL comes from `media_src`, as for every other image.
- **Contrast rules** (`sections` module):
  - `bg-brand` and `overlay-dark` switch text, links and `.b-button` to the on-colour: `--brand-on-primary` for brand, `#fff` for a dark overlay.
  - `overlay-light` uses `--brand-text`, and `overlay-none` changes nothing. The editor warns "Text contrast isn't guaranteed without an overlay", and `T-60` accepts that warning.
  - Links inside `bg-tint` use `--brand-primary-ink`.
- **Padding with a background:**
  - `bg-tint`, `bg-brand` and `bg-image` get `padding-block: calc(var(--brand-space,1rem)*4)` and `padding-inline: 1.5rem`, even with `padding: default`. `--pad-*` classes come after and override it.
  - `.b-section__inner>:last-child{margin-bottom:0}`.
  - Adjacent full-width background sections touch: `.b-section--w-full+.b-section--w-full{margin-top:0}`, and the wrapper carries the block's rhythm margin.
  - Below 768px the pad multipliers become 1.5 / 2.5 / 3.5 / 4.5.
  - Background sections that are not full width get `border-radius: var(--brand-radius, 0)`.
- **Full and wide breakout** uses `margin-inline: calc(50% - 50vw)`, or the clamped wide equivalent. The `sections` module puts `overflow-x: clip` on **`.site-wrapper`** (present in legacy chrome and v2), which is the full-width ancestor. It is not on `.main-content`, because that would clip the breakout itself. It must be `clip`, not `hidden`, which would break `position: sticky`.
- **Canvas:** Puck's root renders only `<main class="main-content">`. `T-45` changes it to `<div class="site-wrapper"><main class="main-content">…</main></div>`. The iframe's `vw` is the iframe viewport, so the calc works in all three Puck viewports.

#### 5.3 Editor (`T-45`)

The Puck `section` field is an object field with visual pickers: swatches for `bg`, width and padding diagrams, alignment icons, and the existing media picker for `bg_image`. It is never a raw dropdown. The React wrapper mirrors §5.2 exactly. One golden parity fixture per field value lives in `api/tests/fixtures/blocks/section_*.json` → `.html`. The canvas gets the derived colours from `derivedColorsCss` (§1.2).

#### 5.4 CSS modules

New shared CSS lives in `api/templates/css_modules.py` as `CSS_MODULES: dict[str, str]`. The keys are `chrome`, `sections`, and one per new block type or variant family that needs CSS (`Features`, `Testimonials`, …, `hero-variants`, …), named by the ticket that adds it.

- **Collecting used modules:** `render_doc(doc, rctx, *, css_features: set[str] | None = None)` takes an optional keyword-only out-parameter. It is threaded into `_render_list` / `_columns`.
  - `compile_site` passes one set for the whole site and adds `chrome` itself when chrome v2 is active.
  - Dual-write callers (`content_handler`, `sites_handler`) don't change, and `RenderContext` stays immutable.
- **Declaring modules:** each `BlockSpec` declares its modules as `css: Callable[[props], tuple[str, ...]] = lambda p: ()`, so features follow validated props. `_render_list` adds `sections` when it wraps a block.
- Renderers may override a module with `TemplateRenderer.module_css(key)`, which defaults to the shared string.
- **`style.css` order is fixed:**
  1. `render_css()`
  2. `blocks_css()` (blocks sites)
  3. `template_tokens_css(tokens)` (blocks sites)
  4. Schema-2 token CSS: the radius and rhythm rule sets driven by tokens, then the renderer's `tokens_v2_css()` (§1.5)
  5. Used modules, sorted by key
  6. `font_face_css`
  7. `derived_colors_css`
  8. `site_style_css`
  9. `section_fonts_css(heading_keys, body_keys)` (`T-62`, `api/templates/site_style.py`)

  Items 4–9 are each `""` when unused, so a site using none of them is byte-identical.
- **Slot 9, section fonts (`T-62`).** Pure. It returns `""` when no rendered section sets a font, so no existing golden hash changes. It uses a custom property, so nested sections resolve to the nearest ancestor (inner wins) whatever the rule order:
  - For each used heading key, sorted: `.b-section--hf-{k}{--section-heading-font:<font_family_css(k)>}`.
  - Once, if any heading key is used: every `HEADING_SELECTORS` entry (§1.2) scoped as `.b-section[class*="b-section--hf-"] <sel>`, set to `{font-family:var(--section-heading-font)}`. It is an explicit selector list, not `:is()`. The lowest specificity is (0,2,1), which beats Site style's heading rule, template `.content h2` rules and the frozen `h1–h4` token rule.
  - For each used body key, sorted: `.b-section--bf-{k}{font-family:<font_family_css(k)>}`. Body text inherits it. Headings keep whatever heading font applies (section, then site). If none is set anywhere they inherit it, as with a site-level `body_font`.
  - Keys that are not catalogue keys with the right role are dropped (render-time re-check, as `clean_value`).
  - A section with only fonts set is still wrapped, so it adds the `sections` module like any other wrapped block (§5.4 "Declaring modules").
  - Its TypeScript mirror is checked against `api/tests/fixtures/section_fonts_css.json` (`{name, heading_keys, body_keys, css}` cases).
  - A site with section fonts links the content-versioned `style.css?v=` like slots 4 and 6–8. `render_site_css` is the single concatenation point. Site style comes last, so its heading, button and radius rule sets win over template and module defaults.
- **Canvas:** `GET /api/templates/{slug}/css` returns items 1–3 plus **all** modules. Byte-identity is not promised for that endpoint. The editor adds the TypeScript `fontFaceCss`, `derivedColorsCss` and `siteStyleCss` mirrors for live preview (`T-46`, `T-47`).

### 6. Doc `schema` versioning and back-compat

- **`SCHEMA_VERSION` stays `1`.** Everything in this ADR is additive:
  - A new optional common prop (`section`).
  - New block types (`T-50`, `T-51`).
  - New enum values appended after the existing default (`T-53` variants).
  - New optional props with defaults equal to today's behaviour.
  - New optional keys on `section` (`heading_font`, `body_font`, `T-62`).

  A v1 doc written before this build is a valid doc after it, with no migration. Bump the version only for a breaking change (renamed or removed prop, or changed meaning). A bump would need its own ADR and a loader that upgrades old docs.
- **Rules for every ticket that touches blocks:**
  - A new prop's default renders exactly today's markup.
  - Never reorder an existing `enum(...)`: its first value is the default.
  - Never change an existing block's markup or CSS for default props.
- **Old docs load:** they have no `section` key, so there is no wrapper. On re-save, normalization drops an all-default or `null` `section` (§5.1), so a doc a client re-saves without real section settings is unchanged.
- **Rollback safety:** older code ignores `section` (filtered as an unknown prop at render), skips unknown block types at compile, and rejects both at save. That is the existing ADR-0003 behaviour. In the other direction, an unknown `section` value renders the block unwrapped (§5.2), never hidden.
- **The byte-identical guarantee is enforced by a golden corpus:**
  - `api/tests/golden/sites/*.json` holds about 25 `SiteSnapshot` fixtures: each template × {blocks site using all 12 v1 blocks plus `_home`; legacy richtext site; branding with all fields; no branding; with tokens}.
  - Plus these edge fixtures:
    - The "with tokens" fixtures set **all 8** current tokens, including `radius`, `spacing` and a font token equal to a catalogue key (`lato`), with no `tokens_schema`.
    - A pinned version with pre-T-43 non-default `header`/`footer` (`show_logo: false`, footer `text` and `links`), which must stay on legacy chrome.
    - A non-PRO site with media and a block link to the gallery.
    - Legacy branding with an 8-digit hex colour.
  - `api/tests/golden/sites.sha256.json` records the sha256 of **every file** of `compile_site` live **and** draft for each fixture.
  - `api/tests/test_golden_sites.py` recompiles the fixtures and compares the hashes.
  - The manifest is generated **once**, by `scripts/golden_sites.py --write` run on `develop` at this ADR's merge commit, and committed in the **first Wave 1 PR** (`T-41`, part 0). Capper merges it before any other Wave 1 PR.
  - During this build, no PR may change an existing hash. A PR that needs to change one is a design change and comes back to this ADR.
  - New behaviour is covered by **new** fixtures that set the new settings.
  - The existing T-31b legacy hash test stays.
- **Real-data check:** fixtures can't catch data-dependent regressions, so `T-41` part 0 also adds a read-only mode, `scripts/golden_sites.py --from-table <env>`.
  - It builds snapshots through `_compile_inputs` / `_build_snapshot` for every published site, compiles live and draft with a pinned `generated_at`, and writes `{tenant/site: {file: sha256}}`.
  - It makes **no** S3 or DynamoDB writes.
  - Capper runs it on stage before and after each wave and diffs the two outputs. Every difference must be explained by an owner setting. It also exposes any `develop` change merged between this ADR and part 0.

### 7. Limits and validation error shape

**Error shape** (same as page docs, `content_handler`): `400 {"error": "<message>", "path": "<location>"}`.

- Validation stops at the first error.
- Paths are rooted at the request field: `style.primary`, `nav.items[2].children[0].link.url`, `footer.columns[1].links[3].label`, `header.layout`, `content[0].props.section.bg_image`.
- Unknown keys fail with `unknown field` (site attributes) or `unknown prop` (block props). `obj()` raises `unknown prop`, so the site-attribute validators wrap it to say `unknown field`.
- All validators raise `DocValidationError(path, message)`. Handlers convert it to the response above.
- **Size** is measured as `len(json.dumps(v, separators=(",", ":"), ensure_ascii=False).encode())`, the same as `validate_doc`.

| Input | Limit |
|---|---|
| `style` | At most 10 known keys. Colours `#rgb`/`#rrggbb`. Font keys at most 40 characters and in the catalogue with the right role. Enums as in §1.1. |
| `header` | Enums and booleans only (§3.1). Not both `show_logo` and `show_title` false. |
| `footer.text` | At most 500 characters. |
| `footer.links` | At most 20. Label at most 100. URL at most 2048. |
| `footer.columns` | At most 4. Heading at most 60. At most 8 links each. Label at most 100. |
| `footer.social` | At most 12, one per network. URL at most 2048, `https://` (or `mailto:` for `email`). |
| `nav.items` | At most 12 top-level. At most 8 children each. At most 60 in total. Label 1–60 after stripping, where set. Serialized at most 16 KB. |
| `section` | Enums only, plus `bg_image` media ID of at most 64 characters (existing `media`). |
| Site item | `style` + `header` + `footer` + `nav` serialized at most 32 KB (the DynamoDB item limit is 400 KB). Checked in `sites_handler` before the write: `400 {"error": "Site settings larger than 32 KB", "path": ""}`. |
| `chrome-preview` body | Same validators and the same 32 KB limit. |
| Page doc | Unchanged: 256 KB, 200 blocks, depth 3. A `section` counts toward the size. |
| Font files | Only catalogue files are ever written, by the platform. No tenant upload path. |

Text fields are validated with `core.text`, which strips control characters, and are HTML-escaped at render, never placed in CSS. The only values that reach `<style>` or `style.css` are regex-checked colours, colours derived from them in Python, enum-mapped lengths, and catalogue constants.

---

## Infrastructure

**No `.tf`, CloudFront Function, Cloudflare Worker or other AWS change is needed.** Both reviews confirmed this against the code.
- Fonts use the existing `/media/*` behaviours and the SPA bucket (§2.3).
- `cf-site-content.js` checks only the tenant on `/media/{tenant}/…`, so `_fonts/…` passes and other tenants' paths still 404.
- The Lambda role already has the S3 actions.
- The SEC-26 media CSP doesn't affect font subresources.
- Packaging changes are build scripts only (`build-lambda-package.sh`, the Vite config), plus possibly a `--content-type` flag in `main.yml` (§2.2).

`node --test infra/tests/*.test.mjs` should stay green without edits. If any ticket finds otherwise, it stops, and Capper posts the `tofu plan` output on JIN-37 for the owner before that part merges.

---

## Implementation map (tickets)

| Ticket | Owner | Contract from this ADR |
|---|---|---|
| `T-41` | Kotter | **Part 0:** golden corpus and manifest, including the edge fixtures and the read-only `--from-table` mode (§6), merged first. **Then:** `api/site_style.py` validation and normalization, `site.style` storage and API, branding-module gating (§1.1, §7). `api/templates/colors.py`, `DEFAULT_COLORS` with its test, `derived_colors_css`, `site_style_css` with the heading, button and template re-pointing rules, and the `palette_css()` audit (§1.2). Precedence and branding handling (§1.3–1.4). TypeScript mirror goldens. |
| `T-42` | Kotter (Aggie: files and licence table) | `api/fonts/` catalogue (24 fonts, §2.1), files and licences, `docs/FONTS.md`, `font_face_css` with weight ranges, `CompiledSiteBundle.font_files`, `ensure_fonts` behind a `fonts=` port, the publish call site, frontend JSON export with `version`, Vite plugin, packaging and CI MIME check (§2). |
| `T-43` | Kotter | Header/footer dense and sparse schema, mechanical v2 trigger, `chrome` object through `_chrome()` for every `render_*`, chrome v2 markup with skip link and accessible brand link, `chrome` module, `social_icons.py` plus its export, snapshot carries `header`/`footer`/`chrome_v2_version`, `POST /api/tenant/sites/{id}/chrome-preview` (header/footer), informational version audit (§3). |
| `T-44` | Kotter | `section` common prop, normalization and plumbing in `catalog.py` (validate, render filter, depth rule, unwrapped-on-invalid), wrapper, `sections` module with contrast, padding and breakout rules, `css_features=` out-parameter and `BlockSpec.css`, `CSS_MODULES`, goldens per value (§5, §5.4). |
| `T-45` | Pixel | Puck `section` field with visual pickers, React wrapper, canvas root `div.site-wrapper`, parity tests (§5.2–5.3). |
| `T-46` | Pixel | Style panel: pre-fill from branding (§1.4), "Template default" options, live preview through the TypeScript mirrors, editor font loading in iframe and parent (§2.4), palettes and pairings from the catalogue, contrast warning when `on(primary)` is below 4.5. |
| `T-47` | Kotter | `tokens_schema: 2`, `accent` token, catalogue-key font tokens, token-driven rule sets, `tokens_v2_css()` per renderer, `V0002` versions (§1.5). Canvas CSS endpoint returns all modules (§5.4). The republish script loads pinned tokens, header/footer and site style. |
| `T-48` | Kotter | `site.nav` validation (optional labels, `nav_label`), storage and render, `RenderContext.gallery`, `auto_add`, dropdowns, mobile menu, nav part of `chrome-preview` (§4). |
| `T-49` | Pixel | Menu editor and header/footer settings page, writing exactly the §3.1 sparse and §4 shapes. Previews come from `chrome-preview`, with no TypeScript chrome mirror. |
| `T-50`–`T-53` | Kotter, then Pixel | New blocks and variants follow §0 and §6, get `section` for free, declare their CSS modules on the spec, and define where `accent` is used. |
| `T-54`–`T-57` | per ticket | Patterns and guided flow write only validated docs and the §1 `style` shape. `T-56`: if the page manager changes any page `path`, it rewrites `nav` and `footer` page links in the same write (§4). Its page order feeds auto-nav and `auto_add`. |
| `T-59` | Capper | Security corpus through every §7 input, including CSS-breaking strings in colours and fonts, `javascript:` in nav, footer and social, an oversized `nav`, and the `chrome-preview` body. |
| `T-60` | Pixel + Capper | Contrast matrix of light and dark palettes × five templates (§1.2), skip link, sticky offset, menu (§3.2, §4). Records the accepted no-JS dropdown limitation. |

---

## Consequences

- **Positive:**
  - Tenants get real control over colours, fonts, header, footer, menu and per-section backgrounds, and chosen fonts finally load.
  - Every choice is a closed value rendered by Python, and every derived colour is computed in Python, so the security model of ADR-0003 is unchanged.
  - No infrastructure change.
  - Existing sites are provably unchanged by the hash corpus and the stage real-data diff until their owner acts. The triggers for new behaviour never depend on data stored before this build.
- **Negative / trade-offs:**
  - Gated append means some CSS is duplicated: override rule sets and per-renderer `palette_css()` / `tokens_v2_css()` instead of editing template CSS in place. A later cleanup can fold it in once every site has republished, but only behind an explicit owner-approved hash reset.
  - Colour maths has to match exactly in Python and TypeScript. The goldens catch floating-point drift.
  - Each tenant holds its own copy of the font files it uses (about 100–300 KB per tenant).
  - The menu markup is duplicated for the no-JS mobile menu, and an open dropdown doesn't close on Escape.
  - Sandboxed `srcdoc` previews fall back to system fonts.
  - The legacy chrome path remains alongside chrome v2 until every site has opted in.
  - The block-link gallery bug (§4) stays until an owner-visible exception fixes it.

---

## Review resolution

Draft 1 was commit `841660e`. Reviews: JIN-60 (Kotter, backend) and JIN-61 (Pixel, frontend/design), both also on PR #23. Every point is resolved in the text above:

| Review point | Resolution |
|---|---|
| K1 header/footer dense vs field overlay | §3.1: dense versions, sparse site overrides, `layout` absence detectable. |
| K2 v2 switch from stored data | §3.2: mechanical trigger on site attributes or post-T-43 keys only. §0 corollary. |
| K3 token reinterpretation | §1.5: `tokens_schema: 2` marker. §6 "with tokens" fixtures set all 8 tokens. |
| K4 / P1 colours not reaching templates | §1.2: `DEFAULT_COLORS`, derived surface/border/muted/heading, `--template-secondary`, `.b-button` on-colour, `palette_css()`. |
| K4 / P2 heading font loses on specificity | §1.2: explicit heading selector list, per-template goldens. |
| K5 two nav call sites, `aria-current` | §3.2: `chrome` object through `_chrome()` from every `render_*`, including `render_index`. |
| K6 gallery tier gate | §4: `RenderContext.gallery` for nav. The block bug is tracked separately. |
| K7a–f / P10 section plumbing, overlay class | §5.1–5.2. |
| K8 `css_features` (open question 4) | §5.4: keyword-only out-parameter plus `BlockSpec.css`. |
| K9 / K10 `ensure_fonts`, `font_base` (open question 5) | §2.3–2.4. |
| K11 tier gating of `style` | §1.1. |
| K12 real-data check | §6 `--from-table`. |
| K13–K17 nits | §1.4, §1.1, §3.1, §7, §2.2. |
| P3 tint / on-primary on dark and legacy sites | §1.2 `derived_colors_css` from effective colours. §5.1. |
| P4 breakout clipped | §5.2: clip on `.site-wrapper`, canvas root. |
| P5 logo-only link name | §3.1 validation, §3.2 alt rule. |
| P6 on-colour formula | §1.2 pinned maths. |
| P7 radius/spacing "Template default" | §1.1. `button: solid` is also dropped, for the same reason. |
| P8 primary ink | §1.2 `--brand-primary-ink`. |
| P9 section padding | §5.2. |
| P11 faux bold | §2.2. |
| P12 font list (open question 1) | §2.1: `figtree`, `dm-serif-display`, `caveat`. |
| P13 editor font loading | §2.2, §2.4. |
| P14 TypeScript signature | §1.2. |
| P15 chrome preview | §3.2 `chrome-preview` endpoint. No TypeScript chrome mirror. |
| P16 labels and renames | §4. |
| P17 skip link, sticky offset, no-JS limitation (open question 2) | §3.2, §4. |
| P18–P23 nits | §3.1 `split`, §3.2 toggle, §3.3 export, §1.1 `accent`, §1.1 spacing values, §2.2 optional 700 italic. |
| Open question 3 (tint, breakout) | §1.2 tint formula, §5.2 breakout. |

**One deliberate difference from a review point:** P2 asked for the heading-font edge-case re-assert to use the full selector list. It stays `h1–h4` (§1.2), because it exists only to undo the frozen `h1–h4` token rule. Widening it would move class-level template faces that a body-font choice never touched.

---

## Lead decisions (Capper, 2026-12-08)

Revision 2 raised four scope calls for the lead. Decided as follows:

1. **`T-41` owns the colour work.** That covers `colors.py`, `DEFAULT_COLORS`, `derived_colors_css`, `site_style_css` and the per-template `palette_css()` audit. Colours that don't reach the template would make site style pointless, so this is core to `T-41`, not extra.
   - `T-41` may deliver it as separate PRs, reviewed and merged in order:
     - part 0: golden corpus
     - part 1: `style` schema, storage and API, colour maths, `site_style_css`
     - part 2: `palette_css()` audit
   - Each PR keeps every golden hash unchanged.
2. **Chrome previews come from Python** through `POST /api/tenant/sites/{id}/chrome-preview` (`T-43` header/footer, `T-48` nav). There is no TypeScript chrome mirror. One renderer for the largest markup surface is worth one more endpoint.
3. **Page-path renames:** no rename path exists today, so nothing is added in `T-48`. The rewrite obligation moves to whichever ticket first introduces a path change, `T-56` if it does (§4).
4. **Block links to a missing gallery** (`LinkList` / `CallToAction` on a site whose tier has no gallery) stay as they are in this build. Fixing them changes existing sites' output, so it falls outside the byte-identity rule and the approved scope. It is recorded as a backlog follow-up for the owner's decision and raised in the Wave 1 report on JIN-37. Nav (§4) is not affected, because it uses `RenderContext.gallery`.

Route correction in revision 3: the site API lives under `/api/tenant/sites/{id}` (`api/handler.py`), so `chrome-preview` is `/api/tenant/sites/{id}/chrome-preview`.

## Lead decisions (Capper, 2026-12-10)

Origin: the owner's request on JIN-53 ("I can't change the font on hero section"). The owner chose a font option on **every** section, not a Hero-only prop. Decided as follows (`T-62a` backend, `T-62b` frontend):

1. **Two optional keys on the common `section` prop:** `heading_font` and `body_font`, font-catalogue keys with the matching role (§5.1). They override Site style for that section only. `null` and absent mean "site default".
2. **Classes, not inline style:** `b-section--hf-{key}` and `b-section--bf-{key}`, appended after the align class (§5.2).
3. **CSS is a new slot 9, `section_fonts_css`, after `site_style_css`** (§5.4). The heading face is carried by the `--section-heading-font` custom property, so the innermost section wins independent of rule order. The scoped heading selector list has a specificity of at least (0,2,1).
4. **Font loading** covers section fonts from the docs being compiled: published docs for live, draft docs for draft (§2.4).
5. **`SCHEMA_VERSION` stays `1`** (§6): the keys are additive and optional. After a rollback, older code's `validate_section` rejects the unknown key, so a block whose `section` sets a font renders unwrapped (all its section settings are lost until the code returns, the existing §5.2 rule), never hidden. Older code also rejects such a doc on save.
6. **Byte identity:** every existing golden hash is unchanged. New behaviour is covered by the `section_heading_font`, `section_body_font` and `section_fonts_both` block goldens and the `sections--business-generic-section-fonts` golden site.

## Amendment: T-60d accessibility fixes, opted-in sites only (2026-12-11)

Origin: `T-60` fix list items K3, K4 and K9 (JIN-58, ticket JIN-121). Capper's decision on JIN-121: sites that have not opted in stay byte-identical (§0), and the fixes ship only behind the existing triggers. Whether legacy sites also change is an owner decision recorded for `T-61`.

1. **Trigger.** `compile_site` adds a new CSS module, `a11y` (§5.4), when **any** existing opt-in trigger holds: site `style` is present (including `{}`), chrome v2 is active (§3.2), or the `sections` module is used. Otherwise nothing is added.
2. **K3, prose links.** The module sets `.content a { text-decoration: underline; }` (RichText, FAQ answers, ImageText text, legacy page and post bodies). At (0,1,1) after `render_css()` it beats each template's `a { text-decoration: none }`. Button-styled links keep their own, more specific rules. `personal-tech` overrides `module_css("a11y")` to drop only this rule, because its `.content a` already has a dashed border (a non-colour cue).
3. **K9, reduced motion.** The module sets `@media (prefers-reduced-motion: reduce) { html { scroll-behavior: auto; } }`, after every template's frozen `scroll-behavior: smooth`.
4. **K4, one `<h1>` per page.** Legacy chrome already has `<h1 class="site-title">`, and its markup is unchanged. On chrome v2, where the title is a `<span>`:
   - `.page-title` (pages, blog, posts, events, gallery, 404) and the index `.hero-title` render as `<h1>`.
   - On the home page (no page title), the first heading in `main` becomes the `<h1>` when it is a Hero heading (`<h1 class="b-hero__heading">`). An authored leading `<h1>` is kept. Otherwise a visually hidden `<h1 class="visually-hidden">{site name}</h1>` comes first (the class is in the `a11y` module).
   - Later headings keep their levels, so none is skipped. Block renderers and their React mirrors are unchanged: the promotion is page-level, and every template sets these classes' size, weight and margin explicitly (with a `*` margin reset), so `<h1>` and `<h2>` render the same.
5. **Goldens.** Every legacy golden hash is unchanged. The hashes of the 13 opted-in golden sites (`style--*`, `sections--*`, `nav--*`, `edge--fonts-schema-2-two-fonts`, `page-manager--order-home-pointer`) and the chrome v2 and heading-font fixtures were regenerated for this change only.

## Amendment: `footer.social` is site-only on tenant sites (JIN-499, JIN-506, 2026-12-25)

Origin: JIN-499. creative-portfolio V0001 stores placeholder social links (`https://instagram.com/example`, `https://youtube.com/@example`, `mailto:studio@example.com`). Under §3.1 key-by-key precedence, any blocks site pinned to it with no `footer.social` of its own would render them. Capper's decision on JIN-506 (option A):

1. **Exception to §0 and §3.1.** A template version's `footer.social` is sample data for the superadmin template preview only and never renders on a tenant site. `site_chrome.effective_footer` drops the version's `social` before the merge, so the effective list is the site's own, else `[]`. Every other footer key still inherits key by key.
2. **Preview.** `admin_templates_handler._sample_snapshot` gives the sample site `footer = {"social": <validated version social>}` when that list is non-empty, so the preview still shows the template's example icons. Stored data that no longer validates gives no sample-site footer and no error.
3. **Trigger unchanged.** `V2_VERSION_KEYS`, `chrome_v2_version` and `uses_chrome_v2` are unchanged: a version whose `footer` has a `social` key still switches its blocks sites to chrome v2 (§3.2).
4. **Evidence that no live site changes.** A read-only prod scan found one template version with a non-empty `footer.social` (creative-portfolio V0001) and no site that inherits it: the only creative-portfolio site sets its own. Capper attaches the real-data golden diff (`scripts/golden_sites.py --from-table`, before and after) to the PR.
5. **Goldens.** Every existing golden hash is unchanged. The new `chrome--creative-portfolio-version-social` golden site covers a blocks site pinned to a version with footer social links and no site social.
6. **Tenant editor.** The Header & footer page no longer offers "Use template default" for social links: only the links the owner adds there appear on the site.
