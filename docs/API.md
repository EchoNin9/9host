# 9host API

API Gateway HTTP API — routes require `Authorization: Bearer <token>` (Cognito or custom JWT) unless noted.

## Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | /api/health | No | Health check |
| POST | /api/auth/site-login | No | Non-Cognito tenant user login. Body: username, password, site (tenant_slug). Returns token. |
| GET | /api/tenants | Yes | List tenants for authenticated user |
| POST | /api/tenants | Yes | Create tenant (self-serve). Body: slug, name?. Tier FREE. Cognito only. |
| GET | /api/tenant | Yes | Tenant metadata (requires X-Tenant-Slug or subdomain) |
| GET | /api/tenant/analytics | Yes | Analytics placeholder (Pro+ tier; requires X-Tenant-Slug or subdomain) |
| GET | /api/tenant/sites | Yes | List sites (requires X-Tenant-Slug or subdomain) |
| POST | /api/tenant/sites | Yes | Create site |
| GET | /api/tenant/sites/{id} | Yes | Get site |
| PUT | /api/tenant/sites/{id} | Yes | Update site |
| DELETE | /api/tenant/sites/{id} | Yes | Delete site |
| GET | /api/tenant/domains | Yes | List domains (Pro+; requires X-Tenant-Slug or subdomain) |
| POST | /api/tenant/domains | Yes | Add domain |
| GET | /api/tenant/domains/{domain} | Yes | Get domain |
| DELETE | /api/tenant/domains/{domain} | Yes | Remove domain |
| GET | /api/tenant/users | Yes | List Cognito users (admin/manager) |
| GET | /api/tenant/users/{sub}/permissions | Yes | Get/put user permissions |
| GET | /api/tenant/tusers | Yes | List non-Cognito tenant users (admin/manager) |
| POST | /api/tenant/tusers | Yes | Create non-Cognito user. Body: username, password, display_name, role. |
| PUT | /api/tenant/tusers/{username} | Yes | Update non-Cognito user |
| DELETE | /api/tenant/tusers/{username} | Yes | Delete non-Cognito user |
| GET | /api/tenant/roles | Yes | List custom roles (admin/manager) |
| POST | /api/tenant/roles | Yes | Create custom role. Body: name, permissions. |
| PUT | /api/tenant/roles/{name} | Yes | Update custom role permissions |
| DELETE | /api/tenant/roles/{name} | Yes | Delete custom role (fail if users assigned) |
| GET | /api/templates | Yes | List templates (tier-filtered; requires X-Tenant-Slug or subdomain) |
| POST | /api/tenant/billing/checkout | Yes | Create Stripe Checkout Session for subscription (admin/manager) |
| POST | /api/tenant/billing/portal | Yes | Create Stripe Customer Portal session (admin/manager) |
| POST | /api/webhooks/stripe | No | Stripe webhook (signature-verified) |
| GET | /api/admin/tenants | Yes | List all tenants (superadmin) |
| GET | /api/admin/tenants/{slug} | Yes | Get tenant (superadmin) |
| PATCH | /api/admin/tenants/{slug} | Yes | Update tenant tier/name/module_overrides (superadmin) |
| GET | /api/admin/templates | Yes | List all templates (superadmin) |
| POST | /api/admin/tenants | Yes | Create tenant (superadmin). Body: slug, name, tier. |
| DELETE | /api/admin/tenants/{slug} | Yes | Delete tenant + cascade (superadmin) |
| GET | /api/admin/tenants/{slug}/domains | Yes | List domains (superadmin) |
| POST | /api/admin/tenants/{slug}/domains | Yes | Add domain (superadmin). Body: domain, site_id. |
| DELETE | /api/admin/tenants/{slug}/domains/{domain} | Yes | Remove domain (superadmin) |
| GET | /api/admin/tenants/{slug}/sites | Yes | List sites (superadmin) |
| POST | /api/admin/tenants/{slug}/sites | Yes | Create site (superadmin). Body: name, slug?, template_id? |
| GET | /api/admin/tenants/{slug}/sites/{id} | Yes | Get site (superadmin) |
| PUT | /api/admin/tenants/{slug}/sites/{id} | Yes | Update site (superadmin) |
| DELETE | /api/admin/tenants/{slug}/sites/{id} | Yes | Delete site (superadmin) |
| GET | /api/admin/tenants/{slug}/users | Yes | List users (superadmin) |
| POST | /api/admin/tenants/{slug}/users | Yes | Add user (superadmin). Body: sub, role?, email?, name? |
| PUT | /api/admin/tenants/{slug}/users/{sub} | Yes | Update user role/email/name (superadmin) |
| DELETE | /api/admin/tenants/{slug}/users/{sub} | Yes | Remove user (superadmin) |
| GET | /api/admin/tenants/{slug}/users/{sub}/permissions | Yes | Get user permissions (superadmin) |
| PUT | /api/admin/tenants/{slug}/users/{sub}/permissions | Yes | Update user permissions (superadmin) |
| PUT | /api/admin/tenants/{slug}/settings | Yes | Update tenant settings (superadmin). Body: tier?, name?, module_overrides?, owner_sub? |
| GET | /api/admin/templates | Yes | List all templates (superadmin) |
| POST | /api/admin/templates | Yes | Create template (superadmin) |
| GET | /api/admin/templates/{slug} | Yes | Get template (superadmin) |
| PUT | /api/admin/templates/{slug} | Yes | Update template (superadmin) |
| DELETE | /api/admin/templates/{slug} | Yes | Delete template (superadmin) |

