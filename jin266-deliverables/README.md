# JIN-266 evidence: re-centre the home Domains band

Tooling is the same as F2 (JIN-185): taste-skill at commit `952435f` (`skills/taste-skill/scripts/`), headless Chromium
(Chrome for Testing 160, `--no-sandbox`), with `landing/` served locally. Baseline = `origin/develop` 830ce69;
after = this branch.

Raw reports are in `checks/base/` and `checks/after/`. Screenshots (after) are `screenshots/home-{1440,390}.png` (full
page) and `screenshots/domains-band-{1440,390}.png` (the band only). The band before this change is in
`screenshots/domains-band-{1440,390}-before.png`.

## Change

- `index.html` section 8: the copy block goes back to `band-copy band-copy-center`, and the closing "See everything
  that's included" paragraph goes back to `band-copy-center`. The heading and lede copy are unchanged, and there is
  still no eyebrow.
- `site-v2.css`: `.domain-pair` and `.trust-row` use `justify-content: center`. Both are only used in this band, so
  they were changed in place. The dead `.domains-copy` rule and its F2 comment are gone, and so is the stale "kept for
  cached pre-F2 HTML" comment.

## copy-lint (home)

| side | result |
|---|---|
| base | 0 FAIL, 0 WARN |
| after | 0 FAIL, 0 WARN |

## consistency (index, `--widths 1440,390`)

(a) = `--page software --category "website builder"`; (b) = (a) plus `--products "editor,site style,pages,seo,sections"`.
Cells are FAIL/WARN counts from each run's `report.json` (both widths together).

| run | side | total | hole | split-align | section-gaps | heading-align |
|---|---|---|---|---|---|---|
| (a) | base | 87F/42W | 0F/1W | 0F/0W | 0F/4W | 0F/2W |
| (a) | after | 87F/41W | **0F/0W** | 0F/0W | 0F/4W | 0F/2W |
| (b) | base | 86F/43W | 0F/1W | 0F/0W | 0F/4W | 0F/2W |
| (b) | after | 86F/42W | **0F/0W** | 0F/0W | 0F/4W | 0F/2W |

- **hole:** the baseline WARN on `section.band.band-domains` (675x243px at 1440) is gone in both runs. The check
  passes.
- **split-align:** passes on both sides, so there are no new findings.
- **section-gaps:** the same 4 WARNs on both sides, with identical selector/width pairs (hero/templates at 1440 and
  390; closing/footer x2 at 1440).
- **heading-align:** still 2 WARN (one at 1440, one at 390), but the wording changes. On the baseline, only the closing h2 is centred ("5
  left, 1 centred"). Now the Domains h2 is centred too ("4 left, 2 centred", naming both). That's expected from
  re-centring, and the pre-F2 layout was the same.
- Every other check has the same counts on both sides.
