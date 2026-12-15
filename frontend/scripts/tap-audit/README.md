# tap-audit

The measurement harness for JIN-183 (batch D, 44 px tap targets). It grades the app
(app.echo9.net) and the landing site (echo9.net) in Chromium with touch emulation. It is not wired
into CI.

## What it checks

Run at every **coarse** viewport (`hasTouch` + `isMobile`): 390×844, 320×640, 744×1133 and
1024×1366. The **fine** viewport, 1440×900, is screenshots only, for the desktop pixel diff.

| Check | Rule |
|---|---|
| Media query | `matchMedia('(pointer: coarse)')` must match in the coarse contexts and not in the fine one. If it doesn't, the run **aborts** (exit 3). |
| Real hit area | Each target is scrolled to the middle of the screen. `elementFromPoint` is probed at its centre and at centre ± 21.5 px on both axes. A probe is a hit when it lands on the target or a descendant. **Pass = all five hit**, i.e. an effective area at least 44 tall **and** 44 wide. For failures, the effective size is measured by walking out from the centre in 0.5 px steps. |
| Labels | For checkboxes, radios and colour inputs, the associated `<label>` counts as the target. Switches (`role=switch` buttons) are measured on their own. |
| Exemption | Links inside running text: a `display:inline` `<a>` in a `<p>`/`<li>` with at least 40 characters of non-link text. "Don't have an account? Create one" is **not** exempt. Exempt links are listed in the JSON (`exempt`) and are still theft-probed. |
| Theft | Every interactive element (small, big or exempt), plus checkbox/radio labels, is probed at its visual centre and 2 px inside each corner. The corner points move further in by the corner radius, so a round button's corner probe still lands on the button. Each point must resolve to the element or a descendant. Wrapped inline links are probed per line box. |
| Scroll extent | `scrollWidth`/`scrollHeight` against client size, for the document and every element whose overflow isn't `visible`. With `--diff <baseline>`, any **NEW** extent (an axis that didn't scroll or clip before, or an element the baseline didn't have) fails. **GREW** (an existing extent got larger) is reported, and fails only with `--strict`. |

"Interactive" means: `a[href]`, `button`, `input` (not hidden), `select`, `textarea`, `summary`,
and the roles `button`, `tab`, `link`, `switch`, `checkbox`, `radio`, `menuitem*`, `option`,
`combobox` and `slider`.

Not measured, and listed under `skipped`/`skippedList` in each JSON:
- elements with no box, or not rendered (closed `<details>`, via `checkVisibility()`);
- anything under `[inert]` or `[aria-hidden=true]` (for example the page behind an open Radix dialog or menu);
- `pointer-events: none` (mostly disabled buttons);
- visually-hidden elements that have no label;
- elements parked off-screen, like a skip link at `top: -100px` before it's focused.

Before measuring, infinite animations (the landing marquee) are paused at time 0 and finite ones
are finished, so the probes don't depend on timing.

## Screens

The full list is in `screens.mjs`.
- **App:** the 19 JIN-179 screens (same names); forgot-password, auth-confirm, site-login; the
  four new-site steps; the superadmin screens.
- **App open states:** the nav drawer (`dashboard-navopen`; at 1024 the toggle collapses the rail
  instead), an open "More actions" menu, the delete confirm dialog, the SEO sheet, each of the
  six content-editor tabs, and the Puck editor with its menu bar open.
- **Landing:** `index.html`, `features.html` and `404.html`, plus the burger menu open on the
  first two. That state is `n/a` where the menu isn't shown.

An action that can't reach its state marks the record `unreached`, rather than measuring the
wrong screen.

## Requirements

- **Node 20+.**
- **Playwright.** It isn't a frontend dependency. The scripts use, in order: `$PLAYWRIGHT` (a path
  to `playwright/index.mjs`), an installed `playwright` package, or `/tmp/jin179-pw`. If none is
  available, run `npm i --no-save playwright@1.66.0 && npx playwright install chromium`, or set
  `PLAYWRIGHT_BROWSERS_PATH` to an existing browser cache. On lin-home:
  `export PLAYWRIGHT_BROWSERS_PATH=/home/adam/.cache/ms-playwright`.
- **`python3`** that can import `api/templates`, to generate the template canvas CSS that the
  mock serves for `/api/templates/{slug}/css`. Without it the canvas previews are unstyled, and
  `meta.json` says so.

## The API is mocked; no credentials

Every API call (any `execute-api` host or `/api/` path) is answered from `fixtures.mjs`, a
fictional "northwind" tenant. Cognito only answers `GetUser` for a fake session that is seeded
in `localStorage`. Any other non-GET request is aborted, and third-party hosts are blocked. The
Cognito pool and client IDs in `mock-api.mjs` are the production app's public config, not
secrets. Never point this at real credentials, and don't set `CONTENT_API_TOKEN`.

The browser clock is pinned to 2026-12-15T12:00Z, so relative dates and token expiry are stable
and the 1440 screenshots can be compared pixel for pixel.

## Run locally (before merging)