## GET /api/tenant/analytics

**Requirements:** Cognito auth, tenant membership, tenant tier Pro or Business.

**Request:** Call from tenant subdomain (e.g. `acme.echo9.net`) or with `X-Tenant-Slug: acme`.

**Response (200):**
```json
{
  "period": "last_30_days",
  "page_views_over_time": [{"date": "2025-02-08", "count": 120}, ...],
  "total_page_views": 4500,
  "unique_visitors": 420,
  "top_pages": [{"path": "/", "views": 1250}, ...],
  "placeholder": true
}
```

**403 (Pro required):** `{"error": "Advanced Analytics requires Pro or Business tier.", "tier": "FREE", "upgrade_required": true}`

## Sites API (/api/tenant/sites)

**Requirements:** Cognito auth, tenant membership (X-Tenant-Slug or subdomain).

**GET /api/tenant/sites** — List sites. Response: `{"sites": [{"id", "name", "slug", "status", "created_at", "updated_at"}, ...]}`

**POST /api/tenant/sites** — Create site. Body: `{"name": "My Site", "slug": "my-site", "status": "draft"}`. slug optional (auto from name). status: draft | published.

**GET /api/tenant/sites/{id}** — Get site. Response: `{"site": {...}}`. Single-site responses (GET and PUT) include the raw `style` when it is set. The list endpoint does not.

Single-site responses (GET, POST, PUT, `template-update`) also carry two read-only fields resolved from the site's template. Both are left out of list responses. A client that sends either one on POST or PUT is ignored, and neither is stored on the site.

- **`base_renderer` (T-46b)**: the Python renderer the site compiles with (`musician-band`, …), resolved as publish does: the tenant fork row first, then the platform template, deprecated, data-only and above-tier templates included. Left out when the site has no template.
- **`allowed_blocks` (T-52b)**: the block types the page editor offers, `{"<BlockType>": true | "<TIER>"}`, copied from the template version the site is pinned to (`template_version`; an unpinned legacy site reads `V0001`). The head is resolved like `base_renderer`, and the version row is the platform version. The allowlist is explicit, the same as in the admin template API: a version with an empty or missing `allowed_blocks` gives `{}` (no blocks), never the whole catalog. `null` when the site has no template, its template head is missing, or the pinned version does not exist. The editor then falls back to the 12 v1 blocks. Tier values are passed through and not enforced here, and page-doc saves do not check this list yet.

