# Runbook: close an account on request (JIN-315)

A superadmin follows this when a user asks for their 9host account to be closed. The privacy policy
promises that closure is **completed within 30 days of the request**, including the user's sites,
media and domains, unless the law requires us to keep something longer (see "Legal holds" below).

**Deadline: every delete step (2–6) must be finished by day 21 after the request**, and the backup
check (step 7) run by then too. Deleted files stay as S3 noncurrent versions for 7 days (and S3
lifecycle runs asynchronously, usually within a day after that), so finishing by day 21 means those
copies are gone by day 30. Start within a week of the request so there is time to retry a failed step.

Everything here uses the admin app (`app.echo9.net`, signed in as a superadmin) or existing API
routes. Steps marked **[manual]** have no 9host tool: they are console or AWS CLI steps.

There is **one stack**: stage and production share `9host-main`, the buckets and the Lambda.
Every delete below is permanent. Local AWS CLI: `AWS_PROFILE=echo9 AWS_DEFAULT_REGION=us-east-1`
(if the profile is not found, also export `AWS_CONFIG_FILE=/home/adam/.aws/config`).

## 0. Record the request

Write down in the support ticket: the requester's email, the date of the request (the 30-day clock
starts here), the **day-21 deadline** and the day-30 date, and how you confirmed they own the
account (reply from the account's email address).
Do not copy the request into chat channels or task trackers beyond the ticket.

## 1. Find the account and what it touches (read-only)

1. Admin app → **Users** (`/admin/users`). Search the email. Note the account's **sub** (the
   Cognito user id) and the tenants listed on its row.
2. Preview the delete without changing anything: open the user's **Delete** dialog and stop at the
   confirm screen, or call `GET /api/admin/users/{sub}/delete-check`. It lists:
   - `memberships`: every tenant the user belongs to, with their role;
   - `owned_tenants`: tenants whose owner is this user (including owners without a membership row);
   - `violations`: tenants that would be left with no admin or no owner.
3. Sort the tenants into two lists:
   - **Close**: tenants that are the requester's own (they are the owner and the only admin). Their
     sites, media and domains are deleted in steps 2–4.
   - **Keep**: tenants other people also run. The requester is only removed from them (step 5).
     If the requester owns a tenant that other admins still use, ask the requester and the other
     admins before deleting anything: either transfer the owner (admin app → tenant → **Settings**,
     or `PUT /api/admin/tenants/{slug}/settings` with `owner_sub`) and keep the tenant, or close it.
4. For each tenant in **Close**, write down its slug, every site (id and slug) and every custom domain
   (admin app → **Tenants** → tenant → **Sites** and **Domains**).

## 2. Delete each site of each tenant being closed

Do this **before** deleting the tenant: only the site delete removes the site's ClouDNS record.

Admin app → **Tenants** → tenant → **Sites** → each site → **Delete** (or
`DELETE /api/admin/tenants/{slug}/sites/{site_id}`). A site delete, in this order:

- removes the custom domains attached to that site (Cloudflare custom hostnames, then the edge KVS
  keys, then the domain row);
- deletes the published files (`s3://9host-sites/{tenant}/{site_id}/`);
- deletes the site's media (`s3://9host-media/{tenant}/{site_id}/`) and releases their bytes from the
  tenant's storage counter (JIN-288; JIN-297 for uploads still in progress);
- deletes the site's rows (pages, posts, events, media items, upload reservations);
- removes the `{site-slug}.echo9.net` edge mapping and the ClouDNS CNAME `{site-slug}.echo9.net`.

A `502` with `code: cloudflare_upstream_error` means a Cloudflare removal failed and nothing was
deleted. Retry later. A `409 Site delete already in progress` clears within 45 seconds.

**[manual] Check the ClouDNS record.** The CNAME removal is best-effort: a failure is only logged
(`CloudNS ...` warning in `/aws/lambda/9host-api`), and the site delete still succeeds. ClouDNS
console → zone `echo9.net` → search the host `{site-slug}`. If a CNAME for it is still there,
delete it there. Leave the edge records alone (`app`, `sites-origin`, `preview`, `tools`, `@`, `www`).

## 3. Remove the remaining custom domains

