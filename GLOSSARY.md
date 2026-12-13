# 9host — Domain Glossary

Canonical ubiquitous language for the 9host multi-tenant website hosting platform. Code, database keys, infrastructure resources, and documentation must use these exact terms.

---

## Core Domain Entities

### Tenant
An isolated customer account identified by a unique, immutable `tenant_slug` (e.g., `echo9`, `acme`). Stored in DynamoDB under partition key `PK = TENANT#{tenant_slug}`, `SK = METADATA`. Holds the subscription `tier` (`FREE`, `PRO`, `BUSINESS`, `VIP`), `storage_used_bytes`, `module_overrides`, and `owner_sub`.

### Site
A website belonging to a `Tenant`, identified by `site_id` (UUID) and a globally unique `site_slug` (e.g., `jinks1` -> `jinks1.echo9.net`). Stored in DynamoDB and compiled into static HTML assets in S3 (`9host-sites`) under `{tenant_slug}/{site_id}/`.

### CustomHostname
A tenant-owned external domain (e.g., `myband.com` or `www.myband.com`) bound to a specific `Site`. Provisioned and SSL-terminated via **Cloudflare for SaaS** on the `echo9.net` zone (`CNAME -> proxy.echonin9.com`), forwarded to the 9host Public Sites CloudFront distribution with `X-Forwarded-Host`, and mapped to `{tenant_slug}/{site_id}` in `HostMappingKVS`.

---

## Identity & Access Management (Hybrid Auth)

### Principal
The authenticated caller inside a `RequestContext`. Always one of two concrete types:
1. **`CognitoUser` (`USER#{sub}`)**: Account owners, Tenant Admins, and platform Superadmins authenticated via the AWS Cognito User Pool (`9host-user-pool`). Supports MFA, Passkeys, and future 3rd-party OIDC/SAML IdP federation.
2. **`TenantUser` (`TUSER#{username}`)**: Lightweight site collaborators created and managed directly by a Tenant Admin inside DynamoDB (`PK = TENANT#{slug}`, `SK = TUSER#{username}`), authenticated via `/api/auth/site-login` using a tenant-scoped HMAC-SHA256 JWT (`site_token`).

### Role & CustomRole
Built-in roles (`admin`, `manager`, `member`; a stored `editor` reads as `member`, T-27) or tenant-defined `CustomRole` entities (`PK = TENANT#{slug}`, `SK = ROLE#{name}`) granting granular module and content permissions within a `Tenant`.

### ImpersonationSession
A Superadmin-only capability triggered via the `X-Impersonate-Tenant: {tenant_slug}` HTTP header. Resolved once inside `RequestContext`, granting effective `admin` role in the target `Tenant` without mutating global frontend state.

---

## Deep Module Boundaries (The 5 Seams)

### 1. EdgeHostRouter (`infra/cf-site-content.js` + `HostMappingKVS`)
The CloudFront viewer-request function on the Public Sites distribution (`*.echo9.net`). Reads the effective hostname (`x-forwarded-host` when verified from the Cloudflare SaaS proxy, otherwise `host`), looks up `{tenant_slug}/{site_id}` in **CloudFront KeyValueStore (`HostMappingKVS`)** in $O(1)$ time, and rewrites the S3 URI to `/{tenant_slug}/{site_id}/published/current/...` directly at `/`.

### 2. RequestContext (`api/request_context.py`)
The deep ingress module for all Lambda API invocations. Encapsulates:
- Local Cognito JWT verification via cached JWKS (`cognito_jwks_cache`) and `TenantUser` HMAC-SHA256 JWT verification.
- Superadmin `ImpersonationSession` resolution.
- Single-read tenant membership, role, and tier feature-gate enforcement.
- Safe JSON response serialization (`Decimal` conversion, CORS headers, and sanitized 500 error responses that never leak Python tracebacks).

### 3. TenantStore (`api/tenant_store.py`)
The deep repository module hiding all DynamoDB single-table (`9host-main`) key construction, GSI queries (`byUser`, `byDomain`, `bySiteSlug`, `byEntity`), atomic storage-quota accounting (`adjust_storage_bytes`), and tenant partition isolation (`PK = TENANT#{slug}`). Exposes a clean protocol with two implementations:
- `DynamoDBTenantStore` (production AWS adapter)
- `InMemoryTenantStore` (fast, zero-AWS `pytest` adapter)

