# Batch scripts and concurrent agent batches

> **Reference:** [TASKS.md](../TASKS.md) | [ORCHESTRATION.md](ORCHESTRATION.md) | release steps: [RUNBOOK_POST_CUTOVER.md](RUNBOOK_POST_CUTOVER.md) §11

This file has two parts:
- **Batch scripts** (below): the operational scripts in `scripts/` that read or write the shared stack, their flags, and which flags write. This is the single home for that information; the runbook links here.
- **Agent batches** (further down, historical): how agent1 and agent2 split the 1.76–2.82 work.

---

## Batch scripts

### Read this first

- **There is one stack.** Stage and production share the `9host-main` table, the `9host-api` Lambda, the `9host-sites` / `9host-media` buckets and one OpenTofu state. A script that writes to the table writes to production, whichever app you think you are testing.
- **Credentials:** none of these scripts has a hard-coded account. Locally use `AWS_PROFILE=echo9` and `AWS_DEFAULT_REGION=us-east-1` (`AWS_REGION` alone raises `NoRegionError` with this botocore). If the profile isn't found, also export `AWS_CONFIG_FILE=/home/adam/.aws/config AWS_SHARED_CREDENTIALS_FILE=/home/adam/.aws/credentials`. Run the Python scripts with the repo venv (`.venv/bin/python`), which has `boto3`.
- **CI runs three writing scripts on every deploy.** After `tofu apply`, both `dev.yml` (push to `develop`) and `main.yml` (push to `main`) run `seed_templates.py`, `backfill_gsi4_sites.py` and `backfill_by_entity.py` against the table from `tofu output -raw dynamodb_table_name`, **with no dry-run flag**. All three are idempotent, so a run with nothing pending writes nothing.

### Summary

| Script | Default run | Flag that writes | Read-only form | In CI |
|---|---|---|---|---|
| `scripts/seed_templates.py` | **writes** (DynamoDB) | (default) | `--dry-run` | yes, default (writes) |
| `scripts/republish_all_sites.py` | dry run (compiles, lists, lists `current/` keys it would prune) | `--apply` (S3 incl. **prune of `current/`**, fonts, DynamoDB, KVS) | default, with one caveat below | no |
| `scripts/prune_published_orphans.py` | read-only report (S3 list/get) | none (no `--apply`) | always | no (pytest only) |
| `scripts/backfill_gsi4_sites.py` | **writes** (gsi4 backfill) | (default); `--cleanup-child-rows --apply` | `--dry-run`; `--cleanup-child-rows` without `--apply` | yes, default (writes) |
| `scripts/golden_sites.py` | check, no AWS | `--write` (repo file only) | default; `--from-table` | indirectly (pytest) |
| `scripts/csp_scan_sites.py` | read-only | none | always | no (pytest only) |
| `scripts/check_csp_headers.sh <phase>` | read-only (public curl) | none | always | no (pytest only) |
| `scripts/reconcile_storage_bytes.py` | dry run (read-only) | `--apply --from-report <json>` (`storage_used_bytes`); `--sweep --apply` (upload reservations) | default; `--sweep` | no |
| `scripts/seed_demo_sites.py` | dry run (HTTP API reads, tenant `e9demo`) | `--apply` (HTTP API writes + publish) | default; `--offline` (no network) | no (pytest only) |
| `scripts/migrate_presigned_media_urls.py` | dry run (DynamoDB scan, S3 list/get) | `--apply` (POST/PAGE `body`/`doc`, published + draft HTML in place, CloudFront invalidation) | default; `--verify` | no |

### `scripts/seed_templates.py`

Seeds and migrates the five platform templates in the `TENANT#_platform` partition: template heads, `V0001`, `V0002` (design tokens, T-47) and the release versions that add the T-50/T-51 blocks and the T-60b/T-60f contrast tokens.

| Flag | Default | Meaning |
|---|---|---|
| `--table` | `$DYNAMODB_TABLE`, else `9host-main` | Table to seed. |
| `--dry-run` | off | Print the plan (`[dry-run] …` lines) and write nothing. |

- **Writes by default.** There is no `--apply`.
- **Append-only:** a missing head is created conditionally. An existing head only gets missing attributes (`base_renderer`, `latest_version`, `published_version`) filled; superadmin edits to name, description and tier are never overwritten. Every version write is a conditional put, so an existing version is never overwritten. A release version is `V{highest + 1}`, copied from the latest version plus the release's blocks or tokens, and is skipped if any version already contains that release.
- **It never publishes.** Apart from creating a head (`published_version = 1`) it never touches `published_version`. Publishing a version and moving sites to it stay superadmin actions, so pinned sites are unaffected.
- **Idempotent:** a second run prints the same plan with no writes.
- **Output:** one line per action, then `Done. {heads_created, heads_updated, versions_created, token_versions_created, release_versions_created, token_release_versions_created}`. Exit 0, or a traceback.

### `scripts/seed_demo_sites.py` (Demo sites seed)

Builds the template demo sites at `https://<template>.echo9.net` in tenant `e9demo` (JIN-440) from
`demo-sites/content/<slug>.json` (format: `demo-sites/README.md`). Unlike the scripts around it, it uses **only
the public HTTP API**, logged in as an e9demo admin, so site creation, DNS, the KVS mapping, the template
tier check and validation all go through the normal handlers. It needs no AWS credentials.

| Flag | Default | Meaning |
|---|---|---|
| `--apply` | off | Write and publish. Without it: a dry run that only reads (GETs) and prints the plan. |
| `--site SLUG` | every file in `demo-sites/content/` (except `_*.json`) | One site; repeatable. |
| `--offline` | off | No network: content checks, the server validators run locally, and the block coverage. For content PRs. |
| `--content-dir` | `demo-sites/` | Where `content/` and `assets/` are. |
| `--api` | `$NINEHOST_API_URL`, else the `9host-api` invoke URL | API base. |

- **Credentials:** `E9DEMO_SEED_PASSWORD` (the Paperclip secret for `e9demo-seed@echo9.net`; `SEED_USERNAME`
  overrides the user), or a ready token in `NINEHOST_ACCESS_TOKEN`. It logs in **once** per run with Cognito SRP
  (`scripts/cognito_srp.py`); Cognito locks the user after repeated failed logins, so don't loop on a bad password.
