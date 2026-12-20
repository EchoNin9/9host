# ADR-0005: Separate throttles for the anonymous API routes (per-client WAF limits rejected on cost)

- **Status:** Accepted by the owner on 20 Dec 2026 (JIN-127, T-59 F-8), pending the owner's approval of the `tofu plan`.
- **Date:** 2026-12-20
- **Deciders:** Adam (owner), Capper (review), Kotter (author). Gap review of the WAF design: Aurelius (JIN-363).

## Context

- `infra/api_gateway.tf` (SEC-06) throttles the HTTP API `9host-api` at 100 req/s with a burst of 200 on the `$default` route, which carries **every** request.
- One client flooding any route, including the anonymous ones, can therefore get every tenant 429s (T-59 F-8).
- The anonymous routes (`api/handler.py`) are:

  | Route | Caller |
  |---|---|
  | `POST /api/auth/site-login` | TUSER login (bcrypt; per-account lockout, SEC-31) |
  | `GET /api/templates/{slug}/css` | Editor canvas, template previews and gallery (about 19 at once) |
  | `GET /api/health` | Nothing configured |
  | `POST /api/webhooks/stripe` | Stripe (billing is off) |

## Options considered

1. **Per-client (per-IP) limits with CloudFront `/api/*` + a WAFv2 web ACL**, in front of a second, unpublished HTTP API so the public execute-api host can't bypass it.
   - Designed and gap-reviewed (Aurelius, JIN-363). A step-A PR was built, tested and planned (PR #156, branch `kotter/JIN-127-adr-api-waf`, ADR rev 2 there).
   - Cost: about $20/month until 31 Jan 2027, then about $14.60/month (AWS WAF bills $0.01 per hour per protected distribution from 1 Feb 2027).
   - **Rejected by the owner on cost** (20 Dec 2026: "we don't need a waf i do not want to pay the additional cost"). PR #156 was closed unmerged. Nothing was applied.
2. **App-level per-IP counters in the Lambda.** Rejected: the flood is throttled by API Gateway before the Lambda runs, so it would still drain the shared bucket. It would also add DynamoDB writes to every request.
3. **Separate route throttles for the anonymous routes ($0).** Chosen.

## Decision

- Give each anonymous route its own route key on `9host-api`. Each route points at the same Lambda integration, and the handler is unchanged (it routes on `rawPath`).
- Give each of those routes a lower route-level throttle (`route_settings` on the `$default` stage):

  | Route key | Rate (req/s) | Burst |
  |---|---|---|
  | `POST /api/auth/site-login` | 5 | 10 |
  | `GET /api/templates/{proxy+}` | 10 | 50 |
  | `GET /api/health` | 1 | 5 |
  | `POST /api/webhooks/stripe` | 5 | 20 |

- Every other request stays on `$default` at 100 / 200.
- **Premise to verify on stage:** each route's throttle is its own bucket, separate from `$default`'s. AWS documents route-level settings as overriding the stage limits "for individual routes", but doesn't spell out the bucketing.
- No new AWS resources with a cost: routes and stage settings are free.

## Consequences

- **Positive:**
  - A flood on site login, template CSS, health or the Stripe webhook is throttled on that route only. The authenticated admin and editor traffic on `$default` keeps working.
  - It costs $0, and the change is small and reversible: delete the routes and the `route_settings`.
- **Negative / residual (accepted with the WAF rejection):**
  - **Not per-client.** During a flood, every legitimate caller of that route is throttled too, for example every site-login user.
  - **`$default` is still shared.** A flood on any other path still drains the 100/200 bucket. That includes authenticated routes without a valid token (cheap 401s) and variants such as `/api/auth/site-login/` (trailing slash), which the handler accepts but which don't match the route key.
  - Stage and prod share this API, so the change goes live for both when it merges to `develop`.
- **Acceptance:**
  - After the apply, send about 50 `GET /api/health` requests in a few seconds from one host. Expect `429` on health, while `GET /api/tenant` without a token still gets its normal `401` in the same window.
  - The admin and editor flows work on stage.
  - Template galleries load all their previews.
- **If per-client limits are wanted later:** option 1's branch and its review are the starting point.
