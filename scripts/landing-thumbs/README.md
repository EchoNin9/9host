# Landing template thumbnails (JIN-190 C2)

The scripts here shoot the five template sample pages (the same documents the template pickers show,
from `frontend/src/components/template-samples/`) and turn them into the landing page's WebP thumbnails.

Keep this folder out of `landing/`, because everything under `landing/` is synced to the public site. The scripts and
their outputs never ship, and only the chosen WebP exports are copied into `landing/img/` (`template-{stem}-{width}.webp`).

## What is pinned

### Template stylesheets [m1]

These are the published versions, fetched read-only and without auth from
`GET /api/templates/{slug}/css?version=N`.

| slug | version | stem | site name in the capture [m8] | sha256 of the stylesheet |
|---|---|---|---|---|
| personal-tech | 5 | personal-tech | Tamsin Okerby | `963eeba2d1023ce6a1ae0042334e8ed70e79deab10e2de28329330fda7be6c70` |
| personal-resume | 6 | resume | Rhea Castellow | `2565e30abae7eddf943709b944273464daa71eb0e4b38d3bb9c84cec88586c78` |
| musician-band | 5 | musician | The Marram Line | `4ba692562483d21d0362dbbcf9bb0e25f8275036cd3bedf31d55d79e4cad5dfe` |
| professional-services | 5 | services | Brackwell & Pryce | `0e7937aee152498f935da01dbad032c618019861270e2610fcdd640a21d38027` |
| business-generic | 5 | business | Crumb & Kiln | `e238458cc0517181d92e190f74a35705f5a46db678dc1140dfe1125284adcd17` |

The site names are invented. Each one was searched once and none turned out to be a real business. Each also fits
on one line beside the nav at 1024 px, and `capture.mjs` checks this (`siteTitleLines`, `titleBesideNav`).

On 2026-12-15, `api.echo9.net` did not resolve (NXDOMAIN), so the stylesheets were fetched from the prod
API's own host, `https://my4b1z5wdg.execute-api.us-east-1.amazonaws.com`. This is the same API and the
same route, and it is also the host C1 used. Check the hashes after fetching (`sha256sum -c`).

### Palette and font presets (JIN-222)

Each template is shot with its own preset from `frontend/src/editor/style-presets.ts`. The style is built as the
new-site flow builds it, `{...palette.colors, heading_font, body_font}`, and passed through `previewCss(style, null, renderer)`.
That call also emits the catalogue `@font-face` rules. `capture.mjs` serves those fonts offline from `api/fonts/files`
at `/fonts/{version}/`, which is the same path the SPA uses.

| stem | renderer | palette as briefed (JIN-222) | **palette shot** (in `landing/img`) | pairing | heading / body font |
|---|---|---|---|---|---|
| business | business-generic | terracotta | **sandstone** | warm | Fraunces / Figtree |
| services | professional-services | evergreen | **coastal** | steady | Oswald / Open Sans |
| resume | personal-resume | harbour | harbour | literary | EB Garamond / Source Serif 4 |
| musician | musician-band | midnight | midnight | poster | Bebas Neue / Work Sans |
| personal-tech | personal-tech | ink | **night-forest** | technical | JetBrains Mono / IBM Plex Sans |

Swaps are applied with `--palettes stem=id,...`; only `ALLOWED_SWAPS` in `config.mjs` is accepted. The committed
exports were shot with `FINAL_PALETTES`:

```sh
--palettes business=sandstone,services=coastal,personal-tech=night-forest
```

Why these swaps:
- With the palettes as briefed, four pairs were under 20 (lowest services↔business 15.3).
- The pre-approved swaps personal-tech → night-forest and services → coastal fixed all but one pair: résumé↔business stayed at 19.7.
- Capper approved one more swap on JIN-223: **business → sandstone**. Sandstone is one of the app's own presets, which fits
  Adam's decision to use the app's presets. That is the only addition to the allow-list. No other palettes are used, and Sunflower stays out.
- Résumé keeps harbour; the plum swap was not needed.

Distinctness of the final shoot (every pair ≥ 20; lowest résumé↔services 21.1):

| pair | cells / mean |
|---|---|
| personal-tech↔resume | 1024 / 226.8 |
| personal-tech↔musician | 73 / 23.5 |
| personal-tech↔services | 1024 / 220.4 |
| personal-tech↔business | 1024 / 222.2 |
| resume↔musician | 1024 / 228.2 |
| resume↔services | 105 / 21.1 |
| resume↔business | 92 / 21.9 |
| musician↔services | 1021 / 220.9 |
| musician↔business | 1024 / 224.5 |
| services↔business | 116 / 23.3 |

### Capture fonts [D2]

The step-1 look-alikes below still load, for template chrome that names a system font. Catalogue fonts set by the preset take precedence.


