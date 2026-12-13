# Section patterns and page layouts (T-54, T-57)

Ready-made sections and whole pages that tenants start from instead of an empty canvas: **37 section
patterns** in 12 categories and **9 page layouts**, all built from the existing 24 blocks.

Where tenants meet them:
- **Page editor, "Add a section"** (`frontend/src/editor/pattern-picker.tsx`, `pattern-insert.tsx`):
  inserts a pattern after the selected block (or after the `Columns` block holding it), else at the end.
- **Page editor, "Start from a layout"**: offered on an empty page; fills it with the layout.
- **Guided new-site flow** (`frontend/src/pages/new-site-flow.tsx`, T-57): the owner picks a home layout
  and optional extra pages from the other layouts.

Both pickers hide any pattern or layout that uses a block the site's pinned template version doesn't
allow (`filterPatterns`, `filterLayouts` against `allowed_blocks`).

## Where they live

Everything ships in the frontend bundle (lead decision on JIN-105); there is no API endpoint.

| Path | What |
|------|------|
| `frontend/src/patterns/sections/<id>.json` | One section pattern: `id`, `name`, `category`, `tags`, `description`, `doc` |
| `frontend/src/patterns/layouts/<id>.json` | One page layout: `id`, `name`, `category`, `tags`, `description`, `title`, `meta_description`, `sections` (pattern ids, top to bottom) |
| `frontend/src/patterns/media/` | Bundled placeholder images (see the licence below) |
| `frontend/src/patterns/index.ts` | The index the pickers import (`SECTION_PATTERNS`, `PAGE_LAYOUTS`, `SECTION_CATEGORIES`), plus the filter and insert helpers |
| `frontend/src/patterns/placeholder-media.ts` | Uploads the placeholders a pattern uses into the site's media library |
| `api/tests/test_patterns.py` | The Python gate: every file validates and renders |
| `frontend/src/__tests__/fixtures/patterns/` | Render context and goldens shared by the pytest and the Vitest parity test |

A layout refers to its sections by id instead of copying their blocks, so a fix to a section fixes
every layout that uses it. Its doc is the sections' blocks in order (`layoutDoc` in `index.ts`,
`compose` in the pytest).

There are no static thumbnail files: the picker draws each pattern live with the same React
renderer as the editor canvas, in the site's own template, colours and fonts, so a thumbnail can
never go stale or show the wrong palette.

## Section patterns

The category list and its order are `SECTION_CATEGORIES` in `index.ts`; a pattern's `category` must
be one of these ids.

| Category (id) | Count | Patterns |
|---|---|---|
| Headers (`hero`) | 6 | `hero-contact-intro`, `hero-split-photo`, `hero-brand-centred`, `hero-photo-background`, `hero-announcement`, `hero-left-minimal` |
| Services and features (`features`) | 4 | `features-four-tinted`, `features-photo-cards`, `features-three-icons`, `features-alternating` |
| About and story (`about`) | 3 | `about-mission-values`, `about-story-photo`, `about-narrow-text` |
| Reviews (`testimonials`) | 3 | `testimonials-with-stats`, `testimonials-single-brand`, `testimonials-three-grid` |
| Pricing (`pricing`) | 2 | `pricing-three-plans`, `pricing-two-plans-faq` |
| Questions (`faq`) | 2 | `faq-simple`, `faq-with-contact` |
| Team (`team`) | 2 | `team-four-grid`, `team-intro-bios` |
| Gallery (`gallery`) | 3 | `gallery-featured`, `gallery-grid-heading`, `gallery-masonry` |
| Calls to action (`cta`) | 3 | `cta-boxed-accent`, `cta-brand-split`, `cta-photo-background` |
| Contact (`contact`) | 3 | `contact-details-map`, `contact-email-social`, `contact-hours-strip` |
| Numbers and logos (`stats`) | 3 | `stats-brand-band`, `logos-trusted-by`, `stats-and-logos` |
| Blog and events (`blog`) | 3 | `blog-latest-cards`, `blog-news-list`, `events-upcoming` |
| **Total** | **37** | |

## Page layouts

Layout categories, in picker order, are `LAYOUT_ORDER` in `index.ts`: `home`, `about`, `services`,
`pricing`, `contact`, `portfolio`, `landing`. The new-site flow offers the `home` layouts first.

