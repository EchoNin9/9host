# JIN-226 evidence: echo9.net hero fills the first screen

Before = `origin/develop` c7e6491. After = branch `pixel/JIN-226-hero-fill`. Both are served locally with `python3 -m http.server` from `landing/`.

## 1. consistency.mjs (taste-skill), same widths both runs
`node consistency.mjs http://localhost:<port>/ --widths 1440x900,1024x768,820x1180,768x1024,390x844 --profile /tmp/... --json`
Chrome runs through a `--no-sandbox` wrapper (`CHROME_PATH`) because this host blocks the Chrome sandbox. Totals: before FAIL 138 / WARN 81, after FAIL 131 / WARN 83.

| check | sev | before | after | where (after) |
|---|---|---|---|---|
| action-count | WARN | 1 | 1 | 1440 |
| action-repeat | WARN | 2 | 2 | 1440,1024 |
| card-layout | FAIL | 9 | 9 | 1440,1440,1024,1024,820,820,768,768,390 |
| col-edge | WARN | 2 | 2 | 1440,1024 |
| container-edges | FAIL | 24 | 24 | 1440,1440,1440,1440,1440,1440,1440,1440,768,768,768,768,768,768,768,768,390,390,390,390,390,390,390,390 |
| copy-headings | WARN | 1 | 1 | 1440 |
| copy-headline | WARN | 1 | 1 | 1440 |
| copy-length | WARN | 1 | 1 | 1024 |
| effects-fit | WARN | 1 | 1 | 1440 |
| empty-visual | WARN | 2 | 2 | 390,390 |
| field-label | FAIL | 1 | 1 | 1440 |
| focus-visible | FAIL | 1 | 1 | 1440 |
| heading-align | WARN | 5 | 5 | 1440,1024,820,768,390 |
| heading-scale | WARN | 2 | 2 | 1024,390 |
| hero-fill | FAIL | 3 | 0 ↓ |  |
| hero-screen | FAIL | 5 | 1 ↓ | 1440 |
| hole | WARN | 1 | 1 | 1440 |
| hover-spill | FAIL | 3 | 3 | 1440,1440,1440 |
| loop-pause | FAIL | 1 | 1 | 1440 |
| marquee | WARN | 1 | 3 **↑** | 820,768,390 |
| nav | WARN | 5 | 5 | 1440,1024,820,768,390 |
| nav-current | WARN | 1 | 1 | 1440 |
| no-visual | FAIL | 5 | 5 | 1440,1024,820,768,390 |
| one-heading | FAIL | 5 | 5 | 1440,1440,768,768,390 |
| one-screen | WARN | 1 | 1 | 1440 |
| one-section | FAIL | 13 | 13 | 1440,1440,1440,1440,768,768,768,768,390,390,390,390,390 |
| photo-repeat | WARN | 15 | 15 | 1440,1440,1440,1024,1024,1024,820,820,820,768,768,768,390,390,390 |
| photo-set | WARN | 4 | 4 | 1440,820,768,390 |
| row-lines | FAIL | 15 | 15 | 1440,1440,1440,1440,1440,1440,768,768,768,768,768,390,390,390,390 |
| section-air | FAIL | 3 | 3 | 1440,768,390 |
| section-air | WARN | 2 | 2 | 768,390 |
| section-gaps | WARN | 8 | 8 | 1440,1440,1440,1024,820,768,768,390 |
| section-height | FAIL | 42 | 42 | 1440,1440,1440,1440,1440,1440,1440,1440,1440,1440,1440,1440,1440,1440,768,768,768,768,768,768,768,768,768,768,768,768,768,768,390,390,390,390,390,390,390,390,390,390,390,390,390,390 |
| split-pair | FAIL | 8 | 8 | 1440,1440,1440,1440,1440,1440,1440,1440 |
| text-only | WARN | 5 | 5 | 1440,1024,820,768,390 |
| visual-caption | WARN | 20 | 20 | 1440,1440,1440,1440,1024,1024,1024,1024,820,820,820,820,768,768,768,768,390,390,390,390 |

- `hero-fill` 3 → 0, `hero-screen` 5 → 1. The remaining `hero-screen` is at 1440x900: there the hero is already taller than the screen (it ends at 1140px), and the brief keeps 1440x900 unchanged.
- `marquee` WARN 1 → 3 (new at 768 and 820). This is the known exception from Aurelius's review. The check fires when a looping line's text is cut at the screen edge under a mask fade. Here that text is the light label chips, which must stay. The taller hero now puts the chips inside the sampled first screen at 768 and 820. A cheap fix would need to change the chips or the marquee, both out of scope, so I didn't chase it.