### 4. SiteCompiler (`api/site_compiler.py`) & SiteStoragePort (`api/site_storage.py`)
- **`SiteCompiler`**: Pure, deterministic in-process module (`compile_site(snapshot, mode) -> CompiledSiteBundle`) that sanitizes rich-text HTML against XSS and renders all template pages, blog posts, events, and media galleries using clean root-relative URLs (`/`, `/blog/`, `/events/`, `/media/...`).
- **`SiteStoragePort`**: Adapter responsible for uploading a `CompiledSiteBundle` to S3 (`published/v{N}/` + `published/current/` or `draft/`), updating `current.json`, and syncing `HostMappingKVS`.

### 5. ApiClient (`frontend/src/lib/api-client.ts`) & TenantScope (`frontend/src/context/tenant-scope.tsx`)
- **`ApiClient`**: Deep frontend HTTP transport replacing the 84 shallow wrapper functions in `api.ts`. Separates `cognito_access_token` from `site_token` and attaches explicit per-request tenant and impersonation headers.
- **`TenantScope`**: React context (`useTenantScope()`) shared by both the Tenant Dashboard (`/:tenantSlug/*`) and Superadmin Console (`/admin/tenants/:slug`), allowing one set of resource views (`SitesView`, `PagesView`, `PostsView`, `EventsView`, `MediaView`, `DomainsView`, `UsersView`, `SettingsView`) to serve both shells.

---

## Feature Flags

### BillingFeatureFlag (`VITE_ENABLE_BILLING` / `BILLING_ENABLED`)
Boolean flag (default `false` in MVP) that hides the Billing tab, pricing tier cards, and upgrade CTAs in the frontend UI while keeping the underlying Stripe Checkout and Webhook handlers tested and ready to enable when set to `true`.
While the API's `BILLING_ENABLED` is off (not `true`/`1`/`yes`), every tier, FREE included, also gets `custom_domains` and `media_gallery` by default (JIN-168, `tier_config.BILLING_OFF_GRANTS`); `advanced_analytics` stays Pro+. The frontend never mirrors this: it reads `tier_defaults` / `required_tier` / `resolved_features` from `GET /api/tenant`. `VITE_ENABLE_BILLING` only decides whether billing UI shows. Do not use `BILLING_ENABLED=true` as a rollback switch for the grant: it also opens Stripe checkout.

### BlockEditorFlag (`VITE_ENABLE_BLOCK_EDITOR`)
Shows the block (WYSIWYG) page editor in the Admin SPA. Set to `"true"` in both deploy workflows.

---

## Site Builder: Templates, Blocks and Style

Terms from ADR-0003 (block editor) and ADR-0004 (site style, chrome, sections). Stored field names and shapes are in [`docs/SCHEMA.md`](docs/SCHEMA.md); CSS variables, block props and "how to add" recipes are in [`docs/TEMPLATES.md`](docs/TEMPLATES.md).

### Two-renderer rule
The Python renderer (`api/blocks/`, `api/templates/`) produces every published page and is the truth. The editor's React canvas (`frontend/src/editor/`) mirrors its output, and **parity goldens** catch any drift.

### Template
One of five platform site designs (`business-generic`, `musician-band`, `personal-resume`, `personal-tech`, `professional-services`), each a `TemplateRenderer` subclass in `api/templates/`. A template provides base CSS and defaults; content, style and layout come from the site.

### Template version
A stored, numbered snapshot of a template's data (`V0001`, `V0002`, …): tokens, presets, header and footer config, and `allowed_blocks`. A site is **pinned** to one version and keeps it until it is updated. Versions are append-only; `scripts/seed_templates.py` never edits one.

### Allowed blocks
The explicit list of block types a template version lets its sites use (`allowed_blocks`). The block picker, the pattern picker and the layout picker hide anything outside it.

### Token (template token)
A named design value on a template version: `primary`, `secondary`, `accent`, `bg`, `text`, `muted`, `on_primary`, `heading_font`, `body_font`, `radius`, `spacing`. It is emitted as a `--template-*` CSS custom property. Versions stored with `tokens_schema: 2` (T-47 on) also re-point the template's hard-coded values at these variables; older versions are never reinterpreted.

### Site style
A site's own design choices (`site.style`): five colours, a heading and a body font, and the `radius`, `spacing` and `button` enums. Emitted as `--brand-*` variables and fixed rule sets. It overrides the template's tokens. It replaces legacy `branding` colours and font, which apply only while a site has no `style`.

### Style precedence
Lowest to highest: renderer defaults → template tokens (pinned version) → site style → section props and section fonts. Each layer overrides only what it sets.

