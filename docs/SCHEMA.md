# 9host DynamoDB Single-Table Schema

> **Table:** `9host-main`  
> **Rule:** Every item MUST have a Partition Key starting with `TENANT#`.  
> **Reference:** Orangewhip used `USER#{sub}` + `PROFILE`; 9host extends with tenant prefix.

---

## Design Principles

1. **Tenant isolation:** All PKs start with `TENANT#{slug}`. No cross-tenant queries without explicit admin bypass.
2. **Single-table:** All entity types live in one table. Entity type is encoded in PK/SK.
3. **Subdomain routing:** `tenant_slug` comes from URL (e.g. `acme.echo9.net` → `acme`).

---

## Entity Layout

### Base Table: PK + SK

| Entity        | PK              | SK                    | Description                    |
|---------------|------------------|------------------------|--------------------------------|
| Tenant        | `TENANT#{slug}`  | `TENANT`               | Tenant metadata, tier, billing |
| User Profile  | `TENANT#{slug}`  | `USER#{sub}#PROFILE`   | User profile within tenant     |
| Site          | `TENANT#{slug}`  | `SITE#{id}`            | Hosted website                 |
| Custom Domain | `TENANT#{slug}`  | `DOMAIN#{domain}`      | Domain → site mapping (Pro+)   |
| User Permissions | `TENANT#{slug}`  | `USER#{sub}#PERMISSIONS` | Per-user module access (Task 1.25) |
| Site Template | `TENANT#_platform` | `TEMPLATE#{slug}`   | Platform site templates (Task 1.30) |
| Tenant User (non-Cognito) | `TENANT#{slug}`  | `TUSER#{username}`   | DB-authenticated tenant user (Task 1.42) |
| Custom Role | `TENANT#{slug}`  | `ROLE#{name}`   | Tenant-defined role with permissions (Task 1.43) |

**Slug rules:** Lowercase, alphanumeric + hyphen. Example: `acme-corp`, `my-band`.

---

## Entity Attributes

### Tenant

```
PK: TENANT#acme
SK: TENANT
---
name: string           # Display name
tier: string           # FREE | PRO | BUSINESS | VIP
owner_sub: string      # Cognito sub of primary tenantadmin (Task 1.26)
module_overrides: map  # (optional) Task 1.28. Override tier features: { custom_domains: true, advanced_analytics: true }
storage_used_bytes: N  # (optional) Task 1.88. Total bytes in 9host-media. Default 0. Updated on upload/delete.
stripe_customer_id: S      # (optional) Stripe customer ID (Task 3.1)
stripe_subscription_id: S # (optional) Active subscription ID
created_at: string     # ISO8601
updated_at: string
```

### User Profile

```
PK: TENANT#acme
SK: USER#abc123-cognito-sub#PROFILE
---
sub: string            # Cognito sub (denormalized for GSI)
email: string
name: string
role: string           # admin | manager | editor | member
created_at: string
updated_at: string
```

### Site

```
PK: TENANT#acme
SK: SITE#site-uuid
---
gsi4pk: string        # SLUG#{site_slug} — for bySiteSlug GSI (Task 1.76)
gsi4sk: string        # SITE#{id} — for bySiteSlug GSI
name: string
slug: string           # URL path segment, e.g. "my-site"
status: string         # draft | published
template_id: string    # (optional) Task 1.32. Template slug used to create site.
header: map            # (optional) T-43 sparse override: layout|sticky|show_logo|show_title (only keys set)
footer: map            # (optional) T-43 sparse override: layout|text|links|columns|social|show_copyright
nav: map               # (optional) T-48 site menu {auto_add, items[]} (ADR-0004 §4) — see below
page_order: list       # (optional) T-56 stored page paths, in page-manager order — see below
home_page: string      # (optional) T-56 stored path of the page served at / — see below
branding: map          # (optional) logo_s3_key; legacy primary_color / font_family (see style)
style: map             # (optional) T-41 site style (ADR-0004 §1.1), strings only — see below
created_at: string
updated_at: string
```

**`nav` (T-48, ADR-0004 §4).** Optional site menu, stored on the `SITE_META#` row and its `SITE#` mirror
(booleans and strings only, no numbers). Absent means today's auto-nav (every page, then Blog, Events,
Gallery). Present switches the site to chrome v2.

```json
"nav": {
  "auto_add": true,
  "items": [
    {"link": {"kind": "page", "path": "about", "url": "", "new_tab": false}},
    {"label": "Services", "children": [
      {"label": "Shop", "link": {"kind": "external", "path": "", "url": "https://shop.example.com", "new_tab": true}}
    ]},
    {"link": {"kind": "page", "path": "old", "url": "", "new_tab": false}, "hidden": true}
  ]
}
```

