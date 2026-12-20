# ADR-0005: Per-client API rate limits with CloudFront `/api/*` and a WAFv2 web ACL

- **Status:** Proposed (JIN-127, T-59 F-8 follow-up). Needs the Aurelius gap review, then the owner's approval of the cost and of each `.tf` plan.
- **Date:** 2026-12-20
- **Deciders:** Adam (owner), Capper (review), Kotter (author)

---

## Context

- `infra/api_gateway.tf` (SEC-06) has one stage-wide throttle on the HTTP API `9host-api`: 100 req/s with a burst of 200. Every caller shares it, so one anonymous client flooding a public route can get **every** tenant 429s (T-59 F-8).
- AWS WAF can't be associated with an API Gateway **HTTP API**, only with REST APIs, CloudFront, ALB and similar.
- The SPA calls the API cross-origin at `VITE_API_URL` = `https://my4b1z5wdg.execute-api.us-east-1.amazonaws.com` (`frontend/src/lib/api-client.ts` `apiBase()`).
- Facts checked on 2026-12-20 (read-only):
  - **One tofu state and one API serve both stage and prod.** `dev.yml` and `main.yml` init the same backend key (`9host/terraform.tfstate`) in the same account. A merge to `develop` applies infra changes to **both** `stage.echo9.net` and `app.echo9.net`.
  - **`main.yml` syncs the prod build into the staging bucket as well** as the production bucket. A build with a hard-coded host would therefore be served on the other hostname.
  - No WAFv2 web ACL exists yet (scope CLOUDFRONT), and no 9host distribution has one attached.
  - Traffic over the last 30 days: `app.echo9.net` about 19.6k requests, `stage.echo9.net` about 20.4k, and the API about 17.0k.
  - No backend code reads the client IP (`sourceIp` / `X-Forwarded-For`), so putting CloudFront in front changes no app logic.
  - Neither app distribution has a `custom_error_response`, so API 4xx/5xx responses pass through unchanged (they aren't rewritten to `index.html`).
- **Anonymous API routes** (`api/handler.py` `_EXACT_ROUTES` / `_PREFIX_ROUTES`; every other route goes through `RequestContext` auth):

  | Route | Caller |
  |---|---|
  | `POST /api/auth/site-login` | SPA `/site-login` (TUSER password login; app-level lockout already exists) |
  | `GET /api/templates/{slug}/css` | SPA editor canvas and template previews; `scripts/landing-thumbs` |
  | `GET /api/health` | monitoring |
  | `POST /api/webhooks/stripe` | Stripe servers (signature-checked; billing is off) |

  Signup (`POST /api/tenants`) and the slug check (`GET /api/validate-slug`) require a Cognito token, so the brief's "signup, slug check" fall under the authenticated rule. They stay rate-limited per IP.

## Decision

### 1. Put CloudFront in front of the API as an `/api/*` behaviour on the existing app distributions (same origin)

- Add the API as a second custom origin on `aws_cloudfront_distribution.staging` and `.production`:
  - The domain comes from `aws_apigatewayv2_api.main.api_endpoint` with `https://` stripped.
  - `https-only`, TLSv1.2, and a 30 s read timeout (the Lambda and HTTP API maximum is 30 s).
- Add an `ordered_cache_behavior` for `path_pattern = "/api/*"`:
  - All seven methods, with `compress = true` and `redirect-to-https`.
  - Cache policy **Managed-CachingDisabled**.
  - Origin request policy **Managed-AllViewerExceptHostHeader**. This forwards every viewer header (`Authorization`, `X-Tenant-Slug`, `Content-Type`, …), the query string and the body, but not `Host`, which API Gateway needs to be its own.
  - No function association and no response-headers policy (the API sets its own headers).
- **Why not a new `api.echo9.net` distribution:**
  - It needs a new DNS record and a more-specific alias beside the sites wildcard `*.echo9.net`, which touches ADR-0001's routing.
  - It keeps CORS preflights on every write.
  - It needs a new CSP `connect-src` host.
  - The same-origin behaviour needs none of that. `connect-src 'self'` and `style-src 'self'` already cover `/api/*` and the template CSS, so **no CSP edit is needed**. This also keeps the change clear of JIN-140, which edits the sites CSP in `cloudfront.tf`.
- **Frontend: a same-origin API base.** `apiBase()` accepts `VITE_API_URL=self` and resolves it to `window.location.origin`. One build then works on both `stage.` and `app.`, which matters because `main.yml` syncs one build into both buckets. An absolute URL still works as today, so tests and harnesses are unchanged.

### 2. WAFv2 web ACL `9host-api-edge` (scope CLOUDFRONT, us-east-1), shared by both app distributions

- New file `infra/api_edge.tf`. Default action is **Allow**.
- A blocked request gets a custom response: **429** with `{"error":"Too many requests. Try again in a few minutes."}` and `Retry-After: 300`.
- Every rule is scoped down to `URI path starts with /api/`, so SPA asset requests are never counted or blocked.

| Priority | Rule | Key | Limit (per 5 min window) | Scope-down (and `/api/`) |
|---|---|---|---|---|
| 0 | `anon-site-login` | IP | **20** (about 1 every 15 s) | `POST /api/auth/site-login` |
| 1 | `anon-unauthenticated` | IP | **300** (1 req/s) | no `Authorization` header (catches template CSS, health and any route probed without a token) |
| 2 | `api-per-ip` | IP | **3000** (10 req/s) | none (all `/api/*`, authenticated included) |
| 3 | `aws-ip-reputation` | — | AWS managed `AWSManagedRulesAmazonIpReputationList` | starts in **Count** mode, then moves to Block after a week of clean metrics |

- **Limits are first proposals.** Rules 0–2 also start in **Count** mode for the stage soak. The stage verification (below) moves them to Block.
- 3000 per 5 min is about 6× the busiest observed admin session (editor load plus autosave). It is still small next to the 100 req/s stage throttle, so one IP can no longer use up the shared stage throttle.
- An office behind one NAT shares one counter. The rule-2 limit leaves headroom for that, and it is a single number to raise.
- The client IP is the viewer IP CloudFront sees. No `X-Forwarded-For` trust is needed or used.
- The Stripe webhook comes from Stripe's IP pool, has no `Authorization` header, and is low volume. It sits under rule 1's 300 per 5 min per source IP. No exemption is needed unless the owner turns billing on at volume.
- CloudWatch metrics and sampled requests are on (free). **WAF full logging is off** (it has a cost; it can be added later).
- WCU: well under the 1500 included per web ACL (no WCU surcharge).

### 3. Close the execute-api bypass: an origin-verify header checked in the Lambda

- CloudFront adds the origin custom header `X-9host-Origin-Verify: <value>` on the API origin. Clients can't see or set it, because CloudFront overwrites a viewer-sent header of the same name.
- The **value is derived, not a new secret:** `sha256("<jwt signing key>:9host-origin-v1")`. This is the same pattern as the preview-function key (`cloudfront.tf`, `9host-preview-v1`). It adds no Secrets Manager cost ($0.40/mo per secret avoided), and the Lambda already loads that key through `secrets_cache`.
  - Rotating the JWT key rotates this value in the same apply. Requests in flight during that apply can see a mismatch until the warm Lambda's `secrets_cache` refreshes. In `enforce` mode, those requests get a brief 403 burst, so the runbook rotates with the mode set to `log`.
  - The value is in tofu state, as the JWT key already is.
- The check sits in `handler.py` `_lambda_handler_impl` before routing, with a constant-time compare. It is controlled by a new Lambda env var `API_ORIGIN_VERIFY`, set from tofu `var.api_origin_verify_mode`:
  - `off` (default): no check.
  - `log`: an unverified request is served, and one structured log line is written (path, method, no header values).
  - `enforce`: an unverified request gets `403 {"error":"Forbidden"}`.
- **Why not CloudFront OAC to a Lambda Function URL (IAM auth):**
  - It closes the bypass with SigV4, but OAC requires viewers to send `x-amz-content-sha256` on every POST/PUT. That is a client-wide change.
  - It also drops the HTTP API stage throttle backstop.
  - Rejected for now. It could be revisited if API Gateway is ever retired.
- **Why not an API Gateway custom domain with `disable_execute_api_endpoint`:** the custom domain is itself publicly resolvable, so it would still need the header check.
- **The stage throttle in `api_gateway.tf` stays unchanged** as the global backstop.

### 4. Rollout (each step is its own PR and its own owner-approved `tofu plan`)

A merge to `develop` applies to the shared state, so "stage first" is enforced per distribution in the config. It doesn't come from the branch.

| Step | PR to `develop` | Live effect |
|---|---|---|
| A | `api_edge.tf` (ACL, rules in **Count**); API origin + `/api/*` + `web_acl_id` on **staging only**; Lambda `API_ORIGIN_VERIFY=log`; `apiBase()` same-origin support + tests; `dev.yml` `VITE_API_URL=self` | Stage SPA calls `stage.echo9.net/api/*` through WAF; prod unchanged |
| A-verify | none | Stage soak, then rules 0–2 moved to **Block** in a small follow-up PR; **flood test** (below) |
| B | Same origin/behaviour/ACL on **production**; `main.yml` `VITE_API_URL=self` | Prod cut over when the owner merges `develop` → `main` |
| C | `API_ORIGIN_VERIFY=enforce`; `docs/STRIPE.md` / `stripe-config.md` webhook URL → `https://app.echo9.net/api/webhooks/stripe`; `scripts/landing-thumbs/README.md` host → `https://app.echo9.net`; `docs/API.md` + RUNBOOK note | Direct execute-api calls get 403. **Precondition:** at least 7 days of `log` lines showing no legitimate unverified callers, and the owner has moved any live Stripe webhook endpoint (owner action in the Stripe dashboard) |

**Rollback:**
- A/B: set `VITE_API_URL` back to the execute-api URL in the workflow and redeploy. The ACL and behaviour can stay (they are inert without callers).
- C: set `var.api_origin_verify_mode` back to `log` or `off`.

**Stage verification (acceptance):**
1. Flood `POST /api/auth/site-login` (and unauthenticated `GET /api/health`) on `stage.echo9.net` from one IP that is **not** the owner's, using a GitHub Actions runner or CloudShell. Use about 60 requests in 2 minutes and expect 429 once the limit is crossed. WAF rate rules act about 30–60 s after the threshold is crossed.
2. During the block, a second client (the owner's browser) still gets normal 200/401 responses on the same routes, and full admin/editor flows work: sign-in, tenant switch, page edit + autosave, publish, media upload URL, domains, users.
3. Check the WAF `BlockedRequests` metric for the rule, and that `9host-api` logs show only verified requests from stage.

## Cost (flagged for owner approval before any apply)

| Item | Monthly |
|---|---|
| Web ACL (one, shared by stage + app) | $5.00 |
| 4 rules × $1 (3 rate-based + 1 AWS managed group; the IP-reputation group has no subscription fee) | $4.00 |
| WAF requests: $0.60 per million. Every request to both app distributions is inspected (about 40k/mo today; 1M/mo would be $0.60) | about $0.03 |
| CloudFront requests and transfer for `/api/*` (about 17k/mo) | $0 (inside the CloudFront always-free tier: 10M requests, 1 TB) |
| Origin-verify value (derived; no new secret) | $0 |
| **Total** | **about $9/month** (about $8 without the IP-reputation group) |

WAF logging, Bot Control, ATP/ACFP and Shield Advanced are **not** included. Each has its own cost and needs its own approval.

## Consequences

- **Positive:**
  - A single IP flooding anonymous routes is cut off at the edge without spending the shared 100 req/s throttle, so other tenants keep working.
  - The API calls become same-origin, which removes CORS preflights (one fewer round trip per write).
  - No CSP or DNS changes.
- **Negative / trade-offs:**
  - About $9/month of fixed cost.
  - An `/api/*` request now takes an extra CloudFront hop. Edge-to-regional latency is small, but cold paths add some.
  - Per-IP limits don't stop a distributed flood. The stage throttle stays the backstop, and AWS Shield Standard (free, automatic on CloudFront) covers L3/L4.
  - Until step C, the execute-api URL remains a bypass.
  - Coupling the origin-verify value to the JWT key means rotating one rotates both. That is acceptable because both live in one apply.
- **Open questions for review:**
  1. Does Managed-AllViewerExceptHostHeader forward `Authorization` on **GET**? AWS docs say CloudFront strips it on GET/HEAD unless it is in the cache policy, and a CachingDisabled policy can't list headers. Step A verifies authenticated `GET /api/tenant` through `stage.echo9.net` before anything else. **Fallback:** a custom cache policy `9host-api-nocache` (min 0, default 0, max 1 s; `Authorization` + `X-Tenant-Slug` + all query strings in the key). It forwards the header and never shares a response across tokens.
  2. Are the rule limits (20 / 300 / 3000 per 5 min) right? They start in Count mode, so the soak data decides.
  3. Is a live Stripe webhook endpoint configured today (billing is off)? If so, the owner moves it before step C.