- **Tenant fixed to `e9demo`** (`X-Tenant-Slug`); there is no flag to change it.
- **Before any call:** checks each file (keys, media refs, page paths and post slugs against the server's slug
  rule and reserved paths, the content API's text limits, `/blocks/` is `noindex`, the footer disclaimer and
  echo9.net link, assets exist and are WebP under 10 MB) and runs `validate_doc`, `validate_seo`, the chrome, nav
  and style validators from `api/` (run it with the repo venv: without them it refuses to run). Any failure exits
  **2** with nothing sent.
- **`--apply`, per site, in order:** create the site if missing (with its template; an existing site on another
  template is an error, never switched) → `template-update` (pins the template's published version; only when the
  site detail says `template_update_available`) → check
  every block type against the site's `allowed_blocks` (for a new site this happens just after it is created, so
  a failure leaves an empty draft site) → media: upload files whose name isn't there yet (`upload-url` + S3 POST +
  media `POST`) and fix caption, `sort_order`, status and `in_gallery` (always sent as an explicit bool, `true` when
  the file leaves it out), matched by the `s3_key` file-name suffix so re-runs never upload twice → site
  `PUT` (name, style, header, footer, nav, logo) → pages (create or `PUT`, then delete pages not in the file,
  template presets included) → posts by slug and events by title (create, update on a difference, delete the rest)
  → `page_order` / `home_page` → publish → **only then** delete media not in the file (and duplicates), so a failed
  run never leaves live pages pointing at deleted objects → if any media was deleted, publish again (media has no
  draft state, so the gallery page lists every row until the next publish).
- **`in_gallery` capability probe (JIN-550):** an API without the media `in_gallery` field ignores it, so hidden
  logos would stay in the gallery and every run would republish. When a file sets `in_gallery: false`, the script
  reads the site's media list before its first write to an existing site; if any row lacks `in_gallery` it stops
  the whole run (exit 1, the remaining sites not run) with nothing written for that site. For a site with no media yet,
  the check is on the first media `POST` response (that one file is uploaded). It applies to the dry run too.