Domains not attached to a site are removed by the tenant delete in step 4. To remove one on its own:
admin app → tenant → **Domains** → **Remove** (or `DELETE /api/admin/tenants/{slug}/domains/{domain}`).
This removes the Cloudflare for SaaS custom hostname (and the `www.` one, if any), then the KVS keys,
then the row.

The app creates **no ClouDNS records for custom domains**. The customer's own DNS (TXT
`_9host-verify.{domain}` and the CNAME/ALIAS to `proxy.echonin9.com`) lives with their DNS provider.
Tell the requester they can delete those records.

**[manual] Check Cloudflare.** Cloudflare dashboard → zone `echonin9.com` → **SSL/TLS** →
**Custom Hostnames** → search each domain and `www.{domain}`. If one is still listed, delete it there.

## 4. Delete each tenant being closed

Admin app → **Tenants** → the tenant → **Delete** (or `DELETE /api/admin/tenants/{slug}`). It:

- removes every remaining custom domain (Cloudflare, KVS, row) and every site's
  `{slug}.echo9.net` mapping;
- deletes `s3://9host-sites/{tenant}/` and `s3://9host-media/{tenant}/` (including `_fonts/`);
- deletes every row in the `TENANT#{slug}` partition: the tenant, sites, content, domains,
  memberships and their permissions, site logins (`TUSER#`), custom roles and upload reservations.

It does **not** remove ClouDNS records; that is why step 2 comes first. A `502` means a Cloudflare
removal failed and the tenant was not deleted; retry.

**[manual] Stripe.** Only if the tenant ever had billing (its record has `stripe_customer_id`;
billing is off today, so normally none): delete that customer in the Stripe dashboard.

## 5. Delete the user

Admin app → **Users** → the account → **Delete**. Tick the boxes the dialog asks for (platform admin,
last admin/owner of a tenant you are keeping on purpose). Nothing is sent for 60 seconds (Undo
window): **keep the tab open** until the toast says the user was deleted. Closing the tab, signing
out or pressing Undo cancels it. API: `DELETE /api/admin/users/{sub}` (with
`?allow_no_admin=1&confirm_superadmin=1` when the preview said so).

This deletes the Cognito user (email, name, password: sign-in stops at once), removes the user's
membership and permission rows in every remaining tenant (the **Keep** list), clears `owner_sub`
where it was this user, and writes a deletion record (see "What remains").

Site logins (`TUSER#`, username + password, managed per tenant) are not linked to the Cognito
account. If the request names a site login in a tenant you are keeping, delete it with
`DELETE /api/admin/tenants/{slug}/tusers/{username}` (its permissions go with it).

## 6. Clear cached copies **[manual]**

Published pages are cached for at most 5 minutes. Media can be cached at the CDN for much longer,
so invalidate each closed tenant's media paths on the sites distribution:

```bash
DIST=$(tofu -chdir=infra output -raw cloudfront_sites_distribution_id)   # E1P9K5ZO6DTDWR on 19 Dec 2026
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/media/{tenant}/*"
```

## 7. Check database backups **[manual]**

Rule: **any manual / on-demand DynamoDB backup must be deleted within 30 days of its creation.**
Check it on every closure, because a backup taken before the deletes still holds the user's rows:

```bash
aws dynamodb list-backups --table-name 9host-main \
  --query 'BackupSummaries[].[BackupName,BackupCreationDateTime,BackupStatus]' --output text
```

- A backup older than 30 days breaks the rule: delete it now (after reading the listing).
- A backup created before the deletes finished must be deleted by **day 30 after the request**,
  even if it is younger than 30 days. Note its ARN and the date in the ticket.