## 2. Geometry (Playwright Chromium, animation paused, document coordinates)
| viewport | motion | hero bottom before → after | screen H | copy top before → after | cards bottom → pause label (top–bottom) → hero bottom (after) | page scrollWidth (after) |
|---|---|---|---|---|---|---|
| 390x844 | normal | 804.6 → **844** | 844 | 125 → 144.7 | 748 → 774–818 → 844 | 390 / 390 |
| 390x844 | reduce | 804.6 → **844** | 844 | 125 → 144.7 | 748 → hidden → 844 | 390 / 390 |
| 768x1024 | normal | 821.1 → **1024** | 1024 | 138.1 → 239.6 | 922.3 → 951.1–995.1 → 1024 | 768 / 768 |
| 768x1024 | reduce | 821.1 → **1024** | 1024 | 138.1 → 239.6 | 922.3 → hidden → 1024 | 768 / 768 |
| 820x1180 | normal | 841.3 → **1180** | 1180 | 142.8 → 312.1 | 1074.6 → 1105.3–1149.3 → 1180 | 820 / 820 |
| 820x1180 | reduce | 841.3 → **1180** | 1180 | 142.8 → 312.1 | 1074.6 → hidden → 1180 | 820 / 820 |
| 1024x1366 | normal | 964 → **1366** | 1366 | 161.2 → 362.1 | 1246.3 → 1284.2–1328.2 → 1366 | 1024 / 1024 |
| 1024x1366 | reduce | 964 → **1366** | 1366 | 161.2 → 362.1 | 1246.3 → hidden → 1366 | 1024 / 1024 |
| 1440x900 | normal | 1139.9 → **1139.9** | 900 | 181 → 181 | 1003.9 → 1049.9–1093.9 → 1139.9 | 1440 / 1440 |
| 1440x900 | reduce | 1139.9 → **1139.9** | 900 | 181 → 181 | 1003.9 → hidden → 1139.9 | 1440 / 1440 |
| 1920x1200 | normal | 1139.9 → **1200** | 1200 | 181 → 211 | 1064 → 1110–1154 → 1200 | 1920 / 1920 |
| 1920x1200 | reduce | 1139.9 → **1200** | 1200 | 181 → 211 | 1064 → hidden → 1200 | 1920 / 1920 |
| 1024x768 | normal | 964 → **964** | 768 | 161.2 → 161.2 | 844.4 → 882.2–926.2 → 964 | 1024 / 1024 |
| 1024x768 | reduce | 964 → **964** | 768 | 161.2 → 161.2 | 844.4 → hidden → 964 | 1024 / 1024 |
- Hero bottom = screen height exactly (0px off) at every width where the hero used to be shorter than the screen.
- At 1440x900 and 1024x768, every measured position (header, hero, copy, h1, actions, showcase, pause label, cards, next section, #templates, footer, document height) is unchanged, with and without reduced motion. The only element that moved is the visually hidden checkbox, which moved on purpose (see 3).
- No horizontal page scroll anywhere (scrollWidth = viewport width).
- Raw data: `measure.json`.

## 3. Keyboard (pause control)
Forward Tab from page load to `#showcase-pause`. Then a strict Shift+Tab: scroll so the button sits under the sticky header or above the viewport, focus the first link in `#templates` without scrolling, and Shift+Tab back to the control. The "visible" column means the whole 44px button is in view and below the sticky header.

| viewport | before: Tab | before: Shift+Tab | after: Tab | after: Shift+Tab |
|---|---|---|---|---|
| 390x664 | not visible (button at 735–779 on a 664 screen; focus scrolled to the checkbox at the hero top) | not visible | visible (344–388) | visible (344–388) |
| 1024x768 | not visible (882–926) | not visible | visible (395–439, header covers 0–69) | visible |
| 1440x900 | not visible (1050–1094) | not visible | visible (462–506, header covers 0–69) | visible |

Before, the checkbox sat at the hero's top-left (no offsets), so focus scrolled the wrong place into view. After, it is anchored at the button. Raw data: `measure.json` (`keyboard`) and `keyboard-strict.json`.

## 4. Tap audit
`node frontend/scripts/tap-audit/run.mjs --mode landing` against both serves, after run with `--diff` against before.
- Small targets, theft and scroll-extent counts are identical on every screen and viewport, including the burger-menu-open states (menu stacking unchanged): all `small 0 theft 0`.
- Scroll diff: 0 NEW, 6 GREW. All 6 are `document` y on `landing-index` and `landing-index--menu-open` at 390, 744 and 1024, i.e. the page got taller because the hero did. Files: `tap-audit/`.

## 5. Screenshots
`shots/{before,after}-{390x844,768x1024,820x1180,1024x1366,1440x900}.png` show the first screen with the animation paused. `shots/kbd-*` show the Shift+Tab state.
**Safari/WebKit is untested.** Playwright WebKit would not launch on lin-home because system libraries are missing (it asks for `playwright install-deps`, which needs sudo).

## 6. Repo checks (worktree)
- `npm --prefix frontend test -- --run`: 73 files, 1460 tests pass.
- `npm --prefix frontend run build`: built.
- `cd api && ../.venv/bin/pytest -q`: 3627 passed, 3 skipped, 1 xfailed.
- `node --test infra/tests/*.test.mjs`: 39/39 pass.

Scripts: `scripts/measure.mjs`, `scripts/strict.mjs`, `scripts/counts.py`.
