# CSP break-glass runbook (JIN-135, plan revision 3 §6)

Use this when an **enforcing** Content-Security-Policy breaks a live surface and waiting for a revert PR (normal path, about 7–12 minutes of `dev.yml`) is too slow. The owner runs it, because it needs the `echo9` profile and it writes to CloudFront.

**Targets:** the enforcing header is gone at the edge **within 15 minutes** of the decision, and the revert PR is merged **within 45 minutes**.

**The normal path is a revert PR.** Revert the phase's PR on `develop`; the containing Deploy Staging run applies it. Break-glass only bridges the gap until that run finishes.

## Which policies

| Incident on | Policies to change | Policy ID |
|---|---|---|
| Tenant sites or landing (after PR-B) | `site`, `site_preview`, `landing` **and** `landing_preview` (all four) | see below |
| stage.echo9.net (after PR-C) | `app_stage` | see below |
| app.echo9.net (after PR-D) | `app` | see below |

| tofu resource | Name | ID (listed 11 Dec 2026; confirm with `tofu state show`) |
|---|---|---|
| `aws_cloudfront_response_headers_policy.site` | `9host-site-security-headers` | `4af84f68-67f8-4a6e-a041-df403e92e169` |
| `aws_cloudfront_response_headers_policy.site_preview` | `9host-site-preview-security-headers` | `18020284-7965-4e1a-9f82-09fd57c2d11a` |
| `aws_cloudfront_response_headers_policy.landing` | `9host-landing-security-headers` | `571d5f69-6fe3-4862-abac-dfabb16341b3` |
| `aws_cloudfront_response_headers_policy.landing_preview` | `9host-landing-preview-security-headers` | created by T-33 PR-1; read it with the `list-response-headers-policies` command below |
| `aws_cloudfront_response_headers_policy.app_stage` | `9host-app-stage-security-headers` | `3cdaacfa-b78b-4cad-a3e4-a58e5f00539a` |
| `aws_cloudfront_response_headers_policy.app` | `9host-app-security-headers` | `0b951adc-fc18-4795-b07c-dfd617f00aa1` |

Re-check an ID at any time (read-only):

```bash
aws cloudfront list-response-headers-policies --type custom --profile echo9 \
  --query 'ResponseHeadersPolicyList.Items[].ResponseHeadersPolicy.[Id,ResponseHeadersPolicyConfig.Name]' --output table
```

Never touch `9host-media-security-headers`: its CSP is the `/media` sandbox and is not part of this rollout.

**Landing is on two policies and two distributions since T-33 (JIN-227).**
- `landing` is on distribution `9host-landing` (`echo9.net`, `www`).
- `landing_preview` is on `9host-landing-preview` (`preview.echo9.net`).
- Both render the same `local.csp_policies["landing"]`, so a landing CSP incident means changing **both** policies.
- `landing_preview` also carries a custom `X-Robots-Tag: noindex, nofollow` header. Filters 2a and 2b keep it (they remove only the CSP headers). Check that the `diff` in step 2 still shows it.
- **Rule:** loosen the landing CSP before content needs it, and tighten it only after that content is released to `main`. A `develop` merge applies the shared CSP to the apex too, while the apex still serves `main`'s `landing/`.

## Step 0: freeze merges and clear deploys

1. Capper announces a merge freeze to `develop` on the CSP ticket and on JIN-126, and stops all coder merges until the revert PR lands.
2. The owner checks for deploys:
   ```bash
   gh run list --repo EchoNin9/9host --workflow "Deploy Staging" --limit 5
   ```
   A run that is `in_progress` or `queued` re-applies the enforcing header after your manual change. Wait for it to finish, or cancel it with `gh run cancel <id>`.

## Step 1: read the current config (read-only)

For each policy ID in scope:

```bash
ID=<POLICY_ID>
aws cloudfront get-response-headers-policy-config --id "$ID" --profile echo9 > "cur-$ID.json"
jq -r .ETag "cur-$ID.json"     # needed for --if-match in step 3
```

## Step 2: build the update body (read-only, local)

`update-response-headers-policy` takes only the **inner** `ResponseHeadersPolicyConfig` object, not the whole `get` output.

**Empty objects must be removed.** The AWS CLI prints unset security headers as empty objects, for example `"XSSProtection": {}`, `"FrameOptions": {}` and `"StrictTransportSecurity": {}` on `site`, `site_preview` and `landing`. `update` rejects those client-side ("Missing required parameter … XSSProtection: Override"), so the filter in plan revision 3 §6 (`del(.SecurityHeadersConfig.ContentSecurityPolicy)` alone) **fails at step 3**. Use one of the filters below instead.

**2a. Remove the CSP (default).** Drops the enforcing header and any Report-Only copy, and leaves every other header unchanged:

