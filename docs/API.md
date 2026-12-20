# 9host API

API Gateway HTTP API — routes require `Authorization: Bearer <token>` (Cognito or custom JWT) unless noted.

## Endpoints

Checked against the route table in `api/handler.py` on `develop` `68c49f0` (12 Dec 2026). Field shapes are in [SCHEMA.md](SCHEMA.md); this file covers requests, responses and errors. Errors are JSON `{"error": "<message>"}`; validation errors on the ADR-0004 fields add `"path"` (for example `{"error": "unknown field", "path": "header.bogus"}`). On a `400` nothing is written.

Every `/api/admin/tenants/{slug}/{sites|domains|users|tusers|roles}/…` route runs the matching tenant handler below as an impersonating superadmin (effective role admin). Each request with `X-Impersonate-Tenant`, or under `/api/admin/tenants/{slug}/`, is written to the CloudWatch audit log (SEC-18).

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | /api/health | No | Health check |
| POST | /api/auth/site-login | No | Non-Cognito tenant user login. Body: username, password, site (tenant_slug). Returns token. Lockout: see "Security behaviour". |
| GET | /api/tenants | Yes | List tenants for authenticated user |
| POST | /api/tenants | Yes | Create tenant (self-serve). Body: slug, name?. Tier FREE. Cognito only. At most 5 per user (SEC-11). |
| GET | /api/validate-slug | Yes | `?slug=` availability check for site slugs |
| GET | /api/tenant | Yes | Tenant metadata (requires X-Tenant-Slug or subdomain). Includes `resolved_features`, `tier_defaults` and `required_tier` (JIN-168), `storage_used_bytes`, and `limits` / `usage` (JIN-265); see below. |
| PUT | /api/tenant | Yes | Update tenant (owner transfer etc.) |
| PATCH | /api/tenant | Yes | Self-serve module toggles (SEC-07 rules below). Response: `module_overrides`, `resolved_features`, `tier_defaults`, `required_tier`. |
| GET | /api/tenant/analytics | Yes | Analytics placeholder (Pro+ tier) |
| GET, POST | /api/tenant/sites | Yes | List / create sites. Create is capped per tier (SEC-11). |
| GET, PUT, DELETE | /api/tenant/sites/{id} | Yes | Get / update / delete a site |
| GET | /api/tenant/sites/{id}/preview | Yes | Merge site + template for preview (`?template=`) |
| POST | /api/tenant/sites/{id}/chrome-preview | Yes | Render unsaved header/footer/nav (T-43, T-48) |
| POST | /api/tenant/sites/{id}/template-update | Yes | Pin the site to its template's published version (takes effect on next publish) |
| POST | /api/tenant/sites/{id}/upload-url | Yes | Presigned media upload (URL lives 600 s). Body: `content_length` (> 0), `filename`. Quota: SEC-09; reservation rows: JIN-297. |
| POST | /api/tenant/sites/{id}/publish | Yes | Publish live |
| POST | /api/tenant/sites/{id}/rollback | Yes | Roll back to a published version |
| GET | /api/tenant/sites/{id}/draft-token | Yes | Draft preview token (bound to the site's host, SEC-12) |
| POST | /api/tenant/sites/{id}/draft-publish | Yes | Compile the draft preview |
| GET, POST | /api/tenant/sites/{id}/{pages\|posts\|events\|media} | Yes | List / create content |
| GET, PUT, DELETE | /api/tenant/sites/{id}/{pages\|posts\|events\|media}/{key} | Yes | Get / update / delete one item (pages are keyed by path) |
| GET | /api/tenant/sites/{id}/media/{id}/url | Yes | Media URL |
| GET, POST | /api/tenant/domains | Yes | List / add domains (`custom_domains`: every tier while billing is off, Pro+ with billing on). Add is capped per tier (JIN-168). |
| GET, DELETE | /api/tenant/domains/{domain} | Yes | Get / remove a domain |
| POST | /api/tenant/domains/{domain}/activate | Yes | Re-check TXT proof and Cloudflare status now (SEC-05) |
| GET | /api/tenant/users | Yes | List Cognito users (admin/manager) |
| GET, PUT | /api/tenant/users/{sub}/permissions | Yes | Get/put user permissions |
| GET, POST | /api/tenant/tusers | Yes | List / create non-Cognito users. Password 8–72 (SEC-31). |
| PUT, DELETE | /api/tenant/tusers/{username} | Yes | Update / delete a non-Cognito user (SEC-03, SEC-04) |
| GET, POST | /api/tenant/roles | Yes | List / create custom roles (built-in admin/manager only) |
| PUT, DELETE | /api/tenant/roles/{name} | Yes | Update / delete a custom role (delete fails if users are assigned) |
| GET | /api/templates | Yes | List templates (tier-filtered) |
| GET | /api/templates/{slug}/css | No | Canvas CSS for the editor (`?version=N`, T-47) |
| POST | /api/tenant/billing/checkout | Yes | Stripe Checkout Session (admin/manager). Redirect allowlist: SEC-23. |
| POST | /api/tenant/billing/portal | Yes | Stripe Customer Portal session (admin/manager) |
| POST | /api/webhooks/stripe | No | Stripe webhook (signature-verified; SEC-22) |
| GET | /api/admin/users | Yes | All users (superadmin) |
| GET | /api/admin/stats | Yes | Platform counts (superadmin) |
| GET | /api/admin/edge-kvs | Yes | CloudFront KVS host mappings, `__` keys hidden (superadmin) |
| GET, POST | /api/admin/tenants | Yes | List / create tenants (superadmin). Create: slug, name, tier; `409` on a lost race (SEC-15). |
| GET, PATCH, DELETE | /api/admin/tenants/{slug} | Yes | Get / update tier, name, module_overrides / delete + cascade (superadmin). GET and PATCH include `tier_defaults_by_tier` (`{TIER: {key: bool}}`, JIN-168). |
| GET, PUT | /api/admin/tenants/{slug}/settings | Yes | Tenant settings (superadmin). Body: tier?, name?, module_overrides?, owner_sub? |
| any | /api/admin/tenants/{slug}/{sites\|domains\|users\|tusers\|roles}/… | Yes | The tenant routes above, for any tenant (superadmin) |
| GET, POST | /api/admin/templates | Yes | List heads / create a head (no versions yet) (superadmin) |
| GET, PUT, DELETE | /api/admin/templates/{slug} | Yes | Head + versions summary / update metadata or `deprecated` / delete (`409` while any site uses it) |
| GET | /api/admin/templates/{slug}/versions/{n} | Yes | One immutable version |
| POST | /api/admin/templates/{slug}/versions | Yes | Create version `V{latest+1}` (tokens, allowed_blocks, page_presets, header, footer) |
| POST | /api/admin/templates/{slug}/publish | Yes | Set `published_version` to an existing version |
| POST | /api/admin/templates/{slug}/preview | Yes | Compile a sample site → `{html}` (no S3 write) |
| POST | /api/admin/templates/{slug}/upgrade-sites | Yes | Pin every site on `{slug}` below `vN` to `vN` |

**No fonts or patterns endpoint.** Fonts are static files: the editor loads them from the SPA at `/fonts/v1/{file}` (synced from `frontend/dist/fonts/` by CI), and published sites and drafts load them from `/media/{tenant}/_fonts/v1/{file}`, copied there by publish and draft-publish. Section patterns and page layouts are JSON bundled in the SPA (`frontend/src/patterns/`); inserting one saves the page through the normal page `PUT`, and its sample images go through `upload-url` + media `POST` like any upload.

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

A successful page, post, event or media write (POST, PUT, DELETE under `/api/tenant/sites/{id}/…`) also bumps the site's `updated_at`, at most once per 60s per site (JIN-264), so it can lag the last edit by up to a minute.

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
  - Validation errors return `400 {"error": "<message>", "path": "style.<key>"}`. Example messages: `unknown field`, `must be a #rgb or #rrggbb colour`, `unknown font`, `Bebas Neue is a heading-only font`, `must be one of …`. Nothing is written.
- **Legacy branding on a styled site**
  - A successful `style` write removes the legacy colour/font keys from `branding` and keeps `logo_s3_key`.
  - While the site has `style`, a non-empty `branding.primary_color` or `branding.font_family` returns `400 {"error": "This site uses Site style; edit colours and fonts there.", "path": "branding.primary_color"}`. This includes a request that sends `style` too.
  - A logo-only `branding` save still works.
- **Size limit:** site settings (`style`, `header`, `footer` and `nav`) larger than 32 KB return `400 {"error": "Site settings larger than 32 KB", "path": ""}`.

`PUT` also accepts `header` and `footer` (T-43, ADR-0004 §3). Both are **sparse per-site overrides**:
an object replaces the stored object, an omitted key leaves it alone, and `null` removes it (the site
then inherits from its template version). Only the keys you send are stored. Admin/manager only.

- Fields, enums, defaults and limits: [SCHEMA.md "Header and footer config"](SCHEMA.md#header-and-footer-config-t-43-adr-0004-3). `nav_style` is not accepted on a site.
- Errors: `400 {"error", "path"}`, for example `{"error": "unknown field", "path": "header.bogus"}`.
  `style`, `header`, `footer` and `nav` together must stay under 32 KB
  (`{"error": "Site settings larger than 32 KB", "path": ""}`). Nothing is written on a 400.
- `GET /api/tenant/sites/{id}` returns `header`/`footer`/`nav` when they are set. The list endpoint does not.

`PUT` also accepts `nav`, the site menu (T-48, ADR-0004 §4). An object replaces the stored menu, an omitted
key leaves it alone, and `null` removes it (back to the auto-nav). Admin/manager only. Shape and limits
(12 top-level items, 8 children, 60 total, 16 KB): [SCHEMA.md](SCHEMA.md#site) `nav`.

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

**GET /api/templates/{slug}/css[?version=N]** — Public CSS for the editor canvas (no auth). It contains the
template CSS, block CSS and every shared CSS module, including the `chrome` module, so the canvas can show any
layout. This endpoint is not byte-identical to published `style.css`.
- A data-only template (no renderer of its own) is served with its head's `base_renderer` CSS.
- `?version=N` (T-47) adds that platform version's token CSS, as a site pinned to it compiles it. `N` must be
  1–4 ASCII digits and between 1 and 9999, else `400 {"error": "version must be a positive integer.", "path": "version"}`
  (T-59a fixed a `500` on `²`). An unknown version is `404 {"error": "Template version not found."}`; an unknown
  template `404 {"error": "Template not found."}`.
- `Content-Type: text/css; charset=utf-8`, `Cache-Control: public, max-age=300`. Other methods get `405`.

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

**Requirements:** Cognito auth, tenant membership (X-Tenant-Slug or subdomain), and the resolved `custom_domains` feature: every tier while billing is off (JIN-168), Pro, Business or VIP with billing on, or a module override. An impersonating superadmin skips this check. Domain write routes also honour a custom role's `domains` permission (T-23). Row shape: SCHEMA.md "Custom Domain".

**403 (tier):** `{"error": "Custom Domains requires Pro, Business, or VIP tier.", "tier": "FREE", "upgrade_required": true}` (billing on only).

**403 (switched off):** the tier grants it but `module_overrides.custom_domains` is `false`: `{"error": "Custom Domains is switched off for this tenant. Turn it on in Modules.", "tier": "<TIER>", "upgrade_required": false}`. A superadmin `false` override is not a durable kill switch: the tenant can switch the module back on (`PATCH /api/tenant`) whenever the tier default grants it. For custom-domain abuse, remove the tenant's domains instead.

**Ownership proof first (SEC-05).** Nothing reaches Cloudflare or the KVS until the tenant proves ownership with a TXT record.

- **`POST /api/tenant/domains`**, body `{"domain", "site_id", "include_www"?}`.
  - **`include_www` (JIN-272)** says whether `www.{domain}` is served too. Each served host is one Cloudflare for SaaS custom hostname, so a domain without www uses one hostname instead of two. Absent or `null` means `true`, so older clients keep apex + www; the SPA always sends it. Any value other than a JSON boolean (`1`, `"true"`) is `400 {"error": "include_www must be true or false."}`.
  - A leading `www.` is stripped and **forces www on**, even with `include_www: false`: `www.example.com` is stored as the `example.com` row with `www`.
  - `201 {"domain": {...}, "message": ...}`. No Cloudflare call is made. With www the message is `"Add TXT _9host-verify.{domain} = {token}, then point {domain} and www.{domain} at proxy.echonin9.com (ALIAS/ANAME for the apex, CNAME for www)."`; without it, `"... then point {domain} at proxy.echonin9.com (ALIAS/ANAME for an apex, CNAME for a subdomain)."`. Without www, `www.{domain}` does not load; the tenant should not point it at the proxy.
  - `409 {"error": "Domain already exists for this tenant."}`.
  - **Domain cap (JIN-168, billing on or off):** FREE 3, PRO 10, BUSINESS 50, VIP unlimited, counting every domain row of the tenant, pending and active. Over the cap: `403 {"error": "{Tier} tier allows {cap} custom domains.", "upgrade_required": true}`. Deleting a domain frees a slot.
  - `409 {"error": "Domain is already in use by another site."}` when another tenant has a **verified or ACTIVE** row for the apex or its `www`. Unverified claims don't block the real owner.
- **Before the proof**, a domain response has `status: "PENDING_VALIDATION"`, `www_domain` and `www_status: "PENDING_VALIDATION"` (only on rows with www), and `validation_records[0] = {"type": "TXT", "name": "_9host-verify.{domain}", "value": "<token>", "purpose": "ownership"}` (the same list is in `acm_validation_records` for older clients).
- **When the proof is checked:** `POST /api/tenant/domains/{domain}/activate` always checks; `GET` list and `GET` one check pending rows at most every 30 s per row. A DNS error counts as "not yet".
- **After the proof**, a Cloudflare custom hostname is created for the domain, and one for `www` on rows with www. `validation_records` then lists Cloudflare's records (domain first, then `www`), and `cf_hostname_id`, `cf_status`, `ssl_status` and `verification_errors` appear when set. The row becomes `ACTIVE` when the apex is active and its KVS mapping was written; `www` is tracked in `www_status` and mapped on publish once active.
- **`activate` responses:** `200 {domain, validation_records, acm_validation_records, message}`. While pending the message is `"Add the _9host-verify TXT record, then point {d} and www.{d} at proxy.echonin9.com (ALIAS/ANAME for the apex, CNAME for www). SSL is issued automatically once verified."` (without www: `"... then point {d} at proxy.echonin9.com (ALIAS/ANAME for an apex, CNAME for a subdomain). ..."`), then `"Domain is active."`. When the domain and its `www` (if any) are already active: `400 {"error": "Domain already ACTIVE. No activation needed."}`.
- **`POST /api/tenant/domains/{domain}/www` (JIN-272)** adds `www.{domain}` to a row created without it, in place (same auth, feature gate and `domains` write permission as the other write routes). It first checks that no other tenant has a verified or ACTIVE row for `www.{domain}` (`409 {"error": "Domain is already in use by another site."}`), then sets `www`, clears any stale `www_*` fields and runs the same status check as `activate`: once ownership is verified it registers `www.{domain}` with Cloudflare, and maps it in the KVS when active. `200 {"domain": {...}, "message": "Point www.{domain} at proxy.echonin9.com (CNAME). SSL is issued automatically once verified."}`. `400` if the row already has www, `404` for an unknown domain, Cloudflare errors as for `activate` (the `www` flag stays set, so the next status poll retries). Removing www in place is not supported; remove and re-add the domain.
- **`DELETE /api/tenant/domains/{domain}`** removes the Cloudflare hostnames and KVS keys first. If any removal fails the row is kept and the response is `502 {"error": "Could not remove the domain's routing. Try again.", "code": "cloudflare_upstream_error"}` (SEC-21). Other Cloudflare errors use `{"error", "code": "cloudflare_<kind>"}` with kinds `upstream_error`, `duplicate`, `not_found`, `not_configured`. Success: `204`.
- Live sites map the domain in the KVS, and `www.{domain}` (rows with www) once `www_status` is `ACTIVE`, only while the tenant has `custom_domains` (SEC-07).

## Security behaviour (SEC-03 … SEC-31, 15–19 Nov 2026)

These are already live on the shared API and edge (they merged to `develop` before the T-40 build). Status and hashes: `TASKS.md`. Stored fields: SCHEMA.md.

**Auth and accounts**
- **Site-login lockout (SEC-31):** 5 failed `POST /api/auth/site-login` attempts lock the TUSER for 15 minutes: `429 {"error": "Too many failed attempts. Try again later."}`. The lock is checked before the password, so a correct password also gets `429` while locked. There is no `Retry-After` header. A bad password is still `401 {"error": "Invalid site or credentials."}`. A successful login or an admin password reset clears the counter.
- **Equal-time misses (SEC-16):** an unknown tenant or user runs bcrypt against a dummy hash and returns the same `401`.
- **TUSER passwords (SEC-31):** 8–72 characters (72 in UTF-8 bytes). `POST /api/tenant/tusers` → `400 {"error": "password is required and must be 8-72 characters."}`; `PUT` → `400 {"error": "password must be 8-72 characters."}`.
- **Token revocation (SEC-04):** site-login JWTs carry `tv` (the row's `token_version`) and must have `exp`, `iat` and `username`. The role comes from the TUSER row on every request, so a deleted user, a demotion or a password reset (which rotates `token_version`) takes effect at once: `403 {"error": "Forbidden. Tenant user is locked to their tenant."}`.
- **Custom roles (SEC-03):** a caller with a custom role may only edit or delete `member` TUSERs (a TUSER may still update their own account): `403 {"error": "Custom roles may only manage: member."}`.
- **Cognito client (SEC-17):** an access token whose `client_id` isn't the app client (`COGNITO_CLIENT_ID`) is treated as unauthenticated (`401`).
- **Impersonation audit (SEC-18):** CloudWatch line `audit: {"event": "superadmin_impersonation", "sub", "tenant", "method", "path", "request_id"}`. No response change.

**Limits**
- **API throttling (SEC-06):** API Gateway `$default` stage, 100 requests/s with a burst of 200, **shared by every caller**. Over the limit API Gateway itself returns `429`. Per-client limits are deferred (F-8, JIN-127).
- **Per-client limits (ADR-0005, JIN-127; staging first):** `stage.echo9.net/api/*` goes through CloudFront and a WAF web ACL to a separate API (`9host-api-edge`, its own 100/200 throttle). Per IP, per 5 minutes: 20 requests to `/api/auth/site-login*`; 300 `/api/*` requests without an `Authorization` header; 300 requests to an anonymous route (`/api/auth/`, `/api/templates/`, `/api/health`, `/api/webhooks/`) whatever headers are sent; 3000 `/api/*` requests overall. While a rule is in Block, the WAF answers `429 {"error": "Too many requests. Try again in a few minutes."}` with `Retry-After: 300` (rules start in Count). The Lambda checks `X-9host-Origin-Verify` (`API_ORIGIN_VERIFY`: `log` for now, no response change). Break-glass: `docs/runbooks/api-waf-break-glass.md`.
- **Storage quota (SEC-09):** `upload-url` reserves the declared `content_length` against the tier quota (FREE 100 MB, PRO 1 GB, BUSINESS 5 GB, VIP 20 GB): `413 {"error": "Storage quota reached ({quota} MB). Delete media to free space."}`. The presigned POST then only accepts up to that `content_length`. The per-file limit is unchanged (10 MB): `400 {"error": "File too large. Max … per upload."}`. Deleting media frees its bytes.
- **Upload reservations (JIN-297):** the presigned POST expires after **600 s**. Each `upload-url` writes an upload reservation row with the counter (one transaction), and the counter is later settled to what actually landed: media `POST` charges the object's real size, media `DELETE` releases exactly what the key is charged, and a sweep settles abandoned and short uploads 5 min after expiry (again 24 h after expiry, for late landers). **Within about 15 min of the upload** (the 600 s URL lifetime plus 5 min) neither media `POST`, media `DELETE` nor a site delete lowers the charge, because the URL could still be replayed (JIN-311): deleting media (or its site) that soon after uploading it frees the quota at the next sweep, not immediately. Media `DELETE` releases nothing if the S3 delete fails (the object stays and stays counted). Before answering `413`, `upload-url` sweeps the tenant's due reservations and retries once. New errors: `400 {"error": "content_length must be positive."}`; `409 {"error": "Site delete in progress."}` while the site is being deleted; `503 {"error": "Storage is busy. Try again."}` if the counter write keeps conflicting (never a 413). The stored filename is cut to 200 characters (the extension is kept).
- **Busy storage (JIN-313):** any route behind the request context (tenant, site, content, admin) answers `503 {"error": "Storage is busy. Try again."}` with `Retry-After: 1` when a DynamoDB write keeps losing to concurrent transactions (`StorageBusyError`, after 4 attempts), instead of `500`. The Stripe webhook keeps its `500` so Stripe redelivers.
- **Media create/delete (JIN-297):** `POST .../media` answers `409 {"error": "Media for this s3_key already exists."}` for a second row on the same key, and `500` (not `404`) when S3 HEAD fails with anything but 404. `POST` / `DELETE .../media` answer `409 {"error": "Site delete in progress."}` during a site delete.
- **Creation caps (SEC-11):** self-serve `POST /api/tenants`: at most 5 tenants where you are admin, `403 {"error": "You can create at most 5 tenants."}`. `POST /api/tenant/sites`: FREE 3, PRO 10, BUSINESS 50, VIP unlimited, `403 {"error": "{Tier} tier allows {cap} sites.", "upgrade_required": true}`.
- **Conditional tenant create (SEC-15):** a lost race on the same slug is `409 {"error": "Tenant already exists: {slug}"}` (self-serve and superadmin).

**Tenants, modules, billing**
- **Module toggles (SEC-07):** `PATCH /api/tenant` merges into `module_overrides`. Turning a module off stores `false`; turning it on removes the key, so the tier decides. A module the tier lacks: `403 {"error": "Cannot enable {k} on {tier} tier. Upgrade required.", "feature": k, "tier": tier, "upgrade_required": true}`. Superadmin grants (`true`) are kept.
- **Gallery page follows `media_gallery` (SEC-08, JIN-168):** `gallery/index.html`, its menu link and its sitemap entry are compiled only when the site has media **and** the tenant's resolved `media_gallery` feature. While billing is off every tier has it (JIN-168); with billing on it is PRO and above, or an override. A site whose tenant lacks it (billing on below PRO, or switched off) loses its gallery page on its **next** publish. Media uploads stay available on every tier.
- **Tier defaults (JIN-168):** `GET /api/tenant` and the `PATCH /api/tenant` response include `tier_defaults` (`{key: bool}` for every module key: what the tier grants with no override) and `required_tier` (`{key: "FREE"|"PRO"|"BUSINESS"}`), both computed by `tier_config` with the billing rule applied. While billing is off, `required_tier` is `"FREE"` for `custom_domains` and `media_gallery`. `resolved_features` is unchanged: the override if set, else the tier default.
- **Reservation sweep on `GET /api/tenant` (JIN-297):** before answering, `GET /api/tenant` settles up to 10 due upload reservations within about 1 s (best effort: it stops at the first row that fails or times out, uses 2 s timeouts, 2 attempts for its idempotent DynamoDB calls and one for the counter adjust and S3 (JIN-313), and a failure is logged and never changes the response), so `usage.storage_bytes` reflects what actually landed.
- **Plan limits and usage (JIN-265):** `GET /api/tenant` (not PATCH) also returns
  `"limits": {"max_sites", "max_domains", "storage_quota_bytes"}` from `tier_config` (`max_sites` / `max_domains` / `storage_quota_bytes` for the tier; `null` = unlimited; a missing or unknown tier gets FREE's caps; the same with billing on or off) and
  `"usage": {"sites", "domains", "storage_bytes"}`. `sites` and `domains` are counted server-side exactly as the create caps count them (all site rows; pending + active domain rows), so they are right even when the domains API is 403 for the tenant. `storage_bytes` equals `storage_used_bytes` (which stays). Counts can exceed the limits after a downgrade. Example (FREE): `"limits": {"max_sites": 3, "max_domains": 3, "storage_quota_bytes": 104857600}`, `"usage": {"sites": 2, "domains": 1, "storage_bytes": 125829120}`.
- **Stripe webhook (SEC-22):** updates never recreate a deleted tenant, and a subscription event older than the last applied one (`stripe_event_created`) is skipped. Both still answer `200 {"received": true}`.
- **Billing redirects (SEC-23):** `success_url`/`cancel_url`/`return_url` must be `https://app.{domain}` or `https://stage.{domain}`: `400 {"error": "success_url and cancel_url must be on the 9host app."}` / `400 {"error": "return_url must be on the 9host app."}`.

**Deletes**
- **Stop on routing failure (SEC-21):** domain, site and tenant deletes stop at the first Cloudflare or KVS error (`502`, see Domains) instead of leaving a live mapping behind.
- **Media with its owner (SEC-28):** deleting a site or tenant also deletes its `9host-media` objects. A site delete also lowers the tenant's `storage_used_bytes`: by what each upload-reserved key is charged (JIN-297) and by the listed size of the other objects it removed (JIN-288), so `usage.storage_bytes` drops with it, after the objects are deleted (JIN-311). Keys uploaded in the last 15 min or so are released at the next sweep instead, which also removes any upload that lands after the delete, with no extra release.
- **Site delete lease (JIN-297):** a site delete holds a 45 s lease; a second `DELETE` meanwhile answers `409 {"error": "Site delete already in progress."}`. The lease is released when the request ends, so after a Cloudflare error a retry works at once. JIN-313: after a failure once media deletion has started (an S3 error, or a later step), the lease is kept until it expires, so a retry answers `409` for up to 45 s.
- **Media delete during a site delete (JIN-313):** media `DELETE` of an object with no upload reservation (older than about a day) answers `409 {"error": "Site delete in progress."}` if a site delete takes the lease (or finishes) while it runs, and `503 {"error": "Storage is busy. Try again."}` on a persistent write conflict; in both cases nothing was deleted.

**Content**
- **Legacy RichText (SEC-19):** RichText HTML is sanitized on save, legacy-wrapped bodies included; a page `body` `PUT` re-wraps the sanitized body into `doc`. No response shape change.

**Edge (sites distribution, SEC-12)** — not API responses, but they change what a browser gets:
- `/site/{tenant}/{site_id}/…` is served only on a host that the KVS maps to exactly that tenant and site. On any other host: `404` (`text/plain`, `Not Found`, `cache-control: no-store`).
- `/media/{tenant}/…` on a site host is served only when `{tenant}` is the host's tenant; otherwise `404`. So is any path with `..`, an unmapped host or a malformed mapping. (The admin apps' own `/media/*` is unchanged.)
- Draft-preview tokens carry `host = {site_slug}.{domain}`; `/preview` with a token for another host is `403 Invalid token`. Drafts open only on the site's own `*.echo9.net` host, not on custom domains.

**Response headers (SEC-26, then JIN-135 CSP)** — set by CloudFront response-headers policies (`infra/cloudfront.tf`):
- Apps (`app.echo9.net`, `stage.echo9.net`): HSTS (1 year), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, and CSP.
- Sites, `/preview` and landing: `nosniff`, `Referrer-Policy` and CSP (no HSTS on sites, because the same responses reach custom domains).
- `/media/*`: `nosniff`, `Referrer-Policy` and a fixed sandbox CSP.
- **CSP modes today:** sites, `/preview`, landing and `stage.echo9.net` **enforce**; `app.echo9.net` is **Report-Only** until PR-D (#72). Break-glass: `docs/runbooks/csp-break-glass.md`. Check with `scripts/check_csp_headers.sh pr-c` (`docs/BATCH_JOBS.md`).