| Id | Name | Category | Sections, top to bottom |
|---|---|---|---|
| `home-bold` | Bold home | `home` | `hero-photo-background`, `stats-brand-band`, `features-photo-cards`, `testimonials-single-brand`, `logos-trusted-by`, `cta-photo-background` |
| `home-classic` | Classic home | `home` | `hero-split-photo`, `features-three-icons`, `about-story-photo`, `testimonials-three-grid`, `cta-brand-split` |
| `home-studio` | Studio home | `home` | `hero-announcement`, `features-four-tinted`, `events-upcoming`, `blog-latest-cards`, `cta-boxed-accent` |
| `about-us` | About us | `about` | `about-narrow-text`, `about-mission-values`, `team-four-grid`, `stats-and-logos`, `cta-brand-split` |
| `services-detail` | Services | `services` | `hero-left-minimal`, `features-photo-cards`, `features-alternating`, `faq-simple`, `cta-boxed-accent` |
| `pricing-plans` | Pricing | `pricing` | `pricing-three-plans`, `testimonials-with-stats`, `faq-with-contact` |
| `contact-page` | Contact | `contact` | `hero-contact-intro`, `contact-details-map`, `contact-hours-strip`, `contact-email-social` |
| `portfolio-work` | Portfolio | `portfolio` | `gallery-featured`, `gallery-masonry`, `testimonials-three-grid`, `cta-photo-background` |
| `landing-offer` | Landing page | `landing` | `hero-brand-centred`, `features-three-icons`, `testimonials-single-brand`, `pricing-three-plans`, `faq-simple`, `cta-brand-split` |

## Rules for a pattern

- It is an ordinary schema-1 block doc. Only existing blocks, enums and the common `section` prop
  (ADR-0004 §5.1); no pattern-specific CSS or rendering path. Tenants still never author `class`,
  `style` or `id`.
- Stored in normalized form: no default-valued `section` keys, `bg_image` only with `bg: image`, no
  empty or `null` section. Rich text is already sanitized (`<br />`, not `<br>`).
- Every block renders against the shared context: links point at pages a starter site has
  (`about`, `services`, `pricing`, `contact`, `work`), at `mailto:hello@example.com`, or at blog/events.
- Block ids start with the pattern id (`hero-split-photo-1`) so ids stay unique when sections are
  combined into a layout. Inserted blocks always get fresh ids anyway.
- Images are `{"media_id": "placeholder-<file name without extension>"}`.
- Plain, realistic small-business copy. No lorem ipsum, no brand names.
- One to four blocks.

## Adding or changing a pattern or a layout

1. Add or edit the JSON file. A new section category needs an entry in `SECTION_CATEGORIES`; a new
   layout category needs one in `LAYOUT_ORDER`. A layout may only list existing pattern ids.
2. `cd api && UPDATE_PATTERN_GOLDENS=1 ../.venv/bin/pytest tests/test_patterns.py` writes the golden.
3. `cd api && ../.venv/bin/pytest tests/test_patterns.py` and
   `npm --prefix frontend test -- --run src/__tests__/patterns.test.tsx` must pass: validation,
   normalization, rendering, size limits, ids, React parity and the editor round trip.
4. Update the tables above. A pattern that needs a new block or prop needs that block first
   (`docs/TEMPLATES.md` §8); patterns never get their own CSS.

## Placeholder images: licence

All 15 files in `frontend/src/patterns/media/` (`scene-1`–`6`, `person-1`–`4`, `logo-1`–`5`) are generated by
`scripts/generate_pattern_placeholders.py` from simple shapes and gradients (landscapes, person
silhouettes, abstract logo marks). They contain no photographs, no third-party artwork and no text
or names. They are original to this repository and released under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/): tenants may keep, change or publish
them without attribution.

They are never hotlinked. When a tenant inserts a pattern, the editor uploads the placeholder files
the pattern uses into that site's own media library (once per site; later inserts reuse them), and
the inserted blocks refer to those media ids. The tenant replaces them with their own images in
the usual way.

Re-running the script produces identical files (fixed seeds), so the images can be regenerated or
restyled without changing any pattern.
