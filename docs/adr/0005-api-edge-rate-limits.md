# ADR-0005: Per-client API rate limits with CloudFront `/api/*`, WAFv2 and an unpublished edge API

- **Status:** Proposed, revision 2 (JIN-127, T-59 F-8 follow-up). Revision 2 applies the Aurelius gap review (JIN-363, verdict REVISE): blockers B1–B3, majors M1–M6 and the minors. The owner's approval of the cost and of each `tofu plan` is still needed.
- **Date:** 2026-12-20
- **Deciders:** Adam (owner), Capper (review), Kotter (author)

---

## Context

- `infra/api_gateway.tf` (SEC-06) has one stage-wide throttle on the HTTP API `9host-api`: 100 req/s with a burst of 200. Every caller shares it, so one client flooding a public route can get **every** tenant 429s (T-59 F-8).
- AWS WAF can't be associated with an API Gateway **HTTP API**, only with REST APIs, CloudFront, ALB and similar.
- The SPA calls the API cross-origin at `VITE_API_URL` = the `9host-api` execute-api URL (`frontend/src/lib/api-client.ts` `apiBase()`).
- **That hostname can't be hidden again.** The repo is public and names it (`scripts/landing-thumbs/README.md`), and the app CSP sends it on every response (`infra/cloudfront.tf` `csp_api`).
- Facts checked on 2026-12-20 (read-only):
  - **One tofu state, one API, one Lambda and one table serve both stage and prod.** `dev.yml` and `main.yml` init the same backend key. A merge to `develop` applies infra changes to **both** `stage.echo9.net` and `app.echo9.net`.
  - **`main.yml` syncs the prod build into the staging bucket too** (`main.yml` "Sync frontend to S3").
  - No WAFv2 web ACL exists. No 9host distribution has one.
  - Traffic over the last 30 days: `app.` about 19.6k requests, `stage.` about 20.4k, the API about 17.0k.
  - No backend code reads the client IP. The Lambda's only invoke permission is API Gateway.
  - Neither app distribution has a `custom_error_response`.
  - The CI deploy policy `9host-deploy` is at **6081 of IAM's 6144 characters**. It has no `wafv2` actions and can't create a new API: its API Gateway grant covers `/apis/*` only, not `/apis`.
- **Anonymous API routes** (`api/handler.py`). Every other route needs a Cognito or site token:

  | Route | Caller |
  |---|---|
  | `POST /api/auth/site-login` | SPA `/site-login`. Bcrypt check; lockout is per account (`site_auth_handler.py`) |
  | `GET /api/templates/{slug}/css` | SPA editor canvas and template previews; `scripts/landing-thumbs` |
  | `GET /api/health` | No monitor is configured in the repo or infra |
  | `POST /api/webhooks/stripe` | Stripe, signature-checked. Billing is off; whether an endpoint is live is unknown |

  `handler.py` strips trailing slashes before routing, so `/api/auth/site-login/` reaches the login handler. Signup (`POST /api/tenants`) and the slug check need a Cognito token.

## Decision

### 1. A second, unpublished HTTP API as the CloudFront origin (review B1)

- **Why not just check a header:**
  - A header check in the Lambda runs **behind** the stage throttle, so a direct flood on the published execute-api host would still drain the bucket that CloudFront's traffic draws from.
  - F-8 would survive: the attacker would just see 403 instead of 200.
- **The fix is a separate throttle bucket.** A new `aws_apigatewayv2_api.edge` (`9host-api-edge`) has the same Lambda proxy integration and its own `$default` stage with its own 100/200 throttle. **CloudFront is its only caller.**
- **Keeping its id unpublished:**
  - The id is never in a bundle, the CSP, a doc or a `tofu output`.
  - The origin domain and the origin-verify value are wrapped in `sensitive()`, so plans print `(sensitive value)`.
  - The CI workflows add a GitHub `::add-mask::` for the id once it exists in state.
  - On the first creation, the apply output's `[id=…]` for `aws_apigatewayv2_api.edge` is redacted by a `sed` filter.
- **The origin-verify header stays as a second layer.**
  - CloudFront adds `X-9host-Origin-Verify` on the edge origin. If a viewer sends that header, CloudFront overwrites it.
  - The value is `sha256("<jwt signing key>:9host-origin-v1")`, the same derivation pattern as the preview key, so there is no new secret.
  - The Lambda checks it with a constant-time compare, controlled by `API_ORIGIN_VERIFY` = `off` / `log` / `enforce`.
  - If the JWT key can't be read, the check **fails open** and logs the failure. The check protects availability, and other routes already fail without that key.