```sh
# 1. Build the branch with the production Cognito IDs; the mock answers the API host.
cd frontend
VITE_API_URL=https://mock.execute-api.us-east-1.amazonaws.com \
VITE_COGNITO_USER_POOL_ID=us-east-1_pv7tjI5Fl VITE_COGNITO_CLIENT_ID=3irqkpenutbh82giap472t876p \
VITE_COGNITO_REGION=us-east-1 VITE_ENABLE_BLOCK_EDITOR=true \
  npx vite build --outDir /tmp/tap-dist
npx vite preview --outDir /tmp/tap-dist --port 4173 --strictPort &

# 2. App audit (about 15 minutes for every screen at 5 viewports)
node scripts/tap-audit/run.mjs --mode app --base http://localhost:4173 --out ../jin183-deliverables/after/app \
  --diff ../jin183-deliverables/baseline/app

# 3. Landing: serve landing/ and audit it
node scripts/tap-audit/serve.mjs ../landing 8099 &
node scripts/tap-audit/run.mjs --mode landing --base http://127.0.0.1:8099 --out ../jin183-deliverables/after/landing \
  --diff ../jin183-deliverables/baseline/landing
```

Useful options:
- `--only site-edit,site-menu` (screen names);
- `--viewports 390,320`;
- `--jobs 4` (parallel browser contexts);
- `--strict` (GREW fails too).

Exit codes: 0 = done; 1 = a scroll-extent diff failed; 3 = the media-query assertion aborted
the run.

Small targets and theft don't change the exit code. Read them from the summary, or from
`summary.json`.

## Run live (after deploy)

Use the same commands with the live base. The API stays mocked:

```sh
node scripts/tap-audit/run.mjs --mode app --base https://app.echo9.net --out ../jin183-deliverables/live/app
node scripts/tap-audit/run.mjs --mode landing --base https://echo9.net --out ../jin183-deliverables/live/landing
```

## Output (`--out <dir>`)

- `json/<screen>@<viewport>.json`: one record per screen and viewport, with:
  - `counts`;
  - `small` (box, effective size, which probes missed and what they hit);
  - `theft` (each failing point and what it hit);
  - `exempt`;
  - `skipped` and `skippedList`;
  - `scroll` (the document and every element with an extent; keys ignore class names, so a fix
    that changes classes still matches);
  - `mediaQuery`, `consoleErrors`, and `unreached`/`notApplicable`/`failed`.
- `png/<screen>@<viewport>.png` (first screen). There is also `-full.png` (full page) at 390 and 1440.
- `summary.md` / `summary.json`: per screen and viewport, *small / theft / scroll extents
  (scrollable + clipped)*, plus anything not measured. Rebuild with `node summary.mjs <dir>`.
- `scroll-diff.json` (with `--diff`).
- `meta.json`: base, viewports, mock API calls that weren't handled, blocked requests.

## Tools

```sh
# Before/after contact sheet of the 390 coarse captures (HTML + PNG pages); --full for full-page
node contact-sheet.mjs --before <baseline-run> --after <new-run> --out <dir>

# 1440 fine pixel diff, threshold 0 (full-page captures; --viewport-only for the first screen).
# Exit 1 on any differing pixel; writes <screen>.diff.png with differences in red
node pixel-diff.mjs --before <baseline-run> --after <new-run> --out <dir>

# Self-test: proves the probe isn't lenient. Covers a 28 px button, a 36 px field, a checkbox
# label, a 36×20 switch, a ::before clipped by overflow:hidden (must not count) and its unclipped
# control, a pseudo stealing a neighbour's edge, the running-text rule, and scroll-extent diffs.
node selftest.mjs
```

## Readable previews (JIN-194)

`readable-previews.mjs` uses the same mocked API to measure the Site style and Menu live previews at
1440×900: the rendered size of body text and menu labels (font-size × the frame's fit scale), and
whether each is visible and inside the pane. With `--checks` it also asserts the Menu page's header
crop: tablet by default, menu open, last item in the pane, no scrollbar inside the frame, closing the
menu shrinks the panel, a label edit keeps it open, phone and desktop widths, a capped (1440×380)
pane that scrolls without jitter, and no `ResizeObserver loop` errors. POST `chrome-preview` is
rendered by `api/templates/chrome.py` from the request, so label edits are real.

```sh
node scripts/tap-audit/readable-previews.mjs --base http://localhost:4173 --out ../jin194-deliverables/measure \
  --label after --checks [--template musician-band] [--scrollbars] [--browser firefox|webkit]
```

`--scrollbars` shows classic scrollbars in Chromium. Exit 1 when a check fails. Writes one JSON per
run and screenshots (Style, Menu, Menu closed/edited/phone/desktop, Header and footer, Menu at 1024
and 390).

## Limits

- Chromium emulation only; no real iOS Safari or Android.
- Content inside iframes (the Puck canvas, the template preview frames) isn't probed. It's the
  tenant site preview, not app chrome.
- The fixtures make the screens look real, but a screen whose API call isn't mocked shows its
  empty or error state. Check `meta.json` → `unhandledApi`.