- `items`: ordered, at most 12 top-level, at most 8 `children` each, at most 60 in total; serialized `nav` at
  most 16 KB. One dropdown level: a child has no `children`.
- Link item `{label?, link, hidden?}`: `link` is the block `link` shape (`home`, `page`, `post`, `blog`,
  `events`, `gallery`, `external`; external URLs `http(s)://` or `mailto:` only), stored normalized.
  `label` (1–60 characters, trimmed, no control characters) is optional for `home`/`page`/`blog`/`events`/
  `gallery`, which then show the page title or "Home"/"Blog"/"Events"/"Gallery", and required for `post` and
  `external`.
- Group item `{label, children, hidden?}`: label only, no `link`.
- `hidden: true` keeps an item out of the rendered menu (stored only when true). Hidden items still count as
  referenced for `auto_add`.
- `auto_add` (default `true`): after the listed items, every auto-nav entry no item or child references.
- At render, a link that doesn't resolve (deleted page, no posts, no gallery page for the tier) is skipped, and so
  is a group with no child left. A stored `nav` that no longer validates renders the auto-nav.

**`page_order` / `home_page` (T-56, `api/page_manager.py`).** Optional, stored on the `SITE_META#` row and its
`SITE#` mirror, and written by the site `PUT`. They are not part of the 32 KB site settings.
- `page_order`: a list of stored page paths, at most 500, no duplicates. Pages it lists come first in that
  order. Pages it doesn't list follow in sort-key order, and paths with no page (deleted, or a draft on
  live) are skipped. Absent or empty means today's order, byte for byte. Auto-nav, `auto_add`, the index
  page list and the sitemap follow it.
- `home_page`: the stored path of the page compiled as `index.html` (its doc on blocks sites, otherwise its
  body). It is also still compiled at `/{path}/`, with `<link rel="canonical">` to `/`. Absent, or naming a page that isn't in the snapshot,
  means `/` is what it was before: the `_home` doc on blocks sites, otherwise the index. It never names
  `_home`.
- Page deletes remove the page from both.

**`style` (T-41, ADR-0004 §1.1).** Optional map of strings, stored on the `SITE_META#` row and its `SITE#`
mirror. Every key is optional and absent means "inherit". `style: {}` means the site's style is managed
here and every value is inherited.

| Key | Value (stored form) |
|---|---|
| `primary`, `secondary`, `accent`, `bg`, `text` | Lower-case `#rrggbb`. Input is `#rgb` or `#rrggbb`, with no alpha. |
| `heading_font` | A font catalogue key with the `heading` role (`api/fonts/catalog.py`). |
| `body_font` | A catalogue key with the `body` role. Display faces are heading-only. |
| `radius` | `none` \| `sm` \| `md` \| `lg`. The default value `default` is never stored. |
| `spacing` | `compact` \| `normal` \| `relaxed`. The default value `default` is never stored. |
| `button` | `outline` \| `pill` \| `soft`. The default value `solid` is never stored. |

- **Precedence**, lowest to highest: renderer defaults → template tokens (blocks sites) → site `style`.
- **Legacy `branding` colours and font** (`primary_color`, `secondary_color`, `background_color`, `text_color`, `font_family`) apply only while `style` is absent. They are removed from `branding` on every `style` write.
- **`logo_s3_key`** stays in `branding`.
- **Tier gating:** `style` is dropped from the publish snapshot when the `branding` module is off.
- **`bg` / `text` output:** besides `--brand-bg` / `--brand-text`, the style sets `--template-bg` and `--template-text` to the effective colours, plus the derived `--template-surface`, `--template-border`, `--template-muted` and `--template-heading`. Then it adds the renderer's `palette_css()`, which re-points the frozen template's colour literals to those variables (ADR-0004 §1.2). Each renderer documents what it re-points and what it keeps. `tests/test_palette_css.py` enforces this audit.

### Site Template (Task 1.30–1.33)

Platform-level templates. Stored under `TENANT#_platform` to satisfy PK rule.

```
PK: TENANT#_platform
SK: TEMPLATE#musician-band
---
slug: string           # musician-band | personal-tech | personal-resume | professional-services | business-generic
name: string           # Display name
description: string    # Short description
tier_required: string  # FREE | PRO | BUSINESS — minimum tier to use this template
components: map        # JSON structure: which backend components/pages to include
created_at: string
updated_at: string
```