**PUT /api/tenant/sites/{id}** — Update site. Body: `{"name", "slug", "status", "template_id", "editor", "branding", "style"}` (all optional).

- **`style` (T-41, ADR-0004 §1)**
  - An object replaces the whole stored style. Fields are described in `docs/SCHEMA.md`.
  - `null` removes it, and the site returns to legacy branding.
  - Omitting `style` leaves it unchanged.
  - Values are normalized: colours become lower-case `#rrggbb`. Empty values and enum defaults (`radius: default`, `spacing: default`, `button: solid`) are dropped.
  - Validation errors return `400 {"error": "<message>", "path": "style.<key>"}`. Example messages: `unknown field`, `must be a #rgb or #rrggbb colour`, `unknown font`, `font cannot be used for body text`, `must be one of …`. Nothing is written.
- **Legacy branding on a styled site**
  - A successful `style` write removes the legacy colour/font keys from `branding` and keeps `logo_s3_key`.
  - While the site has `style`, a non-empty `branding.primary_color` or `branding.font_family` returns `400 {"error": "This site uses Site style; edit colours and fonts there.", "path": "branding.primary_color"}`. This includes a request that sends `style` too.
  - A logo-only `branding` save still works.
- **Size limit:** site settings (`style`, `header`, `footer` and `nav`) larger than 32 KB return `400 {"error": "Site settings larger than 32 KB", "path": ""}`.

`PUT` also accepts `header` and `footer` (T-43, ADR-0004 §3). Both are **sparse per-site overrides**:
an object replaces the stored object, an omitted key leaves it alone, and `null` removes it (the site
then inherits from its template version). Only the keys you send are stored. Admin/manager only.

- `header`: `layout` (`classic|centered|minimal|split`), `sticky`, `show_logo`, `show_title` (booleans;
  `show_logo` and `show_title` cannot both be false). `nav_style` is not accepted on a site.
- `footer`: `layout` (`simple|columns|social`), `text` (≤500), `links` (≤20 `{label, link}`), `columns`
  (≤4 `{heading, links}` with ≤8 links each), `social` (≤12 `{network, url}`, each network at most
  once), `show_copyright` (boolean). `network` is one of facebook, instagram, x, threads, bluesky,
  mastodon, linkedin, youtube, tiktok, github, spotify, soundcloud, bandcamp, email. `url` must be
  `https://` (`mailto:` for email) and pass the external-link rules, so `javascript:`, `data:` and URLs
  without a scheme are rejected. External links to the site's own host are stored as internal links.
- Errors: `400 {"error", "path"}`, for example `{"error": "unknown field", "path": "header.bogus"}`.
  `style`, `header`, `footer` and `nav` together must stay under 32 KB
  (`{"error": "Site settings larger than 32 KB", "path": ""}`). Nothing is written on a 400.
- `GET /api/tenant/sites/{id}` returns `header`/`footer`/`nav` when they are set. The list endpoint does not.

`PUT` also accepts `nav`, the site menu (T-48, ADR-0004 §4). An object replaces the stored menu, an omitted
key leaves it alone, and `null` removes it (back to the auto-nav). Admin/manager only. Shape and rules:
`docs/SCHEMA.md` (`nav`).

- `{"auto_add"?: bool (default true), "items": [...]}`. Item: `{"label"?, "link", "hidden"?}` or a group
  `{"label", "children": [...], "hidden"?}`; children are link items.
- Limits: 12 top-level items, 8 children per group, 60 items in total, labels 1–60 characters, 16 KB.
- Rejected with `400 {"error", "path"}` and nothing written: unknown keys including a client `id`
  (`unknown field`), `children` on a child (`only one dropdown level`), a group with a `link`, a missing
  label on a `post`/`external` link or group, control characters in a label or link, and external URLs that
  are not `http(s)://` or `mailto:` (so `javascript:`, `data:` and scheme-less URLs fail). Paths look like
  `nav.items[2].children[0].link.url`.
