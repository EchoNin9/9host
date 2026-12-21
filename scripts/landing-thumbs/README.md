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

# Product frames and phone crops (JIN-191 C3)

`landing/index.html` and `landing/features.html` show three product frames: the block editor, the Site style panel and the Add a section dialog.
- Each is a `<picture>`: phone crops at ≤ 640 px, desktop frames above that.
- The old single files (`editor-blocks.webp`, `site-style.webp`, `section-patterns.webp`) were kept for one release, then removed in JIN-234.

## What was shot

- **Frontend:** develop **db53a4c** (mint app), on a Vite dev server of `frontend/`, in Chromium (`/tmp/jin179-tools/chrome`, Playwright 1.66). Light scheme, reduced motion. All shots are from one session on 15 Dec 2026.
- **Harnesses (local, not committed; attached on JIN-229):**
  - `frontend/t52-harness.{html,tsx}`: the editor. `page=c3` rebuilds the sample page: the Hero from the "Headline beside a photo" pattern, then the Features and Testimonials samples, plus a `contact` page.
  - `frontend/style-harness.{html,tsx}`: the Site style page.
  - `frontend/pattern-harness.{html,tsx}`: the editor with the Add a section dialog.
  - `frontend/public/__harness__/`: face, logo and photo SVGs, plus the published template stylesheets. `business-generic.css` is v5, sha256 `e238458c…adcd17`, the same file C2 pinned.

## Region boxes

All regions are in app CSS px.

| file | viewport | region (x, y, w, h) | scale factor | native px |
|---|---|---|---|---|
| `editor-blocks-{1600,800}` | 1600×1000 | full viewport | 1 | 1600×1000 |
| `editor-blocks-crop-{1080,720}` | 1600×700 | (0, 67, 276, 331): icon rail + block picker, "Media" at the top | 4 | 1104×1324 |
| `site-style-{1600,800}` | 1600×1000 | full viewport, Coastal selected | 1 | 1600×1000 |
| `site-style-crop-{1080,720}` | 390×844 | (16, 406, 358, 429): "Palettes" heading + 4 rows, below the sticky preview (row 4 loses its last 6 px) | 4 | 1432×1716 |
| `section-patterns-{1600,800}` | 1600×1065 | the dialog's top (160, 24, 1280, 852) | 1.25 | 1600×1065 |
| `section-patterns-crop-{1080,720}` | 390×844 | (16, 13, 358, 429): title, search, chips ("All sections" active), then card 4 "Headline over a photo". The list is scrolled so the card's name and description end 20 px above the bottom edge, which leaves 137 px of its preview | 4 | 1432×1716 |

**Step-2 change:** the section crop was redone in JIN-230.
- Step 1 showed card 1 ("Contact page header"), and most of its preview slice was empty.
- Candidates for cards 2, 3 and 4 are on the JIN-230 contact sheet, and `section-crop-report.json` lists each region.
- Card 4 has a photo with a dark overlay, a line of copy and a button in its slice, so it reads best.
- Card 2's slice is half empty. Card 3's slice is a block of brand colour with two buttons.

**Scale factor 4 at 390:**
- Below 4, a 358 px region can't give 1080 native px (358 × 3 = 1074).
- CSS layout at 390 is the same at any DPR.

## Export

`c3-export.mjs` encodes each file with sharp 0.34 / libwebp 1.6 and picks a candidate:
- It tries lossless and lossy q95..85 with sharp_yuv.
- It takes lossless if that fits the budget. Otherwise it takes the highest lossy quality that fits.
- It resizes with Lanczos-3, downscale only, and refuses to enlarge, so captured px ≥ exported px.

Budgets (1 KB = 1000 B):
- crops ≤ 60 000 B
- 800w ≤ 40 000 B
- 1600w ≤ 90 000 B

| file | px | picked | bytes |
|---|---|---|---|
| editor-blocks-1600 | 1600×1000 | q87 | 88 432 |
| editor-blocks-800 | 800×500 | q90 | 38 456 |
| editor-blocks-crop-1080 | 1080×1295 | q95 | 57 650 |
| editor-blocks-crop-720 | 720×863 | q95 | 36 372 |
| site-style-1600 | 1600×1000 | lossless | 85 944 |
| site-style-800 | 800×500 | q92 | 39 638 |
| site-style-crop-1080 | 1080×1294 | q92 | 58 648 |
| site-style-crop-720 | 720×863 | q95 | 42 844 |
| section-patterns-1600 | 1600×1065 | q89 | 89 768 |
| section-patterns-800 | 800×533 | q92 | 39 158 |
| section-patterns-crop-1080 | 1080×1294 | q86 | 57 592 |
| section-patterns-crop-720 | 720×863 | q95 | 55 522 |

## Markup

```html
<picture>
  <source media="(max-width: 640px)" type="image/webp" srcset="/img/X-crop-720.webp 720w, /img/X-crop-1080.webp 1080w" sizes="92vw" width="1080" height="1294|1295">
  <img src="/img/X-1600.webp" srcset="/img/X-800.webp 800w, /img/X-1600.webp 1600w" sizes="…" width="1600" height="1000|1065" loading="lazy" decoding="async" alt="…">
</picture>
```

