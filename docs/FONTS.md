# Site fonts: catalogue and licences

Tenant sites can use the fonts below, and only these (ADR-0004 §2). Every font file is served by 9host itself. No site, draft or editor page requests fonts from Google Fonts or any other third party.

- **Source of truth:** `api/fonts/catalog.py` (`FONTS`, `FONT_CATALOG_VERSION = "v1"`).
- **Catalogue:** 27 families: 24 self-hosted web fonts (10 sans, 7 serif, 5 display, 2 mono) and 3 system stacks. Display faces are heading-only; every other key can be a heading or body font.
- **Where tenants choose them:** site style `heading_font` / `body_font` (Style panel, with 10 ready-made pairings in `frontend/src/editor/style-presets.ts`), per-section `heading_font` / `body_font` (T-62), and superadmin template tokens (schema 2). Field shapes: `docs/SCHEMA.md`.
- **Files:** `api/fonts/files/`. These are static woff2 instances, `latin` and `latin-ext` subsets, named `{key}-{subset}-{weight}-{style}.woff2`.
  - 136 files, 2,805,376 bytes (2.68 MiB) in total.
  - That includes 700 italic for the body serifs `lora`, `merriweather` and `source-serif-4` (the §2.2 option, 171 KB).
- **Licence texts:** `api/fonts/LICENSES/{key}.txt` (24 files, one per web font). Each is the licence file shipped with the font, including its copyright and Reserved Font Name lines.
- **Frontend copy:** `frontend/src/editor/font-catalog.json`, written by `scripts/export_font_catalog.py`. A pytest test fails when it is stale.
- **Size:** `api/fonts/` is 3.2 MB on disk and ships in the Lambda package (files plus licences).

All 24 web fonts are licensed under the **SIL Open Font License 1.1**. The catalogue accepts only OFL-1.1 or Apache-2.0. The OFL lets us bundle, serve and subset the fonts with any software, including commercial hosting, as long as the fonts are not sold on their own and the licence travels with them. The licence texts in `api/fonts/LICENSES/` satisfy that.

## Where the files came from