- On 19 Dec 2026 the list was empty (the two November backups were deleted with Adam's approval).
  Point-in-time recovery is off, and the account's AWS Backup plan (`fus-dr`) covers only `fus-*`
  tables, not `9host-main`. If either changes, its retention must also fit the 30 days.

## 8. Verify (read-only), at least 15 minutes after the last delete, and by day 21

Upload URLs live 10 minutes, so wait before checking for late uploads.

```bash
# No rows left for a closed tenant
aws dynamodb query --table-name 9host-main --select COUNT \
  --key-condition-expression "pk = :p" --expression-attribute-values '{":p":{"S":"TENANT#{tenant}"}}'
# No membership rows left for the user, in any tenant (byUser index)
aws dynamodb query --table-name 9host-main --index-name byUser --select COUNT \
  --key-condition-expression "gsi1pk = :u" --expression-attribute-values '{":u":{"S":"USER#{sub}"}}'
# No objects left (both should print nothing)
aws s3 ls "s3://9host-sites/{tenant}/" --recursive | head
aws s3 ls "s3://9host-media/{tenant}/" --recursive | head
# Cognito user gone (expect UserNotFoundException)
aws cognito-idp admin-get-user --user-pool-id "$(tofu -chdir=infra output -raw cognito_user_pool_id)" --username "{sub}"
```

Also check admin app → **Edge** (`/admin/edge`): no host mapping for the tenant's site slugs or
domains. If an S3 listing still shows objects (an upload that landed after the delete), delete them
**[manual]**: `aws s3 rm "s3://9host-media/{tenant}/" --recursive` (same for `9host-sites`).
Run the listing first and read it before removing anything.

Then reply to the requester that the account is closed, and close the ticket with the date.

## What remains afterwards, and for how long

| What | Holds | Removed |
|---|---|---|
| Deletion record `TENANT#_platform` / `DELETED_USER#{sub}` | snapshot of the removed memberships (tenant, role, name, email if stored, permissions), who deleted it and when | DynamoDB TTL on `purge_at` = write time (step 5) + 21 days. AWS deletes expired items "typically within a few days", with no hard bound, so 21 days leaves 9 days of slack: **within 30 days of the closure**. It exists so the user's still-valid access token (up to 1 hour) is refused. |
| API log `/aws/lambda/9host-api` | request lines and the `admin_user_deleted` audit line (actor, target sub, the same snapshot) | log retention **90 days** (CloudWatch deletes up to 72 h after that) |
| S3 noncurrent versions (`9host-sites`, `9host-media`; both buckets are versioned) | the deleted files | lifecycle expires noncurrent versions **7 days** after the delete (S3 runs lifecycle asynchronously, usually within a day after that). With every delete done by day 21, they are gone by day 30. |
| CDN caches | cached pages and media | pages within 5 minutes; media at once if step 6 was done, otherwise when the cache entry expires |
| AWS CloudTrail (account-wide, **outside the 9host OpenTofu stack**) | every app sign-in and hourly token refresh (Cognito `InitiateAuth`: time, the user's sub, **IP address and browser user agent**), and the admin AWS API calls (Cognito `AdminDeleteUser` names the sub, not the email) | Trail `452644920012-access-notifications-trail` is logging; trail `shaw-test1` was stopped on 19 Dec 2026. The trail buckets `452644920012-personal-cloudtrail-access-notifications` and `aws-cloudtrail-logs-shaw1` expire objects after **90 days**, and the log groups `aws-cloudtrail-loggroup-shaw1` and `/aws/lambda/CloudTrailEventsNotification` keep **90 days** (all set 19 Dec 2026). CloudTrail event history also keeps 90 days. **Closure does not touch these**: they expire on their own. |

DynamoDB backups are not in this table on purpose: under the rule in step 7 none should outlive
day 30. If step 7 found one, it is listed in the ticket with the date it was deleted.

### Legal holds

The 30-day promise applies "unless the law requires us to keep something longer". Example: under
Canada's copyright notice-and-notice regime, after forwarding a valid notice to the account holder
we must keep records that identify them for **six months** (one year if the copyright owner starts
court proceedings and tells us). If a hold applies, keep only those records, write in the ticket
what was kept, why and until when, delete everything else on the normal schedule, and delete the
held records when the hold ends.

## Notes for whoever changes this

- `purge_at` is the only TTL attribute on `9host-main` (`infra/dynamodb.tf`). Only `DELETED_USER#`
  rows set it (`TenantStore.put_deleted_user`). Never point TTL at `expires_at`: upload
  reservations keep using it after it passes.
- Markers written before JIN-315 have no `purge_at`. Backfill them once, dry run first:
  `.venv/bin/python scripts/backfill_deleted_user_purge_at.py` (read-only), then
  `... --apply`. It sets `purge_at = deleted_at + 21 days`; a marker already older than that is
  removed by TTL once it is enabled, typically within a few days.
- 21 days is deliberate (`DELETED_USER_PURGE_AFTER_S`): TTL has no hard delete bound, and the policy
  says the record is deleted within 30 days of the closure. Do not raise it without changing the policy.
