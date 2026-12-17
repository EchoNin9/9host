# Tap-audit summary

- mode: landing, base: http://127.0.0.1:8262, run at 2026-12-16T23:48:48.375Z (browser clock pinned to 2026-12-15T12:00:00.000Z)
- cell = **small targets / theft failures / scroll extents** (scrollable + clipped); `docX` = the document scrolls sideways
- small = effective hit area under 44×44 outside running text; theft = an interactive element whose centre or a corner probe lands on something else
- 1440 fine is screenshots only and isn't in the table; n/a = the state doesn't exist at that width

| screen | 390 | 320 | 744 | 1024 |
|---|---|---|---|---|
| landing-index | 0 / 0 / 0+4 | 0 / 0 / 0+4 | 0 / 0 / 0+3 | 0 / 0 / 0+3 |
| landing-index--menu-open | 0 / 0 / 0+4 | 0 / 0 / 0+4 | 0 / 0 / 0+3 | 0 / 0 / 0+3 |
| landing-features | 0 / 0 / 0+3 | 0 / 0 / 0+3 | 0 / 0 / 0+2 | 0 / 0 / 0+2 |
| landing-features--menu-open | 0 / 0 / 0+3 | 0 / 0 / 0+3 | 0 / 0 / 0+2 | 0 / 0 / 0+2 |
| landing-404 | 0 / 0 / 0+1 | 0 / 0 / 0+1 | 0 / 0 / 0+1 | 0 / 0 / 0+2 |
| **total small / theft** | **0 / 0** | **0 / 0** | **0 / 0** | **0 / 0** |

## Scroll-extent diff against baseline

- GREW landing-index--menu-open@1024: `document` y 6193 → 6595
- GREW landing-index--menu-open@390: `document` y 7886 → 7926
- GREW landing-index--menu-open@744: `document` y 6418 → 6740
- GREW landing-index@1024: `document` y 6193 → 6595
- GREW landing-index@390: `document` y 7886 → 7926
- GREW landing-index@744: `document` y 6418 → 6740