The files are copied unchanged from the [Fontsource](https://fontsource.org) npm packages `@fontsource/{key}` (versions in the table). Fontsource repackages the upstream Google Fonts releases without modification. The files were fetched once, for `T-42`, and are committed. Nothing is fetched at build time or runtime.

To change a file: replace it from the same package, bump `FONT_CATALOG_VERSION` (the version is a URL path segment, so caches can't serve stale bytes), re-run `scripts/export_font_catalog.py`, and update this table.

To add a font: follow `docs/TEMPLATES.md` §8 "A font", then add its row below. Never reuse a key for a different family.

## Web fonts

Roles: H = heading, B = body. Display faces are heading-only.

| Key | Family | Category | Roles | Licence | Upstream source | Packaged from (version) | Styles shipped | Size |
|---|---|---|---|---|---|---|---|---|
| `inter` | Inter | sans | H, B | OFL-1.1 | https://github.com/rsms/inter | `@fontsource/inter` 5.3.1 (Google Fonts v20) | 400 normal, 400 italic, 700 normal | 6 files, 178 KB |
| `open-sans` | Open Sans | sans | H, B | OFL-1.1 | https://github.com/googlefonts/opensans | `@fontsource/open-sans` 5.3.1 (Google Fonts v44) | 400 normal, 400 italic, 700 normal | 6 files, 100 KB |
| `figtree` | Figtree | sans | H, B | OFL-1.1 | https://github.com/erikdkennedy/figtree | `@fontsource/figtree` 5.3.1 (Google Fonts v9) | 400 normal, 400 italic, 700 normal | 6 files, 52 KB |
| `montserrat` | Montserrat | sans | H, B | OFL-1.1 | https://github.com/JulietaUla/Montserrat | `@fontsource/montserrat` 5.3.1 (Google Fonts v31) | 400 normal, 400 italic, 700 normal | 6 files, 153 KB |
| `poppins` | Poppins | sans | H, B | OFL-1.1 | https://github.com/itfoundry/Poppins | `@fontsource/poppins` 5.3.1 (Google Fonts v24) | 400 normal, 400 italic, 700 normal | 6 files, 40 KB |
| `nunito` | Nunito | sans | H, B | OFL-1.1 | https://github.com/googlefonts/nunito | `@fontsource/nunito` 5.3.1 (Google Fonts v32) | 400 normal, 400 italic, 700 normal | 6 files, 96 KB |
| `work-sans` | Work Sans | sans | H, B | OFL-1.1 | https://github.com/weiweihuanghuang/Work-Sans | `@fontsource/work-sans` 5.3.1 (Google Fonts v24) | 400 normal, 400 italic, 700 normal | 6 files, 103 KB |
| `dm-sans` | DM Sans | sans | H, B | OFL-1.1 | https://github.com/googlefonts/dm-fonts | `@fontsource/dm-sans` 5.3.1 (Google Fonts v17) | 400 normal, 400 italic, 700 normal | 6 files, 65 KB |
| `source-sans-3` | Source Sans 3 | sans | H, B | OFL-1.1 | https://github.com/adobe-fonts/source-sans | `@fontsource/source-sans-3` 5.3.2 (Google Fonts v20) | 400 normal, 400 italic, 700 normal | 6 files, 142 KB |
| `ibm-plex-sans` | IBM Plex Sans | sans | H, B | OFL-1.1 | https://github.com/IBM/plex | `@fontsource/ibm-plex-sans` 5.3.1 (Google Fonts v23) | 400 normal, 400 italic, 700 normal | 6 files, 116 KB |
| `merriweather` | Merriweather | serif | H, B | OFL-1.1 | https://github.com/EbenSorkin/Merriweather4 | `@fontsource/merriweather` 5.3.1 (Google Fonts v33) | 400 normal, 400 italic, 700 normal, 700 italic | 8 files, 368 KB |
| `playfair-display` | Playfair Display | serif | H, B | OFL-1.1 | https://github.com/clauseggers/Playfair-Display | `@fontsource/playfair-display` 5.3.1 (Google Fonts v40) | 400 normal, 400 italic, 700 normal | 6 files, 103 KB |
| `lora` | Lora | serif | H, B | OFL-1.1 | https://github.com/cyrealtype/Lora-Cyrillic | `@fontsource/lora` 5.3.1 (Google Fonts v37) | 400 normal, 400 italic, 700 normal, 700 italic | 8 files, 133 KB |
| `libre-baskerville` | Libre Baskerville | serif | H, B | OFL-1.1 | https://github.com/impallari/Libre-Baskerville | `@fontsource/libre-baskerville` 5.3.1 (Google Fonts v24) | 400 normal, 400 italic, 700 normal | 6 files, 125 KB |
| `eb-garamond` | EB Garamond | serif | H, B | OFL-1.1 | https://github.com/octaviopardo/EBGaramond12 | `@fontsource/eb-garamond` 5.3.1 (Google Fonts v33) | 400 normal, 400 italic, 700 normal | 6 files, 235 KB |
| `source-serif-4` | Source Serif 4 | serif | H, B | OFL-1.1 | https://github.com/adobe-fonts/source-serif | `@fontsource/source-serif-4` 5.3.2 (Google Fonts v15) | 400 normal, 400 italic, 700 normal, 700 italic | 8 files, 154 KB |
| `fraunces` | Fraunces | serif | H, B | OFL-1.1 | https://github.com/undercasetype/Fraunces | `@fontsource/fraunces` 5.3.1 (Google Fonts v38) | 400 normal, 400 italic, 700 normal | 6 files, 112 KB |
| `oswald` | Oswald | display | H | OFL-1.1 | https://github.com/googlefonts/OswaldFont | `@fontsource/oswald` 5.3.1 (Google Fonts v57) | 400 normal, 700 normal | 4 files, 47 KB |
| `bebas-neue` | Bebas Neue | display | H | OFL-1.1 | https://github.com/dharmatype/Bebas-Neue | `@fontsource/bebas-neue` 5.3.1 (Google Fonts v16) | 400 normal | 2 files, 22 KB |
| `abril-fatface` | Abril Fatface | display | H | OFL-1.1 | https://fonts.google.com/specimen/Abril+Fatface (TypeTogether) | `@fontsource/abril-fatface` 5.3.1 (Google Fonts v25) | 400 normal | 2 files, 20 KB |
| `dm-serif-display` | DM Serif Display | display | H | OFL-1.1 | https://github.com/googlefonts/dm-fonts | `@fontsource/dm-serif-display` 5.3.1 (Google Fonts v17) | 400 normal, 400 italic | 4 files, 70 KB |
| `caveat` | Caveat | display | H | OFL-1.1 | https://github.com/googlefonts/caveat | `@fontsource/caveat` 5.3.1 (Google Fonts v23) | 400 normal, 700 normal | 4 files, 135 KB |
| `jetbrains-mono` | JetBrains Mono | mono | H, B | OFL-1.1 | https://github.com/JetBrains/JetBrainsMono | `@fontsource/jetbrains-mono` 5.3.1 (Google Fonts v24) | 400 normal, 400 italic, 700 normal | 6 files, 86 KB |
| `ibm-plex-mono` | IBM Plex Mono | mono | H, B | OFL-1.1 | https://github.com/IBM/plex | `@fontsource/ibm-plex-mono` 5.3.2 (Google Fonts v23) | 400 normal, 400 italic, 700 normal | 6 files, 85 KB |

Notes:

- `source-sans-3` and `source-serif-4`: the Fontsource licence file names "Google Inc." in its copyright line. The upstream copyright holder is Adobe (Reserved Font Name "Source"). The licence terms are the same OFL 1.1.
- **Single-weight families** (`bebas-neue`, `abril-fatface`, `dm-serif-display`) declare `font-weight:100 900`, so a heading at 700 or 800 uses the real glyphs instead of synthesized bold (ADR §2.2). Other families declare exact weights. A request for 800 resolves to the 700 file.

## System stacks

These have no files and are always available. They need no licence.

| Key | Name | Roles | Stack |
|---|---|---|---|
| `system-sans` | System sans | H, B | `system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif` |
| `system-serif` | System serif | H, B | `Georgia, Cambria, "Times New Roman", Times, serif` |
| `system-mono` | System mono | H, B | `ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace` |

## How fonts reach a page

| Consumer | URL | Served from |
|---|---|---|
| Published site, any host | `/media/{tenant}/_fonts/{version}/{file}` | The media bucket key `{tenant}/_fonts/{version}/{file}`. The API writes it at publish (`ensure_fonts`), from the Lambda package. |
| Draft preview | Same URL | Same. `/media/*` is outside `/preview*`, so no token is needed. |
| Editor canvas, Style panel, font picker (`app.` / `stage.`) | `/fonts/{version}/{file}` | The SPA bucket. A Vite plugin copies the files to `dist/fonts/{version}/`, and CI uploads them as `font/woff2`. |

Only fonts a site actually uses get `@font-face` rules, with `font-display: swap`: its site style heading and body fonts, its schema-2 template font tokens, and any font set on a rendered section (`fonts.catalog.used_font_keys`). At publish, `ensure_fonts` (`api/site_storage.py`) copies just those files to the tenant's `_fonts/` prefix. Legacy free-text `branding.font_family` values and template font tokens without `tokens_schema: 2` are never loaded, so those sites render exactly as before.