### Palette
A ready-made set of the five site style colours (`primary`, `secondary`, `accent`, `bg`, `text`) in the Style panel (`PALETTES` in `frontend/src/editor/style-presets.ts`, 12 today). Applying one writes ordinary site style values; no palette id is stored.

### Font pairing
A ready-made heading font plus body font (`PAIRINGS`, 10 today), applied the same way as a palette.

### Font catalogue
The closed list of fonts sites may use (`FONTS` in `api/fonts/catalog.py`, version `v1`): 24 self-hosted web fonts and 3 system stacks. Each key has a role (`heading`, `body`, or heading only for display faces). Every site, preview and editor page loads fonts from 9host, never from a third party. See [`docs/FONTS.md`](docs/FONTS.md).

### Derived colours
Colours Python computes from the effective primary, background and text, so contrast holds whatever the tenant picks: `--brand-on-primary` (text on primary), `--brand-tint` (a light wash of primary), plus surface, border, muted and heading colours.

### Primary ink
`--brand-primary-ink`: the primary colour stepped toward the text colour until it reaches 4.5:1 on both the background and the tint. Links, outline buttons and other "primary as text" use it, so a light primary (such as yellow) stays readable. Emitted only when site style sets a colour or `button: outline` (T-60a).

### Block
One typed content unit in a page's block doc (`Hero`, `Features`, `FAQ`, …; 24 types in `api/blocks/catalog.py`). Props are closed: enums, bounded text and numbers, validated links and media. Tenants never author `class`, `style`, `id`, scripts or SVG.

### Block doc
A page's content as JSON (`schema: 1`, `root`, `content[]`), validated on save and rendered by Python on publish.

### Variant
An optional layout prop on a block (for example Hero `layout: split-left`, Gallery `layout: masonry`). Its default renders the block's earlier markup exactly.

### Section props
The common `section` prop every block takes: `bg` (`none`/`tint`/`brand`/`image`), `overlay`, `width`, `padding`, `align`. Python wraps the block in `div.b-section` with modifier classes; no inline style.

### Section fonts
`heading_font` and `body_font` inside a block's `section` prop (T-62): a catalogue font for just that section, overriding the site style inside it.

### CSS module
A named block of shared CSS in `api/templates/css_modules.py`, appended to a site's `style.css` only when a rendered block or the chrome uses it. This is how new CSS reaches only the sites that opt in.

### Chrome
A site's header, navigation menu and footer. **Chrome v2** (T-43) adds header layouts (`classic`, `centered`, `minimal`, `split`), sticky headers and footer layouts (`simple`, `columns`, `social`). A site gets chrome v2 only when it has `header`, `footer` or `nav`, or its pinned version has a post-T-43 key; otherwise its legacy chrome is unchanged.

### Nav model
A site's menu (`site.nav`, T-48): an ordered list of links and group parents with one dropdown level, `hidden` items, and `auto_add`, which appends every page not already listed. With no `nav`, the site uses the **auto-nav** (every page, then Blog, Events, Gallery).

### Pattern (section pattern)
A ready-made section of one to four blocks (for example "Headline beside a photo") that a tenant inserts instead of starting from empty (T-54). 37 ship in `frontend/src/patterns/sections/`. A pattern is an ordinary block doc: no special rendering. See [`docs/PATTERNS.md`](docs/PATTERNS.md).

### Page layout
A whole starter page made of section patterns, listed by id (9 in `frontend/src/patterns/layouts/`). Offered on an empty page in the page editor ("Start from a layout") and in the guided new-site flow.

### Placeholder media
The CC0 images bundled with patterns. Inserting a pattern uploads the ones it uses into the site's own media library, once per site.

### Page order and home page
`page_order` sets the order of pages in the auto-nav, the index and the sitemap; `home_page` chooses which page is served at `/` (T-56). A site without them renders as before.

### Page SEO
Optional per-page `seo` (title, description, share image, `noindex`) rendered into `<head>` (T-56).

### Autosave
The page editor saves 2 seconds after the last edit (T-55). If someone else saved the page first, autosave stops and asks whether to keep theirs or overwrite with yours.

### Parity fixture (golden)
A shared input file plus the exact output Python produces for it (`api/tests/fixtures/…`). pytest checks Python still produces that output; Vitest checks the React mirror produces the same DOM. Regenerated only for an intended change (`UPDATE_*_GOLDENS=1`). Covers blocks, section props, variants, site style CSS, primary ink, section fonts, chrome and patterns.

### Byte-identical (opt-in-only change)
The rule that a change must not alter the published HTML or CSS of any existing site until its owner changes a setting. New behaviour is keyed on new data (a new prop value, a new key, a new template version), never on existing data.