- **Convergent and authoritative:** the JSON wins. Editor changes to a demo site are overwritten on the next run.
- **Writes only differences (JIN-482):** the site settings `PUT`, each page `PUT` and the `page_order` / `home_page`
  `PUT` happen only when the saved value differs from the file, compared as canonical JSON after the API's own
  save-time normalisation (`validate_style`, the chrome and nav validators, `validate_doc`, `validate_seo`,
  own-host links made internal; `null` = absent, `home_page` `_home` = none, empty `branding` = none). Page docs
  are read with a per-page `GET` (the page list has no `doc`). It publishes only when something changed, or the
  site was never published, is rolled back, or has an edit newer than its last publish (the site's or any page,
  post, event or media row's `updated_at` after `published_at`). Deletes are covered too (JIN-485): a deleted row
  leaves no `updated_at`, but every content `DELETE` bumps the site's `updated_at` past `published_at` with no
  60 s throttle (`TenantStore.bump_site`), so a delete made right after a publish still triggers the next
  publish. The exception is a delete that lands while a publish is in flight: the publish's final write stamps
  `updated_at = published_at` over it, so the seed misses that delete (follow-up ticket). Content `POST` / `PUT` keep the JIN-264 throttle; their own row's `updated_at` shows them. A re-run
  with unchanged content prints `= up to date` and `0 change(s)`, in a dry run and with `--apply`.
- **Deleted or renamed pages and posts (JIN-507):** every publish prunes `published/current/` to the new version's
  files, so the old URL stops serving after the caches below expire
  ([Publish prunes `current/`](#publish-and-rollback-prune-publishedcurrent-jin-507)).
- **Retries:** GET/PUT/DELETE retry 429/502/503/504 and network errors (4 retries, backoff). A POST (create) is
  retried only on 429 and 503, which the API answers without writing, never after a 502/504 or a dropped
  connection, since it may have been applied. S3 uploads retry 5xx and network errors (same key).
- **Output:** the commit it ran from, one `+` / `~` / `-` / `*` line per change, then per site the blocks and
  variant props used on each page and the allowed blocks not used. Record the commit on the site's task.
- **Exit:** 0; 1 if any API call or upload failed, or a site hit an unexpected error (the other sites still run;
  a re-run picks up where it stopped); 2 for invalid content, missing validators or missing credentials.
- **After it runs:** published HTML is cached for up to 5 minutes; invalidate `E1P9K5ZO6DTDWR` only if needed.
  Verify with `scripts/csp_scan_sites.py --tenant e9demo`.
- **Release checklist:** after publishing a new version of a template, re-run this for that template's site
  (`docs/TEMPLATES.md` §1).

### `scripts/republish_all_sites.py`

Recompiles every published site that has a `template_id` so template rendering changes reach live sites; with `--apply` it republishes them.

| Flag | Default | Meaning |
|---|---|---|
| `--table` | `$DYNAMODB_TABLE`, else `9host-main` | Table to read. |
| `--region` | `$AWS_REGION`, else `us-east-1` | Region for DynamoDB and S3. |
| `--tenant` | all tenants (Scan) | One tenant slug (Query). |
| `--apply` | off | Actually publish. |

- **Dry run is the default (SEC-29).** Each site is compiled through `publish_handler._compile_inputs` and `_compile_live`, exactly as a publish would, and printed as `DRY [tenant] name — N files, bundle <digest>, would prune K`, followed by one `- <key>` line per `published/current/` key the new bundle would prune (and `? <key>` for odd keys it would skip). The only S3 calls are `list_objects_v2` on each site's `current/`, so **the dry run needs S3 list access** (`s3:ListBucket` on `9host-sites`). Without it, each site still compiles and prints `prune preview unavailable (<error>)` instead of `would prune K`; it does not count as a failure, and the summary says how many sites have no preview.
  - **A dry run that shows prunes needs a go-ahead before `--apply`.** The summary line says so. A dry run with an unavailable preview does not show what `--apply` would prune: fix the access and re-run it first.
  - **Caveat:** the dry run reads sites through the normal `DynamoDBTenantStore`, whose `get_site` lazily writes a `SITE_META#` row for a site that only has the legacy `SITE#` row. So on a legacy-only site the dry run can write that one row. (`golden_sites.py --from-table` suppresses this; this script does not.)
- **`--apply`, per site:** `publish_handler._publish_site`, the same path as the API's publish:
  1. compile live with the pinned template version's tokens and chrome;
  2. copy the catalogue fonts the site uses to `9host-media` `{tenant}/_fonts/v1/`;
  3. take the site's publish lease (a site already publishing fails with `409`), write `s3://9host-sites/{tenant}/{site}/published/v{N}/` + `manifest.json`, copy to `current/`, write `current.json` (and `default.json` for a tenant without one), then **prune `current/`** to the new version's files;
  4. upsert the CloudFront KVS host mapping, only if `SITE_HOSTS_KVS_ARN` is set (otherwise a logged no-op, the usual local case);
  5. update the site row (`status`, `published_at`, `published_version`, `updated_at`).
- **No CloudFront invalidation.** Invalidate `E1P9K5ZO6DTDWR` `/*` yourself afterwards.
- **Output:** one `OK` / `FAIL` / `SKIP` (or `DRY`) line per site, then a summary. With `--apply` each `OK` line ends `prune <status> (P pruned, F failed)`. **Always exits 0, even when sites fail**: read the summary.

### Publish and rollback prune `published/current/` (JIN-507)

`POST /api/tenant/sites/{id}/publish`, `POST …/rollback?version=N` and `republish_all_sites.py --apply` all make
`{tenant}/{site}/published/current/` hold exactly the new version's files (JIN-468: before this, deleted or renamed
pages and posts kept serving their last HTML).

- **Order:** write `v{N}/` and copy to `current/` → `v{N}/manifest.json` (publish) → `current.json` → only then delete
  the `current/` keys not in the new version. A failure in any write before the prune returns the error as before
  and deletes nothing.
- **Best-effort:** a list or delete failure is logged at ERROR; the publish still succeeds and still updates the site
  row and the KVS. The API result carries `prune_status` (`ok`, `failed`, `refused`, `superseded`), `pruned` and
  `prune_failed` (counts only, never keys).
  - `refused`: the new version has no `index.html`, or the tenant/site ID fails the edge's regexes. Nothing deleted.
  - `superseded`: `current.json` no longer holds this call's version, or the publish lease was lost. Nothing deleted.
- **Never touched:** `v*/` (kept forever), `draft/`, `current.json`, the legacy `{tenant}/default/` copy, a sibling site
  whose ID shares a prefix (`s1` / `s10`), and the tenant storage counter (it covers `9host-media` only).
- **Publish lease:** `publishing_until` / `publish_token` on its own item `SITELEASE#{id}#publish` (JIN-520; 120 s,
  above the 30 s Lambda timeout; separate from the delete lease, so uploads are never blocked). A second publish or
  rollback of the same site meanwhile gets `409`; an expired lease is taken over. A site settings save (`put_site`)
  never writes the lease item, so it can neither drop a live lease nor restore a stale one.
- **Restore record:** each prune logs a `site_prune {json}` line in the API's CloudWatch log group (`tenant`, `site`,
  `version`, `status`, `count`, `keys`, plus `failed_keys` / `skipped_keys`). It is logged at **WARNING** whenever any
  key was deleted, and at ERROR when a delete failed or the prune was refused, because `9host-api` runs at WARNING
  and drops INFO lines. Only a no-op prune (nothing deleted, no odd keys) is logged at INFO, so it does not reach
  CloudWatch. With `republish_all_sites.py --apply` the same line goes to the operator's terminal (stderr), not
  CloudWatch: keep that output. A line stays under 200 KB (CloudWatch's event limit is 256 KB); a longer record is
  split, in order, over numbered `part` / `parts` lines that each repeat the other fields.
- **Restore a pruned file:** preferred, copy it back from an older `v{M}/` of the same site (old versions are kept).
  Alternative, within 7 days: remove the object's S3 delete marker (`9host-sites` is versioned). That is an admin
  action: the Lambda role has no `s3:DeleteObjectVersion`. The next publish prunes it again unless the page is back
  in the site.
- **Cache effects:** a pruned page can keep serving from the CloudFront edge for up to 300 s (`s-maxage=300`) and from
  browsers for up to 60 s (`max-age=60`), so about 6 minutes in the worst case. After that the `site-404` function
  serves the 404, which the edge caches for 60 s. A publish creates no invalidation (CI invalidates on deploy).

### `scripts/prune_published_orphans.py`

Report only: lists the files in `published/current/` that are not in the site's current version, for every site,
straight from S3 (no DynamoDB). There is no `--apply`; the next publish of a site prunes its orphans.

| Flag | Default | Meaning |
|---|---|---|
| `--bucket` | `9host-sites` | Bucket to read. |
| `--region` | `$AWS_REGION`, else `us-east-1` | Region. |
| `--profile` | none | AWS profile (or use `AWS_PROFILE`). |
| `--tenant` | all tenants | One tenant slug. |
| `--json` | off | Print the report as JSON. |

- **Per site** (every `{tenant}/{site}/published/current.json`): read `current.json`, then `v{N}/manifest.json`, list
  `current/` and print each orphan key with its size and last-modified time, then totals.
- **Skipped and reported**, never treated as all-orphans: no `current.json` version, no manifest, a manifest with no
  files or no `index.html`, IDs that fail the edge regexes. Odd keys (`..`, not a plain path) are listed, never counted.
- **Read calls only** (`list_objects_v2`, `get_object`): the client is wrapped so any other S3 call raises.
- **Output:** `ORPH` / `OK` / `SKIP` per site, orphan lines, then a totals line. Exit 0.

### `scripts/backfill_gsi4_sites.py`

Adds `gsi4pk = SLUG#{slug}` / `gsi4sk = SITE#{id}` to site rows that lack them (the `bySiteSlug` index for global slug uniqueness, Task 1.76). SEC-14 restricted it to site rows and added a cleanup mode for child rows that older runs indexed by mistake.

| Flag | Default | Meaning |
|---|---|---|
| `--table` | `$DYNAMODB_TABLE`, else `9host-main` | Table. |
| `--dry-run` | off | Backfill mode only: print `Would update: …` and write nothing. |
| `--cleanup-child-rows` | off | Switch to SEC-14 cleanup mode instead of the backfill. |
| `--apply` | off | Cleanup mode only: actually remove the keys. |

- **Default run writes** (this is how CI runs it): it scans `SITE#` rows without `gsi4pk` that have a `slug` and no further `#` in the id, and sets both keys. Idempotent: `No SITE items need gsi4 backfill.` when nothing is pending.
- **`--cleanup-child-rows`** does not run the backfill. It scans for `SITE#…#…` rows (posts, pages and other children) that carry `gsi4pk`, prints `Would clean: …`, and with `--apply` runs `REMOVE gsi4pk, gsi4sk` on each.
- **Flag traps:** `--apply` without `--cleanup-child-rows` is ignored and the default backfill still writes. `--dry-run` with `--cleanup-child-rows` is ignored; that mode is dry unless `--apply` is given.
- **State on 12 Dec 2026** (read-only run of `--cleanup-child-rows` without `--apply`): `5 child row(s) would be cleaned`. The SEC-14 cleanup has never been applied. Slug checks already ignore child rows (SEC-14), so the leftover keys don't block anyone; applying the cleanup is an owner decision, tracked in `TASKS.md`.
- **Output:** per-row lines, then a count. Always exits 0.

### `scripts/golden_sites.py`

The golden site corpus (ADR-0004 §6): fixtures in `api/tests/golden/sites/*.json` must compile byte-identically, live and draft, to the hashes in `api/tests/golden/sites.sha256.json`. It can also hash real sites, read-only.

| Flag | Default | Meaning |
|---|---|---|
| (none) | | Check mode: recompile every fixture and diff against the manifest. No AWS. |
| `--write` | off | Regenerate `api/tests/golden/sites.sha256.json` (a repo file). Only for new fixtures or an owner-approved reset, never to hide drift. |
| `--from-table TABLE` | off | Real-data mode, read-only (mutually exclusive with `--write`). |
| `--region` | `$AWS_REGION`, else `us-east-1` | `--from-table` only. |
| `--tenant` | all | `--from-table` only: one tenant. |
| `--generated-at` | `2026-01-01T00:00:00+00:00` | `--from-table` only: pinned timestamp so two runs are comparable. |
| `--out PATH` | stdout | `--from-table` only: write the JSON here. |

- **Check mode** prints each difference (`name/mode/path: added|removed|changed`), then `golden sites: OK` (exit 0) or `golden sites: N difference(s)` (exit 1). pytest runs it through `api/tests/test_golden_sites.py`.
- **`--from-table`** wraps the table so only `get_item`, `query` and `scan` are allowed (anything else raises `PermissionError`), turns the store's lazy backfill writes into no-ops, and never touches S3. It covers published sites with a `template_id` and outputs `{"tenant/site_id": {"live/<file>": sha256, "draft/<file>": sha256}}`, or `{"error": …}` for a site that fails to compile. Its only write is the local `--out` file.
- **One run compares nothing.** Run it before and after a change (same `--generated-at`) and diff the two files. For a release, the baseline is the same command run with `main`'s `api/` on the path.

### `scripts/csp_scan_sites.py`

Read-only scan of published live pages in S3 for anything the tenant-site CSP would block (JIN-135 Phase 0).

| Flag | Default | Meaning |
|---|---|---|
| `--profile` | default boto3 chain | e.g. `echo9`. |
| `--region` | `us-east-1` | Not read from the environment. |
| `--bucket` | `9host-sites` | |
| `--tenant` | all | Limit to `{tenant}/`. |
| `--json` | off | JSON instead of text. |

- **Writes nothing** (`list_objects_v2` and `get_object` only). Scope: `{tenant}/{site}/published/current/**` `.html`, `.htm`, `.css`.
- **Blocking kinds:** `script`, `event_handler`, `javascript_url`, `external_script`, `external_style`, `external_font`, `http_image`, `external_media`, `iframe_host` (any host but `www.youtube-nocookie.com`, `player.vimeo.com`, `www.google.com`), `external_other`, `form`, `object`, `embed`, `base`. **Info only:** `inline_style_element`, `style_attribute`, `external_image`, `link_host`.
- **Output:** a header with "sites with findings the §3.2 policy would block: N", one section per site (`BLOCKING` or `clean`), and a totals table. **Always exits 0**: read the count.

### `scripts/check_csp_headers.sh <phase>`

Post-deploy check of the CSP response headers on every surface, with public `curl` only (no AWS, writes nothing). Run it after the deploy that changed a policy has finished.

- **Phase** (required): `none`, `pr-a`, `pr-b`, `pr-c` or `pr-d`. Anything else exits 2. **The current phase is `pr-c`, before and after the `develop` → `main` release, until PR-D (#72) merges.**

  | Phase | `stage.echo9.net` | `app.echo9.net` | sites + `/preview` + custom domain | landing |
  |---|---|---|---|---|
  | `none` | off | off | off | off |
  | `pr-a` | Report-Only | off | Report-Only | Report-Only |
  | `pr-b` | Report-Only | off | enforce | enforce |
  | `pr-c` | enforce | Report-Only | enforce | enforce |
  | `pr-d` | enforce | enforce | enforce | enforce |

- **Targets:** `stage.echo9.net`, `app.echo9.net`, `https://$SITE_HOST/` and `/preview/`, `https://$CUSTOM_HOST/`, `echo9.net`, `www.echo9.net`, `preview.echo9.net`. After T-33 the apex and `www` are served by the `landing` distribution and `preview` by `landing-preview`. Both use the same landing CSP, and `preview` also sends `X-Robots-Tag: noindex, nofollow`, which the script ignores.
- **Environment:** `SITE_HOST` (default `jinks4.echo9.net`), `CUSTOM_HOST` (default `jinks.ca`), `STAGE_RSMS` (0), `MAX_WAIT` (600 s), `RETRY_EVERY` (30 s).
- **Asserts:** only the expected header is present (`Content-Security-Policy` or `-Report-Only`); no `report-uri`/`report-to`; `object-src 'none'`; per surface `script-src` (`'self'` on the apps, `'none'` on sites and landing, one `sha256` hash on `/preview`) and `frame-ancestors`; the Google Fonts and `rsms.me` hosts only on the prod app while it is Report-Only.
- **Output:** retries until `MAX_WAIT` for CloudFront propagation, then `PASS (phase)` (exit 0) or `FAIL (phase) after Ns` (exit 1) with the headers received.

### `scripts/reconcile_storage_bytes.py`

Compares each tenant's `storage_used_bytes` with the bytes of the current objects under `{tenant}/{site_id}/` of its current sites in `9host-media`, and on `--apply` sets the counter to that value (JIN-288). `--sweep` settles upload reservation rows (JIN-297). Core: `api/storage_reconcile.py` and `api/upload_reservations.py`.

| Flag | Default | Meaning |
|---|---|---|
| `--profile` | default boto3 chain | e.g. `echo9`. |
| `--region` | `us-east-1` | |
| `--table` | `$DYNAMODB_TABLE` or `9host-main` | |
| `--bucket` | `9host-media` | `--sweep` HEADs and deletes in this bucket, and is refused unless `--table` and `--bucket` are both production (`9host-main` / `9host-media`) or both not (JIN-311). |
| `--tenant` | all | Repeatable. Also limits `--apply`. |
| `--json-out <path>` | off | Dry run: save the report (needed by `--apply`). |
| `--apply --from-report <path>` | off | Write the report's `actual` per tenant (see below). |
| `--allow-increase` | off | `--apply` may also raise a counter. |
| `--sweep` | off | Settle every due upload reservation, no limit (JIN-297). Alone: dry run. With `--apply`: writes. Takes only `--apply`, `--tenant`, `--out-dir`. |
| `--out-dir` | `.` | Where `--apply` writes `reconcile-apply-<ts>.json` and `--sweep` writes `reconcile-sweep-<ts>.json`. |

- **Dry run writes nothing:** DynamoDB `Query` (byEntity tenants, `SITE_META#` / `SITE#` rows) and consistent `GetItem`, S3 `ListObjectsV2`, STS `GetCallerIdentity`. It never calls the store's lazy backfills (`list_all_tenants`, `list_sites`). Pinned by `api/tests/test_storage_reconcile.py`.
- **Columns:** `counter`, `actual`, `drift = counter - actual`, `direction` (`lower` / `raise` / `none`), `object_count`, `pct_after` / `over_quota_after` (if set to `actual`), `newest_object_at`. Not counted but reported: `fonts_bytes` (`_fonts/`), `orphan_bytes` (prefixes of deleted sites), `other_bytes` (loose keys, other `_` folders), `unreferenced_bytes` (part of `actual`: live-site objects with no MEDIA row and no `logo_s3_key`). JIN-297: `open_reservations` (`open_res`: the tenant's `UPLOADRES#` rows) and `reserved_pending_bytes` (`pending`: the sum over those rows of `charged_bytes` minus the key's current listed size, 0 if absent; what a sweep would still change). Bucket prefixes with no tenant row are listed.
- **`--apply` is bound to the report:** same account, table and bucket; the report must be **15 min to 24 h old** (upload URLs live **600 s** since JIN-297, plus 5 min margin; `MIN_REPORT_AGE` is derived from `upload_reservations.UPLOAD_URL_TTL_SECONDS`). Per tenant it first skips a tenant with **any** `UPLOADRES#` row at apply time (`open_reservations`: apply never sweeps), then re-reads the counter and re-lists, and writes only if counter, actual and object count all still equal the report (conditional on the counter); otherwise it skips with `counter_changed`, `objects_changed` or `tenant_gone`. **Lower-only** unless `--allow-increase` (`increase_not_allowed`). A second apply of the same report is a no-op.
- **`--sweep` (JIN-297):** runs `upload_reservations.settle_reservations` per tenant with no limit or time budget. Pass 1 (from `expires_at + 5 min`): charge each key its current S3 size (HEAD 200: size, 404: 0); if the site is gone, delete the object and charge 0. Pass 2 (from `expires_at + 24 h`): the same, then delete the row. A lost claim re-runs the row from a fresh HEAD and site check. A HEAD error defers the row 5 min, and so does a row whose settle raised (JIN-313: it can no longer block the request-path sweep, which stops at the first deferred or failed row); a site under a delete lease is skipped. Its clients use 5 s / 10 s timeouts and at most 2 attempts per call. Alone it is a dry run (DynamoDB `Query` / `GetItem`, S3 `HeadObject`, STS; pinned by tests). It writes `reconcile-sweep-<ts>.json` (per tenant: counter before and after, rows due and settled, each row's `old` / `new` / `status`), rewritten after each tenant.
- **Operator order (JIN-313):**
  1. `--sweep --apply` (settle the due reservations).
  2. A fresh dry run with `--json-out`. Each tenant still holding `UPLOADRES#` rows gets `eligible_after` in its report row (the latest pass-2 due time among its rows; about 15 min after a media delete of an old file, about 24 h after an upload) and a `WARNING` line.
  3. Wait until `eligible_after` (and at least 15 min, the report's minimum age); get approval.
  4. If the warnings listed tenants, run `--sweep --apply` again: the rows are only removed by a sweep, not by reaching `eligible_after`. A sweep never invalidates the report silently: if it moves a counter, `--apply` skips that tenant (`counter_changed`).
  5. `--apply --from-report`. A tenant that still holds rows is skipped as `open_reservations`, with `eligible_after` in the apply record; run again later.
- **`--apply` keeps skipping any tenant with a row** (a row-aware target would be unsafe). JIN-330: pass 2 deletes a row in the same transaction as its counter change, and `--apply` reads the rows with a strongly consistent Query, so "no rows" proves that no *reservation* adjust is in flight (a pending transaction's row exists until the commit, which changes the counter at the same instant). The site delete's release of keys with no row is still a separate counter write; its orderings against `--apply` end in `objects_changed`, `counter_changed` or a correct counter.
- **Deploy note (JIN-297):** upload URLs issued by the code before JIN-297 live **3600 s** and have no reservation row. **Do not run `--apply` within 65 min of deploying JIN-297.**
- **Rollback:** `reconcile-apply-<ts>.json` (account, table, bucket, ts, report SHA-256, per tenant `old` / `new` / `status`). The restore one-liner is in the script's docstring. A sweep has no rollback record beyond `reconcile-sweep-<ts>.json`'s before/after counters: it only moves counters to measured sizes.
- **IAM:** dry run `dynamodb:Query` (table and `index/byEntity`), `dynamodb:GetItem`, `s3:ListBucket`; apply adds `dynamodb:UpdateItem`.
- **`--sweep` IAM:** `dynamodb:Query`, `dynamodb:GetItem`, `s3:GetObject` on `9host-media/*` (HeadObject) and `s3:ListBucket` on `9host-media` (without it, HeadObject of a missing key answers 403 instead of 404 and those rows are deferred forever); `--sweep --apply` adds `dynamodb:UpdateItem`, `dynamodb:DeleteItem` and `s3:DeleteObject` on `9host-media/*`.
- **What it fixes:** drift from before JIN-297 (uploads that reserved more than they stored or never completed, uploads that landed after their site was deleted, the double release of up to one delete batch when two deletes of the same site overlapped). It needs its own approved run.

#### Upload reservations (JIN-297)

Every `upload-url` writes an `UPLOADRES#{s3_key}` row in the same transaction as the counter reservation (docs/SCHEMA.md). While the row exists the key's share of `storage_used_bytes` is exactly its `charged_bytes`; media create, media delete, site delete and the sweep change it (or, pass 2, delete the row) in one `TransactWriteItems` with the counter change (JIN-330), both conditional, so a crash, a lost response, a timeout or a busy store leaves at worst a row that is still charged, which a sweep settles later. A change of 0 (an object of exactly the reserved size, the common case) stays a plain row write. Size-based releases (listed size) apply only to keys with no row on site delete; a media delete of a key with no row first adopts it into a row (JIN-311, docs/SCHEMA.md).

**Media delete order (JIN-313).** A media delete does every check before anything irreversible: it reads the key's row and, with none, HEADs the key and adopts it (HEAD 200 with a size) in one transaction with the site-lease check, *then* claims the MEDIA row, deletes the object and releases through the row. If a site delete holds the lease (or has finished) the media delete answers `409 Site delete in progress.`; if the adopt transaction keeps conflicting it answers `503 Storage is busy. Try again.`; in both cases nothing has changed. JIN-330: if the final release through the row is busy, its outcome is unknown, or it fails with any other error (JIN-352, e.g. throttling; logged at ERROR), the delete still answers 204 (the MEDIA row and the object are gone); the row is re-read and, if it is still charged, made due for the next sweep's pass 1 at its current charge (`pass1_done = false`, best effort), which charges the deleted key 0. A media create whose settle is busy, ambiguous or fails otherwise still answers 201; if pass 1 already ran on that row (a late lander: pass 1 saw no object and charged 0, then the object landed), the row is made due for pass 1 again (best effort, conditional on its charge), so the next sweep charges the object instead of pass 2 a day later. An adoption that commits before the lease is seen by the site delete's consistent row listing, which settles the row instead of releasing the listed size, so the key is released once either way. Once a site delete has started deleting media, a failure **keeps its 45 s lease** until it expires (longer than the 30 s Lambda timeout), so a media delete that HEADed before the object went cannot release it again; a retry of the failed site delete answers 409 for up to 45 s. The request-path sweep runs on `GET /api/tenant` (up to 10 due rows, about 1 s) and on an `upload-url` quota failure (up to 10 rows), with 2 s boto timeouts, stops at the first deferred or failed row, and never fails the request. Worst case it adds about the 1 s budget plus one row's timeouts.

**Request-path retries (JIN-313, N2; JIN-330).** The sweep uses 2 attempts for its DynamoDB calls (the row Query, the GetItems, the settle transaction, which carries a `ClientRequestToken`, and the plain claim or delete of a change of 0). S3 stays at one attempt. JIN-330 removed the one-attempt counter handle and its proven-no-write retry: the row and the counter change in one transaction, so a lost response no longer drifts under any retry setting. An ambiguous error (a read timeout or other transport error after botocore's attempts) re-reads the row and decides again, never re-applies. The sweep's clients are built once per Lambda container and reused (JIN-313 N4), so `GET /api/tenant` does not open new connections each time; the second attempt also covers a connection the server closed while the container was idle.

**Settle transactions and conflicts (JIN-330).** Mechanism (AWS documentation; moto simulates none of it, and nothing here was measured against DynamoDB): plain `UpdateItem`s on one item never conflict with each other; a plain write to an item held by a pending transaction gets `TransactionConflictException`; two transactions on one item conflict. Before JIN-330 a settle's counter change was a plain write; now it is a transaction on the tenant row (and on the reservation row).

- **Who can lose to a settle transaction.** The `upload-url` reserve (itself a transaction on the tenant row; after 4 attempts it answers `503 Storage is busy`, the error a user sees), `update_tenant`, the five direct tenant-row writers (owner transfer and `module_overrides` PATCH in `tenant_handler`, the Stripe webhook's `_update_tenant`, `billing_handler._update_tenant_stripe_customer`, the superadmin tenant PATCH), `set_storage_bytes_if` (`--apply`) and the site delete's row-less `_release_storage`. All of them already retry a conflict (`retry_on_conflict`, 4 attempts). On the reservation row: the plain claim or delete of a change of 0 and the media delete's fallback write retry too; `_defer` (`sweep_retry_at`, through `_set_attrs_if_exists`) has no conflict retry, and it swallows the error (logged as a WARNING), which is harmless: the row is simply not deferred and the next sweep retries it.
- **Frequency: the main reason exposure is low.** A settle whose change is 0 (an object of exactly the reserved size: the common case, both its pass-1 mark and its pass-2 delete) stays a plain write and holds nothing. Transactions happen only for short or abandoned uploads, media and site deletes, and rows of deleted sites.
- **Sources of concurrency.** The app has no bulk or parallel media delete (one delete behind a confirm dialog, `frontend/src/components/content-editors/media-editor.tsx:130-137`) and uploads one file at a time (`:79`); re-checked by grep. The real concurrency is the `GET /api/tenant` request-path sweep (`api/tenant_handler.py:115`, up to 10 sequential settles per call, each separated by an S3 HEAD and two strongly consistent GetItems) against uploads and against another `GET /api/tenant` of the same tenant (two tabs or devices), plus the site delete's `_zero_site_reservations` loop and the CLI `--sweep`. The settles of one sweep are *assumed* not to conflict with each other: they are sequential, and this assumes a transaction no longer holds the tenant item once its response has returned. That is not settled by the AWS documentation and not verified against real DynamoDB (moto cannot show it); the post-deploy smoke test below checks it. If they do conflict, the cost is retries (and at worst a deferred row), not drift.
- **Budget and latency.** One retry budget per settle call covers every retry (shape switches, conflicts, in-progress): 6 (`SETTLE_ATTEMPTS`) for media create and delete, site delete and the CLI sweep; 3 (`SWEEP_SETTLE_ATTEMPTS`) for the request-path sweep. Backoff before conflict retry *i* is `uniform(0.02, 0.08) * 2**i` s, with no sleep after the last attempt (JIN-352), so a budget of *b* sleeps at most *b* - 1 times. Conflict sleeps happen inside a row and `SWEEP_BUDGET_S` (1 s) is only checked between rows, so one contended row adds to `GET /api/tenant` at most 3 transaction calls (plus one consistent tenant GetItem on the clamp path) and 0.08 + 0.16 = **0.24 s** of sleep before the row is deferred (with a budget of 6 it would be 6 calls and up to **2.48 s**, mean 1.55 s, which is why the request path uses 3). A busy row there costs nothing: it is deferred 5 min and settled by a later sweep.
- **Simulation** (`docs/analysis/jin330_settle_conflict_sim.py`, standard library only, 5,000 trials per row in scenario 1 and 20,000 in scenario 2, seed 330). Assumptions: a committing transaction holds the tenant item for `hold` (10, 20 or 50 ms); an attempt arriving while the item is held loses at once (later arrival loses) and holds nothing; a plain write is rejected, not queued; network time is ignored. N settles of distinct keys of one tenant, all arriving at the same instant (the worst case), budget 6:

  | hold | N = 2 | N = 5 | N = 10 | N = 20 |
  |---|---|---|---|---|
  | 10 ms | 0 | 0 | 0 | 0.00001 (any of 20: 0.0002) |
  | 20 ms | 0 | 0 | 0 | 0.0009 (any of 20: 0.018) |
  | 50 ms | 0 | 0 | 0.0014 (any of 10: 0.014) | 0.063 (any of 20: 0.80) |

  P(a given settle spends its budget: StorageBusyError, nothing written). Spreading the same arrivals over 100 ms lowers every figure (20 ms, N = 20: 0.0003). With the request path's budget of 3 and two concurrent `GET /api/tenant` sweeps (N = 2) it is 0 at every hold time; at N = 5 arriving together it is 0.015 to 0.33 (10 to 50 ms), each one a deferred row, not an error.
- **The reserve's exposure** (scenario 2 of the script, with the request path's settle budget of 3; the figures are the same with 6): one `upload-url` arriving at a random moment during a request-path sweep whose 10 settles are *all* transactions, back to back with a `gap` of other work between them. P(the reserve's 4 attempts all conflict, a 503): hold 10 ms: at most 0.0004; hold 20 ms: 0.0012 (gap 0), 0.008 (gap 30 ms), 0.001 (gap 60 ms); hold 50 ms: 0.30 (gap 0), 0.074 (gap 30 ms), 0.014 (gap 60 ms). That is conditional on an upload landing inside such a sweep of the same tenant, which needs 10 due rows that each need a non-zero settle; the unconditional rate is far lower. Before JIN-330 the settle's plain counter write lost to a reserve and never cancelled one, so this exposure is new. The 503 writes nothing and the user can retry.
- **Attempts: no blanket increase.** Busy is invisible and self-healing on media create and delete (201 / 204, the sweep settles the row) and costs nothing in a sweep. The request path uses 3 instead of 6 (above). Possible follow-up, out of scope: for the site delete loop, where busy costs a 503 and a 45 s lock-out, leave a busy row charged with `pass1_done` reset so the delete completes.
- **Suggested post-deploy smoke test** (only if wanted, on a throwaway tenant): a site delete with about 20 rows needing a release; 10 parallel media deletes; then count `storage settle kept conflicting` / `media delete release busy` warnings and any `TransactionCanceledException` raised from a settle (a classifier "raise") in the `9host-api` logs.

**Window rule (JIN-311).** Media create, media delete and site delete never lower a key's charge while its upload URL could still be used (`now <= expires_at + 5 min`, about 15 min after the upload); they leave it to pass 1 (raising is allowed at any time). User-visible cost: deleting media within about 15 min of uploading it frees the quota at the next sweep, not immediately. A media delete whose S3 delete fails releases nothing.

**Residuals** (also in `api/upload_reservations.py`):
- **No scheduled job.** A dormant tenant is settled on its next `GET /api/tenant` or quota failure, or by `--sweep`.
- **A busy settle** (`storage settle kept conflicting`, StorageBusyError) writes nothing: the row stays charged until a sweep settles it, a temporary over-count on a release or under-count of one file on a charge-back (JIN-330; the claim-then-adjust drift of JIN-297 to JIN-313 is closed). A site delete that hits it after deleting its media answers 503 and keeps its 45 s lease; its unsettled rows stay charged until the sweep. If a media create's busy charge-back of a late lander is followed by a failed best-effort requeue too, that file stays uncounted until pass 2 (`expires_at + 24 h`): bounded, no permanent drift.
- **The site delete lease is advisory.** `put_site` rewrites the whole site row from an earlier read, so a site update racing a site delete can erase the lease; while it is gone a racing media delete can adopt and release a key the site delete already released (one key, clamped at 0). The reserve and adopt transactions check the lease atomically. A tiny race also remains between `get_site`'s lazy `SITE_META#` backfill and a lease on a legacy-only site's `SITE#` row.
- **Unreferenced objects on live sites stay counted and are not user-deletable:** a cancelled picker, a replaced logo, or a media delete whose S3 delete failed (the MEDIA row is gone, the object and its charge stay).
- **Deferred release.** A media delete or site delete within about 15 min of the upload frees the quota at the next sweep (`GET /api/tenant`, a quota failure, or `--sweep`), not at once.
- **Adopted rows** (a media delete of a file with no row) live 15 min (JIN-313; pass 2 removes them), so `--apply` skips such a tenant until then plus a sweep.
- **An upload landing more than 24 h after its URL expired** is not accounted (the row is gone). S3's behaviour for a POST that spans the expiry is untested.
- **An upload that lands after a tenant delete** stays in the bucket (its row went with the tenant partition).
- **Existing drift** needs a separate approved reconcile run (above).
- **Request-path page cap (JIN-313).** `GET /api/tenant` and the quota-failure sweep read only due rows: one Query on the `UPLOADRES#` prefix with a filter (pass 2 due, or pass 1 due and `pass1_done` absent or `false`, and not deferred past now) and a projection, stopping at 10 due rows or 3 pages (about 3 MB of rows). Due rows past that cap wait until earlier rows are settled, which only matters at about 10,000 or more open rows; the filter cuts the payload, not the read capacity. `--sweep` and site delete still read every row.

### `scripts/migrate_presigned_media_urls.py` (JIN-561)

Removes presigned S3 URLs (`AWSAccessKeyId` / `X-Amz-Credential`, signature, STS token) that rich text stored and the
renderer published. Same helper as the save path, render path and publish guard (`api/media_urls.py`): an own-site media
URL becomes `/media/{tenant}/{site}/{file}`, any other signed URL loses its query; unsigned URLs are untouched.

- **DynamoDB:** POST `body`, PAGE `body` and PAGE `doc` (parsed, walked, re-serialized; never regex-edited as text).
  Conditional on the row's `updated_at`, which is **not** bumped; a lost race counts as `confl` and a re-run picks it up.
- **S3, in place, no republish** (a republish would publish unpublished edits and undo rollbacks): text files under
  `{t}/{s}/published/current/`, every `published/v{N}/` (rollback copies them verbatim), `{t}/{s}/draft/` and the
  legacy `{t}/default/`. ContentType, CacheControl and metadata kept; conditional on the ETag (`IfMatch`), so a concurrent
  publish wins (`confl`). `v{N}/manifest.json` keeps the as-published sha256 values.
- **CloudFront:** with `--distribution-id E1P9K5ZO6DTDWR`, the live paths of rewritten `current/` / `default/` files are
  invalidated (more than 100 paths become `/*`). Without it, those pages can serve the old HTML for up to 5 minutes.
- **Flags:** `--table` (required), `--bucket` (default `9host-sites`), `--tenant`, `--apply` | `--verify`,
  `--distribution-id`, `--profile`, `--region`.
- **Output:** per tenant/site counts (rows and objects scanned / found / fixed / conflicts, URL tokens, objects by area)
  and totals. Never prints a URL, signature or token. `--verify` exits 1 if any row or object still holds one.
- **There is one stack**, so "dev first" means one tenant first: `--tenant <slug> --apply`, then `--verify --tenant <slug>`,
  then the whole table.
- **IAM:** dry run / verify: `dynamodb:Scan`/`Query`, `s3:ListBucket`, `s3:GetObject`; `--apply` adds
  `dynamodb:UpdateItem`, `s3:PutObject`, `cloudfront:CreateInvalidation`.

### Other scripts that write

| Script | Writes | Default |
|---|---|---|
| `backfill_by_entity.py` | `gsi3pk`/`gsi3sk` on tenant and domain rows, plus the `MIGRATION#BY_ENTITY` marker (T-17) | **writes**; `--dry-run` to preview. Runs in CI. |
| `backfill_page_docs.py` | `doc` on legacy `PAGE` items (`attribute_not_exists(doc)`) (T-31f) | dry run; `--apply` writes. Not in CI. |
| `backfill_gsi3_users.py` | `gsi3pk`/`gsi3sk` on `USER#` items | **writes**; `--dry-run` to preview. Not in CI. |
| `backfill_deleted_user_purge_at.py` | `purge_at` (TTL) = `deleted_at` + 21 days on `DELETED_USER#` rows that lack it; Query on `TENANT#_platform`, conditional per row (JIN-315) | dry run; `--apply` writes. Not in CI. One-off, after TTL is enabled; see `docs/runbooks/account-closure.md`. |
| `migrate_orangewhip_to_9host.py` | legacy user/profile rows | **writes**; `--dry-run` to preview. Not in CI. |
| `compare_blocks_output.py` | nothing (read-only diff of stored vs forced-blocks compile) | — |
| `export_font_catalog.py`, `export_feature_icons.py`, `export_social_icons.py` | JSON mirrors in `frontend/src/editor/` (repo files) | `--stdout` / `--check` don't write |
| `generate_pattern_placeholders.py` | sample images in `frontend/src/patterns/media/` (repo files) | — |
| `build-lambda-package.sh` | `infra/.build/api_lambda/` only | — |

---

## Agent batches (historical)

> **Purpose:** Task batches that agent1 and agent2 could run in parallel without file conflicts or API dependencies. Kept for history; current ticket status is in [TASKS.md](../TASKS.md).

## Current Batches (Plan Evaluation Roadmap 1.76–1.81, 2.77–2.82)

Optimized for **maximum concurrent agent work**: agent1 and agent2 run in parallel within each batch where dependencies allow.

### Batch 1 — **agent1 + agent2 concurrent**

| Agent | Tasks | Notes |
|-------|-------|-------|
| **agent1** | 1.76 | bySiteSlug GSI (infra/dynamodb.tf, dynamodb_helpers) |
| **agent2** | 2.75, 2.78, 2.82 | FIX /login/site 503 handling; Echo9 Branding; Tier-Specific Locked States |

**Why safe:** No shared files. agent1: `infra/`, `api/`, `docs/`. agent2: `frontend/`. All tasks independent.

---

### Batch 2 — agent1 only (unblocks 2.77)

| Agent | Tasks | Notes |
|-------|-------|-------|
| **agent1** | 1.77 | Enforce Global Slug + GET /api/validate-slug (sites_handler, handler) |

**Why sequential:** 2.77 (slug check UI) needs validate-slug endpoint. No agent2 work this batch.

---

### Batch 3 — **agent1 + agent2 concurrent**

| Agent | Tasks | Notes |
|-------|-------|-------|
| **agent1** | 1.79 | Site Preview API |
| **agent2** | 2.77 | Real-time Slug Check (uses validate-slug from 1.77) |

**Why safe:** Different domains. 2.77 depends on 1.77 ✅ (batch 2).

---

### Batch 4 — **agent1 + agent2 concurrent**

| Agent | Tasks | Notes |
|-------|-------|-------|
| **agent1** | 1.80, 1.81 | Self-Serve Modules tier validation; DNS Verification |
| **agent2** | 2.78, 2.79, 2.82 | Branding; Module Marketplace; Locked States (if not done in Batch 1) |

**Why safe:** agent1: PATCH /api/tenant, domains_handler, DOMAIN schema. agent2: frontend only. No cross-deps.

---

### Batch 5 — **agent1 + agent2 concurrent**

| Agent | Tasks | Notes |
|-------|-------|-------|
| **agent1** | 1.78 | Wildcard Site Routing (*.echo9.net) |
| **agent2** | 2.80, 2.81 | Site Previewer (← 1.79); Domain Setup Guide (← 1.81) |

**Why safe:** 2.80 depends on 1.79 ✅ (batch 3). 2.81 depends on 1.81 ✅ (batch 4). agent1: ACM, CloudFront, middleware.

---

### Batch 6 — agent4 (future)

| Agent | Tasks | Notes |
|-------|-------|-------|
| **agent4** | 4.1 | Self-serve tenant signup flow |

---

## Quick reference

| Batch | agent1 | agent2 | Concurrency |
|-------|--------|--------|-------------|
| **1** | 1.76 | 2.75, 2.78, 2.82 | ✅ agent1 + agent2 |
| **2** | 1.77 | — | agent1 only |
| **3** | 1.79 | 2.77 | ✅ agent1 + agent2 |
| **4** | 1.80, 1.81 | 2.78, 2.79, 2.82 | ✅ agent1 + agent2 |
| **5** | 1.78 | 2.80, 2.81 | ✅ agent1 + agent2 |
| **6** | — | — | agent4: 4.1 |

---

## Historical (Complete)

### Batch 1 — ~~Run concurrently~~ ✅ Complete
- agent1: 1.25, 1.26, 1.27 | agent2: 2.16

### Batch 2 — ~~agent2 only~~ ✅ Complete
- agent2: 2.14, 2.15, 2.17

### Batch 3 — ~~agent1~~ ✅ Complete
- agent1: 1.28–1.33 (tenant modules + templates)