These fonts are used for the capture only. They are injected into the capture document and do not ship. They
are open look-alikes for the fonts the template stacks name:

| family in the template CSS | look-alike | file (sha256) |
|---|---|---|
| Inter | Inter (OFL), google/fonts `ofl/inter` | `Inter[opsz,wght].ttf` (`29160a80…9031`) |
| Fira Code (personal-tech mono stack) | Fira Code (OFL), google/fonts `ofl/firacode` | `FiraCode[wght].ttf` (`9335b082…eeb`) |
| Georgia | Gelasio (OFL), google/fonts `ofl/gelasio` | `Gelasio[wght].ttf` (`4daecea4…04e4`), `Gelasio-Italic[wght].ttf` (`52559e84…c09`) |
| Segoe UI, system-ui | Selawik (OFL), github.com/microsoft/Selawik release 1.01 | `selawk*.ttf` (zip `3f62c51e…d423`) |
| Arial, Helvetica, Helvetica Neue | Liberation Sans (OFL), Ubuntu `fonts-liberation` | `LiberationSans-*.ttf` |

`system-ui` is a CSS generic family, so an `@font-face` cannot rename it. Chromium on Linux resolves the
generic through fontconfig. For that reason `capture.mjs` writes a capture-only `fonts.conf` that aliases
`system-ui`/`sans-serif` to Selawik and passes it to the browser as `FONTCONFIG_FILE`. The fonts actually
used are recorded per template in `capture-report.json` (CDP `CSS.getPlatformFontsForNode`).

## Commands

These run from the repo root, on the branch whose samples you want to shoot. The tools live outside the repo: Playwright
1.66 at `/tmp/jin179-pw`, its browsers at `PLAYWRIGHT_BROWSERS_PATH`, and sharp 0.34 (libwebp 1.6) at
`/tmp/jin190-tools`.

```sh
OUT=jin190-deliverables                      # at the checkout root, untracked; masters never go in the repo
mkdir -p $OUT/css && cd $OUT/css
for p in personal-tech:5 personal-resume:6 musician-band:5 professional-services:5 business-generic:5; do
  s=${p%:*}; v=${p#*:}
  curl -sSf -o $s.v$v.css "https://my4b1z5wdg.execute-api.us-east-1.amazonaws.com/api/templates/$s/css?version=$v"
done
sha256sum *.css        # compare with the table above
cd -

# fonts: put the files named in config.mjs FONT_FACES (and the Selawik .ttf files) in one folder, e.g. /tmp/jin190-fonts/flat

export PLAYWRIGHT_BROWSERS_PATH=/home/adam/.cache/ms-playwright
export PLAYWRIGHT_MODULE=/tmp/jin179-pw/node_modules/playwright/index.mjs
(cd frontend && npm ci)  # capture.mjs loads the real templateSampleDocument + previewCss through Vite

# 1. masters: 1024x768 CSS px at deviceScaleFactor 2 -> 2048x1536 PNG, light scheme, offline
node scripts/landing-thumbs/capture.mjs --css $OUT/css --fonts /tmp/jin190-fonts/flat --out $OUT/masters \
  --palettes business=sandstone,services=coastal,personal-tech=night-forest

# 2. WebP exports [m4]: lossless vs q70..75 + sharp_yuv, picked per image against the budget
SHARP_MODULE=/tmp/jin190-tools/node_modules/sharp \
  node scripts/landing-thumbs/export.mjs --masters $OUT/masters --out $OUT/exports

# 3. contact sheet [M4] + distinctness table, against today's landing/img/template-*.webp
mkdir -p $OUT/old && for s in personal-tech resume musician services business; do
  git show origin/develop:landing/img/template-$s.webp > $OUT/old/template-$s.webp; done
node scripts/landing-thumbs/contact-sheet.mjs --new $OUT/exports --old $OUT/old --out $OUT/contact
```

## Outputs

- `masters/master-{stem}.png`: one 2048×1536 PNG per template. `masters/{stem}.html` is the exact
  document that was shot. `capture-report.json` holds the fold, header and font report, plus any blocked requests (there should be none).
- `exports/template-{stem}-560.webp` and `-1120.webp` for every stem, plus `template-personal-tech-1600.webp`
  and `-2048.webp`. `export-report.json` lists each candidate's size and PSNR, and which one was picked.
  - Budgets: 560 ≤ 30 KB, 1120 ≤ 80 KB, 1600/2048 ≤ 130 KB.
  - Lossless is picked when it fits the budget. Otherwise the highest lossy quality from 70 to 75 that fits is picked.
- `contact/contact-sheet.png` and `contact/contact-sheet-labels.png`: the second one has the landing's `.showcase-label` pill
  over the bottom-left of each thumbnail.
- `contact/distinctness.json`: the 32×32 colour signature distance for each pair of templates. It is computed the same way as the taste-skill
  `consistency.mjs` photo-repeat check.
