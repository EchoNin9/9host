# 9host — Multi-Tenant Website Hosting Platform

> **Branch strategy:** `main` = prod (app.echo9.net) | `develop` = dev (stage.echo9.net)  
> **Agent roles:** agent1 (backend/infra) | agent2 (frontend/ui) | agent3 (payments)  
> **AWS naming:** All AWS resources MUST use prefix `9host` (e.g. 9host-main, 9host-api, 9host-user-pool, 9host-media)  
> **Agent workflow:** Update task status (TODO → DONE) in this file when completing work.  
> **Parallel work:** See [docs/ORCHESTRATION.md](docs/ORCHESTRATION.md) for branch strategy, tofu state rules, and 3–4 task batches per session. [docs/BATCH_JOBS.md](docs/BATCH_JOBS.md) lists concurrent agent1/agent2 batches.

---

## Active Tasks by Agent

### Agent 1 — Backend / Infra

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 1.0 | Create SSL certificates (ACM for stage/prod) | DONE | Certs validated. GitHub repo vars added. |
| 1.1 | Analyze orangewhip schema (User, Profile) and design Tenant model for DynamoDB | DONE | docs/SCHEMA.md. Tenant, User, Site, Domain entities. |
| 1.2 | Extend DynamoDB single-table: TENANT#{slug}, TENANT#{slug}#USER#{sub}#PROFILE, etc. | DONE | infra/dynamodb.tf. Table 9host-main with pk/sk. |
| 1.3 | Implement middleware: extract `tenant_slug` from URL (e.g. `{tenant}.echo9.net`) and inject into Lambda context | DONE | api/middleware.py, api/handler_example.py. |
| 1.4 | Add GSIs for tenant-scoped queries (byTenant, byTenantEntity, etc.) | DONE | byUser, byDomain in dynamodb.tf. See docs/SCHEMA.md. |
| 1.5 | Set up CI/CD: push to `develop` → stage.echo9.net, merge to `main` → prod.echo9.net | DONE | Workflows pass vars. develop→staging, main→prod. |
| 1.6 | Integrate Roborev post-commit hooks for PR reviews | DONE | `roborev init` — post-commit hook installed, repo registered. |
| 1.7 | OpenTofu remote state: create state bucket + lock table, deploy, configure local + CI/CD | DONE | infra/bootstrap/, scripts/init-backend.sh, docs/BACKEND.md. CI uses backend-config. |
| 1.8 | CloudFront + S3: distribution for stage/prod.echo9.net, S3 origin for frontend build | DONE | 9host-frontend-staging, 9host-frontend-production. OAC, BucketOwnerEnforced. CI: -refresh=false workaround for GetBucketAcl. CNAMEs in CloudNS. |
| 1.9 | Cognito User Pool (9host-user-pool) for auth | DONE | 9host-user-pool, app client 9host-frontend, groups admin/manager/editor/member. |
| 1.10 | API Gateway + Lambda: wire api/ handlers, deploy via CI | DONE | 9host-api. HTTP API + Lambda proxy. /api/health, /api/tenant. |
| 1.11 | Wire CloudNS via API: add provider (ClouDNS/cloudns), auth-id + password vars, echo9.net zone | DONE | infra/cloudns/ standalone config. Credentials in Secrets Manager. manage_records for zone-only mode. docs/CLOUDNS.md. |
| 1.12 | Add required DNS records in CloudNS (OpenTofu): ACM validation CNAMEs, stage/prod CNAMEs → CloudFront | DONE | infra/cloudns/ reads remote state, creates CNAMEs. Use manage_records=false when records exist (provider priority-field import bug). |
| 1.13 | Add echo9.ca for stage/prod: refactor domain→domains list, ACM SANs, CloudFront aliases | DONE | domains = [echo9.net, echo9.ca]. Same S3/CloudFront; 4 hostnames total. |
| 1.14 | Extend CloudNS (1.11–1.12) for echo9.ca zone: CNAMEs for stage/prod, ACM validation | DONE | Zones per domain, ACM validation + stage/prod CNAMEs per zone. |
| 1.15 | Add GET /api/tenants endpoint (user's tenants via GSI byUser, Cognito auth) | DONE | api/tenants_handler.py, auth_helpers.py. Unblocks 2.7. |
| 1.16 | Add GET /api/tenant/analytics placeholder (Pro+ tier, tenant-scoped) | DONE | api/analytics_handler.py. Cognito auth, tenant membership, tier check. Unblocks 2.8. |
| 1.17 | Add Sites API: GET/POST/PUT/DELETE /api/tenant/sites | DONE | api/sites_handler.py. Tenant-scoped CRUD, Cognito auth, tenant membership. Unblocks Sites sidebar UI. |
| 1.18 | Add Domains API: GET/POST/DELETE /api/tenant/domains | DONE | api/domains_handler.py. Pro+ tier, tenant membership, GSI byDomain. Unblocks Domains sidebar UI. |
| 1.19 | Add Stripe webhook route: POST /api/webhooks/stripe | DONE | stripe_webhook_handler.py stub. Unblocks 3.3. |
| 1.20 | Migrate single-user schema to multi-tenant (data migration) | DONE | docs/MIGRATION.md, scripts/migrate_orangewhip_to_9host.py. No-op if no legacy data. |
| 1.21 | Add superadmin Cognito group + auth check | DONE | Cognito group superadmin, auth_helpers.is_superadmin(sub). Platform-level vendor/owner. |
| 1.22 | Add superadmin API routes (list all tenants, get any tenant) | DONE | GET /api/admin/tenants, GET /api/admin/tenants/{slug}. Requires superadmin. |
| 1.23 | Add impersonation (X-Impersonate-Tenant for superadmin) | DONE | Superadmin can set X-Impersonate-Tenant to act as any tenant. Middleware override. |
| 1.24 | Enforce role checks in API (tenantadmin vs tenantuser) | DONE | require_tenant_admin_or_manager in sites/domains. admin/manager for POST/PUT/DELETE. |
| 1.25 | Add module permissions entity + API | DONE | USER#{sub}#PERMISSIONS, GET/PUT /api/tenant/users/{sub}/permissions. |
| 1.26 | Add account owner (owner_sub on tenant) | DONE | owner_sub on tenant, GET /api/tenant returns it. Migration sets first user. |
| 1.27 | Add GET /api/tenant/users (list tenant users) | DONE | users_handler.py, admin/manager only. Unblocks 2.14. |
| 1.28 | Add tenant module_overrides + resolved features in GET /api/tenant | DONE | module_overrides map on tenant. resolved_features in response. |
| 1.29 | Add PATCH /api/admin/tenants/{slug} (superadmin: tier, name, module_overrides) | DONE | Friends & family: set tier without Stripe. Superadmin only. |
| 1.30 | Add site template entity + GET /api/templates (tier-filtered) | DONE | Platform templates. PK=TENANT#_platform, SK=TEMPLATE#{slug}. tier_required per template. |
| 1.31 | Add superadmin templates CRUD: GET/POST/PUT/DELETE /api/admin/templates | DONE | Add/remove templates. Same backend components, different configs. |
| 1.32 | Add template_id to Site, validate on POST /api/tenant/sites | DONE | Site created from template. Check tenant tier >= template.tier_required. |
| 1.33 | Seed templates: musician-band, personal-tech, personal-resume, professional-services, business-generic | DONE | scripts/seed_templates.py. CI runs after tofu apply. |
| 1.34 | Add POST /api/admin/tenants endpoint to create a new tenant | DONE | Superadmin only. Accepts slug (max 60 char), name, tier. Validates slug uniqueness. Creates Tenant, User, and membership records. |
| 1.35 | **FIX: handler.py import shadowing — `patch_tenant_handler` overwritten** | DONE | Import alias `admin_patch_tenant_handler` for admin PATCH route. |
| 1.36 | Superadmin: DELETE /api/admin/tenants/{slug} (delete tenant + cascade) | DONE | Cascade-delete all tenant sub-resources (sites, domains, users, memberships, settings). |
| 1.37 | Superadmin: CRUD /api/admin/tenants/{slug}/domains | DONE | Admin-scoped domain management for any tenant, bypasses membership/tier checks. |
| 1.38 | Superadmin: CRUD /api/admin/tenants/{slug}/sites | DONE | Admin-scoped site management for any tenant, bypasses membership. |
| 1.39 | Superadmin: CRUD /api/admin/tenants/{slug}/users | DONE | Add/remove/role-change users in any tenant. DynamoDB profile + permissions. |
| 1.40 | Superadmin: PUT /api/admin/tenants/{slug}/settings | DONE | Update any tenant settings (module_overrides, owner, etc.) via admin API. |
| 1.41 | CI: add path filters to GHA workflows to skip builds on docs/config-only changes | DONE | Add `paths-ignore` to dev.yml/main.yml for TASKS.md, AGENTS.md, .cursor/**, *.md docs, etc. Avoid unnecessary builds on non-code pushes. |
| 1.42 | Schema: non-Cognito tenant user (TUSER) + GSI3 | DONE | docs/SCHEMA.md, infra/dynamodb.tf, dynamodb_helpers, backfill script. |
| 1.43 | Schema: custom role entity (ROLE) | DONE | docs/SCHEMA.md. |
| 1.44 | POST /api/auth/site-login (bcrypt, custom JWT) | DONE | api/site_auth_handler.py, JWT from Secrets Manager. |
| 1.45 | Dual-mode auth middleware (Cognito + custom JWT) | DONE | api/auth_helpers.py, require_tenant_auth. |
| 1.46 | Tenant user CRUD: GET/POST/PUT/DELETE /api/tenant/tusers | DONE | api/tenant_users_handler.py. |
| 1.47 | Custom role CRUD: GET/POST/PUT/DELETE /api/tenant/roles | DONE | api/roles_handler.py. |
| 1.48 | Superadmin: GET /api/admin/users + GET /api/admin/stats | DONE | api/admin_users_handler.py. |
| 1.49 | Admin add-user by email (POST accepts email) | DONE | api/admin_tenant_resources.py. |
| 1.50 | Return owner_email in GET /api/tenant and admin tenant APIs | DONE | handler_example, admin_handler. |
| 1.51 | **FIX: CORS after sign-in — commit billing_handler, stripe_helpers; add PATCH to API Gateway** | DONE | Lambda ImportError caused 502 → CORS preflight failed. |
| 1.52 | **FIX: 500 errors on tenant routes** — GET /api/tenant, tenant settings return 500 (e.g. /{tenant}/settings) | DONE | Top-level try/except in handler; GET /api/admin/tenants/{slug}/settings; owner_email in PUT settings response. |
| 1.53 | **FIX: 500 error on edit/save tenant** — PUT /api/admin/tenants/{slug}/settings returns 500 | DONE | Escaped reserved word 'name' in DynamoDB UpdateExpression. |
| 1.54 | **FIX: Create custom role 500** — POST /api/tenant/roles returns 500 | DONE | Added missing `import os` in roles_handler.py. |
| 1.55 | **FIX: Site login 503** — POST /api/auth/site-login returns 503 | DONE | Auto-generate JWT secret via random_password; remove REPLACE_ME placeholder. |
| 1.76 | Global Site Uniqueness: bySiteSlug GSI | DONE | GSI4 bySiteSlug. gsi4pk=SLUG#{site_slug}, gsi4sk=SITE#{id}. Reserve tenant slugs from site slugs in create_tenant. Backfill script + CI. |
| 1.77 | Enforce Global Slug: POST/PUT /api/tenant/sites + GET /api/validate-slug | DONE | slug_is_taken checks tenant + bySiteSlug; 409 on conflict. validate_slug_handler for 2.77. |
| 1.78 | Wildcard Site Routing: *.echo9.net | DONE | ACM wildcard cert, CloudFront sites dist, CloudNS *.echo9.net CNAME. Serves tenant admin SPA. Site content (platform>site>tenant) in 2.80. |
| 1.79 | Site Preview API: GET /api/tenant/sites/{id}/preview | DONE | Query param template={slug}; merge site + template. Tenant auth (draft preview). Unblocks 2.80. |
| 1.80 | Self-Serve Modules API: PATCH /api/tenant | DONE | Tier validation: reject enabling features tenant's tier doesn't support (403 + upgrade_required). |
| 1.81 | DNS Verification: CNAME/TXT for Custom Domains | DONE | verification_cname_target, verification_txt_record on DOMAIN. CLOUDFRONT_CUSTOM_DOMAIN env. Unblocks 2.81. |
| 1.82 | Add VIP tier (backend) | DONE | VIP = Business features, no payment. Only superadmin assigns. Add api/tier_config.py for extensibility (VALID_TIERS, TIER_FEATURE_RANK, PAYABLE_TIERS). Update admin_handler, admin_tenant_resources, admin_templates_handler, handler_example, templates_handler, sites_handler, domains_handler, analytics_handler. VIP excluded from billing/Stripe. docs/TIERS.md. Unblocks 2.83. |
| 1.83 | **FIX: GET /api/tenant 500 for VIP tier** | DONE | Removed debug instrumentation (handler.py traceback, api.ts fetch/console). Normalized tier to uppercase in get_tenant_handler. |
| 1.84 | **FIX: GET /api/tenant 500 — boto3 import shadowing** | DONE | `handler_example.py` inner `import boto3` (owner_email lookup) shadows module-level import → `UnboundLocalError` on line 64. Billing card shows 'Free' because tenant fetch fails. |
| | **Web Hosting — Phase 1: Foundation** | | |
| 1.88 | Storage tracking schema: `storage_used_bytes` on Tenant, per-tier upload limits in tier_config.py | DONE | No deps. Parallel start. |
| 1.89 | Upload size enforcement: pre-signed POST with `content-length-range` (10 MB per file) | DONE | POST /api/tenant/sites/{id}/upload-url. upload_handler.py. |
| 1.90 | Sites S3 bucket: `9host-sites`, OAC, versioning. Key layout: `{tenant}/{site}/draft/`, `published/v{N}/`, `current.json` | DONE | No deps. Parallel start. |
| 1.91 | Media S3 bucket: `9host-media` for tenant uploads. Key: `{tenant}/{site}/{filename}` | DONE | No deps. Parallel start. |
| | **Web Hosting — Phase 2: Content & Modules** | | |
| 1.93 | Content entities (DynamoDB): SITE#{id}#PAGE, POST, EVENT, MEDIA. `status: DRAFT\|PUBLISHED`, `published_at`. Doc in SCHEMA.md | DONE | docs/SCHEMA.md, dynamodb_helpers. |
| 1.94 | Module definitions: updates/blog, events_shows, media_gallery, branding. Extend module_overrides / resolved_features | DONE | tier_config.CONTENT_MODULE_KEYS, handler_example resolved_features. |
| 1.95 | Content CRUD API: GET/POST/PUT/DELETE for pages, posts, events, media. Per-upload size check. On DELETE: remove S3 + decrement storage. Reserved slug deny-list | DONE | api/content_handler.py. |
| 1.96 | Site publish API: POST /api/tenant/sites/{id}/publish. Atomic versioned publish → render HTML → upload to `published/v{N}/` → manifest.json → swap current.json | DONE | api/publish_handler.py, handler.py, Lambda S3 CopyObject. |
| 1.96b | Site rollback API: POST /api/tenant/sites/{id}/rollback?version=N. Validate version, swap current.json. Admin/manager only | DONE | api/rollback_handler.py. |
| | **Web Hosting — Phase 3: Site Serving & Custom Domains** | | |
| 1.97 | Site content origin: add 9host-sites as CloudFront origin. CF Function: Host → tenant + site → S3 path | DONE | infra/cloudfront.tf, cf-site-content.js, s3.tf bucket policy. |
| 1.98 | Default site resolution: `{tenant}.echo9.net` → tenant's default site from S3 | DONE | GET /api/tenant/default-site, RootRoute redirect to /site/{id}/. |
| 1.99 | Custom domain ACM + CloudFront: dedicated ACM cert per domain (not SAN). On cert issued, add alias to sites distribution | DONE | EventBridge ACM Certificate Available → Lambda 9host-acm-handler, add alias, domain ACTIVE. |
| 1.100 | Domain activation workflow: on DNS verify pass, request ACM cert, store cert ARN, status `PENDING_VALIDATION` | DONE | POST /api/tenant/domains/{domain}/activate. dnspython, ACM RequestCertificate. |
| 1.100b | ACM validation via EventBridge: rule on `aws.acm` cert status → Lambda. On ISSUED: add alias, update domain → ACTIVE. Zero polling | DONE | EventBridge 9host-acm-certificate-available, Lambda 9host-acm-handler. |
| 1.101 | **FIX: upload-url 500** — POST /api/tenant/sites/{id}/upload-url returns 500 (branding/media upload fails) | DONE | Wrong args to require_tenant_admin_or_manager; extract sub from auth_result, handle tenant_user. |
| 1.102 | **FIX: upload-url 403/400** — Allow editor role; sanitize filenames (spaces, parens) | DONE | role_can_upload(admin/manager/editor); FILENAME_UNSAFE sanitize instead of reject. |
| 1.103 | **FIX: S3 CORS on 9host-media** — Browser upload blocked: No 'Access-Control-Allow-Origin' | DONE | aws_s3_bucket_cors_configuration for presigned POST from *.echo9.net, *.echo9.ca, localhost. |
| 1.103 | CloudNS site CNAME sync: add/delete `{site-slug}.echo9.net` on site create/update/delete | DONE | api/cloudns_helpers.py; hooks in sites_handler + admin_tenant_resources. Lambda: CloudNS secret + CLOUDNS_ZONE env. |
| 1.104 | **FIX: GET /api/tenant/sites 500** — ValidationException: FilterExpression cannot use pk/sk | DONE | Remove FilterExpression from query_sites_in_tenant; filter content items (PAGE, POST, etc.) in app. dynamodb_helpers, sites_handler, admin_tenant_resources. |
| 1.105 | **FIX: Superadmin impersonation 403** — tenant routes return "Not a member" when impersonating | DONE | require_tenant_auth + require_tenant_admin_or_manager allow when X-Impersonate-Tenant matches and user is superadmin. auth_helpers, all handlers calling require_tenant_admin_or_manager. |
| 1.106 | Remove debug instrumentation (CloudWatch prints, api.ts console.warn) | DONE | handler.py, middleware.py, sites_handler.py, frontend api.ts. |
| | **Published Site Viewing — {site-slug}.echo9.net displays tenant site** | | |
| 1.107 | Site-slug resolution: extend default_site_handler to try bySiteSlug GSI first, then S3 default.json. Return `{site_id, tenant_slug}` when subdomain is site slug | DONE | api/default_site_handler.py, dynamodb_helpers. Resolves jinks1.echo9.net → tenant + site_id. Unblocks 2.98. |
| 1.108 | CF Function: support `/site/{tenant}/{site_id}/*` path format; use tenant from path when present, else from Host | DONE | infra/cf-site-content.js. Enables site-slug subdomains where tenant ≠ subdomain. |
| 1.109 | Publish: template-aware rendering (components, sections), posts index/detail, events page, branding injection | DONE | api/publish_handler.py. Use template.components; render /blog/, /posts/{slug}/, /events/; site.branding. |
| 1.110 | Media origin: add 9host-media to sites CloudFront, `/media/*` behavior, CF Function rewrite to S3 key, bucket policy | DONE | infra/cloudfront.tf, cf-media-content.js, s3.tf. Media URLs /media/{tenant}/{site}/{filename}. |
| 1.111 | Publish: wire media URLs as `/media/{tenant}/{site}/{filename}` in rendered HTML | DONE | api/publish_handler.py. Gallery page, body URL rewrite, logo. Depends on 1.110. |
| | **Live Site Hosting MVP (docs/WEB_HOSTING_LIVE_PLAN.md)** | | Batch 21–28 |
| 1.112 | Template layout system: `api/templates/` directory, `base_layout.py`, `TemplateRenderer` base class | DONE | Batch 21 |
| 1.113 | Template layouts: musician_band, personal_tech, personal_resume, professional_services, business_generic | DONE | Batch 21 |
| 1.114 | CSS theme generation per template: responsive, typography, color palette, component styles | DONE | Batch 22 |
| 1.115 | Refactor `publish_handler.py` to use template renderer system | DONE | Batch 22 |
| 1.116 | Draft publish: render draft HTML to `{tenant}/{site}/draft/` on save | DONE | Batch 24 |
| 1.117 | Draft token API: `GET /api/tenant/sites/{id}/draft-token` (JWT, 1hr expiry) | DONE | Batch 23 |
| 1.118 | CF Function: `/preview` path handling with JWT exp check, rewrite to draft S3 prefix | DONE | Batch 24 |
| 1.119 | CloudFront KVS for custom domain mapping | DEFERRED | Phase 3 cancelled; CF Functions cannot change origin by host |
| 1.120 | Update `9host-acm-handler` Lambda: write/delete domain mapping in KVS on activation/deletion | DEFERRED | Phase 3 cancelled |
| 1.121 | Update `cf-site-content.js`: KVS lookup for non-echo9 hosts | DEFERRED | Phase 3 cancelled |
| 1.122 | Publish: respect module toggles (`resolved_features`) | DONE | Batch 25 |
| 1.123 | Tenant template schema + fork API: `POST /api/tenant/templates/fork` | DONE | Batch 26 |
| 1.124 | Tenant template CRUD: `GET/PUT/DELETE /api/tenant/templates` | DONE | Batch 27 |
| 1.125 | Publish: resolve tenant templates first, then platform | DONE | Batch 27 |
| 1.126 | Custom domain: update `default_site_handler` for non-echo9 hosts (byDomain GSI) | DEFERRED | Phase 3 cancelled |
| 1.127 | Published site 404 page (template-aware) | DONE | Batch 28 |
| 1.128 | SEO: sitemap.xml + robots.txt on publish, meta tags in HTML | DONE | Batch 28 |
| | **Published Site Viewing — Fixes (site-slug shows admin, links wrong, templates)** | | |
| 1.107a | **FIX: site-slug resolution** — Ensure default-site returns `{site_id, tenant_slug}` for site-slug subdomains when site is published. Debug bySiteSlug GSI, current.json, API response | DONE | Always return {site_id, tenant_slug, published} when GSI resolves. No more falling through to tenant path. |
| 1.108a | **FIX: published site links** — Use `/site/{tenant}/{site_id}/` as base path for all internal links (nav, pages, blog, events, gallery). Root-relative links hit SPA | DONE | site_base param in nav_links, render_index, render_blog_index, render_404. publish_handler passes site_base. |
| 1.115a | **FIX: templates not applied** — Verify publish uses template renderer; ensure template_id on site; re-publish existing sites to apply templates | DONE | Fallback to business-generic renderer when template slug not found. |
| | **Site Hosting Plan — Phase 1: Fix Tenant Site Hosting Display** | | |
| 1.129 | **FIX: CF Function trailing slash** — `.filter(Boolean)` stripped trailing slash → sub-pages 404. SPA routing separation (custom_error_response only on default behavior) | DONE | cf-site-content.js, cloudfront.tf. Commit `2b61d65`. |
| 1.130 | Deduplicate `_collect_published_content()` / `_collect_draft_content()` into `_collect_content()` | DONE | publish_handler.py. Commit `2b61d65`. |
| | **Site Hosting Plan — Task Group 1: Template Rendering Quality** | | |
| 1.131 | Improve `base_layout.py` — footer, responsive meta viewport, semantic HTML | DONE | Commit `d780df8`. |
| 1.132 | Redesign `musician-band` CSS — dark theme, hero banner, tour dates grid | DONE | Commit `d780df8`. |
| 1.133 | Redesign `business-generic` CSS — professional light theme, hero CTA, service cards | DONE | Commit `d780df8`. |
| 1.134 | Redesign `personal-tech` CSS — clean minimal theme, terminal-style hero, project grid | DONE | Commit `94f5ba5`. |
| 1.135 | Redesign `personal-resume` CSS — sidebar layout, timeline, skills grid | DONE | Commit `94f5ba5`. |
| 1.136 | Redesign `professional-services` CSS — corporate theme, service cards, CTA | DONE | Commit `94f5ba5`. |
| 1.137 | Re-publish script (`scripts/republish_all_sites.py`) — re-publish all sites after template updates | DONE | Commit `686786c`. |
| | **Site Hosting Plan — Task Group 2: Draft Preview Fix** | | |
| 1.138 | **FIX: cf-preview-content.js** — Replace `Buffer.from` with CF-compatible `atob()` base64url decoding | DONE | Commit `612131e`. |
| 1.139 | Add extensionless URL path resolution in both preview and site content CF Functions | DONE | Commit `612131e`. |
| 1.140 | Verify draft preview end-to-end — CSS inline, nav links carry token, sub-pages work, gallery included | DONE | Commits `57f9e51`, `b91d44e`, `794eb99`, `22b59c3`. |
| | **Site Hosting Plan — Task Group 3: Rich Text Editor (backend)** | | |
| 1.141 | Add `rich_text_content_css()` to `base_layout.py`; all 5 template CSS files style rich text content | DONE | Commit `df45e70`. |
| | **Site Hosting Plan — Task Group 5: Publish Feedback (backend)** | | |
| 1.142 | Expose `published_at` / `published_version` in site API response | DONE | Commit `3643b7e`. |
| | **Site Hosting Plan — Task Group 6: Backend Refactoring** | | |
| 1.143 | Route registry pattern for handler.py — replace if/elif chain with declarative route table | DONE | `api/handler.py`. Exact routes in O(1) dict lookup, prefix routes in ordered list. |
| 1.144 | Unify `site_base` path construction — extract to shared utility for publish and draft-publish flows | DONE | `api/path_utils.py`. `site_base_path()` + `media_base_url()`. |
| 1.145 | Add input validation middleware — centralize request body validation for content CRUD endpoints | DONE | `api/middleware.py`: `parse_json_body`, `validate_content_status`, `validate_slug_format`. `api/content_handler.py`: `_apply_content_fields` helper. |
| | **Site Hosting Plan — Task Group 7: Custom Domain SSL** | | |
| 1.146 | ACM certificate request automation — Lambda to request + validate ACM certs for custom domains via DNS | DONE | `api/custom_domain_handler.py`: `request_acm_certificate()`, `add_cloudfront_alias()`, `remove_cloudfront_alias()`, `delete_acm_certificate()`. ACM validation records persisted in DynamoDB. |
| 1.147 | CloudFront alternate domain attachment — add/remove custom domains on sites distribution | DONE | Domain delete removes CloudFront alias + deletes ACM cert. `custom_domain_handler.py` shared by `domains_handler.py` and `lambda_acm_handler`. **Removed in T-07: `lambda_acm_handler` and ACM custom-domain infra deleted, superseded by Cloudflare for SaaS.** |
| | **Site Hosting Plan — Task Group 8: Site Content Editor Fix** | | |
| 1.148 | **FIX: media/content loading failure** — pages API response unwrapping, /media/* staging CloudFront, impersonation race condition, Decimal serialization | DONE | Commits `5587093`, `28567af`. |
| 1.149 | **FIX: domain cert status never updates** — check ACM cert status on domain list/get, promote PENDING_VALIDATION → ACTIVE when cert is ISSUED, auto-add CloudFront alias | DONE | `api/domains_handler.py`: `_check_pending_certs()`. List, get, and activate endpoints now call `acm.describe_certificate()` for pending domains. |

### Agent 2 — Frontend / UI

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 2.0 | Scaffold Shadcn/UI (components.json, base components) | DONE | frontend/ with Vite, Tailwind v4, Shadcn new-york. Button, Card, Sidebar. |
| 2.1 | Design Tenant Admin Sidebar | DONE | tenant-admin-sidebar.tsx, tenant-admin-layout.tsx; Dashboard, Sites, Domains, Settings |
| 2.2 | Create FeatureFlag utility (Free, Pro, Business tiers) | DONE | lib/feature-flags.ts, tier-context, tier-provider, use-tier |
| 2.3 | Create HOC `withFeatureGate` to wrap restricted UI elements | DONE | FeatureGate component, hocs/with-feature-gate.tsx |
| 2.4 | Implement tenant context provider (tenant_slug from URL) | DONE | contexts/tenant-context.ts, tenant-provider.tsx; hooks/use-tenant.ts |
| 2.5 | Migrate single-user UI to multi-tenant (tenant switcher, routing) | DONE | TenantSwitcher in sidebar, getSwitchTenantUrl, Landing tenant links |
| 2.6 | Auth UI: login/signup with Cognito | DONE | Custom Shadcn forms, Amplify Auth, AuthProvider, /login, /signup, /auth/confirm |
| 2.6a | CI: pass VITE_COGNITO_* vars to frontend build | DONE | dev.yml, main.yml. Add vars in repo Settings → Actions. |
| 2.7 | Tenant list from API: replace getDemoTenants() with /api/tenants | DONE | useTenants hook, fetchTenants API client, Amplify config. CI: VITE_API_URL from tofu output. |
| 2.8 | Advanced Analytics UI (FeatureGate advanced_analytics) | DONE | TenantAnalytics page, Recharts, FeatureGate, /api/tenant/analytics. |
| 2.9 | Sites UI: connect TenantSites to /api/tenant/sites | DONE | List, create, edit, delete. useSites hook, Sheet forms. |
| 2.10 | Domains UI: connect TenantDomains to /api/tenant/domains | DONE | List, add, remove. useDomains hook, site selector, FeatureGate. |
| 2.11 | Add Sign in link to Landing page (when unauthenticated) | DONE | Link to /login when !isAuthenticated. useAuth hook. |
| 2.12 | Add auth routes: /login, /signup, /auth/confirm (wire to Cognito) | DONE | Login, Signup, AuthConfirm pages. Amplify signIn, signUp, confirmSignUp. |
| 2.13 | Superadmin UI: all tenants list, impersonate tenant | DONE | /admin page, ImpersonationContext, X-Impersonate-Tenant in API client. Stop impersonating in sidebar. |
| 2.14 | Tenantadmin UI: users list, role management | DONE | TenantUsers page, /users route, useTenantUsers. Admin/manager only. |
| 2.15 | Module access UI: tenantadmin configures per-user permissions | DONE | Permissions sheet per user, GET/PUT /api/tenant/users/{sub}/permissions. |
| 2.16 | Role-based UI: hide create/edit/delete for tenantuser in Sites, Domains, Settings | DONE | useTenantRole hook, canEdit for admin/manager. editor/member see view-only. |
| 2.17 | Tenant Settings: show owner, transfer owner (if owner) | DONE | useTenantMetadata, owner display, PUT /api/tenant transfer. |
| 2.18 | Use resolved features from GET /api/tenant in FeatureGate | DONE | TenantTierProvider, TierContext.resolved_features, useFeatureGate checks it first. |
| 2.19 | Superadmin: edit tenant (tier, name, module_overrides) | DONE | Edit sheet on Superadmin page. PATCH /api/admin/tenants/{slug}. |
| 2.20 | Site creation: template selector | DONE | Depends on 1.30, 1.32. Fetch GET /api/templates, picker in Add site flow. template_id in POST. |
| 2.21 | Superadmin: templates management UI | DONE | /admin/templates. List, add, edit, delete. GET/POST/PUT/DELETE /api/admin/templates. |
| 2.22 | Tenant Settings: module_overrides editor | DONE | PATCH /api/tenant. Toggles for custom_domains, advanced_analytics. admin/manager only. |
| 2.23 | Site detail: show template used | DONE | Depends on 1.32. Display which template site was created from on site cards/detail. |
| 2.24 | Billing / upgrade UI | DONE | Billing card in Settings: tier badge, upgrade buttons, manage billing. |
| 2.25 | Stripe checkout flow | DONE | Redirect to Stripe Checkout; success/cancel URL params, refetch on return. |
| 2.26 | Create Tenant UI (Superadmin) | DONE | Add `createAdminTenant` to `api.ts`, "Add Tenant" button + form on superadmin tenants page. Wire to `POST /api/admin/tenants`. Fields: slug (max 60 chars), display name, tier selector. |
| 2.27 | Add Sign Out button | DONE | Add logout button at the bottom of the left navbar (`tenant-admin-sidebar.tsx`). |
| 2.28 | Post-login navigation (Superadmin) | DONE | Redirect superadmin to `/admin` after successful login. |
| 2.29 | Post-login navigation (Tenant User) | DONE | Redirect tenant admin/user to their tenant dashboard (`/{tenantSlug}`) after successful login. |
| 2.30 | Superadmin Portal: Dashboard | DONE | Main dashboard view for superadmins (landing page after auth). |
| 2.31 | Superadmin Portal: Tenants Section | DONE | List all tenants with clickable links to administer each specific tenant. |
| 2.32 | Superadmin Portal: Administer Tenant | DONE | Dedicated view for superadmins to manage a specific tenant's domains, sites, and users. |
| 2.33 | **FIX: Merge route trees to eliminate hasTenant race condition** | DONE | `AppRoutes` conditionally renders two `<Routes>` trees based on `hasTenant` from TenantContext. Because `TenantLocationSync` updates context in `useEffect` (after render), `hasTenant` is stale during the first render after navigation. This causes: (a) tenant user post-login redirect to `/{slug}` caught by platform catch-all → redirect back to `/`, (b) superadmin impersonation `navigate("/{slug}")` similarly fails, (c) "Back to platform" from tenant → `TenantRootRedirect` sends user back to `/{slug}`, (d) "Platform admin" from tenant → `/:tenantSlug` captures `admin` as a slug. **Fix:** merge all routes into one `<Routes>` tree — React Router v6 matches static routes (`/admin`, `/login`) before dynamic (`/:tenantSlug`). Remove conditional `hasTenant` branching and `TenantLocationSync`. |
| 2.34 | **FIX: Hide "Platform admin" link for non-superadmin users** | DONE | Landing page and tenant sidebar show "Platform admin" only when isSuperadmin. |
| 2.35 | Superadmin: delete tenant UI with confirmation | DONE | Delete button + AlertDialog cascade warning on Administer Tenant page. |
| 2.36 | Superadmin: manage tenant domains UI (admin-scoped) | DONE | Add/remove domains via /api/admin/tenants/{slug}/domains in administer-tenant view. |
| 2.37 | Superadmin: manage tenant sites UI (admin-scoped) | DONE | Full CRUD for sites via admin API in administer-tenant view. |
| 2.38 | Superadmin: manage tenant users UI (admin-scoped) | DONE | Add/remove/role-change users via admin API. Permissions sheet. |
| 2.39 | Superadmin: manage tenant settings UI (admin-scoped) | DONE | Edit tier, name, owner_sub, module_overrides via PUT /api/admin/tenants/{slug}/settings. |
| 2.40 | Superadmin: templates management UI enhancements | DONE | Extends 2.21. Validation (slug format, required fields, API errors), preview (components summary in edit), ordering (sort by name/slug/tier), delete confirmation AlertDialog. |
| 2.41 | **FIX: Templates/Administer pages redirect to /admin on load** | DONE | AdminTemplatesPage and AdministerTenantPage use useAdminTenants() but redirected on !isSuperadmin before loading completed. Initial state loading=true, isSuperadmin=false → immediate redirect. Now wait for superadminLoading before redirect. |
| 2.42 | Superadmin dashboard: Total Users box | DONE | fetchAdminStats, Total Users card. |
| 2.43 | Superadmin sidebar: Users nav item | DONE | /admin/users. |
| 2.44 | Superadmin Users page: global list, sort, group by tenant, orphaned | DONE | admin-users.tsx, collapsible groups. |
| 2.45 | Administer tenant Users: add user by email | DONE | AdminUsersTab uses email input. |
| 2.46 | Administer tenant Settings: Owner label + email display | DONE | AdminSettingsTab shows owner_email. |
| 2.47 | Administer tenant Domains: table with Domain, Site, Status | DONE | AdminDomainsTab table + status badge. |
| 2.48 | Tenant dashboard: live site/domain counts | DONE | useSites, useDomains for counts. |
| 2.49 | Tenant sites: tier-filtered template selector on edit | DONE | SiteForm shows template on edit, PUT template_id. |
| 2.50 | Tenant users: add/edit/delete non-Cognito users | DONE | AddTUserForm, EditTUserForm, tusers list. |
| 2.51 | Login page: "Sign in to your site" link | DONE | Link to /login/site. |
| 2.52 | Site login page (/login/site) | DONE | site-login.tsx, username/password/site, JWT storage. |
| 2.53 | Auth context dual-mode (Cognito + custom JWT) | DONE | getToken(), isSiteUser, clearSiteToken, tenant-admin-sidebar. |
| 2.54 | Tenant custom roles CRUD UI | DONE | AddRoleForm, EditRoleForm, roles list in tenant-users. |
| 2.55 | **FIX: /admin/users** — users list not populating when logged in as superadmin | DONE | handler.py: admin_users_handler import shadowed by admin_tenant_resources; alias admin_global_users_handler. admin-users: use getToken(). |
| 2.56 | **FIX: /admin/tenants** — edit tenant does not save any changes | DONE | Use getToken(), add error display. Root cause was 2.55 handler shadowing; PATCH works. |
| 2.57 | **FIX: /admin/tenants** — edit tenant slideout should close after pressing save | DONE | onClose() called on success; fixed with 2.56. |
| 2.58 | **FIX: /admin/tenants/{tenant}** — Users list should show Cognito email addr or username from db | DONE | Backend enriches from Cognito when DB empty. |
| 2.59 | **FIX: /admin/tenants/{tenant}** — Users add user does not save any info | DONE | Email lookup fallback (admin_get_user). Error display. |
| 2.60 | **FIX: /admin/tenants/{tenant}** — Users add user slideout should close when pressing save | DONE | Closes on success; error shown on failure. |
| 2.61 | **FIX: /admin/tenants/{tenant}** — Settings: changing settings are not saved when pressing save | DONE | putAdminTenantSettings; sync state; error display. |
| 2.62 | **FIX: /admin/tenants/{tenant}** — Settings: Owner does not show Cognito ID | DONE | Show owner_email + owner_sub (Cognito ID). |
| 2.63 | **FIX: /admin/tenants** — need delete tenant button with confirmation | DONE | Added delete button with AlertDialog confirmation. |
| 2.64 | **FIX: DialogContent a11y** — add `Description` or `aria-describedby={undefined}` to suppress Radix warning | DONE | Added aria-describedby={undefined} to SheetContent and AlertDialogContent. |
| 2.65 | **FIX: /admin/tenants/{tenant}** — remove editable text box that shows Cognito ID | DONE | Removed editable input for owner_sub. |
| 2.66 | **FIX: /admin/tenants** — remove Edit button (Administer button has all functionality) | DONE | Removed Edit button, TenantEditSheet; Administer has full CRUD. |
| 2.67 | **FIX: /admin/tenants/{tenant}** — Users list should show email address or username if DB user | DONE | Modified admin_users_handler to fetch TUSERs and UI to render username. |
| 2.68 | Superadmin Administer Tenant: add change owner UI | DONE | Settings tab: picker to change owner_sub; restrict to Cognito users only (exclude TUSERs). Backend: PUT /api/admin/tenants/{slug}/settings already accepts owner_sub. |
| 2.69 | **FIX: Superadmin Administer Tenant: add site does not save** | DONE | Adding a site in `/admin/tenants/<tenant>` does not save/update the UI. The payload seems correct in fetch/xhr. |
| 2.70 | **FIX: Superadmin Administer Tenant: add user** | DONE | Support adding non-Cognito (TUSER) users and assigning custom tenant roles in the Add User slideout. |
| 2.71 | **FIX: Add DB user (TUSER) 500** | DONE | POST /api/admin/tenants/{slug}/users with type=tuser returns 500: "cannot access local variable 'get_tuser_item'". Remove redundant in-function imports that shadow module-level import. |
| 2.72 | Administer Tenant Users: edit user Display Name | DONE | Edit name button + EditDisplayNameSheet; updateAdminUser with name. |
| 2.73 | Administer Tenant: Settings default, tab order | DONE | Settings default tab; order Settings, Users, Sites, Domains. |
| 2.74 | Tenant users: owner has full permissions, non-editable | DONE | /{tenant}/users: account owner always has full permissions; hide or disable permissions UI for owner. |
| 2.75 | **FIX: /login/site** — error handling for 503 vs auth failure | DONE | siteLogin returns { ok, error, status }; 503 → "Service unavailable", auth failure → "Invalid username, password, or site". |
| 2.76 | Sitewide: show logged-in user in bottom left corner in sidebar | DONE | Between Sign out and Back to platform. Cognito: name/email via fetchUserAttributes; site user: display_name/username from API. |
| 2.77 | Real-time Slug Check (GitHub-style) | DONE | GET /api/validate-slug?slug={slug}; debounced 400ms in SiteForm. Green check when available, red X when taken. |
| 2.78 | Echo9 Branding Refresh | DONE | index.css brand colors (--brand-primary teal); layouts + sidebar Echo9 branding. |
| 2.79 | Module Marketplace (cPanel-style) | DONE | /modules page with grid of module cards, toggles, tier badges. Reuses module_overrides. |
| 2.80 | Site Previewer (Live Preview) | DONE | SitePreview sheet with template picker; Preview in site dropdown + Edit form. GET /api/tenant/sites/{id}/preview. |
| 2.81 | Domain Setup Guide (DNS Wizard) | DONE | DomainSetupGuideDialog: Own DNS (CNAME + TXT), Our DNS (CloudNS). After add + DNS setup on cards. |
| 2.82 | Tier-Specific Locked States | DONE | UpgradePrompt component; FeatureGate default fallback; link to settings/billing. |
| 2.83 | Add VIP tier (frontend) | DONE | VIP = Business features. Show VIP in superadmin tier dropdowns only (create tenant, administer tenant). Tenant on VIP sees "VIP" badge; non-VIP users never see VIP. Billing/upgrade: never show VIP. feature-flags.ts: add vip, tierRank(vip)=business. Depends on 1.82. |
| 2.84 | VIP: Settings — show "Current tier: VIP" + keep upgrade buttons | DONE | /{tenant}/settings: when tenant is VIP, display "Current tier: VIP" and still show upgrade buttons. |
| 2.85 | VIP: Analytics — no upgrade prompt, show analytics | DONE | /{tenant}/analytics: when tenant is VIP, do not show upgrade button; show full analytics. |
| 2.86 | VIP: Domains — no upgrade prompts, show domain controls | DONE | /{tenant}/domains: when tenant is VIP, do not show upgrade prompts; show domain controls. |
| 2.87 | VIP: Modules — no upgrade prompts, show all module controls | DONE | /{tenant}/modules: when tenant is VIP, do not show upgrade prompts; show control for all modules. |
| | **Web Hosting — Phase 2: Content & Modules** | | |
| 2.89 | Module Marketplace expansion: add updates/blog, events_shows, media_gallery, branding to tenant-modules | DONE | Depends on 1.94. |
| 2.90 | Content editor shell: site content editor layout (sidebar, page/post/event/media tabs). Placeholder for per-module editors | DONE | site-content-editor.tsx, /sites/:siteId/edit, Edit content in dropdown. |
| 2.91 | Updates/Blog editor: list posts, create/edit/delete. Draft vs Published. Publish flow | DONE | posts-editor.tsx, content API. |
| 2.92 | Events/Shows editor: list events, CRUD, date/venue | DONE | events-editor.tsx. |
| 2.93 | Media gallery editor: upload via pre-signed POST, list, caption, reorder | DONE | media-editor.tsx, presigned URL endpoint. |
| 2.94 | Branding editor: logo, colors, fonts. Store in site settings or content | DONE | branding-editor.tsx, site.branding. |
| | **Published Site Viewing** | | |
| 2.98 | RootRoute: when default-site API returns `tenant_slug`, redirect to `/site/{tenant}/{site_id}/` | DONE | App.tsx RootRoute, api.ts fetchDefaultSite. Depends on 1.107. |
| | **Live Site Hosting MVP** | | Batch 21–28 |
| 2.99 | Content editor: gate tabs by module (FeatureGate on Posts/Events/Media/Branding) | DONE | Batch 21 |
| 2.100 | Draft preview button in content editor: call draft-token API, open in new tab | DONE | Batch 23 |
| 2.101 | Template fork UI: "Customize" button in template picker, fork flow | DONE | Batch 26 |
| 2.102 | Tenant template settings page: edit name, default branding, pages, custom CSS | DONE | Batch 27 (MVP lite: ForkTemplateSheet) |
| 2.103 | Template picker: show tenant templates with "Custom" badge alongside platform templates | DONE | Batch 27 |
| 2.98a | **FIX: RootRoute fallback** — When fetchDefaultSite fails, show "Site not found" instead of redirecting to tenant admin | DONE | SiteNotFound component. Use published flag from API. |
| | **Site Hosting Plan — Phase 1: Fix Tenant Site Hosting Display** | | |
| 2.104 | Publish button + `publishSite()` API function in content editor | DONE | Commit `932c40a`. |
| 2.105 | Pages editor CRUD, template selector tab, branding logo display fix | DONE | Commit `e9ed4d3`. |
| | **Site Hosting Plan — Task Group 1: Template Rendering Quality** | | |
| 2.106 | SVG template thumbnails + card-based template picker in site creation UI | DONE | Commit `686786c`. |
| | **Site Hosting Plan — Task Group 3: Rich Text Editor** | | |
| 2.107 | Add TipTap dependency (`@tiptap/react`, `starter-kit`, `link`, `image`, `underline`) | DONE | Commit `df45e70`. |
| 2.108 | Create `<RichTextEditor>` component with toolbar (bold, italic, underline, headings, links, lists, images, blockquote, code, undo/redo) | DONE | Commit `df45e70`. |
| 2.109 | Replace `<Textarea>` in `pages-editor.tsx` body field with `<RichTextEditor>` | DONE | Commit `df45e70`. |
| 2.110 | Replace `<Textarea>` in `posts-editor.tsx` body field with `<RichTextEditor>` | DONE | Commit `df45e70`. |
| | **Site Hosting Plan — Task Group 4: Media Integration in Content** | | |
| 2.111 | Media picker dialog — browse/select from uploaded media with thumbnail grid + inline upload | DONE | Commit `0f3c5bb`. |
| 2.112 | Integrated media picker into `<RichTextEditor>` — "Insert image" opens picker when `siteId` provided | DONE | Commit `0f3c5bb`. |
| 2.113 | Drag-and-drop + paste image upload in RichTextEditor with upload overlay UI | DONE | Commit `0f3c5bb`. |
| | **Site Hosting Plan — Task Group 5: Publish Feedback & UX** | | |
| 2.114 | Show live site link (`<slug>.echo9.net`) in publish success message | DONE | Commit `3643b7e`. |
| 2.115 | Last published timestamp + version banner in content editor | DONE | Commit `3643b7e`. |
| 2.116 | Unsaved changes indicator (amber badge + beforeunload + confirm on close) in pages-editor and posts-editor | DONE | Commit `3643b7e`. |
| | **Site Hosting Plan — Task Group 7: Custom Domain SSL** | | |
| 2.117 | DNS validation instructions UI — show required CNAME records for domain verification | DONE | `domain-setup-guide.tsx`: Step 1 (CNAME+TXT) + Step 2 (ACM validation CNAME records with copy buttons). |
| 2.118 | Domain status polling — check ACM cert status and show progress in UI | DONE | `use-domains.ts`: auto-poll every 10s when PENDING_VALIDATION (30min timeout). `tenant-domains.tsx`: Activate SSL button, status badges, polling indicator. |
| | **Site Hosting Plan — Task Group 9: Dark Mode Toggle** | | |
| 2.119 | Add dark mode toggle to superadmin and tenant admin interfaces | DONE | `hooks/use-theme.ts` (localStorage-persisted, system preference support), `components/theme-toggle.tsx`, added to both sidebar footers. |

### Agent 4 — Self-Serve (Future)

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 4.1 | Self-serve tenant signup flow | DONE | POST /api/tenants (Cognito, Free tier). Landing: Create tenant sheet. |

### Agent 3 — Payments

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 3.1 | Integrate Stripe for tier subscriptions (Free, Pro, Business) | DONE | Checkout, portal, webhook. docs/STRIPE.md. |
| 3.2 | Map Stripe subscription status → FeatureFlag tier | DONE | |
| 3.3 | Implement upgrade/downgrade flows and webhooks | DONE | |

### Web Hosting — Post-MVP (Deferred)

| ID | Agent | Task | Status | Notes |
|----|-------|------|--------|-------|
| 1.92 | agent1 | Routing split: `app.echo9.net/{tenant}` = admin, `{tenant}.echo9.net` = public only. Separate CF behaviors | DEFERRED | Post-MVP. |
| 1.92b | agent1 | Auth Cookie Policy: cross-subdomain cookie policy for `app.echo9.net` | DEFERRED | Post-MVP. Depends on 1.92. |
| 2.88 | agent2 | Admin URL migration: update frontend routing to `app.echo9.net/{tenant}` | DEFERRED | Post-MVP. Depends on 1.92. |
| 1.101 | agent1 | Tenant custom templates: `TENANT#{slug}` SK `TEMPLATE#{slug}` | DEFERRED | Post-MVP. |
| 1.102 | agent1 | Template CRUD API (tenant): GET/POST/PUT/DELETE /api/tenant/templates. Pro+ for custom | DEFERRED | Post-MVP. Depends on 1.101. |
| 2.95 | agent2 | Template builder UI: create/edit templates. Layout, sections, branding | DEFERRED | Post-MVP. Depends on 1.102. |
| 2.96 | agent2 | Site template picker on edit: change template for existing site | DEFERRED | Post-MVP. Depends on 2.95. |
| 1.103 | agent1 | Superadmin quota override: PATCH /api/admin/tenants/{slug} accepts `storage_quota_override` | DEFERRED | Post-MVP. |
| 2.97 | agent2 | Superadmin quota UI: edit storage quota override in Administer Tenant | DEFERRED | Post-MVP. Depends on 1.103. |
| 1.95b | agent1 | Orphan cleanup: scheduled Lambda to sweep 9host-media for unreferenced objects | DEFERRED | Post-MVP. DELETE hook in 1.95 handles cleanup. Manual sweep quarterly. |

### Overhaul and follow-on tickets — `T-01`–`T-39` (Nov 2026)

> Moved here from `AGENTS.md` (T-61), which now only points to this file. Specs: `docs/UNATTENDED_ORCHESTRATION.md` (`T-01`–`T-12`, and §7 for `T-13`–`T-19`); outcomes and rollout commands: `docs/RUNBOOK_POST_CUTOVER.md` §5–§10. Hashes are as recorded at the time.

**Overhaul (`T-01`–`T-12`).** Deployed 2026-11-12: `develop` and `main` both live (PR #16, merge `f3f7741`); the §6 cutover is complete. Pushes to `develop`/`main` run `tofu apply` + frontend deploy via CI.

| ID | Agent | Task | Status | Notes |
|----|-------|------|--------|-------|
| T-01 | agent1/agent2 | Pytest + Vitest harness & HTML sanitizer | DONE | |
| T-02 | agent1 | Deep `RequestContext` & auth/secret caching | DONE | |
| T-03 | agent1 | Deep `TenantStore`; fix `SITE#` scan + media delete crash | DONE | |
| T-04 | agent1 | Pure `SiteCompiler` (root `/` links + XSS clean) & `SiteStoragePort` | DONE | |
| T-05 | agent3/agent2 | Fix Stripe billing bugs + `VITE_ENABLE_BILLING` feature flag | DONE | |
| T-06 | agent1 | CloudFront KVS + `cf-site-content.js` + preview HMAC verify | DONE | |
| T-07 | agent1 | `CloudflareSaaSAdapter`; delete AWS ACM custom-domain infra | DONE | |
| T-08 | agent1 | Split admin SPA (`app`/`stage`) vs public sites (`*.echo9.net`) + S3 lifecycle | DONE | Code only; see runbook §6 before pushing. |
| T-09 | agent1 | Migrate API handlers to `RequestContext`/`TenantStore`; drop duplicate admin CRUD | DONE | |
| T-10 | agent2 | Frontend deep `ApiClient`; delete `RootRoute`; unify admin/tenant views | DONE | |
| T-11 | agent1 | Clean vendored wheels from `api/` into a build-artifact step | DONE | |
| T-12 | all | Full regression suite, OpenTofu validate, spec/standards review gate | DONE | |

**Follow-on tickets (`T-13`–`T-39`).** Full scope in runbook §7 and later sections.

| ID | Agent | Task | Status | Notes |
|----|-------|------|--------|-------|
| T-13 | agent1 | Migrate remaining legacy-auth handlers to `RequestContext`; delete `auth_helpers`/`middleware` auth path | DONE `9033b46` | |
| T-14 | agent1 | Atomic site-metadata writes, S3 cleanup on site delete, migration marker on tenant create | DONE `e61f57b` | |
| T-15 | agent1 | Verify & enforce custom `ROLE` permissions server-side | DONE `519e416` | |
| T-16 | agent1 | CI test gate, deploy-role KVS scoping, untrack `infra/api.zip`, `tofu fmt` drift | DONE `e549b3d`, `ce1e516`, `1398c06` | ClouDNS provider bug → T-24. |
| T-17 | agent1 | `byEntity` index entries for tenants/domains to replace superadmin scans | DONE `f26969b` | |
| T-18 | agent1/agent2 | Small hardening (sanitizer `rel`, `X-Forwarded-Host` trust, Cloudflare poll throttle, admin console polish) | DONE `53a27b4` | Edge-function part reverted in `3394394`/`aa3ad44` (sites 503 for ~15 min) → T-21; prod `/media/*` → T-22. |
| T-19 | all | Post-deploy runtime verification (edge functions, Lambda bundle, Cloudflare, browser) | DONE `d8c90e2` | Browser checks need the owner. |
| T-20 | agent1/agent2 | Superadmin users console: platform admins (Cognito `superadmin` group) in their own section | DONE `7d2c0d4` | Owner request 2026-11-12. |
| T-21 | agent1 | Re-land the `X-Forwarded-Host` proxy-secret edge check; CI `test-function` step | DONE `5f088e4` | **Enforcement rolled out 2026-11-12:** Worker version `2a231778`, `PROXY_SECRET` set, `__proxy_secret__` KVS key written; forged `X-Forwarded-Host` → 404. Rollback: delete the KVS key (runbook §7 status). |
| T-22 | agent1 | `/media/*` cache behaviour on the production admin SPA distribution | DONE `55de689` | |
| T-23 | agent1 | Enforce remaining CustomRole permission keys (domains, analytics, settings, users) | DONE `f068e73` | |
| T-24 | agent1 | ClouDNS provider read bug: move `echo9.net` edge records to an API script | DONE `b9b544f` | `infra/cloudns/scripts/edge_records.py`. |
| T-25 | owner | Expired cert on non-9host distribution `E164B9WJ8ALT9F` | Superseded 2026-11-12 | Distribution **disabled**; aliases `echonin9.com`/`echo9.tech` (+www) removed; `echo9.ca`/`www.echo9.ca` left attached until T-36. |
| T-26 | — | Align the admin SPA with `docs/ui-mockups.html` | Superseded by T-30 | 2026-11-12. |
| T-27 | agent1/agent2 | Drop the built-in `editor` role; stored `editor` reads as `member` | DONE `ca81513` | Owner decision 2026-11-12. |
| T-28 | agent1 | CI `test-function` gate depends on `jinks4.echo9.net` staying mapped | OPEN (noted) | Change `--mapped-host` in `infra/tests/cf_test_function.py` if that site is ever removed. |
| T-29 | agent2 | Showcase redesign of the landing page (`landing/`) | DONE `c04f424` | Live on echo9.net via `develop`, owner-approved (before T-33; `develop` now deploys landing to `preview.echo9.net` only). |
| JIN-164 | agent2 | Rebuild the echo9.net landing (`landing/`) in a Wix/Squarespace style showing the T-40–T-62 site-builder features; drop the "pure static HTML" wording | IN REVIEW (PR to `develop`) | Real screenshots in `landing/img/`, new `site-v2.css` (old `style.css` kept one release, then delete), `og-image.png`. No JS, enforced landing CSP. Merge order: after the owner approves screenshots and after JIN-168. At the time a develop merge published to echo9.net (shared bucket); since T-33 it publishes to `preview.echo9.net` only, and echo9.net/www change with the develop→main release. |
| T-29a | agent2 | Landing refresh steps 1–2: dark showcase hero (CSS-only template marquee, quieter header, Tools link kept) and template image gallery | DONE `975eb2d` (#83), prod `ab7f248` (#85) | Follows the 2026-12-13 design critique (Wix-style direction). Landing release develop→main #85: OpenTofu no changes. Old `landing/style.css` deleted after that release; `security-corpus.test.ts` now checks `site-v2.css` and `features.html`. |
| T-29b | agent2 | Landing colour: move the hero/CTA warm tone away from brown to **mint green** | DONE `975eb2d` (#83), prod `ab7f248` (#85) | Owner request 2026-12-13. `landing/site-v2.css`: hero, gallery CTA and closing glows `rgb(61 220 151)`; hero/closing `em` `#7ff0bd`; `--accent` light `#0c7050` (6.1:1 on white), dark `#5fe3a8`; `--accent-soft`/`--bg-tint` green. `favicon.svg` dot mint. `og-image.png` regenerated from the new hero (1200×630) with new `og:image:alt`. Branch also has landing refresh steps 1 (dark showcase hero) and 2 (template gallery). |
| T-29c | agent2 | Landing refresh step 3: homepage as alternating full-width bands; detail moved to `/features.html` | DONE `22eb4c3` (#84), prod `ab7f248` (#85) | Homepage: hero, stats, templates, editor band, dark style band, tint setup/sections band, domains + trust band, FAQ, closing (about 7,560 px tall on desktop, down from 12,900). Feature rows, section patterns, five-step setup, modules, speed/security and the full included list now live on `landing/features.html` (page TOC, anchors `#editor`, `#style`, `#navigation`, `#pages`, `#patterns`, `#setup`, `#modules`, `#trust`, `#included`). `.html` path because the landing distribution has no directory-index rewrite. Footer Product link 'All features'. |
| T-30 | agent2 | Redesign the admin SPA (app/stage); supersedes T-26 | DONE `00a560b` | Audit `docs/T-30-ux-audit.md`. On app.echo9.net after owner merge (PR #20). |
| T-31 | agent1/agent2 | WYSIWYG site templates (block editor) | DONE | ADR-0003 accepted (`0e575f7`); T-31a–e `9dedac2`, `d04fb49`, `9662205`, `0c6d55d`; T-31f `58c045f`, `96ed354` (2026-11-15: all 3 live sites on blocks, new sites default to blocks; runbook §10). Block editor on `app` too (`VITE_ENABLE_BLOCK_EDITOR` in `main.yml`, PR #22). |
| T-32 | agent1/agent2 | WYSIWYG template admin | OPEN | T-32a `ae07655`, T-32b `6d70bb3` DONE (full page, no side sheet). |
| T-33 | kotter | Split landing preview from production: `develop` deploys only to `preview.echo9.net`, prod `echo9.net`/`www` only from `main` | IN REVIEW (JIN-227: PR-1 additive, PR-2 cutover, rollback branch `kotter/JIN-227-rollback`) | Plan rev 2 on JIN-227 (owner-approved 19 Dec, incl. noindex on preview). New bucket + distribution `9host-landing-preview`, same CSP via headers policy `landing_preview` (+ `X-Robots-Tag: noindex, nofollow`); deploy policy `9host-landing*`. `dev.yml` syncs only the preview pair, `main.yml` only `9host-landing` (`infra/tests/landing-split.test.mjs`). `edge_records.py` maps `preview` to `cloudfront_landing_preview_domain`. CSP rule: loosen before content needs it, tighten only after it is released. |
| T-34 | agent1/agent2 | Template/block tier gating (Pro+ blocks via `tier_config.py` + `FeatureGate`) | TODO | `allowed_blocks` tier values are stored but not enforced. |
| T-35 | agent1/agent2 | T-30 follow-ups | OPEN (partly closed) | Item list below. |
| T-36 | owner | Delete disabled `E164B9WJ8ALT9F` after observation, its expired cert `0c9db415-7a99-4933-864b-eb3967ffc397`, and old origins (API Gateway `uc61iphvod`, S3 `e9lbp-blog.echon9ne.com`, `www.echon9ne.com`) | TODO (owner sign-off) | No access logs existed, so confirm nothing broke first. `get-distribution-config` backup taken 2026-11-12. Frees `echo9.ca`/`www.echo9.ca`. |
| T-37 | owner | `echo9.ca` / `echo9.tech` business site (own distribution, certs, DNS) | Not 9host scope | Other project. |
| T-38 | agent1/agent2 | WYSIWYG follow-ups from the §9 run | OPEN (mostly closed) | Item list below. |
| T-39 | agent1 | Drop the page `body` dual-write and the legacy (no-doc) compile branch after observation (ADR-0003 §4); decide whether to bulk-set `editor=blocks` on sites with no `editor` | TODO | |

Landing production cutover done 2026-11-12 (`echo9.net`/`www.echo9.net` → `9host-landing`); see runbook §6 DONE.

### Customization Build — `T-40`–`T-62` (2026-12, ADR-0004)

> Plan approved on JIN-36; kickoff JIN-37. Contract: [docs/adr/0004-site-style-chrome-and-sections.md](docs/adr/0004-site-style-chrome-and-sections.md). Lead/reviewer: Capper. agent1 = Kotter (backend), agent2 = Pixel (frontend/design), agent3 = Capper's own commits. PRs to `develop`; existing sites stay byte-identical (golden hash corpus, ADR-0004 §6).
>
> **This file is the single home for ticket status and merge hashes.** Hashes are the merge commits on `develop` from `git log --first-parent origin/main..origin/develop` (`develop` = `68c49f0`, `main` = `9e4b270`, 12 Dec 2026). None of these is on `main` yet: the release is PR #74, and the steps are in [docs/RUNBOOK_POST_CUTOVER.md](docs/RUNBOOK_POST_CUTOVER.md) §11. Field shapes are in [docs/SCHEMA.md](docs/SCHEMA.md), endpoints in [docs/API.md](docs/API.md).

| ID | Agent | Task | Status | Notes |
|----|-------|------|--------|-------|
| T-40 | lead | ADR-0004: site style, fonts, header/footer, nav model, section props, schema back-compat | DONE `922cb9e` (#23) | Wave 0. No infra change needed (fonts via existing `/media/*` + SPA `/fonts/`). |
| T-41 | agent1 | A1 Per-site `style` (colours, fonts, radius, spacing, button); validation, storage, CSS vars, derived palette colours, precedence; golden corpus + read-only `--from-table` check | DONE `d920fc7` (#28) | Part 0 `af8c480` (#25): `api/tests/golden/sites/` (32 fixtures), `sites.sha256.json`, `scripts/golden_sites.py`. Part 1 `d920fc7` (#28). Part 2 `1ad518d` (#32): per-renderer `palette_css()` audit. ADR-0004 §1.2 amendment `938b08e` (#33, docs only). |
| T-42 | agent1 | A2 Self-hosted font catalogue, `@font-face` for used fonts only, `ensure_fonts`, `/fonts/{version}/` for the editor | DONE `63d05a7` (#26) | 27 families (24 web fonts + 3 system stacks), catalogue `v1`, 136 woff2 files in `api/fonts/files/`. Touched `dev.yml`/`main.yml` (fonts synced with `font/woff2` content type); see runbook §11 infra table. |
| T-43 | agent1 | B1 Render header/footer config (layouts, sticky, columns, social); per-site override; chrome v2; `chrome-preview` endpoint | DONE `44392ed` (#29) | |
| T-44 | agent1 | C1 Common `section` props on every block (bg, width, padding, align); CSS modules | DONE `ce60e08` (#27) | |
| T-45 | agent2 | C1 React mirror of section props, visual pickers, parity tests | DONE `63b4736` (#30) | Canvas derived colours `15b97d7` (#31). |
| T-46 | agent2 | A3 "Site style" panel with live preview, palettes, font pairings | DONE `4e4ccd6` (#41) | Fresh start of JIN-45 as JIN-85. 12 palettes, 10 pairings. |
| T-46b | agent1 | Hero alt CTA keeps its colour with a site primary; site response exposes `base_renderer` | DONE `9f48cbc` (#42) | |
| T-46c | agent2 | Site style preview uses the site's `base_renderer` | DONE `adf09fe` (#43) | |
| T-47 | agent1 | A4 Real tokens for the five templates (`V0002`); republish script + canvas CSS load tokens and site style | DONE `069ff0e` (#40) | `tokens_schema: 2`, canvas CSS `?version=N`. |
| T-48 | agent1 | B2 Site `nav` model: order, labels, hide, external links, one dropdown level, no-JS mobile menu; nav part of `chrome-preview` | DONE `9384abb` (#39) | |
| T-49 | agent2 | B2/B3 Menu editor and header/footer settings page with previews | DONE `c50bdae` (#48) | |
| T-50 | agent1 | C2a New blocks: Features, Testimonials, PricingTable, FAQ, Stats, ImageText | DONE `c3b730a` (#38) | |
| T-51 | agent1 | C2b New blocks: Team, LogoRow, SocialLinks, ButtonGroup, CardGrid, Banner | DONE `685e385` (#44) | Social URLs `https://` only: `4a5ebee` (#45). Catalogue is now 24 blocks. |
| T-52 | agent2 | C2 React mirrors, Puck fields, parity tests for T-50/T-51; categorised block picker | DONE `b181af0` (#46) | |
| T-52b | agent1 | Site detail exposes the pinned template version's `allowed_blocks` | DONE `e3cdb2a` (#47) | Page-doc saves don't enforce the list yet. |
| T-53 | agent1 → agent2 | C3 Variants on Hero, Gallery, CallToAction, PostList/EventList | DONE `a30dcb4` (#36) + `d6a8b2e` (#37) | Backend #36, React mirror #37. |
| T-54 | agent2 | D1 Section patterns library | DONE `67d3b23` (#49) + `2e39e65` (#51) | 37 section patterns, 9 page layouts, bundled in the SPA. No backend storage or endpoint was needed: inserting a pattern uploads its sample images through the existing `upload-url` + media path. |
| T-55 | agent2 | D2 Autosave with save state and conflict-safe writes; duplicate page | DONE `5cca2b1` (#34) | |
| T-55b | agent1 | Conditional page `PUT` on `if_updated_at` → `409` `code: "conflict"` | DONE `4675eb9` (#35) | |
| T-56 | agent1 → agent2 | D3 Page manager: reorder, set as home, per-page SEO with preview | DONE `060ddb3` (#50) + `fc6ed97` (#55) | Backend #50, UI #55. No page path ever changes, so nav/footer links need no rewrite (ADR-0004 §4). |
| T-57 | agent2 | D4 Guided new-site flow: template → palette/fonts → starter pages → editor | DONE `a6f428c` (#54) | |
| T-58 | agent2 | D5 Editor fixes: cramped canvas, unsaved-changes ConfirmDialog, loading flashes | DONE `c6954a9` (#24) | |
| T-59 | lead | Security review of every new input surface (style, fonts, nav, section props, blocks, patterns) | DONE `2f11ed2` (#56) | JIN-57. Verdict: pass with accepted risks. #56 is the payload corpus (tests only). Findings F-1…F-10, L-1: see "Deferred" below. |
| T-59a | agent1 | Input robustness F-3…F-7 (non-ASCII `version` 500, non-string create fields, `$`-anchored regexes, bidi/C1, legacy font quote) | DONE `b570a76` (#57) | JIN-111 / JIN-117. |
| T-59b | agent2 | Self-host admin + landing fonts (F-2); sanitizer parity nits (F-10) | DONE `e238da3` (#64) | JIN-112. |
| T-60 | agent2 + lead | Visual, responsive and accessibility pass on stage across all five templates | DONE | JIN-58. Pixel's frontend fixes P1–P8 `c14ee8a` (#58). Fix list (K1–K12, P1–P15, R1–R3): JIN-58 `fix-list` document. Test sites (tenant `t60-check`, leave in place): t60-business, t60-band, t60-cv, t60-dev, t60-firm, t60-co (.echo9.net). Contact-page Google Map kept by owner decision (P12). |
| T-60a | agent1 | Primary ink for primary-as-text; musician-band header nav contrast (K1, K2) | DONE `b712f13` (#62) | |
| T-60b | agent1 | Template-default contrast (K5, K6) in a new unpublished version; ButtonGroup secondary contrast (K7) | DONE `0f803e3` (#61) | |
| T-60c | agent1 | Wide sections keep the page gutter on phones (K8) | DONE `47db637` (#60) | |
| T-60d | agent1 | Prose link underline, one h1 per page, reduced-motion scroll, opted-in sites only (K3, K4, K9) | DONE `d480d5e` (#59) | |
| T-60e | agent2 | Canvas mirrors the primary-ink CSS (P14) | DONE `1bec5b3` (#63) | |
| T-60f | agent1 | Template-default contrast on each template's latest version (R1–R3) | DONE `03ef339` (#65) | |
| T-60g | agent2 | Publish the T-60f template versions; re-check 3 on stage | DONE (data only, no PR) | JIN-132. Owner-approved template publishes on the shared table, so they are live on app.echo9.net too: V4 of all five templates (11 Dec 01:15 UTC); V5 of business-generic, personal-resume, professional-services (06:52 UTC); personal-tech V5, musician-band V5, personal-resume V6 (07:53 UTC). Published versions now: business-generic 5, musician-band 5, personal-resume 6, personal-tech 5, professional-services 5. |
| T-60h | agent2 | Editor canvas no longer inherits the admin's `--brand-primary` (P15) | DONE `68c49f0` (#73) | JIN-151. |
| T-61 | lead + agent1 + agent2 | Docs, final report, `develop` → `main` recommendation (owner merges) | DONE (PR #76) | JIN-59. Backend docs and runbook §11 in this PR (JIN-156); frontend docs in Pixel's PR (JIN-157). The final report and the release decision are on JIN-37. |
| T-62 | agent1 → agent2 | Per-section heading/body font (`section.heading_font` / `section.body_font`) | DONE `5fe9ab0` (#53) + `5013eaa` (#52) | Backend T-62a #53, editor T-62b #52. |

#### CSP rollout (T-59 F-1, JIN-135) — merged to `develop`

The owner approved F-1 on JIN-126. Every `.tf` PR here had an owner plan approval; the links are in the runbook §11 infra table.

| ID | Agent | Task | Status | Notes |
|----|-------|------|--------|-------|
| JIN-135 PR-0 | agent1 | Read-only CSP scanner for published sites (`scripts/csp_scan_sites.py`) | DONE `ae89edd` (#66) | |
| JIN-135 PR-0b | agent1 | Puck editors import `no-external.css` (no `rsms.me`) | DONE `bd8b1e9` (#67) | |
| JIN-135 PR-A | agent1 | CSP Report-Only on stage app, sites, `/preview` and landing | DONE `eb0d521` (#68) | Includes JIN-138's `c6be0ad` (drop `rsms.me` from `app_stage`). |
| JIN-141 PR-B | agent1 | Enforce CSP on sites, `/preview` and landing | DONE `7867f4c` (#70) | |
| JIN-135 PR-C | agent1 | Enforce CSP on `app_stage`; prod `app` Report-Only | DONE `7615526` (#71) | |
| JIN-145 PR-D | agent1 | Enforce CSP on prod `app`; drop the transitional font hosts | TODO (draft #72) | Merges only after the release and the JIN-148 gate. |
| — | — | Ignore `.paperclip-inbound/` | DONE `710cc0b` (#69) | `.gitignore` only. |

#### Billing-off grant (JIN-168)

| ID | Agent | Task | Status | Notes |
|----|-------|------|--------|-------|
| JIN-168 | agent1 | While billing is off, every tier gets `custom_domains` + `media_gallery`; per-tenant domain cap (FREE 3, PRO 10, BUSINESS 50); `GET /api/tenant` returns `tier_defaults` / `required_tier` and the frontend reads them | IN REVIEW (#80) | Owner decision 13 Dec (JIN-164). Merging to `develop` releases the prod API. Rollback: revert on `develop`, never `BILLING_ENABLED=true`. FREE domain cap (3) confirmed by Adam, 13 Dec. |

#### November security fixes `SEC-03`–`SEC-31` (15–19 Nov 2026, agent1)

Direct commits to `develop`, not PR merges, made before the T-40 build started. They are in `main..develop`, so PR #74 releases them, but everything except the admin bundle is **already live in production** (one shared stack; see runbook §11). Behaviour and response changes: [docs/API.md](docs/API.md) "Security behaviour". Infra commits and their approval state: runbook §11 infra table.

| ID | Task | Status | Notes |
|----|------|--------|-------|
| SEC-03 | Custom roles can only edit or delete `member` TUSERs | DONE `13553f3` | `403 "Custom roles may only manage: member."` |
| SEC-04 | Re-check the TUSER row on every request; revoke tokens on delete/demote/reset | DONE `1b72d41` | `token_version` on the TUSER row, `tv` claim in the site-login JWT. |
| SEC-05 | TXT ownership proof before Cloudflare/KVS; apex + `www` per domain | DONE `3353145` | `_9host-verify.{domain}` TXT. |
| SEC-06 | API Gateway throttling | DONE `4ea1e51` | `$default` stage: 100 rps, burst 200, shared by all callers. Anonymous routes have their own lower throttles (F-8 / JIN-127, ADR-0005). **Infra.** |
| SEC-07 | Tenant module toggles can't outlive a downgrade | DONE `dd41d91` | |
| SEC-08 | Gallery page is PRO-only | DONE `dd41d91` | A non-PRO site with media loses `/gallery/` on its next publish. |
| SEC-09 | Per-tier storage quota on upload | DONE `a75e9a2` | `413` over quota. |
| SEC-10 | — | no commit found | No commit, code or doc in the repo mentions SEC-10. |
| SEC-11 | Creation caps: 5 tenants per user, sites per tier | DONE `a75e9a2` | |
| SEC-12 | Host binding for `/site/`, draft previews and `/media/` on site hosts | DONE `bdd282f` + `ad7ceae` | Cross-tenant paths return 404 at the edge. **Infra** (edge functions). |
| SEC-13 | — | no commit found | No commit, code or doc in the repo mentions SEC-13. |
| SEC-14 | gsi4 backfill indexes site rows only; slug checks ignore child rows | DONE `c1ae059` | The child-row cleanup (`--cleanup-child-rows --apply`) is manual and has **never been applied**: see "Deferred". |
| SEC-15 | Conditional tenant create | DONE `a75e9a2` | `409` on a lost race. The site-slug race is still open. |
| SEC-16 | Equal-time misses on site login | DONE `4ea1e51` | |
| SEC-17 | Cognito `client_id` check | DONE `de99f3c` | Lambda env `COGNITO_CLIENT_ID`. **Infra.** |
| SEC-18 | Impersonation audit log | DONE `de99f3c` | CloudWatch `audit:` line per impersonated request; no table row. |
| SEC-19 | Sanitize legacy RichText on save | DONE `de99f3c` | |
| SEC-20 | Stop caching the Cognito token; clear impersonation on sign-out | DONE `0894213` | Frontend only. |
| SEC-21 | Domain/site/tenant deletes stop on a Cloudflare or KVS failure | DONE `806f16a` | |
| SEC-22 | Stripe webhook can't resurrect tenants or apply stale events | DONE `41cb787` | |
| SEC-23 | Allowlist billing redirect URLs | DONE `41cb787` | |
| SEC-24 | — | no commit found | No commit, code or doc in the repo mentions SEC-24. |
| SEC-25 | — | no commit found | No commit, code or doc in the repo mentions SEC-25. |
| SEC-26 | Security response headers on every distribution | DONE `76df55a` (IAM) + `0a417f0` (policies) | **Infra.** CSP was added later by JIN-135 (above). |
| SEC-27 | — | no commit found | No commit, code or doc in the repo mentions SEC-27. |
| SEC-28 | Delete media with its site/tenant | DONE `72b4bec` | |
| SEC-29 | `republish_all_sites.py` lists only unless `--apply` | DONE `72b4bec` | |
| SEC-30 | — | no commit found | No commit, code or doc in the repo mentions SEC-30. |
| SEC-31 | Site-login lockout; TUSER password length 8–72 | DONE `4ea1e51` | 5 failures → 15-minute lock (`429`). |

Also in the range: `c88370c` (T-31 `AGENTS.md` note, docs only).

#### `T-35` and `T-38` item lists (moved here from `AGENTS.md`)

**T-35 (T-30 follow-ups)** [agent1/agent2]

| Item | State | Ref |
|---|---|---|
| `GET /sites/{id}/versions` for the rollback list | Remaining | No such route on `develop`. |
| Invite account users by email | Remaining | No invite flow on `develop`. |
| Unsaved-changes guard → `ConfirmDialog` | Closed | T-58 `c6954a9` (#24). |
| `set-state-in-effect` lint debt | Remaining | T-58 recorded 11 pre-existing ESLint problems, unchanged. |
| Loading flashes (tenant badge shows FREE, user menu "Signed in ?") | Closed | T-58 `c6954a9` (#24). |
| Tier shows Free when impersonating `jinks` but VIP otherwise | Not verified | T-58 removed the "Free while loading" flash, which may have been the cause. Re-check on stage while impersonating. |

**T-38 (WYSIWYG follow-ups from the §9 run)** [agent1/agent2]

| Item | State | Ref |
|---|---|---|
| Render template `header`/`footer` config | Closed | T-43 `44392ed` (#29). |
| `republish_all_sites.py` loads pinned template tokens | Closed | T-47 `069ff0e` (#40). |
| Editor-canvas CSS endpoint applies tokens | Closed | T-47 `069ff0e` (#40): `GET /api/templates/{slug}/css?version=N`. |
| Template version diff summary | Remaining | Not built. |
| Template editor canvas cramped below ~1600px | Closed | T-58 `c6954a9` (#24). |

#### Deferred and follow-up work (open after T-61)

| ID | Agent | Task | Status | Notes |
|----|-------|------|--------|-------|
| T-60 polish K10 | agent1 | Duplicate "Main" nav label | TODO | JIN-58 `fix-list`, polish. |
| T-60 polish K11 | agent1 | Lazy logo with no size (0×0 focus target; still on t60-band) | TODO | JIN-58 `fix-list`, polish. |
| T-60 polish K12 | agent1 | Hero-announcement gap on mobile | TODO | JIN-58 `fix-list`, polish. |
| T-60 polish P9 | agent2 | Guided-flow resume; Puck internals | TODO | JIN-58 `fix-list`, polish. |
| T-60 polish P10 | agent2 | Page editor at 360 px wide | TODO | JIN-58 `fix-list`, polish. |
| T-60 polish P11 | agent2 | Admin layout polish | TODO | JIN-58 `fix-list`, polish. |
| F-8 | agent1 | Anonymous-route throttles (per-client WAF limits rejected on cost) | IN REVIEW | JIN-127, ADR-0005. Owner rejected the WAF on cost (20 Dec 2026, PR #156 closed) and chose separate $0 route throttles for site-login, template CSS, health and the Stripe webhook. Not per-client. |
| CSP PR-D | agent1 | Enforce CSP on prod `app.echo9.net` | BLOCKED | Draft #72 (JIN-145). Gate: JIN-148 (A1–A11 on prod against the new bundle), after the release. |
| JIN-140 | agent1 | Allow only the Cloudflare Web Analytics beacon on tenant sites | BACKLOG | Owner decision (JIN-126): blocked for now. |
| SEC-14 cleanup | owner | Remove leftover gsi4 keys from child rows: `backfill_gsi4_sites.py --cleanup-child-rows --apply` | TODO (owner decision) | Never applied: the read-only run on 12 Dec found 5 child rows. Slug checks already ignore them. |
| JIN-62 | agent1 | Block links to `/gallery/` on sites without the gallery page (SEC-08) | BACKLOG | Needs owner sign-off: changes published output. Moot while billing is off: JIN-168 gives every tier the gallery page. |
| L-1 / F-9 | — | NUL/control characters kept in rich text; `data:image/svg+xml` hrefs in rich text | Accepted risk | T-59 report (JIN-57). L-1 is pinned as a strict `xfail` in `api/tests/test_security_corpus.py`. |
| T-52b follow-up | agent1 | Enforce `allowed_blocks` on page-doc saves | TODO | Today the list only drives the editor's picker. |
| SEC-15 follow-up | agent1 | Site-slug create race | TODO | Recorded in the SEC-15 commit as still open. |
| Flaky vitest teardown | agent2 | `src/__tests__/page-manager-ui.test.tsx` sometimes leaves a Radix `react-focus-scope` timer that calls `dispatchEvent` after jsdom teardown. Vitest reports an unhandled error and exits 1 although every test passes | TODO | Seen in 1 of 4 runs on `68c49f0` (1187 tests passed; JIN-59 `verification` document). Not a test failure; re-run if CI hits it. |
| JIN-190 (C2) | agent2 | echo9.net template thumbnails re-shot with each template's own palette and font preset (business sandstone, services coastal, résumé harbour, musician midnight, personal-tech night-forest), responsive 560/1120 (+1600/2048) WebP, light `.showcase-label` chip, no marquee stagger | DONE | `scripts/landing-thumbs/` (JIN-221/222/223). #102 (develop) / #103 (main), prod d0ccba3. |
| JIN-191 (C3) | agent2 | echo9.net product frames (editor blocks, site style, add a section) re-shot from today's mint app at develop db53a4c; `<picture>` with 358 CSS px phone crops (720/1080w) at ≤ 640 px and 800/1600w desktop frames, `sizes` per layout, new alts | DONE #104 (develop decd6e8) / #105 (main 2a3aed2), prod run 49480960451 | `scripts/landing-thumbs/c3-*.mjs` (JIN-229 step 1, JIN-230 step 2). Old `editor-blocks.webp`, `site-style.webp`, `section-patterns.webp` kept for one release; JIN-234 removes them (not before 22 Dec 2026). |

---

## Save Points

> **Use when pausing work.** Document where you stopped and what to do next.

### Next Task Batches — Web Hosting (2026-03-15)

Optimized for **concurrent agent work**. See [docs/WEB_HOSTING_PLAN.md](docs/WEB_HOSTING_PLAN.md) for full plan.

### Batches 9–16 — ✅ Complete (2026-03-16)

| Batch | Agent 1 (Backend) | Agent 2 (Frontend) | Concurrency |
|-------|-------------------|--------------------|-------------|
| **9** | 1.88 Storage tracking, 1.90 Sites S3, 1.91 Media S3 | 2.90 Content editor shell | agent1 + agent2 |
| **10** | 1.89 Upload size enforcement, 1.93 Content entities, 1.94 Module defs | 2.89 Module marketplace expansion (← 1.94) | agent1 → agent2 |
| **11** | 1.95 Content CRUD API | 2.91 Blog editor, 2.92 Events editor (← 1.95, 2.90) | agent1 → agent2 |
| **12** | 1.96 Site publish API | 2.93 Media editor, 2.94 Branding editor (← 1.95, 2.90) | agent1 + agent2 |
| **13** | 1.96b Rollback API | — | agent1 only |
| **14** | 1.97 Site content origin, 1.98 Default site resolution | — | agent1 only |
| **15** | 1.99 Custom domain ACM, 1.100 Domain activation | — | agent1 only |
| **16** | 1.100b EventBridge ACM validation | — | agent1 only |

> **Arrows (←)** = depends on. Batches are sequential; agents within a batch run concurrently.
> **Parallel start (no deps):** 1.88, 1.90, 1.91, 1.94, 2.90.

### Save Point: Web Hosting MVP complete (2026-03-16)

**Status:** All Web Hosting batches 9–16 complete. Tasks 1.88–1.100b, 2.89–2.94 done. Deploy Staging GHA passing.

**Completed this session:**
- **1.100b** — ACM validation via EventBridge: rule on `aws.acm` cert status → Lambda 9host-acm-handler. On ISSUED: add alias, update domain → ACTIVE. Zero polling.

**Completed (batches 9–16):**
- 1.88–1.91 Storage, upload limits, Sites S3, Media S3
- 1.93–1.96b Content entities, CRUD API, publish, rollback
- 1.97–1.100b Site content origin, default site, custom domain ACM, domain activation, EventBridge validation
- 2.89–2.94 Module marketplace expansion, content editor shell, blog/events/media/branding editors

**Next:** Published Site Viewing (1.107–1.111, 2.98) or Post-MVP deferred. See batches below.

### Batches 17–20 — Published Site Viewing (2026-03-17)

| Batch | Agent 1 (Backend) | Agent 2 (Frontend) | Concurrency |
|-------|-------------------|--------------------|-------------|
| **17** | 1.107 Site-slug resolution, 1.108 CF Function path format | — | agent1 only |
| **18** | — | 2.98 RootRoute redirect with tenant_slug (← 1.107) | agent2 only |
| **19** | 1.109 Publish template-aware rendering, 1.110 Media origin | — | agent1 only |
| **20** | 1.111 Publish media URLs (← 1.110) | — | agent1 only |

> **Execution order:** 17 → 18 (agent2 can start after 1.107). 19 and 20 sequential.

---

### Previous Task Batches (1.76–1.84, 2.75–2.87) — ✅ Complete

All prior batches complete. See plan evaluation roadmap below for reference.

### Plan Evaluation Roadmap (1.76–1.81, 2.77–2.82) — ✅ Complete

From Plan Evaluation Feedback (plan_evaluation_feedback_9e308802). Suggested execution order (all done):

1. **1.76** → **1.77** (GSI + slug validation) ✅
2. **2.77** (slug check UI) ✅
3. **1.79** → **2.80** (preview API + UI) ✅
4. **1.81** → **2.81** (DNS verification + wizard) ✅
5. **1.78** (wildcard routing) ✅
6. **1.80**, **2.78**, **2.79**, **2.82** ✅

---

### Save Point: agent2 tasks 2.75, 2.78, 2.82 (2026-03-12)

**Status:** agent2 tasks 2.75, 2.78, 2.82 complete. Merged into `develop` via branch `agent2/task-2.75-2.78-2.82`.

**Completed this session:**
- **2.75** — Site login: 503 → "Service unavailable", auth failure → "Invalid username, password, or site"
- **2.78** — Echo9 branding: index.css brand colors (teal), layouts + sidebar
- **2.82** — UpgradePrompt component; FeatureGate default fallback; link to settings/billing

**Next:** 2.77 (Real-time Slug Check), 2.79 (Module Marketplace), 2.80 (Site Previewer), 2.81 (Domain Wizard).

---

### Save Point: CORS fix deployed (2026-03-12)

**Status:** Task 1.51 complete. CORS errors after sign-in resolved — Lambda was failing with ImportError (billing_handler, stripe_helpers untracked). Committed both files, added PATCH to API Gateway CORS allow_methods. Deploy Staging succeeded. stage.echo9.net operational.

**Completed:** 1.0–1.51, 2.0–2.54, 3.1. Stripe checkout/portal backend in place.

**Next (priority order):**
1. **3.2** — Map Stripe subscription status → FeatureFlag tier (agent3)
2. **3.3** — Upgrade/downgrade flows and webhooks (agent3)
3. **2.24** — Billing / upgrade UI (agent2, depends on 3.1, 3.2)
4. **2.25** — Stripe checkout flow (agent2, depends on 3.1)

### ~~Save Point: Navigation & CRUD bugfixes (2026-03-11)~~ Superseded

**Status:** 1.35, 2.33, 2.26, 2.34 complete. Superseded by CORS fix save point.

### ~~Save Point: Superadmin Portal & Post-Login Routing (2026-03-11)~~ Superseded

**Status:** agent2 tasks 2.20, 2.23, 2.27, 2.28, 2.29, 2.30, 2.31, 2.32 complete. Superadmin portal is built (`/admin`, `/admin/tenants`, `/admin/templates`), post-login routing correctly directs superadmins to `/admin` and single-tenant users to `/:tenantSlug`. Site template selection integrated into site creation.

**Next:** agent3 Stripe integration (3.1–3.3) and agent2 billing UI (2.24–2.25), or agent2 Create Tenant UI for Superadmin (2.26).

### ~~Save Point: Templates backend complete (2026-03-11)~~ Superseded

**Status:** agent1 tasks 1.0–1.33 complete (module_overrides, resolved_features, PATCH admin tenants, templates CRUD, template_id on sites, seed templates in CI). agent2 tasks 2.0–2.19, 2.21, 2.22 done (resolved features, superadmin edit tenant, templates UI, module_overrides editor).

**Next:** agent2 tasks 2.20 (template selector in Add site flow), 2.23 (show template on site cards/detail). Then agent3 Stripe (3.1–3.3) and 2.24–2.25 billing UI.

### ~~Save Point: Batch 1 complete (Phase 2)~~ Superseded

### ~~Save Point: SSL certificates created (Phase 1)~~ ✅ Complete

**Status:** SSL certs validated. GitHub repo vars added. Tasks 1.0–1.24, 2.0–2.13 complete.

---

## Schema Reference (from orangewhip.surf)

9host uses **DynamoDB single-table design** like orangewhip, extended for multi-tenancy:

| Orangewhip (single-tenant) | 9host (multi-tenant) |
|---------------------------|----------------------|
| `USER#{sub}` + `PROFILE` | `TENANT#{slug}#USER#{sub}` + `PROFILE` |
| Single band | Multiple tenants via `TENANT#{slug}` prefix |
| Cognito groups (admin, manager, editor, band) | Cognito groups + tenant membership |
| No tenant slug in URL | `tenant_slug` from subdomain (e.g. `{tenant}.echo9.net`) |

---

## Feature Tiers

| Tier | Custom Domains | Advanced Analytics | Payment | Assignable by |
|------|----------------|-------------------|--------|---------------|
| Free | ✅ while billing is off (JIN-168), ❌ with billing on | ❌ | — | superadmin |
| Pro | ✅ | ✅ | Stripe | superadmin, checkout |
| Business | ✅ | ✅ (+ more) | Stripe | superadmin, checkout |
| VIP | ✅ | ✅ (+ more) | — | superadmin only |

VIP: friends/family, same features as Business, no payment. Only superadmin can assign. Non-VIP users do not see VIP tier exists. See [docs/TIERS.md](docs/TIERS.md) for extensibility.

---

## Roborev

- Run `roborev status` to check daemon and review queue.
- Run `roborev fix` to auto-fix unaddressed findings.
- Run `roborev refine` to apply fixes and re-check.
- **Required:** Iterate (`roborev fix` → `roborev refine` → commit if needed) until Roborev reports 0 issues. Do not stop with unresolved findings.
- If blocked: mark task as `BLOCKED` in this file.

---

## Blocked / Notes

- **CloudNS vs Route 53:** CloudNS is manageable — official Terraform provider (ClouDNS/cloudns) exists. Tasks 1.11–1.12 automate DNS. **Alternate:** migrate echo9.net to Route 53 for native ACM auto-validation and CloudFront integration; larger migration, no third-party API.
- **CI permissions:** Deploy policy includes S3 bucket read (GetAccelerateConfiguration, GetBucketRequestPayment, GetEncryptionConfiguration, etc.), CloudFront ListTagsForResource, Cognito GetUserPoolMfaConfig/SetUserPoolMfaConfig, Secrets Manager GetResourcePolicy for OpenTofu plan/apply, and IAM self-update (ListPolicyVersions, CreatePolicyVersion, etc.) for deploy policy changes.
- **DynamoDB:** Table-level `hash_key`/`range_key` deprecated (provider does not support table-level `key_schema`). GSI blocks migrated to `key_schema`.