**Header/footer on template versions (T-43, ADR-0004 §3.1):** a `TEMPLATE#{slug}` version item
stores `header` and `footer` **dense**, with every field resolved:
`header = {layout, sticky, show_logo, show_title}` and
`footer = {layout, text, links, columns, social, show_copyright}`. The deprecated `nav_style`
(`default|centered|minimal`) is accepted on write as an alias for `layout`. A site's effective config is
built key by key: defaults, then the pinned version, then the site's sparse `header`/`footer`. The
version's header/footer reach the publish snapshot for `editor=blocks` sites only. A site renders
**chrome v2** only when it has `header`, `footer` or `nav`, or when its raw stored version has a post-T-43
key (`layout`, `sticky`, `show_title`, `columns`, `social`, `show_copyright`). Otherwise it renders the
legacy markup, byte-identical.

**Templates:** musician-band, personal-tech, personal-resume, professional-services, business-generic

**Access:** GET /api/templates returns tenant-tier-filtered list. Superadmin CRUD via /api/admin/templates.

### Tenant Template (Task 1.123 — Forked from Platform)

Tenant-owned templates. Pro+ tier. Copy-on-write from platform template.

```
PK: TENANT#acme
SK: TEMPLATE#my-band-theme
---
slug: string           # Unique within tenant (e.g. my-band-theme)
name: string           # Display name
description: string    # Optional
forked_from: string    # Original platform template slug (e.g. musician-band)
tier_required: string  # Inherited or overridden
components: map        # Merged from base + customizations
customizations: map    # (optional) Overrides: default_branding, css_overrides, components.pages, etc.
created_at: string
updated_at: string
```

**Access:** GET/POST/PUT/DELETE /api/tenant/templates. Pro+ tier.

### Custom Domain (Pro+)

```
PK: TENANT#acme
SK: DOMAIN#example.com
---
site_id: string        # SITE#id
status: string         # pending | verified | PENDING_VALIDATION | ACTIVE (Task 1.99)
created_at: string
updated_at: string
verification_cname_target: string   # (optional) Task 1.81. CNAME target user should add (e.g. CloudFront domain)
verification_txt_record: string     # (optional) Task 1.81. TXT value for ownership verification (e.g. 9host-verify=abc123)
acm_certificate_arn: string        # (optional) Task 1.99. ACM cert ARN when requested; EventBridge adds alias on ISSUED
```

### User Permissions (Task 1.25)

```
PK: TENANT#acme
SK: USER#{sub}#PERMISSIONS
---
permissions: map       # { sites: bool, domains: bool, analytics: bool, settings: bool }
updated_at: string
```

Tenantadmin configures what tenantuser can access. If missing, all modules allowed (role-based).

### Tenant User (non-Cognito) (Task 1.42)

```
PK: TENANT#acme
SK: TUSER#jane
---
username: string       # Unique per tenant; same username can exist in different tenants
password_hash: string  # bcrypt hash
display_name: string   # Optional display name
role: string           # manager | member | {custom_role_name}
created_at: string
updated_at: string
gsi3pk: string         # ENTITY#USER (for superadmin global listing)
gsi3sk: string         # TENANT#{slug}#TUSER#{username}
```

No Cognito sub. Authenticated via POST /api/auth/site-login. Same username can exist in different tenants.

### Custom Role (Task 1.43)

```
PK: TENANT#acme
SK: ROLE#content-editor
---
name: string           # Role name (slug format, unique per tenant)
permissions: map        # { sites: bool, domains: bool, analytics: bool, settings: bool, users: bool }
created_at: string
updated_at: string
```

Built-in roles `manager` and `member` are implicit (not stored). Custom roles are created by tenant admin. Role name cannot be `manager` or `member`.

### Content Entities (Task 1.93)

Site-scoped content for web hosting. Stored under tenant partition with SK prefix `SITE#{id}#`.

**PAGE** — Static pages (home, about, contact).

```
PK: TENANT#acme
SK: SITE#{site_id}#PAGE#{path}
---
path: string           # URL path, e.g. "home", "about"
title: string
body: string           # HTML or markdown
doc: string            # (optional) block doc JSON, schema 1 (ADR-0003; blocks sites only)
seo: map               # (optional) T-56 {title?, description?, image?: {media_id}, noindex?} — see below
public_path: string    # (optional) T-56, `_home` only: its public slug once another page is home
status: string         # DRAFT | PUBLISHED
published_at: string   # (optional) ISO8601 when published
created_at: string
updated_at: string
```