- External links to the site's own host are stored as internal links, as for the footer.
- A menu link to a page that is later deleted is not an error: it is skipped when the site renders.

`PUT` also accepts `page_order` and `home_page`, the page manager (T-56). Admin/manager only. For each one,
a value replaces the stored one, an omitted key leaves it alone, and `null` removes it. Both are returned by
`GET /api/tenant/sites/{id}` when set. The list endpoint does not return them. Shape: `docs/SCHEMA.md`
(`page_order`, `home_page`).

- `page_order`: a list of stored page paths (`_home` included), each at most once, at most 500. Listed pages
  come first in that order, and the others follow in path order, so new pages appear last. The order drives
  the automatic menu (`nav_links()` and chrome v2), `auto_add`, the index page list and the sitemap. It
  doesn't change a custom `nav`'s listed items. Errors: `400 {"error", "path"}` with `must be a list`,
  `more than 500 items`, `must be a string`, `unknown page` or `listed twice`, for example
  `{"error": "unknown page", "path": "page_order[1]"}`.
- `home_page`: the stored path of the page served at `/`. No page is renamed: the page also stays at
  `/{path}/`, and that copy carries `<link rel="canonical" href="https://{slug}.{domain}/">`. `home` links
  (`/`) reach it. `"_home"` clears the pointer, because `_home` is home by
  default on blocks sites. Errors: `400` with `path: "home_page"` and `unknown page` or `must be a string`.
  Live output uses the pointer only once that page is published. Until then `/` stays as it was, and draft
  preview already shows the new home.
- **Demoted `_home`:** on a blocks site, the first time another page is home, the `_home` page gets a
  `public_path` derived from its title. That happens on whichever write gets there first: a `PUT` setting
  `home_page`, a `PUT` switching the site to `editor: "blocks"` with a stored `home_page`, a page `POST`
  creating `_home`, or a template apply seeding a `_home` preset. Seeding also skips any preset whose path
  equals a demoted `_home`'s `public_path`. The slug is
  unique against the site's other page paths (`-2`, `-3`… on a clash), avoids reserved paths, and is never
  recomputed. The page is then served at `/{public_path}/`, `page` links with that path resolve to it, and
  `POST .../pages` refuses that path with `409`. Its stored key stays `_home`, so `page_order` and
  `home_page` refer to it as `_home`.
- No page `path` ever changes, so `nav` and `footer` links need no rewrite (ADR-0004 §4).
- Deleting a page removes it from `page_order` and clears `home_page` if it was the home page.