```bash
jq '
.ResponseHeadersPolicyConfig
| del(.SecurityHeadersConfig.ContentSecurityPolicy)
| if .CustomHeadersConfig then
    .CustomHeadersConfig.Items = ((.CustomHeadersConfig.Items // []) | map(select(.Header | ascii_downcase != "content-security-policy-report-only")))
    | .CustomHeadersConfig.Quantity = (.CustomHeadersConfig.Items | length)
    | if .CustomHeadersConfig.Quantity == 0 then del(.CustomHeadersConfig) else . end
  else . end
| walk(if type == "object" then with_entries(select(.value != {})) else . end)
' "cur-$ID.json" > "new-$ID.json"
```

**2b. Demote to Report-Only (optional).** Moves the enforcing value into a `Content-Security-Policy-Report-Only` custom header, so browsers keep logging violations but block nothing. It errors out if the policy has no enforcing CSP:

```bash
jq '
.ResponseHeadersPolicyConfig
| (.SecurityHeadersConfig.ContentSecurityPolicy.ContentSecurityPolicy // error("no enforcing CSP on this policy")) as $csp
| del(.SecurityHeadersConfig.ContentSecurityPolicy)
| .CustomHeadersConfig = {Items: (((.CustomHeadersConfig.Items // []) | map(select(.Header | ascii_downcase != "content-security-policy-report-only")))
                                  + [{Header: "Content-Security-Policy-Report-Only", Value: $csp, Override: true}])}
| .CustomHeadersConfig.Quantity = (.CustomHeadersConfig.Items | length)
| walk(if type == "object" then with_entries(select(.value != {})) else . end)
' "cur-$ID.json" > "new-$ID.json"
```

**Check before step 3.** The only differences from `cur` should be the CSP lines and the removed `{}` entries:

```bash
diff <(jq -S .ResponseHeadersPolicyConfig "cur-$ID.json") <(jq -S . "new-$ID.json")
grep -ciE 'content-security|ContentSecurityPolicy' "new-$ID.json"   # 2a: 0; 2b: 1
```

## Step 3: apply (writes to CloudFront; owner only)

```bash
aws cloudfront update-response-headers-policy --id "$ID" \
  --if-match "$(jq -r .ETag "cur-$ID.json")" \
  --response-headers-policy-config "file://new-$ID.json" --profile echo9
```

A `PreconditionFailed` error means the policy changed since step 1 (a deploy probably ran). Go back to step 0.

## Step 4: confirm at the edge

No invalidation is needed: the policy applies to each response.

**Sites or landing incident, before PR-C is live** (stage app still Report-Only), after filter 2b: run the public header check for the phase you rolled back **to**:

```bash
scripts/check_csp_headers.sh pr-a   # sites + /preview + landing back to Report-Only
```

**Sites or landing incident, after PR-C is live:** don't use `check_csp_headers.sh pr-a`. It also expects `app_stage` to be Report-Only, and after PR-C stage is enforcing, so the check fails on `stage.echo9.net` even when the rollback worked. No phase of the script matches "sites rolled back, app enforcing", so check the site surfaces with the `curl` lines below.

**Filter 2a (any time):** `check_csp_headers.sh` reports the CSP as absent on those surfaces, which is expected, so check by hand.

Manual check for the site surfaces (2a: no `content-security-policy` line at all; 2b: only `content-security-policy-report-only`):

```bash
curl -sSI https://echo9.net/ | grep -i content-security
curl -sSI https://www.echo9.net/ | grep -i content-security
curl -sSI https://preview.echo9.net/ | grep -iE 'content-security|x-robots-tag'   # x-robots-tag must remain
curl -sSI https://<site>.echo9.net/ | grep -i content-security
curl -sSI https://<site>.echo9.net/preview/ | grep -i content-security   # 403 without a token; still carries the header
curl -sSI https://<custom-domain>/ | grep -i content-security            # e.g. jinks.ca
```

## Step 5: hold until the revert PR lands

1. Check `gh run list --workflow "Deploy Staging"` again. If a run started meanwhile, repeat step 4 after it finishes.
2. Open the revert PR for the phase. When it merges, its apply is a no-op against the break-glass state (or restores the earlier Report-Only header), which clears the drift.
3. Capper lifts the merge freeze after the revert's Deploy Staging run passes `scripts/check_csp_headers.sh <earlier phase>`.

## Dry run record

- **11 Dec 2026 (before PR-B), Kotter:** steps 1–2 only, against the live `site`, `site_preview` and `landing` policies (Report-Only at the time). No `update-*` call was made.
  - The plan's §6 filter produced `new.json` files that fail botocore's client-side validation for `UpdateResponseHeadersPolicy` on all three policies (empty `XSSProtection`, `FrameOptions` and `StrictTransportSecurity`). That was fixed in filter 2a.
  - Filter 2a gave a valid `new.json` for all three, with only the CSP and the empty objects removed.
  - Against a simulated PR-B (enforcing) config, built from each live policy with the Report-Only value moved into `SecurityHeadersConfig.ContentSecurityPolicy`, filter 2a gave the same `new.json`. Filter 2b gave back exactly today's Report-Only config. That held both with `CustomHeadersConfig` absent and with `{Quantity: 0}`.
