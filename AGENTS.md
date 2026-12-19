# 9host — Agent Guide

## Agent Roles

| Agent | Focus | Expertise |
|-------|-------|-----------|
| **agent1** | Backend / Infra | OpenTofu, AWS CloudFront KVS, Cloudflare for SaaS, DynamoDB Single Table (`TenantStore`), Lambda (`RequestContext`, `SiteCompiler`), Cognito + `TUSER` Hybrid Auth (all AWS resources prefixed `9host`) |
| **agent2** | Frontend / UI | React, Vite, Tailwind, Shadcn/UI, `ApiClient`, `TenantScopeProvider`, `FeatureGate` + `VITE_ENABLE_BILLING` flag |
| **agent3** | Payments | Stripe API, subscriptions, webhooks, `VIP` / `FREE` / `PRO` / `BUSINESS` tier mapping |

## Tech Stack

- **Backend:** AWS Lambda, API Gateway, DynamoDB (`9host-main` single-table behind `TenantStore`). All AWS resources use prefix `9host`.
- **Edge & Custom Domains:**
  - `app.echo9.net` (prod) / `stage.echo9.net` (stage): React Admin & Superadmin SPA.
  - `*.echo9.net` + `(www.)echo9.net`: Public static sites served directly from `S3-9host-sites` at `/` via `cf-site-content.js` + CloudFront KeyValueStore (`HostMappingKVS`).
  - Custom Domains: **Cloudflare for SaaS** on `echo9.net` (`CNAME -> proxy.echonin9.com`) + fallback Worker forwarding `X-Forwarded-Host` to CloudFront.
- **Auth:** Hybrid Cognito User Pool (`USER#{sub}` for Tenant Admins / Superadmins) + DynamoDB `TUSER` / `ROLE` / `GROUP` entities unified inside `RequestContext`.
- **Frontend:** React + Vite + TypeScript + Tailwind CSS + Shadcn/UI.

> **Next work starts here:** [`docs/RUNBOOK_POST_CUTOVER.md`](docs/RUNBOOK_POST_CUTOVER.md) (post-cutover tasks A–F, guardrails, live resource IDs).

## Architecture & Unattended Execution Documents

Before starting work, read:
1. **[`GLOSSARY.md`](GLOSSARY.md)** — Canonical domain and deep-module terminology.
2. **[`docs/SPEC.md`](docs/SPEC.md)** — Full technical specification for the 5 deep modules and 9 bug fixes.
3. **[`docs/UNATTENDED_ORCHESTRATION.md`](docs/UNATTENDED_ORCHESTRATION.md)** — Dependency-graphed tickets (`T-01` – `T-12`) and unattended Claude Opus 4.6 execution runbook.
4. **[`docs/adr/0001-edge-routing-split-and-cloudflare-for-saas.md`](docs/adr/0001-edge-routing-split-and-cloudflare-for-saas.md)** & **[`docs/adr/0002-deep-module-seams-and-hybrid-auth.md`](docs/adr/0002-deep-module-seams-and-hybrid-auth.md)**.
5. **[`docs/adr/0003-wysiwyg-templates.md`](docs/adr/0003-wysiwyg-templates.md)** & **[`docs/adr/0004-site-style-chrome-and-sections.md`](docs/adr/0004-site-style-chrome-and-sections.md)** — block editor, site style, fonts, header/footer, nav, section props.
6. **[`docs/TEMPLATES.md`](docs/TEMPLATES.md)** — tokens, blocks, layouts and how to add them (with [`docs/PATTERNS.md`](docs/PATTERNS.md), [`docs/FONTS.md`](docs/FONTS.md), [`docs/ICONS.md`](docs/ICONS.md)).

## Ticket status

Ticket status, merge hashes, the T-35 and T-38 follow-up lists, the SEC rows and deferred work all live in **[`TASKS.md`](TASKS.md)**.

## Standing rules

Standards, test commands, commit format and the directory table are in **[`CLAUDE.md`](CLAUDE.md)**. They are not repeated here.

### Privacy and terms

- Changes to data collection, logging, retention or third-party services require an owner-approved update to landing/privacy.html (and terms.html where relevant). Adam approves the exact text before it merges (JIN-167): a `develop` merge publishes `landing/` on `preview.echo9.net`, and the next `develop` → `main` release publishes it on `echo9.net` and `www` (T-33).

### Landing deploys (T-33)

- `develop` (`dev.yml`) deploys `landing/` only to `preview.echo9.net` (bucket and distribution `9host-landing-preview`, `X-Robots-Tag: noindex, nofollow`). `main` (`main.yml`) deploys it only to `echo9.net` and `www` (`9host-landing`). `infra/tests/landing-split.test.mjs` pins this.
- Both distributions serve the same landing CSP (`local.csp_policies["landing"]`), and a `develop` merge applies infra to both at once. **Loosen the landing CSP before content needs it; tighten it only after that content is released.**

## Site builder conventions

