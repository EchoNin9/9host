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
| `scripts/republish_all_sites.py` | dry run (compiles, lists) | `--apply` (S3, fonts, DynamoDB, KVS) | default, with one caveat below | no |
| `scripts/backfill_gsi4_sites.py` | **writes** (gsi4 backfill) | (default); `--cleanup-child-rows --apply` | `--dry-run`; `--cleanup-child-rows` without `--apply` | yes, default (writes) |
| `scripts/golden_sites.py` | check, no AWS | `--write` (repo file only) | default; `--from-table` | indirectly (pytest) |
| `scripts/csp_scan_sites.py` | read-only | none | always | no (pytest only) |
| `scripts/check_csp_headers.sh <phase>` | read-only (public curl) | none | always | no (pytest only) |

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

### `scripts/republish_all_sites.py`

Recompiles every published site that has a `template_id` so template rendering changes reach live sites; with `--apply` it republishes them.

| Flag | Default | Meaning |
|---|---|---|
| `--table` | `$DYNAMODB_TABLE`, else `9host-main` | Table to read. |
| `--region` | `$AWS_REGION`, else `us-east-1` | Region for DynamoDB and S3. |
| `--tenant` | all tenants (Scan) | One tenant slug (Query). |
| `--apply` | off | Actually publish. |

- **Dry run is the default (SEC-29).** Each site is compiled through `publish_handler._compile_inputs` and `_compile_live`, exactly as a publish would, and printed as `DRY [tenant] name — N files, bundle <digest>`. No S3 client is created.
  - **Caveat:** the dry run reads sites through the normal `DynamoDBTenantStore`, whose `get_site` lazily writes a `SITE_META#` row for a site that only has the legacy `SITE#` row. So on a legacy-only site the dry run can write that one row. (`golden_sites.py --from-table` suppresses this; this script does not.)
- **`--apply`, per site:** `publish_handler._publish_site`, the same path as the API's publish:
  1. compile live with the pinned template version's tokens and chrome;
  2. copy the catalogue fonts the site uses to `9host-media` `{tenant}/_fonts/v1/`;
  3. write `s3://9host-sites/{tenant}/{site}/published/v{N}/` + `manifest.json`, copy to `current/`, write `current.json` (and `default.json` for a tenant without one);
  4. upsert the CloudFront KVS host mapping, only if `SITE_HOSTS_KVS_ARN` is set (otherwise a logged no-op, the usual local case);
  5. update the site row (`status`, `published_at`, `published_version`, `updated_at`).
- **No CloudFront invalidation.** Invalidate `E1P9K5ZO6DTDWR` `/*` yourself afterwards.
- **Output:** one `OK` / `FAIL` / `SKIP` (or `DRY`) line per site, then a summary. **Always exits 0, even when sites fail**: read the summary.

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

- **Targets:** `stage.echo9.net`, `app.echo9.net`, `https://$SITE_HOST/` and `/preview/`, `https://$CUSTOM_HOST/`, `echo9.net`, `preview.echo9.net`.
- **Environment:** `SITE_HOST` (default `jinks4.echo9.net`), `CUSTOM_HOST` (default `jinks.ca`), `STAGE_RSMS` (0), `MAX_WAIT` (600 s), `RETRY_EVERY` (30 s).
- **Asserts:** only the expected header is present (`Content-Security-Policy` or `-Report-Only`); no `report-uri`/`report-to`; `object-src 'none'`; per surface `script-src` (`'self'` on the apps, `'none'` on sites and landing, one `sha256` hash on `/preview`) and `frame-ancestors`; the Google Fonts and `rsms.me` hosts only on the prod app while it is Report-Only.
- **Output:** retries until `MAX_WAIT` for CloudFront propagation, then `PASS (phase)` (exit 0) or `FAIL (phase) after Ns` (exit 1) with the headers received.

### Other scripts that write

| Script | Writes | Default |
|---|---|---|
| `backfill_by_entity.py` | `gsi3pk`/`gsi3sk` on tenant and domain rows, plus the `MIGRATION#BY_ENTITY` marker (T-17) | **writes**; `--dry-run` to preview. Runs in CI. |
| `backfill_page_docs.py` | `doc` on legacy `PAGE` items (`attribute_not_exists(doc)`) (T-31f) | dry run; `--apply` writes. Not in CI. |
| `backfill_gsi3_users.py` | `gsi3pk`/`gsi3sk` on `USER#` items | **writes**; `--dry-run` to preview. Not in CI. |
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