**Page `seo` (T-56).** Optional. `title` is at most 70 characters and `description` at most 200, both
single-line strings. `image` is `{media_id}` naming one of the site's `MEDIA` rows. `noindex` is stored only
when true. Empty values are never stored, and an empty `seo` removes the attribute. It is rendered into that
page's `<head>` (see `docs/API.md`). A page without it keeps today's head.

**`public_path` (T-56).** Only on a blocks site's `_home` page. It is set once, from the page's title, the
first time another page is `home_page` (site `PUT` of `home_page` or of `editor: "blocks"`, page `POST` of
`_home`, or a template apply seeding `_home`), and never recomputed (a title change keeps it). A re-promoted
`_home` keeps it, is compiled at `/{public_path}/` too, and that copy links `rel="canonical"` to `/`. It is unique
against the site's other page paths and is not a reserved path. While it is set, the page is also compiled
at `/{public_path}/`, `page` links with that path resolve to it, and no other page can be created at that
path. The row key stays `_home`.

**Block doc `section` prop (ADR-0004 §5, T-44).** Every block, nested ones included, accepts one
optional common prop, `section`. Closed enums (first value is the default), a media reference and
two font-catalogue keys:

| Field | Values | Rule |
|---|---|---|
| `bg` | `none`, `tint`, `brand`, `image` | |
| `bg_image` | `{media_id}` (≤ 64 chars) | Required when `bg = image` (`section.bg_image: required for image background`); dropped otherwise. Resolves only against the site's media; if it doesn't, the section renders as `bg = none`. |
| `overlay` | `dark`, `light`, `none` | Kept only with `bg = image`. |
| `width` | `default`, `narrow`, `wide`, `full` | Must be `default` inside `Columns` (`section.width: must be default inside Columns`); coerced to `default` at render. |
| `padding` | `default`, `sm`, `md`, `lg`, `xl` | |
| `align` | `default`, `left`, `center`, `right` | |
| `heading_font` | font-catalogue key with the `heading` role (`api/fonts/catalog.py`) | T-62. Optional; absent or `null` = the site's heading font (Site style, then template). Errors: `unknown font`, `must be a font key`. System stacks (`system-sans`, …) are allowed and load no files. |
| `body_font` | font-catalogue key with the `body` role | T-62. Same rules; a display face fails with `<Name> is a heading-only font`. |

Stored form is normalized by `validate_doc`: dependent fields are dropped first, then defaults; if
nothing is left (or `section: null`) the key is removed. A section that sets only a font is kept. The
fonts render as `b-section--hf-{key}` / `b-section--bf-{key}` classes on the wrapper (never inline
`style`); the published site and the draft preview load the chosen fonts (`@font-face` in `style.css`).
Inside nested sections the innermost heading font wins. Docs without `section` are unchanged
(`SCHEMA_VERSION` stays `1`). Unknown keys fail with `unknown prop`; errors use the usual
`content[i].props.section.<field>` path.

**POST** — Blog posts, updates.

```
PK: TENANT#acme
SK: SITE#{site_id}#POST#{id}
---
id: string             # UUID
slug: string           # URL slug
title: string
body: string
status: string         # DRAFT | PUBLISHED
published_at: string   # (optional) ISO8601
created_at: string
updated_at: string
```

**EVENT** — Events, shows, tour dates.

```
PK: TENANT#acme
SK: SITE#{site_id}#EVENT#{id}
---
id: string             # UUID
title: string
event_date: string    # ISO8601 date
venue: string         # (optional)
location: string     # (optional)
status: string        # DRAFT | PUBLISHED
published_at: string  # (optional)
created_at: string
updated_at: string
```

**MEDIA** — Media gallery items (references to S3 objects in 9host-media).

```
PK: TENANT#acme
SK: SITE#{site_id}#MEDIA#{id}
---
id: string             # UUID
s3_key: string         # {tenant}/{site}/{filename} in 9host-media
caption: string        # (optional)
sort_order: number     # (optional) for ordering
status: string         # DRAFT | PUBLISHED
published_at: string   # (optional)
created_at: string
updated_at: string
```

**Access:** Query PK=`TENANT#{slug}`, SK begins_with `SITE#{id}#PAGE`, `SITE#{id}#POST`, etc.

---

## Access Patterns