- **Old `9host-api` at step C:** set `disable_execute_api_endpoint` (or a throttle of about 1 req/s), so the public host stops reaching the Lambda.
- **Residual risk: this is secrecy by obscurity.** If the edge id leaks and is flooded, the impact is today's F-8 (no worse). The response is a rotation: bump `var.api_edge_generation` in one PR, which replaces the edge API with a new id (runbook).
- **HTTP APIs have no idle cost.**
- **Rejected: Lambda Function URL + OAC.** It is the only hard close, but with OAC signing on, CloudFront **replaces the viewer's `Authorization` header** with its own SigV4 signature. Every POST/PUT would also need `x-amz-content-sha256` from the client. Both mean a client-wide auth change.
- **Rejected: migrate to a REST API with a regional WAF.** It is a bigger migration (payload v1, new stage), and I couldn't confirm whether WAF evaluation precedes the stage throttle.

### 2. Put CloudFront in front of the API as an `/api/*` behaviour on the existing app distributions (same origin)

- The edge API is a custom origin on `aws_cloudfront_distribution.staging` (step A) and `.production` (step B): `https-only`, TLSv1.2, 30 s read timeout.
- An `ordered_cache_behavior` for `path_pattern = "/api/*"` has:
  - all seven methods;
  - cache policy **Managed-CachingDisabled** (`4135ea2d-…`);
  - origin request policy **Managed-AllViewerExceptHostHeader** (`b689b0a8-…`).
- Those policies forward `Authorization` on GET too (AWS docs: "all headers in the viewer request except for the Host header"), plus `X-Tenant-Slug` and `X-Impersonate-Tenant`, the query string and the body.
- The two managed IDs are hard-coded, with no data source, so the deploy role needs no extra read action.
- **The rev-1 fallback cache policy is dropped.** Its key would omit `X-Impersonate-Tenant`, and any non-CachingDisabled policy reintroduces 10 s caching of errors.
- **The `/api/*` behaviour gets its own response-headers policy (review M5):**
  - `nosniff`, HSTS, `frame-options DENY`, `referrer-policy no-referrer`;
  - CSP `default-src 'none'; frame-ancestors 'none'`.

  API responses now share an origin with the SPA that holds the site token in `localStorage`. This policy lives in `api_edge.tf`, not in the CSP locals.
- **Why not a new `api.` distribution:** it needs DNS beside the `*.echo9.net` wildcard, keeps CORS preflights, and needs a new CSP host.
- **No CSP edit:** `connect-src 'self'` and `style-src 'self'` already cover same-origin `/api/*`.
- **JIN-140:** steps A and B edit **the same file, different blocks**. They change the staging/production distribution blocks; JIN-140 changes the CSP locals. Whoever lands second re-plans.
- **Frontend:** `apiBase()` accepts `VITE_API_URL=self` and resolves it to `window.location.origin`. An absolute URL keeps working.

### 3. WAFv2: one web ACL per protected distribution (review M2, B2)

- Created by `for_each` over `var.api_edge_waf_mode`, a map of environment to `count` or `block`. Step A has `{ staging = "count" }`; step B adds `production = "count"`.
- Each environment soaks in Count and moves to Block on its own schedule.
- Under the pricing from 1 Feb 2027, separate ACLs cost the same as one shared ACL (billing is per protected resource).

**Rules.** Every rule is scoped to URI paths starting with `/api/` and keyed on the viewer IP (5-minute window). A blocked request gets **429**, `Retry-After: 300` and a JSON body.

| Priority | Rule | Limit per IP per 5 min | Scope-down (and `/api/`) |
|---|---|---|---|
| 0 | `anon-site-login` | **20** | URI starts with `/api/auth/site-login`, after URL_DECODE + LOWERCASE. A trailing slash or encoding can't escape it (review M1) |
| 1 | `anon-no-auth` | **300** | `/api/*` with no `Authorization` header |
| 2 | `anon-routes` | **300** | An anonymous route prefix: `/api/auth/`, `/api/templates/`, `/api/health`, `/api/webhooks/`, whatever headers are sent. A junk `Authorization` header can't escape it (review M1) |
| 3 | `api-per-ip` | **3000** | All `/api/*` |
| 4 | `aws-ip-reputation` | — | AWS managed `AWSManagedRulesAmazonIpReputationList` |

