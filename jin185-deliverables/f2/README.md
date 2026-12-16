# JIN-185 F2 evidence: echo9.net copy, nav and lede contrast

Tooling: taste-skill at commit `952435f` (`skills/taste-skill/scripts/`). Both sides served locally from `landing/`:
baseline = `origin/develop` 86c73f8, after = this branch. Headless Chromium with `--no-sandbox`.

Raw reports: `checks/base/` and `checks/after/`. Screenshots (after): `screenshots/{home,features}-{1440,390}.png`.

## copy-lint

| page | baseline | after |
|---|---|---|
| home | 0 FAIL, 1 WARN (`copy-eyebrows` x7) | 0 FAIL, 0 WARN |
| features | 0 FAIL, 2 WARN (`copy-stat-strip`, `copy-eyebrows` x10) | 0 FAIL, 1 WARN (`copy-stat-strip`, baseline) |

## consistency (1440 and 390)

(a) = `--page software --category "website builder"`; (b) = (a) plus `--products "editor,site style,pages,seo,sections"`.
Cells are FAIL/WARN counts.

| page | run | side | total | copy-headings | nav-labels | split-align | section-gaps | text-contrast |
|---|---|---|---|---|---|---|---|---|
| home | (a) | base | 94F/49W | 1F/1W | 0F/8W | 0F/0W | 0F/4W | 4F/0W |
| home | (a) | after | 90F/42W | 1F/1W | 0F/0W | 0F/0W | 0F/4W | 0F/0W |
| home | (b) | base | 94F/49W | 1F/1W | 0F/8W | 0F/0W | 0F/4W | 4F/0W |
| home | (b) | after | 89F/43W | 0F/2W | 0F/0W | 0F/0W | 0F/4W | 0F/0W |
| features | (a) | base | 99F/30W | 1F/0W | 0F/0W | 0F/1W | 0F/7W | 4F/0W |
| features | (a) | after | 97F/29W | 1F/0W | 0F/0W | 0F/1W | 0F/6W | 2F/0W |
| features | (b) | base | 99F/30W | 1F/0W | 0F/0W | 0F/1W | 0F/7W | 4F/0W |
| features | (b) | after | 96F/30W | 0F/1W | 0F/0W | 0F/1W | 0F/6W | 2F/0W |

- **(b) copy-headings:** features leaves only the closing line ("Ready to make it yours?"). Home leaves the closing line
  ("Make a site that looks like yours.") plus the gallery card title "Personal & Tech" (an h3). That one was already in the
  baseline and isn't one of the h2s F2 covers.
- **(b) nav-labels:** passes on both pages (home went from 8 WARN to 0).
- **split-align:** no new findings. The one on features (`#patterns`) is in the baseline.
- **section-gaps:** no new findings. Every WARN in the after column is a selector/width pair that's also in the baseline.
  Features drops one (`#included` / closing, 192px gap at 1440).
- (a) still FAILs copy-headings by design: without `--products`, the checker can't tell that "The editor:" / "Site style:"
  name product parts.

## Internal links

57 internal hrefs across `index.html` and `features.html`, with every page and `#anchor` resolved: 0 broken.

## Lede contrast (light theme)

- `--lede` #4a4c52 is 8.58:1 on `--bg` and 7.93:1 on `--bg-soft`/`--bg-tint`.
- `.band-dark` overrides `--lede` to #c4c5cb: 11.35:1 on #0c0c0e.
- The dark theme `--lede` equals `--muted` (#a6a8b0), so it's unchanged. `--hero-muted` is untouched.