**POST /api/tenant/sites/{id}/chrome-preview** — Render unsaved header/footer settings for the editor
canvas. Body: `{"header"?, "footer"?, "nav"?}`. Validation, limits and roles are the same as `PUT`. A key
left out uses the saved value, and `null` means inherit (for `nav`: the auto-nav). Response:
`{"header_html", "footer_html", "nav": [{"label", "href", "source", "resolved", "hidden", "children"}]}`.
`nav[]` starts with the listed items in request order, index-aligned with `nav.items` and each item's
`children` (`source: "listed"`, hidden and broken ones included: `resolved: false` and `href: ""` for a
link that doesn't resolve, such as a deleted page). A group has `href: ""` and is `resolved` when any child
is. The `auto_add` entries follow (`source: "auto"`). Nothing is stored. Also served as
`POST /api/admin/tenants/{slug}/sites/{id}/chrome-preview` for superadmins. Errors: `401`, `403`
(member), `404` (unknown site), `400` as above.

**GET /api/templates/{slug}/css** — Public CSS for the editor canvas. It contains the template CSS, block
CSS and every shared CSS module, including the `chrome` module, so the canvas can show any layout.
This endpoint is not byte-identical to published `style.css`.

**DELETE /api/tenant/sites/{id}** — Delete site. 204 No Content.

**PUT /api/tenant/sites/{id}/pages/{path}** — Update a page. Body: `{"title", "body", "status", "doc", "seo", "if_updated_at"}` (all optional). Response: `{"page": {...}}` with a new `updated_at`.

- **`doc`**: the block document (ADR-0003), validated by `validate_doc`. Every block accepts the common
  `section` prop (shape: `docs/SCHEMA.md`). Since T-62 it also takes `heading_font` and `body_font`:
  font-catalogue keys with the `heading` / `body` role, `null` or absent for the site default. Errors:
  `400 {"error", "path"}`, for example `{"error": "unknown font", "path": "content[0].props.section.heading_font"}`
  or `{"error": "Bebas Neue is a heading-only font", "path": "content[0].props.section.body_font"}`.
  Publishing copies the fonts the published docs use to the tenant's font prefix; a draft preview does the
  same for the draft docs.
- **`seo` (T-56)**, also accepted by `POST .../pages`: `{"title"?, "description"?, "image"?: {"media_id"}, "noindex"?}`.
  An object replaces the stored `seo`. `null`, or an object with nothing set, removes it. An omitted key
  leaves it alone. Title and description are single-line: spaces are collapsed and control characters are
  rejected. Limits: title 70 characters, description 200 characters. `image` must be one of the site's
  media ids, never a URL. `noindex: false` and empty strings are not stored. Errors:
  `400 {"error", "path"}`, for example `{"error": "longer than 70 characters", "path": "seo.title"}`,
  `{"error": "unknown media", "path": "seo.image.media_id"}`, `{"error": "unknown field", "path": "seo.keywords"}`.
  Nothing is written on a 400.
- Page responses (`GET`, list, `POST`, `PUT`) include `seo` and a demoted `_home`'s `public_path` only when
  they are set.
- Published output: a page with `seo` gets `<title>` (the SEO title, else `Title — Site`), `meta description`,
  `robots noindex`, Open Graph (`og:type`, `og:site_name`, `og:url`, `og:title`, `og:description`, `og:image`)
  and Twitter card tags. Every value is escaped. URLs are absolute on `https://{site slug}.{domain}`, the
  sitemap's origin, in draft and live alike. `noindex` pages are left out of `sitemap.xml`. A page without
  `seo` keeps exactly the head it had before.

- **`if_updated_at` (T-55b)** is the page's `updated_at` as the client last saw it. It makes the save conditional, so two editors (or two tabs autosaving) can't silently overwrite each other.
  - Absent, `null` or `""`: no check. The save is last-write-wins, as before.
  - Equal to the stored `updated_at`: the save goes ahead.
  - Different: nothing is written. The response is `409 {"error": "Page was changed elsewhere.", "code": "conflict", "page": {...}}`, where `page` is the page as stored now (same shape as `GET`). Reload or merge it, then retry with its `updated_at`.
  - Not a string: `400 {"error": "if_updated_at must be a string."}`.
  - The check is atomic: the store writes with a DynamoDB condition on `updated_at`, so a save that loses a race also gets the 409. If the page was deleted in the meantime, the response is `404`.
  - `if_updated_at` is never stored. Pages only: posts, events and media ignore it.

## Domains API (/api/tenant/domains)

**Requirements:** Cognito auth, tenant membership, tenant tier Pro or Business (X-Tenant-Slug or subdomain).

**GET /api/tenant/domains** — List domains. Response: `{"domains": [{"domain", "site_id", "status", "created_at", "updated_at"}, ...]}`

**POST /api/tenant/domains** — Add domain. Body: `{"domain": "example.com", "site_id": "uuid", "status": "pending"}`. domain and site_id required. status: pending | verified.

**GET /api/tenant/domains/{domain}** — Get domain. Response: `{"domain": {...}}`

**DELETE /api/tenant/domains/{domain}** — Remove domain. 204 No Content.

**403 (Pro required):** `{"error": "Custom Domains requires Pro or Business tier.", "tier": "FREE", "upgrade_required": true}`
