# 9host — Post-Cutover Runbook (autonomous, 2026-11-12 →)

For a fresh Commander agent. Read this file, `AGENTS.md`, `CLAUDE.md` and `GLOSSARY.md` first. `docs/UNATTENDED_ORCHESTRATION.md` §6–§7 hold the history and the full ticket specs for `T-13`–`T-19`. This file overrides them where they conflict.

> **Releasing `develop` to `main` (PR #74, Dec 2026): §11.** It has the owner's pre-checks, the required bundle backup, what the merge does, the rollback rules (never revert `main`) and the infra approval table.

---

## 1. Current state (verified 2026-11-12)

- **Live:** `develop` and `main` are both deployed (PR #17, merge `440f83a`, 2026-11-12). Tasks A–F and §7 items 1–5 are done; landing cutover done (§6 DONE). Baselines: pytest 360, vitest 43, edge 21. **Next run: §8.**
- **Admin SPA:** `app.echo9.net` (prod) and `stage.echo9.net` (staging).
- **Tenant sites:** `*.echo9.net` is served as static HTML by CloudFront `E1P9K5ZO6DTDWR` (`d2nqdv42n1qlhv.cloudfront.net`) via `cf-site-content.js` + KVS `9host-site-hosts-kvs` (`arn:aws:cloudfront::452644920012:key-value-store/10537886-08ea-4b05-87c9-68a1684e6f41`). Unmapped hosts return 404.
- **Admin SPA distributions:** production `E26B25DDJUH6YE` (`d1y8o0nam8q0rq`), alias `app` only (`prod` retired, NXDOMAIN); staging `E1NLQ7KZ99HQJ5` (`d327su5s05gt98`).
- **Landing (LIVE 2026-11-12; split by T-33):** `echo9.net` and `www.echo9.net` → CloudFront `EYLR0G6R8Z1BK` (`dggrw8k6efaha.cloudfront.net`), bucket `9host-landing`, synced from `landing/` by `main.yml` only. `preview.echo9.net` → distribution `9host-landing-preview` (`tofu output cloudfront_landing_preview_domain`), bucket `9host-landing-preview`, synced by `dev.yml` only, with `X-Robots-Tag: noindex, nofollow`. A `develop` merge shows on preview only; the apex and `www` change only with a `develop` → `main` release. Not a tenant site; never in the KVS.
- **Custom domains:** Cloudflare for SaaS on zone `echonin9.com` (fallback origin `proxy.echonin9.com`, Worker `9host-custom-domain-proxy`). Customers point `CNAME`/`ALIAS -> proxy.echonin9.com` plus a `_cf-custom-hostname` TXT.
  - Live: `oliverjinks.com` and `www.oliverjinks.com`.
  - Live: `jinks.ca` (ACTIVE 2026-11-12, KVS key present, 200). `www.jinks.ca` is not configured (no Cloudflare custom hostname, no KVS key).
- **Published sites** (tenant `jinks`). Republished 2026-11-12 with root-relative links:

  | Subdomain | Site ID |
  |---|---|
  | `jinks4` | `80e9d9b4-3695-4bce-bebb-188cb01e8e15` |
  | `jinks-ca` | `8e19335e-8c56-4668-a900-6fff06bc507c` |
  | `oliverjinks-com` | `4ee567a5-e8a7-4164-9bdb-2a2cab21868a` |

- **Baseline checks (all must stay green):**
  - `cd api && ../.venv/bin/pytest -q` (361)
  - `npm --prefix frontend test -- --run` (43)
  - `npm --prefix frontend run build`
  - `node --test infra/tests/*.test.mjs` (21)
  - `scripts/build-lambda-package.sh && AWS_PROFILE=echo9 AWS_REGION=us-east-1 tofu -chdir=infra validate`

## 2. Guardrails (hard rules)

1. **Branches:** work on `develop` only. Commit per ticket as `agent{N} task {T-XX}: ...` with the `Co-Authored-By` trailer from the session. **Never push to or merge into `main`**; the owner merges `develop` → `main` after reviewing staging.
2. **`develop` CI applies the shared OpenTofu state, which includes production infrastructure** (one state for staging and production distributions, Lambda, DynamoDB). Treat every push of a `.tf` change as a production change: plan locally first, and say in the commit message what it changes.
3. **Local tofu:**
   - **Root config:** init with `-backend-config="bucket=9host-tofu-state-452644920012" -backend-config="key=9host/terraform.tfstate" -backend-config="region=us-east-1" -backend-config="dynamodb_table=9host-tofu-state-lock"`, and pass `-var='github_org_repo=EchoNin9/9host' -var='domains=["echo9.net"]'`.
   - **Applying:** `tofu plan -out=<file>`, then `tofu show <file>`, then `tofu apply <file>`. Applies without a reviewed plan are refused by the session's safety checks.
   - **`infra/cloudns`:** state is local and manages only the zone (`T-24`). The `echo9.net` edge records (`app`, `sites-origin`, `tools`, `preview`) are managed by `infra/cloudns/scripts/edge_records.py` (dry run by default; `--apply` to write; the dry run must show the intended change only). Pre-T-24 state backup: `infra/cloudns/terraform.tfstate.pre-T24.backup`.
4. **ClouDNS edits:** allowed only on zone `echo9.net`, and only for the records named in a task. **Never read or edit `jinks.ca`** (owner's personal zone and a real-customer test). Never touch MX/NS/TXT mail records anywhere.
5. **AWS:** `--profile echo9`, `us-east-1`, account `452644920012`. Only modify or delete resources named `9host*` or listed here.
   - Do not touch `E164B9WJ8ALT9F` (disabled 2026-11-12; deletion is `T-36`, owner sign-off), `E1S4CU3NV8WOAL` (URL shortener), or any non-9host distribution or certificate.
   - The local AWS CLI is old and lacks `cloudfront-keyvaluestore`; use boto3 from `.venv` for KVS.
6. **Secrets:**
   - Cloudflare for SaaS credentials are in AWS secret `9host-cloudflare`; ClouDNS in `9host-cloudns`.
   - A Workers-only deploy token is in local `.env.cloudflare` (`CLOUDFLARE_WORKERS_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`).
   - Never print secret values.
7. **Stop and ask the owner** before:
   - anything irreversible not listed here;
   - any change to `echo9.net` / `www.echo9.net` DNS;
   - removing aliases from `E164B9WJ8ALT9F`;
   - anything that would take a live site offline.
8. **Delegation:** the Commander keeps its context lean.
   - Use **Opus** subagents for code tickets (`T-13`, `T-14`, `T-15`, `T-17`, landing site) and **Sonnet** for checks, packaging and reviews.
   - Brief each subagent with exact file ownership, acceptance criteria and test commands. Subagents never commit, never push and never apply infrastructure.
   - The Commander reviews `git diff --stat` plus test output, commits, pushes, and watches CI (`gh run watch <id> --exit-status`), fixing failures until green.

---

## 3. Tasks (do in this order)

### A. Confirm `jinks.ca` activation (read-only)
- Poll the domain row (`TENANT#jinks` / `DOMAIN#jinks.ca`) via `custom_domain_handler.refresh_domain_status` (run from `api/` with env `CLOUDFLARE_SECRET_ARN=9host-cloudflare DOMAINS=echo9.net SITE_HOSTS_KVS_ARN=<KVS ARN>`), until it is `ACTIVE` and the KVS has a `jinks.ca` key.
- Then `curl https://jinks.ca/` should return 200. Allow about 1 minute of 404 after activation while the KVS propagates.
- **Do not change `jinks.ca` DNS.** If it is still pending after 24h, report the `verification_errors` to the owner.

### B. Republish the 3 sites (owner item 2)
- Republish each site above through the app's own publish path in `api/publish_handler.py`; don't hand-write S3 objects.
- **Acceptance:**
  - `published_version` increments.
  - `https://<slug>.echo9.net/` returns 200, and its HTML contains root-relative links (`href="/blog/"`) and no `/site/jinks/`.
  - `oliverjinks.com` still returns 200.
- Invalidate `E1P9K5ZO6DTDWR` `/*` afterwards.

### C. Retire `prod.echo9.net` (owner item 3)
- **Before:** check `app.echo9.net` serves the current bundle and that nothing in the repo (frontend env, Cognito, docs) still points users at `prod`.
- **Changes:**
  - Remove `prod.{d}` from the production distribution aliases and the `aws_acm_certificate.main` SANs in `infra/` (create-before-destroy cert replacement; the `stage` and `app` validation CNAMEs already exist).
  - Remove `https://prod.*` from the Cognito callback and logout URLs.
- **Apply:** plan locally, push to `develop`, watch CI.
- **After CI is green:** delete ClouDNS `echo9.net` records `740575166` (CNAME `prod`) and `740290818` (its ACM validation CNAME) via the API. Verify the IDs and hosts first.
- **Acceptance:** `prod.echo9.net` no longer resolves; `app.echo9.net` and `stage.echo9.net` still return 200 and login works.

### D. `T-19` — post-deploy runtime verification (owner item 4)
- Run the checks in `UNATTENDED_ORCHESTRATION.md` §7 `T-19` against the live stack and append a pass/fail table there:
  - a draft-preview link loads, and a tampered token gets 403;
  - Lambda logs show no `MissingDependencyException` or "falling back to get_user";
  - publishing writes the subdomain KVS key;
  - the Edge & Domains panel hides `__` keys;
  - TUSER site-login, with a manager able to edit.
- Every failure becomes its own `T-2x` ticket, fixed via subagent and pushed to `develop`.
- Browser checks: use the claude-in-chrome tools if available. Otherwise mark those rows "needs owner" — do not guess.

### E. `T-13`–`T-18` — follow-on tickets (owner item 5)
- Implement per `UNATTENDED_ORCHESTRATION.md` §7, one commit and push per ticket, CI green before the next.
- `T-15` starts by proving or disproving the custom-role gap with a failing test.
- **Additions to `T-16`:** fix the ClouDNS provider read bug, either by pinning or upgrading the provider if a fixed version exists, or by moving the three `echo9.net` edge records to an API script. Then drop the `-refresh=false` rule from this file.
- **Additions to `T-18`:**
  - Reserve platform hostnames as tenant site slugs: `app`, `stage`, `prod`, `www`, `tools`, `sites-origin`, `proxy`, `preview`, `api`, `admin`. Enforce it in slug validation (`api/validate_slug_handler.py` and the site create/update path) with a test.
  - Optionally move `CLOUDFLARE_WORKERS_TOKEN` deploys into CI.

### F. Standalone `(www.)echo9.net` landing site (owner item 6)
- **Owner decision 2026-11-11:** the landing page is its own website, not a tenant site. Never map it in the KVS. Keep `serve_landing_domain = false` and `landing_site = null`.
- **Staging URL: `preview.echo9.net`.** It's a specific alias, allowed alongside `*.echo9.net` on another distribution. Reserve `preview` as a slug (task E/`T-18`) before going live.
- **Since T-33 (JIN-227):** two buckets and two distributions, with the same landing CSP on both.
  - `develop` (`dev.yml`) syncs `landing/` to `9host-landing-preview` and invalidates `9host-landing-preview`, which serves **only** `preview.echo9.net` and adds `X-Robots-Tag: noindex, nofollow`.
  - `main` (`main.yml`) syncs to `9host-landing` and invalidates `EYLR0G6R8Z1BK`, which serves **only** `echo9.net` and `www.echo9.net`.
  - `infra/tests/landing-split.test.mjs` pins the split; `infra/tests/landing-preview.test.mjs` pins preview as a copy of the apex distribution.
  - The two response headers policies (`landing`, `landing_preview`) read the same `local.csp_policies["landing"]`, and a `develop` merge applies infra to both at once. So **loosen the landing CSP before content needs it, and tighten it only after that content is released to `main`.**
  - The steps below are the original (pre-T-33) build record.
- **Build:**
  - A small static site, either in a new top-level `landing/` folder (plain HTML/CSS) or a minimal Vite build, using `docs/ui-mockups.html` as the design reference. It must include the `⚡ Echo9 Tools (tools.e9.cx ↗)` button.
  - It must not expose tenant domains, subdomains or KVS entries (SPEC Public Landing Security Rule).
- **Infrastructure:**
  - Add OpenTofu resources: S3 bucket `9host-landing` (private, OAC) and CloudFront distribution `9host-landing` with alias `preview.echo9.net` and the existing `*.echo9.net` wildcard cert.
  - Add a ClouDNS `CNAME preview -> <landing dist>` in `infra/cloudns` (with `-refresh=false`).
  - Add a CI step to sync `landing/` to the bucket and invalidate it.
- **Acceptance:** `https://preview.echo9.net/` returns 200 with the landing page; `tools.e9.cx` button present; no tenant data.
- **STOP after staging.** The production cutover needs the owner, because `echo9.net` / `www.echo9.net` are held by the non-9host distribution `E164B9WJ8ALT9F`:
  - remove those aliases there;
  - add them to `9host-landing` (the apex needs a cert covering `echo9.net`);
  - change ClouDNS `@` (`180304152`) and `www` (`180304155`), currently web redirects to `tools.e9.cx`.
  Write the exact cutover steps into this file and report.
- **Report only, don't fix:** `E164B9WJ8ALT9F` has an **EXPIRED** `echo9.net` certificate (HTTPS broken for `echo9.ca`, `echo9.tech`, `echonin9.com` aliases there).

---

## 4. Definition of done for this runbook
- A–F complete, or blocked with a clear owner question.
- All baseline checks green.
- The last `develop` CI run green.
- `AGENTS.md` ticket checkboxes and this file's task list updated with outcomes and commit SHAs.
- Final report to the owner: what changed in production, what is waiting for them (landing cutover, `develop` → `main` merge), and any new tickets.

---

## 5. Outcomes (2026-11-12, Commander run)

| Task | Outcome | Commits |
|---|---|---|
| A. `jinks.ca` | **Still `PENDING_VALIDATION`** at 07:47 UTC, `verification_errors: []`, no KVS key. Waiting on Cloudflare; re-check with `refresh_domain_status`. Escalate to the owner if still pending 24h after the DNS change. | — |
| B. Republish | Done via `publish_handler._publish_site`. jinks4 v17→18, jinks-ca v1→2, oliverjinks-com v4→5. All 200, root-relative links, no `/site/jinks/`. `oliverjinks.com` 200. Invalidation `IL33NWU7ETAWGB2H75Q4WOQQA`. | — (data only) |
| C. Retire `prod` | Done. Cert replaced without the prod SAN, prod alias removed from `E26B25DDJUH6YE`, Cognito prod URLs removed. ClouDNS `740575166` + `740290818` deleted (owner-approved). `prod.echo9.net` is NXDOMAIN. `app`/`stage` 200, owner verified superadmin login on `app`. | `318938f`, `c75b9bc` |
| D. `T-19` | All automated checks pass (results table in `UNATTENDED_ORCHESTRATION.md` §7). **Needs owner:** Edge & Domains panel in a browser; live manager TUSER login + edit. | `d8c90e2` |
| E. `T-16` | CI test gate (pytest/vitest/build/edge) before AWS creds; CI on Node 22; deploy-role KVS key actions scoped to the KVS ARN (policy compacted to 5986/6144 chars); `tofu fmt`. ClouDNS provider bug **not** fixed upstream → `T-24`. | `e549b3d`, `ce1e516`, `1398c06` |
| E. `T-14` | Atomic `update_site`, S3 prefix cleanup on site/tenant delete, migration marker on tenant create. | `e61f57b` |
| E. `T-13` | All legacy handlers on `RequestContext`; `auth_helpers.py` / `with_tenant` deleted. Auth now runs before input validation (401/403 instead of 400). | `9033b46` |
| E. `T-15` | Gap was real (custom role with `sites` permission got 403). Content routes now honour `permissions.sites`. Other permission keys → `T-23`. | `519e416` |
| E. `T-17` | Tenants/domains get `gsi3` `ENTITY#…` keys; superadmin lists query instead of scan; CI backfill step. | `f26969b` |
| E. `T-18` | Reserved slugs (`api/reserved_slugs.py`), platform hosts incl. `app.`, link `rel`, Cloudflare poll throttle, console polish. **Edge-function part reverted:** the new `cf-site-content.js` threw `FunctionExecutionError` in the real runtime and all tenant sites returned **503 for ~15 min** (07:30–07:45 UTC) → `T-21`. Production `/media/*` behaviour not done (needs `.tf`) → `T-22`. | `53a27b4`, `3394394`, `aa3ad44` |
| `T-20` (new, owner) | Platform admins listed in their own section of the superadmin Users console; Lambda gets `cognito-idp:ListUsersInGroup`. | `7d2c0d4` |
| F. Landing | Live at `https://preview.echo9.net/` (CloudFront `EYLR0G6R8Z1BK` / `dggrw8k6efaha.cloudfront.net`, bucket `9host-landing`). 200, tools.e9.cx button, custom 404, no tenant data. ClouDNS `preview` CNAME applied with `-target`. **Production cutover waits for the owner** (§6). Since T-33, `preview` is on its own distribution and bucket (`9host-landing-preview`); see §3 F. | `7eeb732` |

### New tickets
- `T-21`: Re-land the `X-Forwarded-Host` proxy-secret check in `cf-site-content.js` (code in `53a27b4`). First find the runtime error with `aws cloudfront test-function` against the DEVELOPMENT stage; add a CI step that runs `test-function` before the function is published. Then the Worker secret + `__proxy_secret__` KVS key rollout (order in the `53a27b4` report: Worker secret → Worker deploy → KVS key).
- `T-22`: Add the `/media/*` cache behaviour to the production Admin SPA distribution (staging has it).
- `T-23`: Enforce the remaining CustomRole permission keys (`domains`, `analytics`, `settings`, `users`) server-side.
- `T-24`: ClouDNS provider read bug (`retrec.priority` string vs number, unfixed in 1.3.3): upstream fix to `cloudns-go`, or move the `echo9.net` edge records to an API script and keep only the zone in tofu.
- `T-25` (owner, report only): `E164B9WJ8ALT9F` has an **expired** `echo9.net` certificate; HTTPS is broken for its `echo9.ca`, `echo9.tech`, `echonin9.com` aliases.
- `T-26` (owner decision): Align the Admin SPA with `docs/ui-mockups.html` screens 2–4. Today it matches the information architecture only: shadcn/teal theme vs the mockup's dark/coral/Geist (L); Sites cards lack live URLs, version, inline Publish/Rollback (M); sidebar tenant-switcher card (M); domains as a single status table (M); superadmin edge kvs grid + Cognito/TUSER cards (M). The landing page (screen 1) already matches. Keep `proxy.echonin9.com` (the mockup's `proxy.echo9.net` is wrong).

## 6. Landing production cutover (owner-run; do not automate)

The wildcard cert (`aws_acm_certificate.wildcard`) already includes the `echo9.net` apex, and `www` is covered by `*.echo9.net`. No cert change is needed.

1. **Pre-checks:**
   - The wildcard cert is `ISSUED` with SANs `*.echo9.net` and `echo9.net`.
   - `https://preview.echo9.net/` returns 200.
   - `preview` is reserved (done in `T-18`).
2. **Remove `echo9.net` and `www.echo9.net` from `E164B9WJ8ALT9F`:**
   - `get-distribution-config`, edit `Aliases`, then `update-distribution --if-match <ETag>`, and wait for `Deployed`.
   - Its cert is expired, so the update may be rejected (`InvalidViewerCertificate`). If so, attach a valid cert for its remaining aliases in the same update.
   - There's no visitor impact: those names are currently ClouDNS web redirects, not pointed at that distribution.
3. **Add the aliases to `9host-landing`:**
   - In `infra/landing.tf`, add `echo9.net` and `www.echo9.net` to the landing aliases.
   - Keep `serve_landing_domain = false` and `landing_site = null`.
   - Plan locally (expect only an in-place `aws_cloudfront_distribution.landing` alias change), then push to `develop`.
   - `CNAMEAlreadyExists` means step 2 isn't finished.
4. **Update ClouDNS (`echo9.net` only):**
   - Verify `180304152` = `@` WR and `180304155` = `www` WR.
   - Delete `180304152`, then add an `ALIAS @ -> dggrw8k6efaha.cloudfront.net` (TTL 300).
   - Delete `180304155`, then add a `CNAME www -> dggrw8k6efaha.cloudfront.net`.
   - Do each delete and add back to back. Leave `tools` alone.
5. **Verify:**
   - `echo9.net` and `www.echo9.net` return 200 with the landing page and the tools button.
   - `tools.echo9.net` still returns 301.
   - Tenant subdomains still work.
   - Invalidate `EYLR0G6R8Z1BK` `/*` (apex and `www` only since T-33; `preview.echo9.net` is `9host-landing-preview`, `tofu output -raw cloudfront_landing_preview_distribution_id`).
6. **Rollback:**
   - Recreate the WR records `@` and `www` -> `https://tools.e9.cx` (301).
   - The aliases can stay on the landing distribution.

## 7. Next run (fresh Commander, from 2026-11-13)

Same guardrails (§2) and workflow: one commit + push to `develop` per ticket, CI green before the next, never push to `main`. Run the baseline checks (§1) first; expected counts now: pytest 337, vitest 43, edge 19.

Order and acceptance:
1. **A carry-over: `jinks.ca`.** Poll as in §3 A. If `ACTIVE`, confirm the KVS key and that `https://jinks.ca/` returns 200. If still pending, report `verification_errors` and do not touch its DNS.
2. **`T-21` edge proxy-secret check** (Opus).
   - Start from the reverted code in `53a27b4` (`git show 53a27b4 -- infra/cf-site-content.js infra/tests/edge-functions.test.mjs`).
   - Find the runtime error that made every request 503. Reproduce it with `aws cloudfront test-function` on a scratch function `9host-site-content-t21` (create, test, delete). **Never `update-function` / `publish-function` the live `9host-site-content`.** CI deploys it.
   - Add a CI step that runs `test-function` against the DEVELOPMENT stage before the publishing apply. The deploy role must allow `cloudfront:TestFunction`; watch the 6144-char policy limit (currently ~6060).
   - Acceptance:
     - `test-function` returns 200 / a rewritten URI for a mapped host, and 404 for an unmapped one.
     - After pushing, `jinks4.echo9.net`, `oliverjinks.com` and `www.oliverjinks.com` return 200 within 5 minutes. Otherwise revert immediately by git revert + push (revert the tests too, or the CI gate blocks the revert).
   - Leave the Worker secret, `wrangler deploy` and the `__proxy_secret__` KVS key to the owner. Write the exact commands in this file.
3. **`T-22` production `/media/*` behaviour** (Opus).
   - Mirror the staging distribution's `/media/*` ordered cache behaviour onto `aws_cloudfront_distribution.production` in `infra/cloudfront.tf`.
   - Plan locally: only an in-place update of `E26B25DDJUH6YE`, plus Lambda hash noise.
   - Acceptance: `curl -sI https://app.echo9.net/media/<existing key>` returns the same as on `stage`.
4. **`T-23` remaining CustomRole permissions** (Opus).
   - Use `RequestContext.require_permission(module, roles)` (from `T-15`) on the domains, analytics, settings and users routes, with the same semantics: built-in roles are unchanged, and custom roles need `permissions[module] is True`.
   - Acceptance: tests in `api/tests/test_custom_roles.py` for each key (granted gets 2xx, absent gets 403); built-in role behaviour unchanged.
5. **`T-24` ClouDNS records** (Opus).
   - Preferred: move the `echo9.net` edge records (`app`, `sites-origin`, `tools`, `preview`) out of OpenTofu.
     - `tofu state rm` them in `infra/cloudns`, after backing up `terraform.tfstate`.
     - Add an idempotent `infra/cloudns/scripts/edge_records.py` that reads targets from root `tofu output` and upserts them through the ClouDNS API (secret `9host-cloudns`).
     - Keep only the zone in tofu.
   - The script's dry run must show **no changes** against live DNS before any real run. Never touch `jinks.ca`, `@`, `www`, or MX/NS/TXT records.
   - Then remove the `-refresh=false` / `-target` rule from §2.3.
6. **Owner-only, do not do:**
   - `T-25` (expired cert on `E164B9WJ8ALT9F`).
   - `T-26` (Admin SPA restyle to the mockups; wait for the owner's go-ahead).
   - The §6 landing production cutover.

Finish by updating §5 / `AGENTS.md` with outcomes and SHAs, and reporting what changed in production and what is waiting on the owner.

### §7 status (2026-11-12, second Commander run)

Items 1–5 done; item 6 untouched (owner). Every push was green in develop CI, and after each one `jinks4.echo9.net`, `oliverjinks.com`, `www.oliverjinks.com`, `app.echo9.net`, `preview.echo9.net` returned 200.

| Item | Outcome | Commit |
|---|---|---|
| 1. `jinks.ca` | `ACTIVE`, `verification_errors: []`, KVS key present, `https://jinks.ca/` 200 (first curl 404 during KVS propagation). `www.jinks.ca` not configured — owner decision. | — |
| 2. `T-21` | Root cause of the T-18 503: cloudfront-js-2.0 rejects `await` inside call arguments (`String(await kvsHandle.get(...))`) with a load-time SyntaxError; Node accepts it. Fixed (await only as a plain assignment), proven with `test-function` on scratch `9host-site-content-t21` (deleted). Fails open while `__proxy_secret__` is absent (today). CI now runs `infra/tests/cf_test_function.py` (DEVELOPMENT stage, mapped + unmapped host) before apply; deploy policy gained `cloudfront:TestFunction` (6072/6144 chars). New edge tests incl. a static `await`-placement guard. LIVE published 11:29 UTC, all sites 200. The commit also carries T-24's deletion of `infra/cloudns/scripts/import-existing-records.sh`. | `5f088e4` |
| 3. `T-22` | Production `E26B25DDJUH6YE` has the `/media/*` origin + behaviour; media bucket policy allows it. `app` and `stage` both return 200 `binary/octet-stream` 980813 bytes for `/media/jinks/80e9d9b4-…/014445eb-joshing-logo1.png` (app was 403). | `55de689` |
| 4. `T-23` | `require_permission` on domains (POST/DELETE/activate), analytics (GET), settings (PATCH `/api/tenant`), users (`/api/tenant/users`, `/api/tenant/tusers`). Escalation guard: `/api/tenant/roles` stays built-in admin/manager only; custom-role callers may assign only `member`/`editor` to TUSERs. Built-in roles unchanged. pytest 361. | `f068e73` |
| 5. `T-24` | `infra/cloudns` manages only the zone; edge records via `infra/cloudns/scripts/edge_records.py` (dry run 0 changes vs live DNS; never applied). State backup `infra/cloudns/terraform.tfstate.pre-T24.backup`. §2.3 updated. | `b9b544f` |

#### Owner: `T-21` proxy-secret rollout (only while all sites are 200)
Run from the repo root, in one shell.
1. Deploy the Worker (already sends `X-9host-Proxy-Secret` only when `PROXY_SECRET` is set, so harmless):
   `set -a; . ./.env.cloudflare; set +a; export CLOUDFLARE_API_TOKEN="$CLOUDFLARE_WORKERS_TOKEN"; (cd infra/cloudflare-worker && npx wrangler deploy)` — rollback `npx wrangler rollback`.
2. Set the secret: `export PROXY_SECRET="$(openssl rand -hex 32)"; (cd infra/cloudflare-worker && printf %s "$PROXY_SECRET" | npx wrangler secret put PROXY_SECRET)` — rollback `npx wrangler secret delete PROXY_SECRET` (delete the KVS key first if written).
3. Write the KVS key (enforcement starts):
   `.venv/bin/python -c "import os,boto3;c=boto3.Session(profile_name='echo9',region_name='us-east-1').client('cloudfront-keyvaluestore');a='arn:aws:cloudfront::452644920012:key-value-store/10537886-08ea-4b05-87c9-68a1684e6f41';c.put_key(KvsARN=a,Key='__proxy_secret__',Value=os.environ['PROXY_SECRET'],IfMatch=c.describe_key_value_store(KvsARN=a)['ETag']);print('ok')"; unset PROXY_SECRET`
   Verify: `oliverjinks.com` and `www.oliverjinks.com` 200; `curl -s -o /dev/null -w '%{http_code}' -H 'X-Forwarded-Host: oliverjinks.com' https://sites-origin.echo9.net/` → 404.
   Rollback (instant): same snippet with `c.delete_key(KvsARN=a,Key='__proxy_secret__',IfMatch=...)`.

#### New notes / tickets
- `T-27`: owner decision 2026-11-12 — drop the built-in `editor` role (in progress).
- `T-28`: The CI test-function gate uses `jinks4.echo9.net` as its mapped host; change `--mapped-host` in `cf_test_function.py` if that site is ever removed.
- `www.jinks.ca`: add a Cloudflare custom hostname + KVS key if wanted (owner).

### Follow-up tickets (owner, 2026-11-12)
Main merged from develop (PR #18) after owner review of stage + preview.

- `T-29` **Landing showcase redesign.** `landing/` (preview.echo9.net, later echo9.net) is good enough for now but not showcase quality. Redesign with high-quality design skills (design-director / artifact-design level polish): typography, hierarchy, imagery, motion, responsive, dark mode. Keep the `⚡ Echo9 Tools (tools.e9.cx ↗)` button and the SPEC Public Landing Security Rule (no tenant data). Plain static output synced by CI.
- `T-30` **Admin SPA redesign (app/stage).** Current UX is awkward and the UI is ugly. Audit flows (sites, publish, pages/posts/events/media, domains, users, superadmin console), then redesign navigation, layout and visual system on shadcn/Tailwind. Supersedes `T-26` (mockups in `docs/ui-mockups.html` are a starting reference, not a spec). Owner reviews on stage before main.
- `T-31` **WYSIWYG templates.** Refactor the site templates system (`api/templates/`, `SiteCompiler`) so tenants edit pages visually in a WYSIWYG editor that round-trips to the compiled static HTML. Must keep `compile_site` pure, HTML sanitization, root-relative links, and draft preview. Needs a design spike (editor library, content model/migration) before code.
- `T-32` **WYSIWYG template admin.** Refactor the superadmin template admin section into a WYSIWYG interface for creating/editing platform templates; depends on `T-31`'s content model.

### §6 landing cutover — DONE (2026-11-12, owner-approved)
- `E164B9WJ8ALT9F`: removed `echo9.net`/`www.echo9.net` aliases (6 remain). The update was rejected because its access-log bucket `e9-vir-logs` no longer exists, so logging was disabled in the same update (it was already delivering nowhere). Its expired cert did not block the update (T-25 still open).
- `infra/landing.tf`: aliases `preview`, `echo9.net`, `www.echo9.net` (`8e20512`); develop + main CI green (PR #19).
- ClouDNS `echo9.net`: deleted WR `180304152` (@) → added ALIAS @ `935394382` → `dggrw8k6efaha.cloudfront.net` (TTL 300); deleted WR `180304155` (www) → added CNAME www `935394533` → same. MX/NS/TXT and `tools` untouched.
- Verified: `https://echo9.net/` and `https://www.echo9.net/` 200 with the tools button; `tools.echo9.net` 301; tenant sites, app, preview 200. Invalidated `EYLR0G6R8Z1BK` `/*`.
- Rollback: delete ALIAS `935394382` / CNAME `935394533`, recreate WR `@` and `www` → `https://tools.e9.cx` (301).
- Note: `edge_records.py` does not manage `@`/`www`; they are hand-managed records.

## 8. Next run (fresh Commander, from 2026-11-13)

Same guardrails (§2) and workflow: one commit + push to `develop` per ticket, CI green before the next, smoke-check after every push (`jinks4.echo9.net`, `oliverjinks.com`, `www.oliverjinks.com`, `jinks.ca`, `app.echo9.net`, `echo9.net`, `www.echo9.net`, `preview.echo9.net`), never push to `main`. `echo9.net` / `www.echo9.net` are now LIVE production — landing changes ship to production on the owner's main merge, so review on `preview.echo9.net` first.

Order:
1. **`T-29` landing showcase redesign** (Opus + design-director skill). Files: `landing/` only. Acceptance: showcase-quality, responsive, light/dark, accessible (WCAG AA), fast (no heavy frameworks; plain static output synced by CI), tools.e9.cx button kept, no tenant data, custom 404 kept. Verify on `preview.echo9.net` with screenshots (claude-in-chrome if available) at desktop + phone width.
2. **`T-30` Admin SPA redesign** (Opus + design-director). Start with a UX audit of `frontend/src` flows (sites, publish/rollback, pages/posts/events/media, domains, users/roles, superadmin console) written into `docs/T-30-ux-audit.md`, then implement the visual system + navigation on shadcn/Tailwind in small commits. Keep `FeatureGate`, `TenantScope`, `ApiClient` seams; vitest + build green. Owner reviews on `stage.echo9.net`.
3. **`T-31`/`T-32` WYSIWYG** — design spike only this run: `docs/adr/0003-wysiwyg-templates.md` (editor library options, content model, sanitization and `compile_site` purity, migration of existing sites, template-admin UX). No code until the owner approves the ADR.

Owner-only (do not do): `T-21` proxy-secret rollout (§7 status), `T-25` expired cert on `E164B9WJ8ALT9F`, `www.jinks.ca`, `develop` → `main` merges.

### §8 status (2026-11-12, third Commander run)

Items 1–3 done. Every CI push green; after each, `jinks4.echo9.net`, `oliverjinks.com`, `www.oliverjinks.com`, `jinks.ca`, `app.echo9.net`, `echo9.net`, `www.echo9.net`, `preview.echo9.net` returned 200. No `.tf` changes.

| Item | Outcome | Commit |
|---|---|---|
| `T-29` landing | Redesign: serif/mono type, one vermilion signal colour, CSS/SVG hero, Edit→Compile→Serve band, modules, 5 layouts, domains, custom 404, `favicon.svg`, OG/canonical. No JS, ~40 KB, AA contrast both themes, reduced-motion respected. **Went LIVE on echo9.net/www via develop** (develop CI syncs `landing/` to the shared prod bucket; owner approved for bootstrap — see `T-33`). | `c04f424` |
| `JIN-164` landing | Rebuild as a long, light-first builder page (Wix/Squarespace style): hero with a real editor screenshot, stats strip, 5 template cards (screenshots of the T-60 reference sites, no hosts shown), feature rows (editor, site style, header/footer & menus, pages & SEO), section patterns, 5-step guided setup, modules, fast/secure/accessible, domains, "everything included", FAQ, multi-column footer. "Pure static HTML" wording removed; "Get started" → `app.echo9.net/signup`; no pricing or contact links (owner). CSS is `site-v2.css` (new name because landing objects carry no Cache-Control; delete `style.css` one release later). `og-image.png` 1200×630, `summary_large_image`. Still no JS; passes the enforced landing CSP. **Deploy:** merging to `develop` publishes to echo9.net (shared `9host-landing` bucket); merge only after owner approval of the screenshots and after JIN-168, then open a `landing/`-only develop→main release PR. **Rollback:** revert the PR on `develop` (the reviewer who merged it does this; the Deploy Staging run takes about 9 minutes). **Post-deploy:** `echo9.net`, `www`, `preview` and a 404 URL return 200/404 with the new page; `curl -I` shows `image/webp` for `/img/*.webp`; `scripts/check_csp_headers.sh`; browser console clean in Chromium and Firefox. | PR (JIN-164) |
| `T-30` Admin SPA | Audit `docs/T-30-ux-audit.md`; tokens + Geist type, new shell/nav/breadcrumbs/user menu, ConfirmDialog, rollback dialog, publish-needs-template, flow fixes. Seams unchanged, no API changes, vitest 44. Verified on stage (desktop). Template sheet left for T-31d/T-32b. | `00a560b` |
| `T-31`/`T-32` ADR | `docs/adr/0003-wysiwyg-templates.md` **Accepted** with owner answers: Puck (pinned) + TipTap, block-JSON doc rendered by pure Python registry, `_home` page doc, pin+deprecate template versions, drop tenant forks, embeds in / contact form out, all sites at once, no side-slide sheets. | `7f3d631`, `4496b3c`, `d98ea51`, `0e575f7` |
| `T-31a` spike | GO. `@puckeditor/core@0.23.0` exact, React 19.2 OK, Puck in lazy chunk (~152 KB gz JS + 14 KB CSS). Entry +5.8 KB gz is TipTap 3.20.4→3.33.1 hoisting, not Puck — decide: npm `overrides` or bump app TipTap. Iframe needs template CSS. Drag/typing not browser-verified. Local branch `worktree-agent-a4aef99b10c37b60b`, not pushed. | `917ade4` (branch) |

Incident: during the T-31a check a subagent reused the Commander's Chrome tab on stage and left the owner's session impersonating `jinks` (client-side localStorage only, no API write). Cleared by the Commander via "Stop impersonating".

New tickets: `T-33` landing preview/prod split, `T-34` template tier gating, `T-35` T-30 follow-ups (see `AGENTS.md`).

Next run: `T-31b` (block core, Python registry + golden fixtures) after the TipTap-version decision; `T-33` needs a reviewed `.tf` plan.

### Owner follow-ups done (2026-11-12, same run)
- `develop` → `main`: PR #20, merge `9dc5dc4` (owner-approved); main CI green; app.echo9.net serves the T-30 SPA; all 8 sites 200.
- `T-31a`: owner chose latest deps — TipTap 3.33.1 (all `@tiptap/*`), Puck 0.24.0 exact on the spike branch (`a47bbec`); single TipTap copy; vitest 44, build green; Puck lazy chunk 157.7 KB gz.
- `T-21` proxy secret **rolled out** (Commander, owner-approved): Worker deployed (version `2a231778`), `PROXY_SECRET` set, `__proxy_secret__` KVS key written. Custom domains 200; forged `X-Forwarded-Host` to `sites-origin.echo9.net` → 404 within 20 s. Rollback: delete the KVS key (snippet in §7 status).
- `E164B9WJ8ALT9F`: **disabled**; removed `echonin9.com`, `www.echonin9.com` (Cloudflare redirects them to GitHub) and `echo9.tech`, `www.echo9.tech` (no DNS). `echo9.ca` / `www.echo9.ca` remain attached (both already failed HTTPS on the 2022-expired cert). Owner plan: echo9.ca/echo9.tech become the business site in a separate project (`T-37`); delete distribution, cert and old origins after observation (`T-36`). Re-enable = set `Enabled=true` and restore aliases.

## 9. Next run — WYSIWYG editor (fresh Commander, autonomous)

Spec: `docs/adr/0003-wysiwyg-templates.md` (Accepted; read "Owner Answers" and the UX rule at the end). Same guardrails (§2) and workflow as §8: one ticket per commit + push to `develop`, CI green and the 8-site smoke check after every push, never push to `main`. Owner preferences: dependencies latest/near-latest (Puck exact-pinned, currently 0.24.0; TipTap 3.33.1); no side-slide sheets for template editing/picking; no raw JSON shown to users.

State: the `T-31a` spike is on `develop` (`5ef5f07`, `2b712e6`, `2e7a486`): Puck route `/:tenantSlug/sites/:siteId/editor-spike`, registered only when `VITE_ENABLE_BLOCK_EDITOR=true`, which `dev.yml` sets for stage and `main.yml` does not. Keep that flag as the gate for all editor work until the owner says otherwise.

Order (ADR implementation table): `T-31b` block core (Python registry + golden fixtures) → `T-31c` save path (sanitize on save) → `T-31d` editor UI + full-page template picker (replaces the spike route) → `T-31e` preview + `_home` → `T-32a` template data/versioning (pin + deprecate, drop tenant forks) → `T-32b` full-page template admin (remove the Sheet) → `T-31f` backfill. `T-34` tier gating is out of scope.

Stop and ask the owner before:
- `T-31f` backfill or any bulk write to `9host-main`: take an on-demand DynamoDB backup first and state its ARN;
- republishing live tenant sites (`jinks4`, `jinks-ca`, `oliverjinks-com`) with the block compiler: compiled output must be byte-identical for legacy pages (ADR migration rule); diff `published/current/` before/after on stage;
- any `.tf` change (plan + show first) or new AWS resource.

Subagents: Opus for code tickets, Sonnet for review/CI triage. **Subagents must not use the Chrome tools**; only the Commander does visual checks, in its own new tab, and never clicks tenant rows in the superadmin console (2026-11-12 incident: a subagent left the owner's stage session impersonating `jinks`).

Finish: update §9 status + `AGENTS.md` with outcomes and SHAs; report stage URLs for owner review.

### §9 status (2026-11-14, fourth Commander run)

`T-31b` → `T-32b` done; stopped before `T-31f` as required. Every push was green in develop CI; after each, all 8 smoke sites returned 200. No `.tf` changes, no new AWS resources, no live site switched to blocks or republished. Baseline now: pytest 492, vitest 102, edge 21.

| Ticket | Outcome | Commit |
|---|---|---|
| `T-31b` | Pure `api/blocks/` (12 blocks incl. Embed youtube/vimeo/google_maps), `render_doc`, legacy wrap; docs compile only when `site.editor == "blocks"`; legacy bundles byte-identical (sha256 hash test). Lambda bundle copies `api/blocks`. | `9dedac2` |
| `T-31c` | Page `doc` validated + sanitized on save, own-host links normalized, dual-write `body`; `_home` only with a doc; post body sanitized on save; site `editor` flag on PUT/PATCH; publish snapshot carries page `doc` + media `id`. | `d04fb49` |
| `T-31d` | Full-page Puck editor `/:tenantSlug/sites/:siteId/pages/:pagePath/edit` (flag + blocks site), full-page template gallery `/:tenantSlug/sites/:siteId/template` (side-sheet picker removed — **not flag-gated**, ships to app on main merge), public `GET /api/templates/{slug}/css`; React/Python golden parity. | `9662205` |
| `T-31e` | Editor Preview (popup-safe), pinned Home page row (`_home`), "Link to page" in the TipTap link dialog. | `0c6d55d` |
| `T-32a` | Template head + immutable `#V#{n}` versions via `TenantStore`; superadmin create/update/deprecate/delete(409 while pinned)/versions/publish/preview/upgrade-sites; site `template_version` pin + `template-update`; tokens CSS only on blocks sites; forks removed (rows kept). Backup before seed: `arn:aws:dynamodb:us-east-1:452644920012:table/9host-main/backup/01794699789463-25f6dd1c`. CI seed wrote exactly 5 head attribute fills + 5 `V0001` items under `TENANT#_platform`. | `ae07655` |
| `T-32b` | `admin-templates.tsx` table (no Sheet/raw JSON); full-page `/admin/templates/:slug/edit` (details, tokens, presets in shared Puck, allowed blocks, header/footer, versions, sandboxed preview). Works without the flag for metadata/tokens/versions. Visually checked on stage (list + edit page, read-only). | `6d70bb3` |

Not verified by the Commander (needs owner): the tenant page editor on stage — the owner's superadmin session sees no `jinks` sites without impersonation, and the Commander may not start impersonation. Use a test tenant/site; switching a site to blocks changes its next **live** publish.

Waiting on the owner: `T-31f` backfill (take a fresh DynamoDB backup first), republishing live sites with the block compiler, `develop` → `main` merge (the template gallery and template admin change prod UI). New follow-ups: `T-38`.

## 10. Next run — `T-31f` backfill + blocks rollout (fresh Commander)

Read first: `AGENTS.md`, `CLAUDE.md`, `GLOSSARY.md`, this file §1, §2 and §9 (incl. §9 status), and `docs/adr/0003-wysiwyg-templates.md` §4 (migration) and Owner Answer 9 (all sites at once; the per-site flag stays only as a rollback switch). Same guardrails (§2) and workflow as §9: one commit and push per step to `develop`, CI green, then the 8-site smoke check (`jinks4.echo9.net`, `oliverjinks.com`, `www.oliverjinks.com`, `jinks.ca`, `app.echo9.net`, `echo9.net`, `www.echo9.net`, `preview.echo9.net`). Never push to `main`. Opus for code, Sonnet for checks/CI triage; subagents never commit, push, use Chrome or touch AWS.

**Why this is risky:** `9host-api` is one Lambda shared by stage and prod, and `9host-main` is one shared table. Every backend push and every data write is a production change. CI runs every `scripts/*` step in `dev.yml` against the prod table on each push.

### Facts established in the §9 run (2026-11-14)
- A site compiles block docs only when `site.editor == "blocks"`. Default/absent is `"richtext"`, and today **no site is on blocks**.
- **Expected output when a legacy site flips to `blocks` (verified locally with legacy-wrapped docs):**
  - live mode: only `style.css` changes (`blocks_css()` is appended); every HTML file is byte-identical;
  - draft mode: every HTML file changes, because draft inlines the CSS into each page. That is expected, not a regression.
  - Anything else in the live diff is a bug: stop.
- A `_home` page doc replaces `index.html` only on blocks sites, and only when it exists. No site has one yet.
- Templates: all 5 are at `V0001` with empty tokens, so the `--template-*` CSS is empty. From `T-47`, the seed adds each template's design tokens as an unpublished `V0002`; V0001-pinned sites are unaffected. `republish_all_sites.py` loads pinned tokens, header/footer and site style through `_compile_inputs`, and its dry run compiles every site without writing.
- In this environment the session's permission check blocked an ad-hoc boto3 read of `9host-main`. `aws dynamodb create-backup` / `describe-backup` were allowed. Do DynamoDB reads and writes through repo scripts. If a step is blocked, ask the owner to run it with `! <command>` instead of working around it.
- `jinks` sites are not visible on stage in the owner's superadmin session without impersonation, and agents must never start impersonation. Visual checks of the tenant page editor are the owner's.
- Last backup: `arn:aws:dynamodb:us-east-1:452644920012:table/9host-main/backup/01794699789463-25f6dd1c` (pre-T-32a). Take a new one; don't reuse it.

### Steps
1. **Baseline:** run the §1 checks. Expect pytest 492, vitest 102, edge 21, build green.
2. **Write the backfill script (Opus): `scripts/backfill_page_docs.py`.**
   - Idempotent. Flags: `--table`, `--dry-run` (the default; a real run needs `--apply`), optional `--tenant` and `--site`.
   - For every `PAGE` item without `doc`, set `doc = json(legacy_doc(body))` using the same compact JSON form as `content_handler` saves. Use a conditional update (`attribute_not_exists(doc)`) and never touch `body`.
   - Skip `_home`. Print one line per item and a summary of counts.
   - Pytest against moto: dry run writes nothing; apply writes the docs; a second apply writes nothing; pages that already have a `doc` are untouched; other tenants are untouched.
   - **Do NOT add it to `.github/workflows/*.yml` in this run.** A CI step would bulk-write prod on every push without a stop point. Wiring it into CI is a separate, owner-approved change.
   - Commit and push. CI green and the smoke check are enough here; no data has been written yet.
3. **Dry run against prod (read-only):** `AWS_PROFILE=echo9 .venv/bin/python scripts/backfill_page_docs.py --table 9host-main` (dry run). If the permission check blocks it, ask the owner to run it with `!`. Report the per-tenant/site counts.
4. **STOP — owner approval required.** Report the dry-run counts and wait for an explicit go.
5. **After the go:**
   - Take a fresh on-demand backup (`aws dynamodb create-backup --table-name 9host-main --backup-name 9host-main-pre-T31f-<date>`), wait for `AVAILABLE`, and state the ARN.
   - Run with `--apply`. Re-run the dry run: it must report 0 pending.
6. **Per-site rollout check (do not republish live sites yet):** for each of `jinks4` (`80e9d9b4-…`), `jinks-ca` (`8e19335e-…`), `oliverjinks-com` (`4ee567a5-…`):
   - Download `published/current/` from S3 `9host-sites` (`jinks/<site_id>/published/current/`) into the scratchpad. This is the "before".
   - Compile locally (live mode, pure `compile_site` on a snapshot built by the same code path as `publish_handler._collect_content`) with `site.editor` forced to `"blocks"`. Diff it against "before".
   - **Pass:** only `style.css` differs, and only by the appended block CSS. If anything else differs: stop and report.
7. **STOP — owner approval required** before flipping `editor` to `"blocks"` on live sites and republishing. Report the diffs and the exact commands. After a go, for each site: PATCH or update `editor = "blocks"` through the app's own path, republish via `publish_handler`, check `https://<host>/` is 200, re-diff live vs the step-6 "before" (only `style.css`), and invalidate `E1P9K5ZO6DTDWR` `/*`. Do one site at a time, starting with `jinks4`.
8. **Flip the default (code):** new sites get `editor = "blocks"` at create time. Existing absent values are left alone; the owner decides whether to bulk-set them later. Keep the `richtext` path and the dual-write `body`. Rollback is to set `editor = "richtext"` and republish.
9. Update §10 status and `AGENTS.md` (`T-31` done or remaining) with SHAs and the backup ARN. Report to the owner.

### Out of scope this run
- Dropping the dual-write and the legacy branch (ADR §4: "later"; it needs an observation period first). Open a ticket for it.
- `T-34` tier gating, `T-38` follow-ups, `develop` → `main` merges, edge or `.tf` changes.

### Rollback
- Data: restore from the step-5 backup only if `doc` writes are wrong. Normally there is nothing to undo, because `doc` is ignored on richtext sites.
- Site: set `editor = "richtext"`, republish, and invalidate. The output is byte-identical to before.

### §10 status (2026-11-15, fifth Commander run)

Done; owner approved steps 5 and 7. Every push green in develop CI and all 8 smoke sites 200 after each. No `.tf` changes, no new AWS resources. Baseline now: pytest 498, vitest 102, edge 21.

| Step | Outcome | Ref |
|---|---|---|
| 2 | `scripts/backfill_page_docs.py` (dry run default, `--apply`, conditional write, skips `_home`) + 5 moto tests; `scripts/compare_blocks_output.py` (read-only: stored vs forced-blocks compile, diffed against `published/current/`). Not in CI. | `58c045f` |
| 3–5 | Dry run: 5 pages, 4 pending (jinks4 2, jinks-ca 1, oliverjinks-com 1; its `_home` already had a doc). Backup `arn:aws:dynamodb:us-east-1:452644920012:table/9host-main/backup/01794765902342-2bb07b28` (AVAILABLE), then `--apply`: 4 written, re-run 0 pending. | — |
| 6–7 | `jinks4` → v19, `jinks-ca` → v3 with `editor=blocks`; live diff = `style.css` (block CSS appended) only, plus on `jinks4` a pre-existing link attribute-order change in `about`/`mission` (`T-18`/`T-31b` sanitizer; owner accepted). `oliverjinks-com` was already on blocks (owner, v7 2026-11-15 00:41Z); its forced-blocks compile equals live, so no republish. Invalidations of `E1P9K5ZO6DTDWR` `/*` done. | — |
| 8 | New sites get `editor="blocks"`. Fix found during rollout: a rich-text page save (prod `app`, flag off) kept the stale `doc`, which wins on blocks sites; a body-only PUT now re-wraps `legacy_doc(body)`. | `96ed354` |

Notes: scripts need `AWS_DEFAULT_REGION=us-east-1` (`AWS_REGION` alone raises `NoRegionError` with this botocore). New follow-up: `T-39` (drop dual-write/legacy branch; bulk-set `editor` on old sites). Rollback per site: `editor=richtext`, republish, invalidate.

## 11. Release `develop` (SEC-03…31 + T-40–T-62) to production

**Owner-run. Agents never merge to `main` and never run these steps.** Written 12 Dec 2026 against `develop` `68c49f0` and `main` `9e4b270`. The release PR is **EchoNin9/9host#74** (`develop` → `main`).

### 11.0 What this release actually changes

`dev.yml` and `main.yml` apply **the same OpenTofu state, the same `9host-api` Lambda and the same `9host-main` table**. Everything on `develop` except the admin bundle is therefore **already live in production**: the API, the site compiler, the edge functions, the security headers and CSP, and the template versions. Merging #74 changes one thing that users see: **the admin app at app.echo9.net** gets the new bundle (`frontend/dist/`, including `/fonts/`). The Lambda is re-applied with the same code (a `source_code_hash`-only change).

What is in the range (`git log --first-parent origin/main..origin/develop`; ticket status and merge hashes in `TASKS.md`):
- the November security fixes SEC-03…SEC-31 (direct commits, 15–19 Nov), several with infra;
- the T-40–T-62 site builder (PRs #23–#55), T-59/T-59a/T-59b, T-60 and T-60a–h (#56–#65, #73);
- the CSP rollout PR-0 to PR-C (#66–#71). The prod app stays **Report-Only** until PR-D (#72), which merges only after this release and the JIN-148 gate.

Already changed for published sites when these merged to `develop` (not at release): SEC-08 gallery page only with the `media_gallery` feature (on each site's next publish; since JIN-168 every tier has it while billing is off), SEC-12 cross-tenant `/site/…` and `/media/…` paths return 404, SEC-19 legacy RichText sanitized on save, SEC-26 security headers with enforcing CSP on sites, `/preview` and landing.

### 11.1 Pre-checks (all must pass; stop on any failure)

Run every step from the repo root of a checkout, in one terminal. Set `RELEASE_HEAD` to the full hash the final report on JIN-37 recommends (`68c49f0` plus docs-only merges):
```bash
RELEASE_HEAD=<full hash from the JIN-37 report>
```

1. **#74's head is the recommended hash.** #74 follows the `develop` branch, not a commit:
   ```bash
   gh pr view 74 --repo EchoNin9/9host --json headRefOid --jq .headRefOid   # must equal $RELEASE_HEAD
   git fetch origin && git diff --stat 68c49f0.."$RELEASE_HEAD"               # only *.md files (or empty)
   ```
   Until you decide, only markdown-only PRs may merge to `develop`; anything else moves #74 and deploys to the shared stack.
2. **The four suites pass on `RELEASE_HEAD`.** In a clean checkout, create `.venv` first (steps 5–7 use it too); skip that line if `.venv` already exists:
   ```bash
   git switch --detach "$RELEASE_HEAD"
   test -x .venv/bin/python || { python3.12 -m venv .venv && .venv/bin/pip install -q -r api/requirements-dev.txt; }
   cd api && ../.venv/bin/pytest -q && cd ..
   npm --prefix frontend ci && npm --prefix frontend test -- --run
   npm --prefix frontend run build
   node --test infra/tests/*.test.mjs
   ```
   "CI green" for this release means: these four pass, `git diff --stat 68c49f0..RELEASE_HEAD` is markdown only, and Deploy Staging run 49025453422 succeeded on `68c49f0`. Docs PRs and #74 show **no checks**: both workflows are push-only and ignore `**/*.md`.
3. **No deploy is running:**
   ```bash
   gh run list --repo EchoNin9/9host --workflow dev.yml --limit 5
   gh run list --repo EchoNin9/9host --workflow main.yml --limit 5
   ```
   All `completed`. Both workflows share the `9host-tofu-deploy` concurrency group, but don't stack them.
4. **`tofu plan` shows only the Lambda hash. This is the only gate.** `main.yml` runs `tofu plan` and then `tofu apply -auto-approve` with no pause, so nothing in the workflow can stop on a bad plan. Run it yourself first, from `RELEASE_HEAD` (step 2 already switched to it); the last line returns to the repo root for steps 5–7:
   ```bash
   git rev-parse HEAD                                # must equal $RELEASE_HEAD
   scripts/build-lambda-package.sh
   cd infra
   AWS_PROFILE=echo9 tofu init -reconfigure -backend-config="bucket=9host-tofu-state-452644920012" \
     -backend-config="key=9host/terraform.tfstate" -backend-config="region=us-east-1" \
     -backend-config="dynamodb_table=9host-tofu-state-lock"
   AWS_PROFILE=echo9 tofu plan -no-color -lock=false \
     -var="github_org_repo=EchoNin9/9host" -var='domains=["echo9.net"]' > release-plan.txt
   cd ..
   ```
   **Expected:** `Plan: 0 to add, 1 to change, 0 to destroy`, and the one change is `aws_lambda_function.api` with only `source_code_hash` (and the computed `last_modified`) changing. Anything else: **stop**, don't merge.
   - A local build always hashes differently from CI's, so that one Lambda change is expected here and carries no information. In the `main.yml` log the plan will most likely say **"No changes"** for the Lambda instead: CI's build hash has been stable since 11 Dec 07:52 UTC (six later Deploy Staging runs left the function alone). Both are fine.
   - `api/requirements.txt` leaves `cryptography`, `awscrt` and `dnspython` unpinned and the package build uses `--upgrade`. On 12 Dec the deployed versions (51.0.1, 0.38.3, 2.9.2) were the latest on PyPI, so a merge ships nothing new. On merge day, `.venv/bin/pip index versions cryptography` (and the same for `awscrt`, `dnspython`) should still show those as the latest; if one has moved, the release deploys it to the shared Lambda untested. Decide whether to accept that or pin first.
5. **The three data scripts `main.yml` runs write nothing** (all dry runs, read-only):
   ```bash
   AWS_PROFILE=echo9 AWS_DEFAULT_REGION=us-east-1 .venv/bin/python scripts/seed_templates.py --table 9host-main --dry-run
   AWS_PROFILE=echo9 AWS_DEFAULT_REGION=us-east-1 .venv/bin/python scripts/backfill_gsi4_sites.py --table 9host-main --dry-run
   AWS_PROFILE=echo9 AWS_DEFAULT_REGION=us-east-1 .venv/bin/python scripts/backfill_by_entity.py --table 9host-main --dry-run
   ```
   Expected (as on 12 Dec): `seed_templates` prints `Seeding 5 templates in table 9host-main (dry run)...` and then `Done.` with every count 0, and no `[dry-run]` lines in between; `backfill_gsi4_sites` prints `No SITE items need gsi4 backfill.`; `backfill_by_entity` prints `Would index 0 tenant row(s) and 0 domain row(s) in 9host-main.` `dev.yml` has already run all three against the shared table, so `main.yml`'s writing runs should find nothing to do.
6. **SEC-14 child-row check (read-only):**
   ```bash
   AWS_PROFILE=echo9 AWS_DEFAULT_REGION=us-east-1 .venv/bin/python scripts/backfill_gsi4_sites.py --table 9host-main --cleanup-child-rows
   ```
   Never add `--apply` here. On 12 Dec it reported `5 child row(s) would be cleaned`: the SEC-14 cleanup has never been applied. That's harmless (slug checks ignore child rows) and doesn't block the release; applying it is a separate owner decision (`TASKS.md`, "Deferred"). Record the count.
7. **Published-site baselines (read-only).** The first records what the compiler would produce from the table; the second records the files actually live in `9host-sites`:
   ```bash
   AWS_PROFILE=echo9 AWS_DEFAULT_REGION=us-east-1 .venv/bin/python scripts/golden_sites.py \
     --from-table 9host-main --out golden-before.json
   aws s3api list-objects-v2 --bucket 9host-sites --profile echo9 \
     --query 'Contents[].[Key,ETag]' --output text | sort > sites-before.txt
   ```
   No `{"error": …}` entries. Keep both files for 11.5.

Script flags and what writes: `docs/BATCH_JOBS.md`.

### 11.2 Back up the prod admin bundle (required)

`9host-frontend-production` has **versioning disabled** (`infra/s3.tf`) and `main.yml` syncs with `--delete`. After the merge, no copy of today's bundle exists anywhere unless you take one now. This copy is the **only** rollback for the admin app.

Take the copy **outside the repo checkout**, in a directory that holds nothing else, and write down its full path:

```bash
B="$HOME/9host-rollback/prod-frontend-$(date -u +%Y%m%dT%H%MZ)"
mkdir -p "$B"
aws s3 sync s3://9host-frontend-production/ "$B/" --profile echo9
aws s3 ls s3://9host-frontend-production/ --recursive --summarize --profile echo9 > "$B.listing.txt"
find "$B" -type f | wc -l     # expect 19
echo "$B"                      # record this literal path; 11.6 needs it, and B won't exist in a new terminal
```

On 12 Dec the bucket held **19 objects, 2,336,094 bytes**, and `fonts/` was empty. The `find` count must match the `Total Objects` line at the end of `$B.listing.txt` (the listing sits next to the directory, not inside it, so a restore doesn't upload it). Keep the copy until 11.5 passes and you are happy with the release.

### 11.3 Merge #74

Merge it in the GitHub UI (a merge commit). `main.yml` ("Deploy Production"; expect about as long as Deploy Staging, which took 8m26s on `68c49f0`) then runs automatically:

1. pytest, vitest, the frontend build and the edge-function tests (any failure stops it before AWS);
2. `tofu plan` (log only, not a gate), then `tofu apply` of the deploy policy, the `cloudfront test-function` smoke test of the sites function, and the full `tofu apply -auto-approve` on the **shared** state;
3. `seed_templates.py`, `backfill_gsi4_sites.py` and `backfill_by_entity.py` against `9host-main` (all writing, all idempotent);
4. the frontend build synced to **both** buckets, `9host-frontend-production` **and** `9host-frontend-staging`, with `--delete`; `fonts/` synced with `font/woff2` and a one-year immutable cache; `index.html` re-uploaded with `no-cache`;
5. invalidations of the prod app (`E26B25DDJUH6YE`), stage app (`E1NLQ7KZ99HQJ5`) and sites (`E1P9K5ZO6DTDWR`) distributions;
6. the landing sync and invalidation of `9host-landing` / `EYLR0G6R8Z1BK` (echo9.net and www only). Since T-33, `develop` deploys `landing/` only to `preview.echo9.net`, so this step is what publishes `develop`'s landing changes to the apex.

Watch it: `gh run watch <id> --repo EchoNin9/9host --exit-status`. Stage gets the same bundle it already serves.

If the vitest step fails only with the known flaky teardown error (`TASKS.md`, "Flaky vitest teardown": every test passes but vitest reports an unhandled `dispatchEvent` error and exits 1), the job has stopped before AWS and nothing is deployed. Re-running **that same new run** (`gh run rerun <id> --repo EchoNin9/9host`) is safe: it runs from the same `main` commit. This is different from re-running an old Deploy Production run, which 11.6 forbids.

### 11.4 What you don't need to do

- **Republish: not required, and no published site changes because of the release.** Publishing runs in the shared Lambda, which already runs `develop`'s compiler. Published sites are static files in `9host-sites`; `main.yml` doesn't touch them, it only invalidates the sites distribution. Evidence: Capper's same-render baseline (the `verification` document on JIN-59, 12 Dec). It ran `golden_sites.py --from-table 9host-main` read-only twice, once with `main`'s `api/` and once with `develop`'s:
  - 10 published sites covered, 0 errors under either compiler;
  - 2 compile byte-identically;
  - the other 8 differ only because each was opted in through the stage editor: the six `t60-check` test sites; `jinks` `80e9d9b4…` (a section font on its About page); and `jinks` `8e19335e…` (section props and musician-band template v5, already republished through the shared Lambda on 12 Dec). In every case the HTML diff is only the `style.css?v=<hash>` link, plus additive CSS in `style.css`.
  - **SEC-08 exception:** no site in the table loses its gallery page today. With billing on, a site below PRO that has media and no gallery module loses `/gallery/` on its **next** publish (true since 15 Nov). While billing is off (prod today), JIN-168 gives every tier `media_gallery`, so a FREE site with media **gains** `/gallery/` on its next publish. `republish_all_sites.py` and `golden_sites.py --from-table` print the `BILLING_ENABLED` state they resolved from your shell before doing any work: check it says `off` for prod.
- **Fonts: no separate step.** `main.yml` syncs `frontend/dist/fonts/` (136 woff2 files) to the prod bucket. Sites already get their fonts from `/media/{tenant}/_fonts/v1/`, copied there by publish.
- **Feature flags: nothing to set.** Both workflows build the frontend with the same values: `VITE_API_URL` (from `tofu output`), `VITE_COGNITO_USER_POOL_ID` and `VITE_COGNITO_CLIENT_ID` (repo variables), `VITE_COGNITO_REGION` (variable, default `us-east-1`) and `VITE_ENABLE_BLOCK_EDITOR: "true"`. The frontend also reads `VITE_ENABLE_BILLING`, which neither workflow sets, so billing stays off on both.

### 11.5 After the release

1. **Reload every open admin tab** (yours and anyone else's), on app.echo9.net and stage. A tab opened before the release keeps running the old bundle until it is reloaded; there is no version check. An old page editor that is already open keeps saving, and drops content (11.7).
2. **Smoke checks** (all 200):
   ```bash
   for u in https://app.echo9.net/ https://stage.echo9.net/ https://jinks4.echo9.net/ https://oliverjinks.com/ \
            https://www.oliverjinks.com/ https://jinks.ca/ https://echo9.net/ https://www.echo9.net/ \
            https://preview.echo9.net/ https://t60-business.echo9.net/ https://t60-co.echo9.net/; do
     printf '%s %s\n' "$(curl -s -o /dev/null -w '%{http_code}' "$u")" "$u"; done
   ```
   Then check that the prod app serves the new bundle, the same as stage:
   `diff <(curl -s https://app.echo9.net/ | grep -o 'assets/index-[^"]*') <(curl -s https://stage.echo9.net/ | grep -o 'assets/index-[^"]*')` prints nothing. Sign in on app.echo9.net and open a page in the editor: the block picker lists Features, Testimonials, PricingTable and FAQ.
3. **CSP headers:** `scripts/check_csp_headers.sh pr-c` prints `PASS (pr-c)`. The phase stays `pr-c` until PR-D merges.
4. **Published sites unchanged:** list the live files again and compare with the 11.1 step 7 listing:
   ```bash
   aws s3api list-objects-v2 --bucket 9host-sites --profile echo9 \
     --query 'Contents[].[Key,ETag]' --output text | sort > sites-after.txt
   diff sites-before.txt sites-after.txt
   ```
   Expected: no difference. A site published in between is the only acceptable reason for one. This is the check that reads the live files. Running `golden_sites.py` again with `--out golden-after.json` and diffing it with `golden-before.json` only shows whether the **table** changed (any saved edit counts, published or not), so use it to explain a difference, not as the check.
5. **Then the CSP PR-D gate, JIN-148:** A1–A11 on app.echo9.net in three engines, against the new bundle, under Report-Only. PR-D (#72) is posted for your `tofu plan` approval only if that is clean.

### 11.6 Rollback

**Fix-forward is the default.** Restoring the old admin bundle is the last resort, because it brings back data loss (11.7).

**The only rollback is the admin bundle, from the 11.2 copy, to the production bucket only.** `--delete` replaces everything in the bucket with whatever the source directory holds, so set the source explicitly and check it before anything writes:

1. **Set `B` to the literal path you recorded in 11.2 and check it.** Don't rely on a `B` left over from an earlier shell.
   ```bash
   B=/path/recorded/in/11.2          # e.g. /home/<you>/9host-rollback/prod-frontend-20261213T0900Z
   test -s "$B/index.html" && test -d "$B/assets" && echo "backup OK: $(find "$B" -type f | wc -l) files" \
     || echo "STOP: backup not found"
   ```
   Continue only on `backup OK: 19 files`.
2. **Dry run.** The output must show only uploads of files from `$B` (19 of them) and deletes of the new bundle's files, nothing else:
   ```bash
   aws s3 sync "${B:?}/" s3://9host-frontend-production/ --delete --dryrun --profile echo9
   ```
3. **Restore, fix `index.html` caching, invalidate:**
   ```bash
   aws s3 sync "${B:?}/" s3://9host-frontend-production/ --delete --profile echo9
   aws s3 cp s3://9host-frontend-production/index.html s3://9host-frontend-production/index.html \
     --metadata-directive REPLACE --cache-control "no-cache, no-store, must-revalidate" \
     --content-type "text/html; charset=utf-8" --profile echo9
   aws cloudfront create-invalidation --distribution-id E26B25DDJUH6YE --paths "/*" --profile echo9
   ```
Don't touch `9host-frontend-staging`: stage keeps the new bundle.

**This restore works only while the prod app's CSP is Report-Only**, which is the state until PR-D (#72) merges. PR-D enforces CSP on app.echo9.net without the transitional Google Fonts and `rsms.me` hosts (`infra/cloudfront.tf`, `app` entry), and the old bundle loads both, so after PR-D its styles and fonts would be blocked. After PR-D, put the `app` policy back to Report-Only first (`docs/runbooks/csp-break-glass.md`, the app.echo9.net row), then restore.

**Never revert the merge on `main`, and never run `main.yml` from an older ref** (no `workflow_dispatch` on an old commit, no re-run of an old Deploy Production run). Either one runs `main.yml` in full from the 15 Nov tree against the **shared** stack:
- `tofu apply` with `main`'s old config, which has none of the response-headers policies: CSP and the SEC-26 security headers come off every site, `/preview`, landing and both apps. The SEC-12 edge functions, SEC-06 throttling and SEC-17's `COGNITO_CLIENT_ID` revert too.
- The 15 Nov Lambda goes onto the one shared function, so stage also loses every T-59 fix and every new endpoint, while the data keeps the new shapes.
- The old bundle is synced to **both** buckets, stage included.
- The old `backfill_gsi4_sites.py` has no SEC-14 child-row check and puts gsi4 keys back on post and page rows.
- It probably fails part-way: `main`'s deploy policy has no permission to delete the response-headers policies it would then try to remove, so the run could stop with the stack half reverted (suspected, not tested; JIN-154 review).

**Infra, the Lambda and the data have no rollback through this release.** They were applied by `dev.yml` when each change merged to `develop` (11.8), and the release only re-applies them. For CSP, use its own break-glass, `docs/runbooks/csp-break-glass.md`. Anything else is a fix-forward PR to `develop`.

### 11.7 What the old admin bundle drops (JIN-155)

Source: Pixel's result on JIN-155, 12 Dec 2026. It is an **offline replay**, not a live browser run: `main`'s real page-editor save code (`toPuckData` → edit → `toDoc`) against `develop`'s real API handlers on a local table. The test login needed for the live run had been deleted on 11 Dec. Pixel also confirmed that the bundle deployed on app.echo9.net is that code. The replay doesn't cover the Puck runtime between load and save, or the real Lambda and table.

- **Only page content is at risk.** One save in the old page editor returns `200` with no warning, and:
  - deletes every T-50/T-51 block (Features, Testimonials, PricingTable, FAQ, Stats, ImageText, Team, LogoRow, SocialLinks, ButtonGroup, CardGrid, Banner);
  - removes every block's `section` settings (background, width, padding, align) and section fonts;
  - resets every T-53 variant to its default and removes Hero `cta2`. The variant props (`VARIANT_KEYS` in `frontend/src/editor/variants.ts`) are Hero `layout`, `height`; Gallery `layout`, `captions`, `aspect`; CallToAction `layout`, `tone`; PostList `display`, `per_row`, `show_image`, `show_date`, `show_excerpt`; EventList `display`, `per_row`, `show_date`, `show_venue`.
  Until that save, the old editor shows each new block as a "No configuration for {type}" placeholder, so it looks as if it's still there.
- **What survives:** per-page SEO, page title and description; site style, nav, header/footer, page order, home page and logo. The old Branding tab saves fine unchanged on a styled site; changing a colour or font there is refused with a `400`, so nothing is lost.
- **Tabs left open across the release:** an old page editor that is already open keeps saving and dropping content. One that hasn't opened the editor yet usually fails to load the editor chunk (the release deletes the old files) and shows an error. It **can still lose content**: the old chunk (`assets/page-editor-*.js`) is served with no `Cache-Control`, so the browser may load it from its own cache, and that editor then drops content on save as above. Reloading every tab (11.5 step 1) is the fix in both cases.
- **A rollback to the old bundle** makes every admin session the old editor: any page with new blocks, section settings or variants loses them the first time it is saved there. This is the same loss as the JIN-145 incident, where a test page had to be restored from a snapshot (JIN-147).

### 11.8 Infra, edge, IAM and workflow commits in the release

Every `.tf`, edge-function, IAM and workflow commit in `main..develop` (`git log 9e4b270..68c49f0 -- infra .github`). **Stage and production are one stack**, so "applied" means applied to production by the `dev.yml` (Deploy Staging) run on that date; #74 re-applies the same state. All the runs listed succeeded.

| Commit | PR / merge | Change | Owner approval | Applied (Deploy Staging run) |
|---|---|---|---|---|
| `4ea1e51` SEC-06/16/31 | direct push | `infra/api_gateway.tf`: `$default` stage throttling, 100 rps / burst 200 | no approval link found | run 43759119824, 15 Nov 2026 20:37 UTC |
| `bdd282f` SEC-12 | direct push | `infra/cf-site-content.js`, `infra/cf-preview-content.js`: bind `/site/` and draft previews to their own host | no approval link found | run 43787521830, 16 Nov 2026 01:39 UTC |
| `ad7ceae` SEC-12 | direct push | `infra/cf-site-content.js`, `infra/cloudfront.tf`: `/media/` on site hosts serves only the host's tenant | no approval link found | run 43788187503, 16 Nov 2026 01:46 UTC |
| `de99f3c` SEC-17 | direct push | `infra/lambda.tf`: Lambda env `COGNITO_CLIENT_ID` | no approval link found | run 44606804554 (push ending `76df55a`), 19 Nov 2026 20:15 UTC |
| `76df55a` SEC-26 | direct push | `infra/iam.tf`: CI deploy role may manage CloudFront response-headers policies | no approval link found | run 44606804554, 19 Nov 2026 20:15 UTC |
| `0a417f0` SEC-26 | direct push | `infra/cloudfront.tf`, `infra/landing.tf`: security response-headers policies on every distribution | no approval link found | run 44607978806, 19 Nov 2026 20:22 UTC |
| `47c0f89` T-42 | #26 → `63d05a7` | `.github/workflows/dev.yml`, `main.yml`: sync `fonts/` separately as `font/woff2`, immutable | no approval link found | `dev.yml` part: run 48174164866, 8 Dec 2026 22:14 UTC. The `main.yml` part takes effect at this release. |
| `8fb3693` JIN-135 PR-A, `c6be0ad` JIN-138 | #68 → `eb0d521` | `infra/cloudfront.tf`, `infra/landing.tf`: CSP Report-Only on stage app, sites, `/preview` and landing; no `rsms.me` on `app_stage` | Plan run and approved by an agent at the owner's request (owner-created JIN-139, "run tofu plan on #68 … say whether you approve"): https://github.com/EchoNin9/9host/pull/68#issuecomment-7629233741 | run 48843763910, 11 Dec 2026 18:07 UTC |
| `7cc230a` JIN-141 PR-B | #70 → `7867f4c` | `infra/cloudfront.tf`: enforce CSP on sites, `/preview` and landing | Owner: JIN-135 card "CSP PR-B (#70): please run tofu plan and approve on the PR", answered "Plan matches and is approved" 11 Dec 21:38 UTC; plan record https://github.com/EchoNin9/9host/pull/70#issuecomment-7635780797 | run 48881479274, 11 Dec 2026 21:40 UTC |
| `6010180` JIN-135 PR-C | #71 → `7615526` | `infra/cloudfront.tf`: enforce CSP on `app_stage`; prod `app` Report-Only | Owner: JIN-135 card "CSP PR-C (#71): the plan matches. Approve the merge?", answered "Approve" 11 Dec 21:56 UTC; plan https://github.com/EchoNin9/9host/pull/71#issuecomment-7636106464 | run 48884926234, 11 Dec 2026 22:01 UTC |

For the six November SEC commits (pushed straight to `develop` before the build started on 8 Dec) and the T-42 workflow change, Paperclip tickets, commit messages and the PR comments were searched and no owner approval was found.

### 11.9 Cost

Measured read-only on 12 Dec 2026.
- **SPA fonts:** `9host-frontend-staging/fonts/` holds 136 objects, 2,805,376 bytes (2.8 MB). `9host-frontend-production/fonts/` is empty today and will match stage after the release.
- **Per-tenant font copies:** 90 objects, 1,805,568 bytes (1.8 MB) in `9host-media` under `{tenant}/_fonts/`. Publishing copies only the files a site uses, once per tenant.
- **Lambda package:** `api/fonts` adds 3.2 MB (136 files). It has been in the shared Lambda since T-42 merged to `develop`; the release doesn't change it.
- **Whole prod admin bucket today:** 19 objects, 2.3 MB (what 11.2 backs up).
- About 7.8 MB of new storage in total: at S3 Standard's $0.023 per GB-month that is well under $0.01 a month. Egress: fonts are served same-origin through CloudFront with a one-year immutable cache, so each browser fetches a file once. Nothing is requested from Google Fonts or any other third party.
