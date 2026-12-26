# 9host DynamoDB Single-Table Schema

> **Table:** `9host-main`  
> **Rule:** Every item MUST have a Partition Key starting with `TENANT#`.  
> **Reference:** Orangewhip used `USER#{sub}` + `PROFILE`; 9host extends with tenant prefix.
>
> **This file is the single home for field shapes and their validation limits** (checked against `develop` `68c49f0`, 12 Dec 2026). Other docs link here instead of restating them: endpoints and error responses are in [API.md](API.md), how to author tokens, blocks, fonts and patterns is in [TEMPLATES.md](TEMPLATES.md), terms are in [GLOSSARY.md](../GLOSSARY.md).

**Customization fields (ADR-0004), where they are below:**

| Field | Stored on | Section |
|---|---|---|
| `style` | site | [Site → `style`](#site) |
| `header`, `footer` | site (sparse), template version (dense) | [Header and footer config](#header-and-footer-config-t-43-adr-0004-3) |
| `nav` | site | [Site → `nav`](#site) |
| `page_order`, `home_page` | site | [Site → `page_order` / `home_page`](#site) |
| `seo`, `public_path` | page | [Content Entities → PAGE](#content-entities-task-193) |
| `doc`, block `section` props and section fonts | page | [Block docs](#block-docs-adr-0003-adr-0004-5) |
| `tokens`, `tokens_schema: 2`, `allowed_blocks`, `page_presets` | template version | [Site Template](#site-template-task-130133-t-32a-t-47) |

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
| Site Template (head) | `TENANT#_platform` | `TEMPLATE#{slug}`   | Platform site templates (Task 1.30, T-32a) |
| Site Template version | `TENANT#_platform` | `TEMPLATE#{slug}#V#{nnnn}` | Immutable template version, e.g. `#V#0005` (T-32a) |
| Tenant User (non-Cognito) | `TENANT#{slug}`  | `TUSER#{username}`   | DB-authenticated tenant user (Task 1.42) |
| Custom Role | `TENANT#{slug}`  | `ROLE#{name}`   | Tenant-defined role with permissions (Task 1.43) |
| Upload Reservation | `TENANT#{slug}`  | `UPLOADRES#{s3_key}`   | One per issued upload URL; settles the storage counter (JIN-297) |
| Site Publish Lease | `TENANT#{slug}`  | `SITELEASE#{id}#publish` | Per-site publish/rollback lease (JIN-520): `site_id`, `publishing_until`, `publish_token`. No GSI keys, no TTL; deleted with the site |
| Deleted User | `TENANT#_platform` | `DELETED_USER#{sub}` | Marker written when a superadmin deletes a Cognito user (JIN-269): `sub`, `deleted_at`, `deleted_by`, `was_superadmin`, `memberships` (snapshot of the removed rows), `owned_tenants`, `purge_at`. Refuses the deleted user's still-valid token. Expires by TTL (JIN-315). |

**Slug rules:** Lowercase, alphanumeric + hyphen. Example: `acme-corp`, `my-band`.

**TTL (JIN-315):** DynamoDB TTL is on attribute `purge_at` (epoch seconds). Only Deleted User rows set it, to write time + 21 days. TTL has no hard bound (AWS: "typically within a few days" of expiry), so 21 days leaves 9 days of slack for the policy's "within 30 days of the closure". Do not set `purge_at` on any other row, and never TTL `expires_at`: upload reservations still read it after it passes. Runbook: [runbooks/account-closure.md](runbooks/account-closure.md).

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
storage_used_bytes: N  # (optional) Task 1.88. Bytes in 9host-media. SEC-09: reserved atomically when an
                       #   upload URL is issued (conditional ADD, capped at the tier quota). JIN-297: a key with an
                       #   Upload Reservation row counts exactly that row's charged_bytes, settled by media create,
                       #   media delete, site delete and the sweep; keys with no row are released by size on media
                       #   delete and, per delete batch, on site delete (JIN-288). Never below 0, and no write ever
                       #   creates this row (conditional on attribute_exists(pk)). Older drift: reconcile script
stripe_customer_id: S      # (optional) Stripe customer ID (Task 3.1)
stripe_subscription_id: S # (optional) Active subscription ID
stripe_event_created: N   # (optional) SEC-22. Stripe `event.created` of the last applied subscription event;
                          #   older events are skipped
gsi3pk / gsi3sk: S     # ENTITY#TENANT / TENANT#{slug} (T-17, byEntity)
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
SK: SITE_META#site-uuid    (read path; mirrored to the legacy SK SITE#site-uuid on every write)
---
gsi4pk: string        # SLUG#{site_slug} — for bySiteSlug GSI (Task 1.76). Legacy SITE# row only.
gsi4sk: string        # SITE#{id} — for bySiteSlug GSI
name: string
slug: string           # URL path segment, e.g. "my-site"
status: string         # draft | published
editor: string         # (optional) "blocks" | "richtext". Absent reads as "richtext"; new sites get "blocks" (T-31f)
template_id: string    # (optional) Task 1.32. Template slug used to create site.
template_version: N    # (optional) T-32a pin to TEMPLATE#{template_id}#V#{n}. Absent reads as 1. New sites
                       #   get the template's published_version
published_version: N   # (optional) last published S3 version (published/v{N}/)
published_at: string   # (optional) ISO8601
header: map            # (optional) T-43 sparse override: layout|sticky|show_logo|show_title (only keys set)
footer: map            # (optional) T-43 sparse override: layout|text|links|columns|social|show_copyright
nav: map               # (optional) T-48 site menu {auto_add, items[]} (ADR-0004 §4) — see below
page_order: list       # (optional) T-56 stored page paths, in page-manager order — see below
home_page: string      # (optional) T-56 stored path of the page served at / — see below
branding: map          # (optional) logo_s3_key; legacy primary_color / font_family (see style)
style: map             # (optional) T-41 site style (ADR-0004 §1.1), strings only — see below
deleting_until: N      # (optional) JIN-297 site delete lease: epoch seconds, now + 45. Never in API responses
delete_token: string   # (optional) JIN-297 lease owner (uuid4); the lease is released only by its owner
created_at: string
updated_at: string
```

**Site delete lease (JIN-297).** `DELETE /api/tenant/sites/{id}` sets `deleting_until` / `delete_token` with
one conditional `UpdateItem` on `SITE_META#{id}` (on `SITE#{id}` for a legacy-only site) when the row exists and
has no unexpired lease, and removes both in `finally`, conditional on its token, except after a failure once
media deletion has started: then the lease is kept until it expires (JIN-313). 45 s is above the 30 s Lambda
timeout and below the 60 s UI undo window. While it is held a second site delete, `upload-url` and media
POST/DELETE return `409`; the upload reservation transaction also checks it atomically. It is advisory:
`put_site` and other site writers ignore it. The serializer allow-list (`_site_to_response`) and the publish
output never carry these fields.

The site rows no longer carry `publishing_until` / `publish_token` (JIN-520): JIN-507 put the publish lease
there. `put_site` (and the lazy `SITE_META#` backfills) strip both attributes from what they write once
`publishing_until <= now`, so an expired legacy copy is scrubbed on the next write and never restored. For one
release a copy still live at write time is kept (JIN-520 compat): it may belong to a previous-release publish
still writing to S3, whose own lease check only gates its prune. Re-writing it never extends it past its own
`publishing_until`. The acquire reads a live legacy copy as held (below).

**Site publish lease (JIN-507, JIN-520).** Publish and rollback (API and `republish_all_sites.py --apply`) hold a
per-site lease on its own item, for 120 s, above the 30 s Lambda timeout. A second publish or rollback meanwhile
returns `409`; an expired lease is taken over; a missing site is `404`. The storage layer re-checks the token
(strongly consistent read) just before it prunes `published/current/` and skips the prune if it was lost. It is on
its own item because `put_site` rewrites the whole site row from an earlier read: with the lease on the row, a
concurrent settings save or page delete could drop a live lease (the prune is then superseded) or restore a stale
one (a spurious `409` for up to 120 s). Separate from the delete lease on purpose: uploads and media writes check
only `deleting_until`.

- **Acquire** is one `TransactWriteItems`: (a) a ConditionCheck that `SITE_META#{id}` exists with no live
  `publishing_until`; (b) a ConditionCheck that `SITE#{id}` has no live `publishing_until` (passes when the row is
  absent); (c) a Put of the lease item, conditional on `attribute_not_exists(pk) OR publishing_until <= :now`.
  (a)'s lease half and (b) are the one-release mixed-version compatibility read of JIN-507's on-row lease, marked
  `JIN-520 compat: remove after one release` in `tenant_store.py`. Cancellation: (a) failed → a consistent re-read
  (`SITE_META#` present: a live legacy lease, `409`; a legacy-only site: `get_site` backfills `SITE_META#` and the
  acquire is retried once; else `404`), whatever the others say; else (b) or (c) failed → `409`. A
  `TransactionConflict` (upload-url's reserve holds `SITE_META#`) is retried with a fresh `ClientRequestToken`.
- **Check** (`holds_site_publish_lease`): a strongly consistent get of the lease item; held iff its
  `publish_token` is ours. **Release:** `DeleteItem` conditional on `publish_token = :tok` (a mismatch is a no-op).
- **Cleanup:** `delete_site_cascade` deletes the lease item last (after `SITE_META#`, so no acquire can recreate
  it); the tenant delete cascade removes the whole partition. Nothing else expires it: the table TTL is
  `purge_at` only, so an expired item stays until the next acquire overwrites it or the site is deleted.

```
PK: TENANT#tenant-slug
SK: SITELEASE#site-uuid#publish    (JIN-520; not under SITE#: no site or content prefix query matches it)
---
site_id: string
publishing_until: N    # epoch seconds, now + 120. Expired (<= now) is free to take over
publish_token: string  # lease owner (uuid4); released only by its owner. Never in API responses
```

**Site rows.** Site metadata lives on `SITE_META#{id}` and is mirrored to the legacy `SITE#{id}` row (Bug #3,
expand-contract). `update_site` sets changed fields on both rows atomically. **SEC-14:** only a site row may
carry `gsi4pk`/`gsi4sk`, and a `bySiteSlug` hit counts only when `gsi4sk` is exactly `SITE#{id}` (no further
`#`). Child rows (`SITE#{id}#PAGE#…`, `#POST#…`) that older backfill runs indexed are ignored; removing their
keys is a manual cleanup (`docs/BATCH_JOBS.md`, `backfill_gsi4_sites.py --cleanup-child-rows`).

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
| `heading_font` | A font catalogue key with the `heading` role (`api/fonts/catalog.py`, catalogue `v1`, 27 families). |
| `body_font` | A catalogue key with the `body` role. Display faces are heading-only. |
| `radius` | `none` \| `sm` \| `md` \| `lg`. The default value `default` is never stored. |
| `spacing` | `compact` \| `normal` \| `relaxed`. The default value `default` is never stored. |
| `button` | `outline` \| `pill` \| `soft`. The default value `solid` is never stored. |

- Keys and enums are defined in `api/templates/site_style.py` (`STYLE_KEYS`, `ENUMS`) and validated by `api/site_style.py` `validate_style`. An unknown key fails with `unknown field`; a display face as `body_font` fails with `<Name> is a heading-only font`; a non-string fails with `must be a font key`, an unknown key with `unknown font`.
- Rendered values: `radius` none/sm/md/lg = `0`/`4px`/`8px`/`16px`; `spacing` compact/normal/relaxed = `0.75rem`/`1rem`/`1.375rem`.
- **Size:** `style`, `header`, `footer` and `nav` together are at most 32 KB of compact JSON (`MAX_SITE_SETTINGS_BYTES`).
- **Precedence**, lowest to highest: renderer defaults → template tokens (blocks sites) → site `style`.
- **Legacy `branding` colours and font** (`primary_color`, `secondary_color`, `background_color`, `text_color`, `font_family`) apply only while `style` is absent. They are removed from `branding` on every `style` write.
- **`logo_s3_key`** stays in `branding`.
- **Tier gating:** `style` is dropped from the publish snapshot when the `branding` module is off.
- **`bg` / `text` output:** besides `--brand-bg` / `--brand-text`, the style sets `--template-bg` and `--template-text` to the effective colours, plus the derived `--template-surface`, `--template-border`, `--template-muted` and `--template-heading`. Then it adds the renderer's `palette_css()`, which re-points the frozen template's colour literals to those variables (ADR-0004 §1.2). Each renderer documents what it re-points and what it keeps. `tests/test_palette_css.py` enforces this audit.

### Header and footer config (T-43, ADR-0004 §3)

Validated by `api/site_chrome.py`. The same field set is stored two ways:
- **Site** `header` / `footer`: a **sparse** override. Only the keys sent are stored; `null` keys are dropped.
- **Template version** `header` / `footer`: **dense**. Every field is resolved against the defaults below. The deprecated `nav_style` (`default` | `centered` | `minimal`) is accepted on a version write as an alias for `layout` (`classic` | `centered` | `minimal`) when `layout` is absent, and is never stored. A site does not accept `nav_style`.

A site's effective config is built key by key: defaults, then its pinned version, then the site's sparse override. The exception is `footer.social` (below). The version's header/footer reach the publish snapshot for `editor=blocks` sites only.

**`header`**

| Field | Values | Default |
|---|---|---|
| `layout` | `classic` \| `centered` \| `minimal` \| `split` | `classic` |
| `sticky` | boolean | `false` |
| `show_logo` | boolean | `true` |
| `show_title` | boolean | `true` |

`show_logo` and `show_title` can't both be `false` (`header.show_title: logo or title must be shown`).

**`footer`**

| Field | Values | Default |
|---|---|---|
| `layout` | `simple` \| `columns` \| `social` | `simple` |
| `text` | string, at most 500 characters | `""` |
| `links` | at most 20 `{label, link}`; `label` at most 100 characters; `link` is the block `link` shape (see `nav` above) | `[]` |
| `columns` | at most 4 `{heading, links}`; `heading` at most 60 characters; at most 8 links each | `[]` |
| `social` | at most 12 `{network, url}`, each network at most once | `[]` |
| `show_copyright` | boolean | `true` |

- `network` is one of `facebook`, `instagram`, `x`, `threads`, `bluesky`, `mastodon`, `linkedin`, `youtube`, `tiktok`, `github`, `spotify`, `soundcloud`, `bandcamp`, `email`.
- `url` is at most 2048 characters and must start with `https://` (`mailto:` for `email`) and pass the external-link rules, so `javascript:`, `data:` and scheme-less URLs fail (`must be a valid https:// URL`).
- External links to the site's own host are stored as internal links.
- **`social` is site-only (JIN-499).** A site's effective `social` is its own list, else `[]`; it never inherits the pinned version's list. A template version's `footer.social` is sample data for the superadmin template preview only (shown as the sample site's own) and never renders on a tenant site. It still counts for the chrome v2 trigger below.
- Unknown keys fail with `unknown field`. Errors use paths like `footer.columns[1].links[0].label`.
- **Chrome v2 trigger:** a site renders the v2 header/footer markup only when it has `header`, `footer` or `nav`, or (blocks sites) when its pinned version's raw header/footer has a post-T-43 key (`layout`, `sticky`, `show_title`, `columns`, `social`, `show_copyright`). Otherwise it renders the legacy markup, byte-identical. Stored chrome that no longer validates renders as if absent.
- `style`, `header`, `footer` and `nav` together are at most 32 KB.

### Site Template (Task 1.30–1.33, T-32a, T-47)

Platform templates live under `TENANT#_platform` (to satisfy the PK rule) as a **head** row plus immutable **version** rows. The five templates are `business-generic`, `musician-band`, `personal-resume`, `personal-tech`, `professional-services`; each has a Python renderer in `api/templates/` (module names use underscores). Seeded and migrated by `scripts/seed_templates.py` (`docs/BATCH_JOBS.md`).

**Head:**

```
PK: TENANT#_platform
SK: TEMPLATE#musician-band
---
slug: string             # lowercase alnum + hyphen, at most 64
name: string
description: string
tier_required: string    # FREE | PRO | BUSINESS — minimum tier to select it
base_renderer: string    # Python renderer slug. Seeded heads use their own slug; an admin-created head defaults
                         #   to business-generic (a data-only template borrows another template's renderer)
latest_version: N        # highest version written
published_version: N     # version new sites are pinned to; 0 = unpublished (can't be selected)
deprecated: bool         # can't be newly selected; sites already on it keep working
components: map          # legacy (pre-T-32a); only returned by GET /api/templates, not used to compile
created_at / updated_at: string
```

**Version** (written by `POST /api/admin/templates/{slug}/versions`, never edited afterwards):

```
PK: TENANT#_platform
SK: TEMPLATE#musician-band#V#0005
---
schema: 1                # TEMPLATE_SCHEMA
tokens_schema: 2         # every version written from T-47 on (ADR-0004 §1.5)
tokens: map              # see below
allowed_blocks: map      # {BlockType: true | "<TIER>"}; a list in the request means all true. Tier values are
                         #   stored, not enforced (T-34). Absent in the request = the whole catalogue
page_presets: map        # {path: doc JSON string}; at most 20; path is `_home` or a valid page slug that is not
                         #   reserved and not blog/posts/events/gallery; each doc passes validate_doc
header: map              # dense, see "Header and footer config"
footer: map              # dense
```

**`tokens` (`api/template_schema.py` `validate_tokens`).** All optional; empty values are dropped; unknown keys fail with `tokens.<key>: unknown token`.

| Token | Value (validation) | `tokens_schema` |
|---|---|---|
| `primary`, `secondary`, `bg`, `text` | `#` + 3–8 hex digits | 1 and 2 |
| `heading_font`, `body_font` | schema 2: a font catalogue key with the matching role; schema 1: free-text font stack | 1 and 2 |
| `radius`, `spacing` | a length: 1–2 digits, optional 1–2 decimals, `px` or `rem` (e.g. `8px`, `1.25rem`) | 1 and 2 |
| `accent`, `muted`, `on_primary` | colour, as above | 2 only (`accent` T-47; `muted`, `on_primary` T-60b) |

The CSS variable each token sets (`--template-*`), the seeded values and the contrast releases are in [TEMPLATES.md](TEMPLATES.md) §3–§4.

- **`tokens_schema: 2`** is the marker that switches on the new token behaviour: catalogue font keys, `accent`/`muted`/`on_primary`, and each renderer's `tokens_v2_css()` rules (`api/templates/tokens_v2.py`). A version without it (the seeded `V0001`s) compiles exactly as before. `validate_version` never writes schema 1 again.
- Token CSS is emitted on blocks sites only. A site uses the tokens of the version it is pinned to (`template_version`).
- How to author a template version: [TEMPLATES.md](TEMPLATES.md).

**Access:** `GET /api/templates` returns the tenant-tier-filtered list. Superadmin CRUD and versioning via `/api/admin/templates` ([API.md](API.md)).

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

Custom domains go through Cloudflare for SaaS (T-07); the ACM fields from Task 1.99 are legacy. SEC-05 stores one row per **apex** (a leading `www.` is stripped) and, when the row has `www`, tracks `www.{apex}` on the same row. www is optional since JIN-272: each served host is one Cloudflare for SaaS custom hostname.

```
PK: TENANT#acme
SK: DOMAIN#example.com
gsi2pk: DOMAIN#example.com   gsi2sk: TENANT#acme   (byDomain)
gsi3pk: ENTITY#DOMAIN        (byEntity, T-17)
---
site_id: string             # site id the domain serves
status: string              # PENDING_VALIDATION | ACTIVE (older rows may still say pending | verified)
verify_token: string        # SEC-05: random hex; the tenant publishes TXT _9host-verify.{apex} = verify_token
ownership_verified: bool    # SEC-05: true once the TXT matched (legacy ACTIVE rows were grandfathered to true).
                            #   Only verified or ACTIVE rows count as "in use" for another tenant's claim
www: bool                   # www.{apex} is served too. JIN-272: set from include_www on create (default true
                            #   when the client omits it; forced true for a www. input) or by POST .../www.
                            #   Rows created before SEC-05 have no flag and stay apex-only. No migration
cf_hostname_id: string      # Cloudflare custom hostname for the apex (created only after the TXT proof)
cf_status, ssl_status: string
validation_records: string  # JSON list of Cloudflare validation records for the apex
verification_errors: ...    # Cloudflare's verification errors, if any
www_cf_hostname_id, www_status, www_ssl_status, www_validation_records   # the same for www.{apex} (rows with www)
last_checked_at: string     # last status poll; GETs poll at most every 30 s per row
created_at / updated_at: string
verification_cname_target, verification_txt_record, acm_certificate_arn  # legacy (Task 1.81 / 1.99)
```

The row is `ACTIVE` once the apex is active on Cloudflare and its KVS host mapping was written; on rows with `www`, www is tracked separately and is mapped in the KVS on publish once `www_status` is `ACTIVE`. A row without `www` uses one Cloudflare hostname and one KVS key. Responses: [API.md](API.md) "Domains API".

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
token_version: string  # SEC-04: random hex, set on create and rotated on a password change. Site-login JWTs carry
                       #   it as `tv`; a token whose `tv` doesn't match the row (or whose row is gone) gets no role
failed_logins: N       # SEC-31: failed site logins since the last success (removed on success or admin reset)
locked_until: N        # SEC-31: epoch seconds; set for 15 minutes after the 5th failure. No TTL, no separate row
```

Passwords are 8–72 characters (72 measured in UTF-8 bytes, the bcrypt limit; SEC-31).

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

#### Block docs (ADR-0003, ADR-0004 §5)

A page `doc` (blocks sites) is a compact JSON string, validated and normalized on save by `validate_doc` in `api/blocks/catalog.py`:

- `{"schema": 1, "root"?: {"props"}, "content": [block, …]}`, each block `{"type", "props"}`. `SCHEMA_VERSION` is still `1`: every ADR-0004 addition is optional.
- Limits: at most 200 blocks (`MAX_BLOCKS`), nesting depth 3 (`MAX_DEPTH`, `Columns`), 262144 bytes (`MAX_DOC_BYTES`, 256 KB).
- 24 block types (`BLOCKS`): Banner, ButtonGroup, CallToAction, CardGrid, Columns, Divider, Embed, EventList, FAQ, Features, Gallery, Hero, Image, ImageText, LinkList, LogoRow, PostList, PricingTable, RichText, SocialLinks, Spacer, Stats, Team, Testimonials. Their props and variants are documented in [TEMPLATES.md](TEMPLATES.md).
- Unknown types and props fail. Errors are `{"error", "path"}` with paths like `content[2].props.items[0].title`.
- Rich text (`RichText`, FAQ answers, `ImageText` text) is sanitized on save, legacy-wrapped bodies included (SEC-19).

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

#### Other content entities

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
in_gallery: bool       # (optional, JIN-550) stored only when false: left out of /gallery/ and Gallery
                       #   source=all (still usable by id: LogoRow, Image, ...). Missing = true; setting
                       #   true or null removes the attribute. The publish snapshot carries it only when false.
status: string         # DRAFT | PUBLISHED
published_at: string   # (optional)
created_at: string
updated_at: string
```

**Access:** Query PK=`TENANT#{slug}`, SK begins_with `SITE#{id}#PAGE`, `SITE#{id}#POST`, etc.

### Upload Reservation (JIN-297)

One row per issued upload URL, written in the same transaction as the storage counter reservation
(`TenantStore.reserve_upload`). No GSI attributes. `s3_key` is `{tenant}/{site_id}/{8 hex}-{name}`, so
`UPLOADRES#{tenant}/{site_id}/` is a per-site prefix.

```
PK: TENANT#acme
SK: UPLOADRES#acme/{site_id}/1a2b3c4d-photo.jpg
---
site_id: string        # the site the upload URL was issued for
s3_key: string         # the media object key (also the SK suffix)
reserved_bytes: N      # content_length declared at upload-url
charged_bytes: N       # this key's whole share of storage_used_bytes while the row exists
expires_at: N          # epoch seconds: the presigned POST's expiry (issue time + 600)
created_at: string     # ISO8601
pass1_done: bool       # the sweep's first pass ran
sweep_retry_at: N      # (optional) epoch seconds; the sweep skips the row until then (HEAD error)
adopted: bool          # (optional, JIN-311) written by a media delete for a key that had no row
```

**Invariant.** While the row exists, the key's share of `storage_used_bytes` is exactly `charged_bytes`. Every
non-zero change is one `TransactWriteItems` (JIN-330, `TenantStore.settle_upload_reservation`): the row update
(`charged_bytes = :old` to `:new`; for pass 2 the row delete), conditional on `charged_bytes = :old`, and the
tenant counter change by `new - old` (`ADD` on an existing tenant row; a release subtracts while the counter is
at least `|delta|`, else clamps to 0). Both commit or neither does. A `delta = 0` change and a change for a
deleted tenant are a plain single-item row write (no counter change, no tenant row created). Media create sets
it to the object's size, media delete and site delete to 0;
none of them lowers it while `now <= expires_at + 5 min` (the URL may be replayed; JIN-311): the sweep does.
The sweep (`api/upload_reservations.py`) sets it to the object's current size (0 if absent, or if the site is
gone, after deleting the object): pass 1 from `expires_at + 5 min` (sets `pass1_done`), pass 2 from
`expires_at + 24 h`, which deletes the row (conditional on `charged_bytes`, in the same transaction as its
counter change). Site delete deletes the objects
first, then settles the rows, and keeps them so the sweep deletes late landers. Tenant delete removes them with
the partition.

**Adopted rows (JIN-311).** A media delete of a key with no row (a legacy upload, or a row pass 2 removed) first
writes one with a conditional Put (`attribute_not_exists`), in one transaction with a ConditionCheck that
`SITE_META#{site_id}` exists and holds no active lease (JIN-313; a failed check is `409`, nothing written), before
it claims the MEDIA row or deletes the object: `charged_bytes = reserved_bytes` = the HEAD size,
`expires_at = now - 86400 + 900` (JIN-313; before: `now - 901`), `pass1_done = true`, `adopted = true`, then
settles it to 0. A deleter that
loses the Put takes the row path, so N concurrent deletes of one key release it once. Pass 2 removes the row
15 min later (until then `--apply` skips the tenant as `open_reservations`; reports give `eligible_after`).

**Access:** GetItem PK=`TENANT#{slug}`, SK=`UPLOADRES#{s3_key}` (strongly consistent); Query SK begins_with
`UPLOADRES#` (tenant; strongly consistent in the reconcile, JIN-330) or `UPLOADRES#{tenant}/{site_id}/` (site;
strongly consistent on site delete). Writes: the settle transaction above (row + `TENANT`); `pass1_done = false`
with `sweep_retry_at` removed, conditional on `charged_bytes` (a media delete whose release was busy, JIN-330);
`sweep_retry_at` (best effort). JIN-313: the
request-path sweep queries the tenant prefix with a FilterExpression for due rows
(`(expires_at < :p2 OR (expires_at < :p1 AND (attribute_not_exists(pass1_done) OR pass1_done = :false))) AND
(attribute_not_exists(sweep_retry_at) OR sweep_retry_at <= :now)`, `:p1 = now - 300`, `:p2 = now - 86400`) and a
projection, capped at its row limit or 3 pages.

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
| Check site slug taken globally | Query GSI | GSI4PK=`SLUG#{slug}` (bySiteSlug); only hits with GSI4SK exactly `SITE#{id}` count (SEC-14) |
| Get template version | GetItem | PK=`TENANT#_platform`, SK=`TEMPLATE#{slug}#V#{nnnn}` |
| List template versions | Query | PK=`TENANT#_platform`, SK begins_with `TEMPLATE#{slug}#V#` |
| List site content (pages, posts, etc.) | Query | PK=`TENANT#{slug}`, SK begins_with `SITE#{id}#` |
| Get upload reservation | GetItem (consistent) | PK=`TENANT#{slug}`, SK=`UPLOADRES#{s3_key}` |
| List upload reservations (tenant / site) | Query | PK=`TENANT#{slug}`, SK begins_with `UPLOADRES#` / `UPLOADRES#{slug}/{site_id}/` |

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

**Query:** `gsi4pk = SLUG#my-site` → returns site(s) with that slug. Tenant slugs are reserved from site slugs: creating a tenant with slug `my-site` is rejected if a site already uses it. Since SEC-14 only legacy `SITE#{id}` rows carry these keys; a hit whose `gsi4sk` has a further `#` (a child row from an older backfill) is ignored.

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