These apply to every change under `api/blocks/`, `api/templates/`, `api/fonts/`, `api/site_*.py` and `frontend/src/editor/` or `frontend/src/patterns/`. Terms are defined in [`GLOSSARY.md`](GLOSSARY.md); field shapes are in [`docs/SCHEMA.md`](docs/SCHEMA.md); CSS variables, block props and the "how to add" recipes are in [`docs/TEMPLATES.md`](docs/TEMPLATES.md).

### Python is the truth (two renderers)
- `api/blocks/` and `api/templates/` produce every published page. The React canvas mirrors that output and never invents markup or CSS of its own.
- Every block, prop, variant, section prop, site style rule and pattern you mirror needs a **parity golden**: a shared fixture that pytest and Vitest both check (table in TEMPLATES.md §7). Add the golden with the change; never skip a case to make a test pass.
- Regenerate goldens (`UPDATE_*_GOLDENS=1`) only for an intended output change, and read the diff it writes.

### Opt-in only: existing sites stay byte-identical
- A change must not alter the published HTML or CSS of any existing site until its owner changes a setting. Key new behaviour on new data: a new enum value, a new prop, a new site key, a new template version.
- Existing CSS strings are frozen (ADR-0004 §0). New CSS goes in a new CSS module in `api/templates/css_modules.py`, emitted only when a rendered block uses it.
- Enums keep their order and the first value is the default; new values are appended. A new prop's default renders the old markup exactly, with no class, wrapper or module.
- Template data is append-only: a new token or block list is a new template version, never an edit to a stored one. Stored data written before a change is never reinterpreted (for example, tokens without `tokens_schema: 2`).
- Check it: `scripts/golden_sites.py --from-table` output before and after the change must match for every published site (flags in `docs/BATCH_JOBS.md`).

### Site style precedence
- Lowest to highest: renderer defaults → template tokens (pinned version) → site `style` → section props and section fonts. Each layer overrides only the keys it sets.
- Legacy `branding` colours and font apply only while a site has no `style`.
- Contrast is computed, not hoped for: derived colours (`--brand-on-primary`, `--brand-tint`, `--brand-primary-ink`) come from the *effective* colours in Python. Text that uses the primary colour reads `--brand-primary-ink`; `accent` is decoration only and never carries text contrast.
- `style.css` has one fixed order (TEMPLATES.md §2); add new parts at the end, empty when unused.

### Section props on every block
- The `section` prop (`bg`, `overlay`, `width`, `padding`, `align`, `heading_font`, `body_font`) is handled once in `api/blocks/catalog.py` for every block. Don't add per-block background, width or font props, and don't add `section` to a `BlockSpec`.
- Inside `Columns`, `width` must stay default. An invalid section renders the block unwrapped, never hidden.
- Blocks inside a `brand` or image section drop their own tints and inherit the section's on-colour.

### Tenants never author style
- No tenant-authored `class`, `style`, `id`, script or SVG. Every style choice in the UI maps to a closed enum or a validated token that Python renders.
- Never widen the HTML sanitizer allowlist. Rich text goes through `sanitize_html` on save and on render.
- Icons are Python SVG constants chosen by key (feature icons, social icons). Only ever add keys.
- Fonts come only from the catalogue and are self-hosted. Palettes and pairings write ordinary style values.

### CSP limits on blocks
Published sites are served with an enforcing Content-Security-Policy (`csp_site_template` in `infra/cloudfront.tf`; break-glass in `docs/runbooks/csp-break-glass.md`). A block or template must work within it:
- **No JavaScript.** `script-src 'none'` on live sites (`/preview` allows only the pinned draft-token script hash). Interactive parts use native HTML: `<details>`/`<summary>` for FAQ, menus and dropdowns.
- **No external CSS or fonts.** `font-src 'self'`; all CSS is in `style.css` or inline `<style>` from Python. Never `@import` or link a third-party stylesheet, in sites or in the admin app (`csp-no-external-css.test.ts`).
- **No inline `style` attributes** in block markup (classes only).
- **Iframes only from the Embed allowlist** (`youtube-nocookie.com`, `player.vimeo.com`, `google.com/maps`). A new embed provider needs the `csp_embeds` list in `infra/cloudfront.tf` changed too, which is an infra change for the owner to approve.
- Images may be any `https:` URL by policy, but blocks only ever render the site's own snapshot media.

### Patterns and page layouts
- A section pattern is an ordinary schema-1 block doc using existing blocks and the common `section` prop: no pattern-specific CSS or rendering path. Rules and the golden workflow are in [`docs/PATTERNS.md`](docs/PATTERNS.md).
- Pickers hide patterns and layouts that use a block the site's template version doesn't allow.
- Images are bundled CC0 placeholders, copied into the site's media on insert, never hotlinked.

### Design bar for editor UI
- Prefer visual pickers (swatches, thumbnails, live previews) to raw dropdowns.
- Check every UI change at mobile, tablet and desktop widths, with keyboard only, and for colour contrast (WCAG AA).
- For published-site changes, check the six T-60 reference sites on stage (`t60-*.echo9.net`, listed in [`docs/TEMPLATES.md`](docs/TEMPLATES.md) §9) at 360, 768, 1024 and 1440 px with axe, and compare the editor canvas with the live page. Known deferred gaps (K10–K12, P9–P12) are listed there too.