| Pattern                         | Operation | Key Condition                          |
|---------------------------------|-----------|----------------------------------------|
| Get tenant                      | GetItem   | PK=`TENANT#{slug}`, SK=`TENANT`        |
| Get user profile in tenant      | GetItem   | PK=`TENANT#{slug}`, SK=`USER#{sub}#PROFILE` |
| Get site in tenant              | GetItem   | PK=`TENANT#{slug}`, SK=`SITE#{id}`     |
| List users in tenant            | Query     | PK=`TENANT#{slug}`, SK begins_with `USER#` |
| List sites in tenant            | Query     | PK=`TENANT#{slug}`, SK begins_with `SITE#` |
| List domains in tenant          | Query     | PK=`TENANT#{slug}`, SK begins_with `DOMAIN#` |
| List tenants for user (by sub)  | Query GSI | GSI1PK=`USER#{sub}`, SK begins_with `TENANT#` |
| Get user permissions            | GetItem   | PK=`TENANT#{slug}`, SK=`USER#{sub}#PERMISSIONS` |
| List templates (platform)       | Query     | PK=`TENANT#_platform`, SK begins_with `TEMPLATE#` |
| List all users (superadmin)     | Query GSI | GSI3PK=`ENTITY#USER` |
| Get tenant user (non-Cognito)   | GetItem   | PK=`TENANT#{slug}`, SK=`TUSER#{username}` |
| List tenant users (non-Cognito) | Query     | PK=`TENANT#{slug}`, SK begins_with `TUSER#` |
| Get custom role                | GetItem   | PK=`TENANT#{slug}`, SK=`ROLE#{name}` |
| List custom roles              | Query     | PK=`TENANT#{slug}`, SK begins_with `ROLE#` |
| Check site slug taken globally | Query GSI | GSI4PK=`SLUG#{slug}` (bySiteSlug) |
| List site content (pages, posts, etc.) | Query | PK=`TENANT#{slug}`, SK begins_with `SITE#{id}#` |

---

## GSIs

### GSI1: byUser (user → tenants)

**Purpose:** "Which tenants does this Cognito user belong to?" (tenant switcher, auth checks)

| Attribute | Key Type | Example                |
|-----------|----------|------------------------|
| gsi1pk    | Partition| `USER#{sub}`           |
| gsi1sk    | Sort     | `TENANT#{slug}#PROFILE`|

**Projection:** ALL

**Query:** `gsi1pk = USER#{sub}` → returns all tenant memberships for user.

### GSI2: byDomain (domain → tenant/site)

**Purpose:** "Which tenant/site does `example.com` map to?" (routing, SSL)

| Attribute | Key Type | Example           |
|-----------|----------|-------------------|
| gsi2pk    | Partition| `DOMAIN#{domain}` |
| gsi2sk    | Sort     | `TENANT#{slug}`   |

**Projection:** ALL

**Query:** `gsi2pk = DOMAIN#example.com` → returns tenant + site for custom domain.

### GSI3: byEntity (all users across tenants)

**Purpose:** "List all users across all tenants" (superadmin global user list)

| Attribute | Key Type | Example |
|-----------|----------|---------|
| gsi3pk    | Partition| `ENTITY#USER` |
| gsi3sk    | Sort     | `TENANT#{slug}#USER#{sub}` or `TENANT#{slug}#TUSER#{username}` |

**Projection:** ALL

**Query:** `gsi3pk = ENTITY#USER` → returns all Cognito and non-Cognito users. USER# items use `gsi3sk = TENANT#{slug}#USER#{sub}`; TUSER# items use `gsi3sk = TENANT#{slug}#TUSER#{username}`.

### GSI4: bySiteSlug (Task 1.76)

**Purpose:** "Is this site slug taken globally?" (global site uniqueness, reserve tenant slugs from site slugs)

| Attribute | Key Type | Example           |
|-----------|----------|-------------------|
| gsi4pk    | Partition| `SLUG#{site_slug}`|
| gsi4sk    | Sort     | `SITE#{id}`       |

**Projection:** ALL

**Query:** `gsi4pk = SLUG#my-site` → returns site(s) with that slug. Tenant slugs are reserved from site slugs: creating a tenant with slug `my-site` is rejected if a site already uses it.

---

## Migration from Orangewhip

| Orangewhip (single-tenant) | 9host (multi-tenant)                    |
|----------------------------|----------------------------------------|
| `USER#{sub}`               | `TENANT#{slug}` (partition for all)    |
| `PROFILE`                  | `USER#{sub}#PROFILE` (SK)              |
| Single band                | Multiple tenants via slug              |
| Cognito groups             | Cognito + tenant membership (role)     |

---

## Lambda Context

Middleware extracts `tenant_slug` from:

- Subdomain: `{tenant}.echo9.net` → `tenant`
- Header: `X-Tenant-Slug` (for API calls)
- Path: `/{tenant}/...` (fallback)

Injected into Lambda event: `event.tenant_slug`.