Rules 1 and 2 are two rules because WAF allows only three nested and/or/not levels under a scope-down (`tofu validate` rejected `or → and → not`). Each has its own counter.

- **Limits are first proposals, and the soak decides them.** 3000 per 5 min is about 6× the busiest observed admin session.
- **Logging (review M6):** each ACL logs to its own CloudWatch log group, `aws-waf-logs-9host-api-edge-<env>`, kept 90 days, the same as the API logs (`infra/logs.tf`).
  - The logging filter keeps only COUNT or BLOCK matches.
  - The `authorization` and `cookie` headers are redacted.
  - Without logs the soak has no data: sampled requests last only 3 hours.
- **Residual risks:**
  - Per-IP limits don't stop a distributed flood. The edge API throttle remains the backstop, and Shield Standard covers L3/L4.
  - AWS doesn't document IPv6 prefix grouping (SUSPECTED), so a client rotating inside a /64 may evade per-IP limits.
  - WAF detection is "usually below 30 seconds" but can take "up to several minutes". So the claim is "bounded quickly", not "never touches the throttle".

### 4. CI permissions (review B3)

- `9host-deploy` gains:
  - `wafv2:*`;
  - the WAF log-delivery actions (`logs:*LogDelivery*`, `logs:*ResourcePolic*`);
  - log groups `aws-waf-logs-9host-*`;
  - `apigateway` on `/apis` and `/tags/*` (needed to create the edge API).
- To stay under 6144 characters, the CloudFront statement's long explicit list becomes wildcards: `*Distribution*`, `*OriginAccessControl*`, `*Function*`, `*Polic*`, tags, invalidation.
- The existing targeted `-target=aws_iam_policy.deploy` step applies the policy before the main apply, so there's no part-way failure.

### 5. Rollout (each step is its own PR and its own owner-approved `tofu plan`)

| Step | PR to `develop` | Live effect |
|---|---|---|
| A | `api_edge.tf`: edge API, staging ACL (Count), logging, response-headers policy. `/api/*` + `web_acl_id` on **staging only**. IAM. Lambda `API_ORIGIN_VERIFY=log`. `apiBase()` `self` + tests. `dev.yml` `VITE_API_URL=self`. Masking/redaction in both workflows. Break-glass runbook | Stage SPA → `stage.echo9.net/api/*` → WAF → edge API. Prod unchanged. Old API unchanged |
| A-verify | none | Soak and flood tests (below). Then a small PR sets `staging = "block"` |
| B | Production origin/behaviour, `production = "count"` ACL. `main.yml` `VITE_API_URL=self` | Prod cut over when the owner merges to `main`. Soak at least 7 days in Count, then a PR sets `production = "block"` |
| C | `API_ORIGIN_VERIFY=enforce`; old API `disable_execute_api_endpoint`; docs (Stripe webhook URL → `https://app.echo9.net/api/webhooks/stripe`, landing-thumbs host); CSP `csp_api` removal follow-up | Direct calls to the old host fail |

- **Step C precondition (review M3):** B is **released to `main`**, and there are at least 7 days, counted from that release, with zero `origin_verify_miss` lines except reviewed ones. One Lambda serves both hosts, so `enforce` goes live for prod at the `develop` merge. Also:
  - The owner has moved any live Stripe webhook.
  - Tabs still running an old bundle get errors until they reload (accepted).
- **During A-verify (review M4):**
  - A `main` release overwrites the staging bucket with a bundle built for execute-api, which silently takes stage off the WAF path. So the soak starts and ends with a check that the stage bundle has no `execute-api` string. If a release happened, the soak window restarts.
  - Right after a `dev.yml` deploy, the distribution can still be propagating (`wait_for_deployment = false`). For a few minutes `/api/*` may hit the SPA behaviour. It heals itself.
- **Rollback:**
  - A/B: set `VITE_API_URL` back to the execute-api URL in the workflow and redeploy (old API untouched until C).
  - C: set `API_ORIGIN_VERIFY` back to `log` and re-enable the old endpoint.
  - Fast path for a bad rule: `docs/runbooks/api-waf-break-glass.md`.