The `sizes` values below were measured against the live layout. Each is ≤ 1 % over the drawn width at 390, 640, 641–900 and ≥ 1265, and 7–10 % over in the 901–1264 band, never under.

| context | `sizes` |
|---|---|
| index `.band-media` | `(max-width: 900px) 93vw, (max-width: 1264px) 57vw, 675px` |
| features `.window` | `(max-width: 900px) 93vw, (max-width: 1264px) 53vw, 625px` |
| features `.patterns-media` | `(max-width: 900px) 93vw, (max-width: 1264px) 52vw, 616px` |

## Commands

```sh
export CHROME_PATH=/tmp/jin179-tools/chrome PLAYWRIGHT_BROWSERS_PATH=/home/adam/.cache/ms-playwright
(cd frontend && npx vite --port 5291 --strictPort --host 127.0.0.1) &   # with the harnesses in place
node scripts/landing-thumbs/c3-capture.mjs --out jin191-deliverables/raw                # step 1 frames + crops
node scripts/landing-thumbs/c3-section-crop.mjs --out jin191-deliverables/raw --pick 4  # step 2 section crop
SHARP_MODULE=/tmp/jin190-tools/node_modules/sharp node scripts/landing-thumbs/c3-export.mjs --raw jin191-deliverables/raw --out jin191-deliverables/exports
SHARP_MODULE=/tmp/jin190-tools/node_modules/sharp node scripts/landing-thumbs/c3-contact-sheet-step2.mjs --raw jin191-deliverables/raw --shots <verify>/shots-after --pick 4 --out jin191-deliverables/contact
node scripts/landing-thumbs/c3-verify.mjs --root landing --out <verify>   # currentSrc matrix, CLS, CSP, payload, shots, Firefox
```

## og card (JIN-225)

`og-capture.mjs` builds echo9.net's 1200×630 share card, `landing/og-image-v2.png`, which `og:image` and
`twitter:image` on `index.html` and `features.html` point at. `landing/og-image.png` (T-29b) is left untouched as
the rollback and is removed in a later housekeeping ticket.

It is not a straight hero capture: at 1200×630 the live hero's showcase starts below the fold (JIN-372, B1). Instead
`og-card.html` (capture-only, never shipped) composes the card from the live pieces.

**Inputs**
- `og-card.html` in this folder: loads `/site-v2.css` and the landing fonts, reuses the hero's markup and classes
  (`.hero`, `.eyebrow`, `h1 em`, `.lede`, `.showcase-card`, `.showcase-label`); its `<style>` only fixes the
  1200×630 frame and lays the cards out in a static row (no marquee, no edge mask, no pause control).
- `landing/site-v2.css`, `landing/fonts/*`, and `landing/img/template-{resume,musician,services,business}-1120.webp`,
  left to right. Personal & Tech is left out on purpose: its near-black page vanishes on the dark card.

**Re-run** (from the repo root, in a clean worktree; tools as installed on lin-home):

```sh
PLAYWRIGHT_MODULE=/tmp/jin179-pw/node_modules/playwright/index.mjs \
SHARP_MODULE=/tmp/jin190-tools/node_modules/sharp \
PLAYWRIGHT_BROWSERS_PATH=/home/adam/.cache/ms-playwright \
  node scripts/landing-thumbs/og-capture.mjs            # --out <file> to write elsewhere, --raw <file> to keep the unquantised screenshot
```

The script serves `landing/` at `/` and this folder at `/__og/` from a local static server, then renders in Chromium
(Playwright 1.66) at 1200×630, DPR 1, `colorScheme: 'dark'`, `reducedMotion: 'reduce'`, after `document.fonts.ready`
and every `img` is `complete && naturalWidth > 0`.

**Checks** (any failure exits non-zero and writes nothing). It prints a table of each card's stem, label and rect, and requires:
- exactly 4 `.og-card img`, 4 distinct stems, in the order résumé, musician, services, business, each the `-1120` file;
- each card ≥ 70% of its width and ≥ 150 px of its height inside the clip, with its top 35% (the headline band) fully in frame;
- no two cards overlapping; the h1 fully inside the clip; Geist and Instrument Serif italic loaded;
- output, via `sharp(out).metadata()`: PNG, 1200×630, `isPalette: true`, ≤ 208 KB. It prints the byte size and sha256.

The encode is `png({ palette: true, colours: 256, effort: 10, compressionLevel: 9 })` on purpose (sharp's default
dither keeps the mint glow free of banding; JIN-225 measured ≤ 3/255 error in the glow). The numbers are a minimum:
look at the image and check each card's headline reads at 1:1.

`frontend/src/__tests__/landing-lint.test.ts` (JIN-372 M3) guards the result in CI: the `og:image` file exists under
`landing/`, is a 1200×630 PNG ≤ 208 KB, `twitter:image` equals `og:image`, and `og:image:alt` equals
`twitter:image:alt` and is non-empty.

Shot on 2026-12-21 at develop `d4a88f3`: 78,484 B, sha256 `e0115cb91a34036596a0f31c6db71ff4029edd926a27555b7f27f2682652a754`.
