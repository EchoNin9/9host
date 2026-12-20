# API WAF break-glass (ADR-0005)

Use this runbook when the `/api/*` WAF rules block legitimate users, or when the unpublished `9host-api-edge` id has leaked. **Only the owner runs the AWS commands below.** They are live mutations, and each one needs a follow-up PR so tofu state matches again.

## What's where

- **Web ACLs:** `9host-api-edge-<env>` (`staging`, `production`), scope CLOUDFRONT, us-east-1. Rules:
  - `anon-site-login`: 20 per 5 min per IP;
  - `anon-no-auth`: 300 per 5 min per IP;
  - `anon-routes`: 300 per 5 min per IP;
  - `api-per-ip`: 3000 per 5 min per IP;
  - `aws-ip-reputation`.
- **Mode:** `var.api_edge_waf_mode` (`count` or `block` per environment), in `infra/variables.tf`.
- **Logs:** CloudWatch log group `aws-waf-logs-9host-api-edge-<env>` (us-east-1). It holds COUNT and BLOCK matches only, with `authorization` and `cookie` redacted, kept 90 days.
- **Origin check:** Lambda env `API_ORIGIN_VERIFY` (`off`, `log` or `enforce`), from `var.api_origin_verify_mode`. Its log lines are `origin_verify_miss` and `origin_verify_unavailable` in `/aws/lambda/9host-api`.

## 1. A rule blocks real users

**Preferred: a PR.** Set the environment to `count` in `var.api_edge_waf_mode` (or raise the rule's `limit` in `infra/api_edge.tf`), get the plan approved, then merge.

**Faster: a console change, then a PR.**
1. Open AWS console → WAF & Shield → Web ACLs (Global / CloudFront) → `9host-api-edge-<env>`.
2. On the Rules tab, edit the rule and set its action to **Count**. A managed group uses "Override rule group action".
3. The change is live in about a minute.
4. Open the PR above **the same day**. The next `develop` deploy would otherwise put the rule back to Block.

**To find who was blocked:** CloudWatch Logs Insights on `aws-waf-logs-9host-api-edge-<env>`:

```
fields @timestamp, httpRequest.clientIp, httpRequest.uri, terminatingRuleId, action
| filter action = "BLOCK"
| sort @timestamp desc
| limit 100
```

## 2. Take the WAF off `/api/*` entirely

1. Revert the workflow to the execute-api URL: in `dev.yml` (and `main.yml` after step B), restore the "Get API URL" step and `VITE_API_URL: ${{ steps.api-url.outputs.url }}`.
2. Merge and let it deploy. The SPA calls the public `9host-api` directly again.
3. This works only **before step C**, because step C disables that host. After C, use section 1 instead.

## 3. The `9host-api-edge` id leaked, or the edge API is being flooded directly

1. In a PR, bump `var.api_edge_generation` in `infra/variables.tf` (for example `1` → `2`). The plan shows `aws_apigatewayv2_api.edge` being replaced, and its integration, route, stage, Lambda permission and the distributions' origin following it.
2. The workflows mask the new id once it's in state, and redact it from the creation line.
3. Check the plan output in the Actions log shows no execute-api hostname for the edge API.

## 4. The origin check in `enforce` mode rejects real traffic

- Set `var.api_origin_verify_mode = "log"` in a PR (or set the Lambda env var `API_ORIGIN_VERIFY=log` in the console, then the PR).
- **Before rotating the JWT signing key** (`random_password.jwt_signing`), switch to `log`. The origin value is derived from that key, and CloudFront propagation plus the 300 s `secrets_cache` TTL mean minutes of mismatches.