### 6. Acceptance (review M6)

**Step A (stage):**
1. An authenticated `GET /api/tenant` through `stage.echo9.net` returns 200.
2. Admin and editor flows work through `/api/*`: sign-in, tenant switch, page edit + autosave, publish, media upload URL, domains, users, impersonation.
3. Stage bundle contains no `execute-api`.
4. `9host-api-edge` gets traffic; `origin_verify_miss` lines appear only for the old API.
5. **Forged header:** `X-9host-Origin-Verify: x` sent through CloudFront is overwritten (the request still verifies). Sent directly to the old API, it logs a miss.
6. **Per-rule floods** from one non-owner IP (a GitHub Actions runner), with rules temporarily in Block. Each flood records time-to-block and whether a second client (the owner's browser) is unaffected throughout:

   | Rule | Flood |
   |---|---|
   | 0 | More than 20 `POST /api/auth/site-login` against a **nonexistent site**, so no real account locks |
   | 1 | More than 300 `GET /api/health` with no `Authorization` header |
   | 2 | More than 300 `GET /api/health` with a junk `Authorization` header |
   | 3 | More than 3000 authenticated-shape requests with a junk token (cheap 401s) |

7. WAF logs show the matches with `authorization` redacted.

**Soak exit (per environment):** at least 7 days in Count, every COUNT match in the logs reviewed, and zero matches from known-legitimate sessions. Otherwise the limit is raised and the soak restarts.

**Step B (prod):** items 1–4 on `app.echo9.net` after release; a 7-day Count soak; then Block.

**Step C:** a direct call to the old host fails, and the app and stage flows pass again.

## Cost (flagged for owner approval before any apply)

AWS WAF pricing changes on **1 Feb 2027**: "billed for protected resources, requests, and premium requests". That is $0.01 per hour per protected resource; "a web ACL associated with 10 resources counts as 10 protected resources". Web ACL and rule fees end.

| Item | Until 31 Jan 2027 | From 1 Feb 2027 |
|---|---|---|
| Stage ACL (step A on) | $5 + 5 rules × $1 = $10 | $7.30 |
| Prod ACL (step B on) | $10 | $7.30 |
| WAF requests (about 40k/mo; $0.60 per million) | about $0.03 | about $0.03 |
| WAF logs (filtered to matches; $0.50/GB ingest) | about $0 | about $0 |
| CloudFront `/api/*` requests (about 17k/mo) | $0 (always-free tier) | $0 |
| Edge HTTP API ($1 per million) | moves existing calls; no net change | same |
| **Total with stage + prod protected** | **about $20/month** | **about $14.60/month** |

- **Cheaper option, for the owner to choose:** protect prod only in steady state, about $7.30/month from Feb. Stage would then need its own edge API so an unprotected stage can't drain prod's bucket, and the stage ACL would be attached only for soaks.
- **Considered and not chosen: CloudFront flat-rate plans** (Free $0, Pro $15 per distribution, WAF included). The Free plan has no header-based rules, no custom response and no WAF logs. It also can't be used while a distribution has legacy `forwarded_values` behaviours, which both app distributions do. Feasibility is SUSPECTED; this is from the feature table only.
- **Not included:** Bot Control, ATP/ACFP, Shield Advanced.

## Consequences

- **Positive:**
  - One IP flooding the API is cut off at the edge within about 30 s (sometimes minutes).
  - After C, the public execute-api host no longer reaches the Lambda, so F-8's shared bucket is gone.
  - API calls become same-origin, so there are no CORS preflights.
  - No CSP or DNS change.
- **Negative / trade-offs:**
  - About $14.60/month.
  - An extra CloudFront hop.
  - The edge API's protection is obscurity plus a header check (rotation is cheap).
  - Distributed floods are not covered.
  - Rotating the JWT key rotates the origin-verify value. In `enforce` that means minutes of 403s (CloudFront propagation + 300 s `secrets_cache` TTL), so rotate with the mode at `log`.
  - Stage and prod still share one table and one Lambda (out of scope).
- **Follow-ups after C:**
  - Remove `csp_api` from the app CSP. It is pinned by `infra/tests/csp-policy.test.mjs` and `scripts/check_csp_headers.sh`.
  - Point `scripts/landing-thumbs` at `app.echo9.net`.
