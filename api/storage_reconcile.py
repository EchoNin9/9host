"""
Storage counter reconcile (JIN-288): compare each tenant's ``storage_used_bytes`` with the bytes
really held in the 9host-media bucket, and optionally set the counter to that value.

The counter is raised when an upload URL is issued (the *claimed* size, upload_handler) and lowered
by media delete and, since JIN-288, site delete. Since JIN-297 every upload has a reservation row
(``UPLOADRES#``) that the sweep (upload_reservations.py) settles to what actually landed, so new drift
only comes from the documented residuals; older drift needs this reconcile. This module is the core of
``scripts/reconcile_storage_bytes.py`` (the CLI documents usage, IAM and the restore command).

**Dry run (``build_report``) is strictly read-only:** DynamoDB ``Query`` / ``GetItem`` and S3
``ListObjectsV2`` only (pinned by tests/test_storage_reconcile.py). In particular it never calls
``list_all_tenants`` (lazy byEntity backfill) or ``list_sites`` / ``get_site`` (lazy SITE_META
backfill), which can write.

- **Tenants:** the byEntity GSI (``ENTITY#TENANT``), read directly. The counter and tier come from a
  strongly consistent ``GetItem`` on the base-table tenant row.
- **Sites:** ``SITE_META#`` rows plus legacy ``SITE#{id}`` rows (an unmigrated legacy site counts as
  current). The same ``SITE#`` query yields the MEDIA rows (``s3_key``); sites' ``branding.
  logo_s3_key`` are the other references.
- **Objects:** ``list_objects_v2`` under ``{tenant}/`` (trailing slash: ``acme`` never matches
  ``acme-2``). Current versions only: the bucket is versioned and noncurrent versions are not counted
  by the counter either. Per tenant, each object falls in one bucket:

  ===================== ============================================================================
  ``actual``            ``{tenant}/{site_id}/...`` of a current site: what the counter should equal
  ``fonts_bytes``       ``{tenant}/_fonts/...`` (catalogue font copies, never reserved)
  ``orphan_bytes``      ``{tenant}/{x}/...`` where x is not a current site (deleted-site leftovers,
                        late uploads after a site delete)
  ``other_bytes``       keys directly under ``{tenant}/`` and other ``_``-prefixed folders
  ===================== ============================================================================

  ``unreferenced_bytes`` (informational, a subset of ``actual``): objects of live sites with no MEDIA
  row and no ``logo_s3_key`` reference (abandoned uploads, or images only used inside page docs).
- **Bucket root:** top-level prefixes with no tenant row are listed as ``tenantless_prefixes``.
- **Reservations (JIN-297):** ``open_reservations`` is the tenant's count of ``UPLOADRES#`` rows and
  ``reserved_pending_bytes`` is the sum over them of ``charged_bytes`` minus the key's current listed
  size (0 when absent): what the sweep would still change. Read with the same ``Query``. JIN-313:
  ``eligible_after`` (ISO, or None) is the latest pass-2 due time among those rows: the earliest time a
  ``--sweep --apply`` can remove them all, and so the earliest an ``--apply`` can act on the tenant. Also
  in the report's ``warnings`` (printed by the CLI) and in an ``open_reservations`` apply result.

**Apply (``apply_report``) writes only what an approved dry-run report says.** The report must be for
the same account, table and bucket, and between ``MIN_REPORT_AGE`` (15 minutes: the 600 s upload-URL
lifetime, ``upload_reservations.UPLOAD_URL_TTL_SECONDS``, plus 5 minutes margin, so no URL issued before the
report can still land) and 24 hours old. Per tenant it first skips a tenant with any ``UPLOADRES#`` row
(reason ``open_reservations`` with ``eligible_after``: apply never sweeps; run ``--sweep`` first), then
re-reads the counter
(consistent) and re-lists the objects, and writes ``actual`` only if counter, actual and object_count
all still equal the report, with ``set_storage_bytes_if`` (conditional on the counter). Anything else is
skipped with a reason. Raising a counter needs ``allow_increase``.

**Sweep (``sweep_tenants``, CLI ``--sweep``)** runs ``upload_reservations.settle_reservations`` for each
tenant with no limit or budget, against the given bucket (HEAD and delete); with ``dry_run`` it only
reports what it would settle (Query / GetItem / HeadObject). The CLI refuses ``--sweep`` unless the
table and bucket are both production (``9host-main`` / ``9host-media``) or both not, so a table copy
can never delete from 9host-media. This module never imports ``upload_handler`` (or PyJWT). Deploy note: URLs issued before JIN-297 live 3600 s and have no row, so do not ``--apply``
within 65 minutes of deploying it.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable

import upload_reservations
from dynamodb_helpers import PLATFORM_TENANT, SITE_META_PREFIX, pk_tenant, sk_tenant
from tenant_store import BY_ENTITY_MIGRATION_SK, ENTITY_TENANT, UPLOADRES_PREFIX, _is_legacy_site_row
from tier_config import storage_quota_bytes
from upload_reservations import PASS2_AFTER_S, UPLOAD_URL_TTL_SECONDS

REPORT_KIND = "9host-storage-reconcile"
APPLY_KIND = "9host-storage-reconcile-apply"
SWEEP_KIND = "9host-storage-reconcile-sweep"
REPORT_VERSION = 1
MIN_REPORT_AGE = timedelta(seconds=UPLOAD_URL_TTL_SECONDS) + timedelta(minutes=5)  # 15 min
MAX_REPORT_AGE = timedelta(hours=24)
FONTS_DIR = "_fonts"
LIST_PAGE_SIZE = 1000

ROW_FIELDS = (
    "tenant", "tier", "quota", "counter", "actual", "drift", "object_count", "fonts_bytes",
    "orphan_bytes", "other_bytes", "unreferenced_bytes", "newest_object_at", "pct_after",
    "over_quota_after", "direction", "open_reservations", "reserved_pending_bytes",
)
TOTAL_FIELDS = ("counter", "actual", "drift", "object_count", "fonts_bytes", "orphan_bytes", "other_bytes",
                "unreferenced_bytes", "open_reservations", "reserved_pending_bytes")

# Apply statuses / skip reasons
APPLIED, UNCHANGED, SKIPPED = "applied", "unchanged", "skipped"
COUNTER_CHANGED, OBJECTS_CHANGED, TENANT_GONE = "counter_changed", "objects_changed", "tenant_gone"
INCREASE_NOT_ALLOWED = "increase_not_allowed"
OPEN_RESERVATIONS = "open_reservations"


class ReportError(ValueError):
    """The report can't be applied (wrong target, wrong age, or not a reconcile report)."""


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Read-only enumeration
# ---------------------------------------------------------------------------


def list_tenant_slugs(store) -> list[str]:
    """Every tenant slug in the byEntity GSI. A direct Query: no lazy backfill (list_all_tenants)."""
    rows = store._query_entity(ENTITY_TENANT)
    return sorted({r["pk"][len("TENANT#"):] for r in rows
                   if r.get("sk") == sk_tenant() and str(r.get("pk", "")).startswith("TENANT#")})


def read_sites(store, tenant_slug: str) -> tuple[set[str], set[str]]:
    """(current site ids, referenced media keys) from two Queries; never writes (unlike list_sites)."""
    pk = pk_tenant(tenant_slug)
    sites = {r["sk"][len(SITE_META_PREFIX):]: r for r in store._query_prefix(pk, SITE_META_PREFIX)}
    refs: set[str] = set()
    for row in store._query_prefix(pk, "SITE#"):  # legacy site rows + every content row
        sk = row.get("sk", "")
        if _is_legacy_site_row(row):
            sites.setdefault(sk[len("SITE#"):], row)  # unmigrated legacy site: still current
        elif sk.split("#")[2:3] == ["MEDIA"] and row.get("s3_key"):
            refs.add(str(row["s3_key"]))
    for row in sites.values():
        branding = row.get("branding")
        if isinstance(branding, dict) and branding.get("logo_s3_key"):
            refs.add(str(branding["logo_s3_key"]))
    return set(sites), refs


def read_reservation_rows(store, tenant_slug: str) -> list[dict]:
    """The tenant's upload reservation rows (one strongly consistent Query, read-only). JIN-330: a pending
    settle transaction's row exists until it commits, and the commit changes the counter at the same
    instant, so "no rows" in this read means no reservation adjust is in flight for the tenant."""
    return store._query_prefix(pk_tenant(tenant_slug), UPLOADRES_PREFIX, consistent=True)


def read_reservations(store, tenant_slug: str, rows: list[dict] | None = None) -> dict[str, int]:
    """{s3_key: charged_bytes} of the tenant's upload reservation rows (one Query, read-only)."""
    rows = read_reservation_rows(store, tenant_slug) if rows is None else rows
    return {str(r["s3_key"]): int(r.get("charged_bytes") or 0) for r in rows if r.get("s3_key")}


def eligible_after(rows: list[dict]) -> str | None:
    """JIN-313: the latest pass-2 due time among ``rows`` (``expires_at + 24 h + 1 s``), ISO; None for
    no rows. A ``--sweep --apply`` from then removes every row, so ``--apply`` can act on the tenant."""
    due = [int(r.get("expires_at") or 0) + PASS2_AFTER_S + 1 for r in rows]
    return _iso(datetime.fromtimestamp(max(due), timezone.utc)) if due else None


def scan_objects(s3, bucket: str, tenant_slug: str, site_ids: set[str], refs: set[str],
                 page_size: int = LIST_PAGE_SIZE, watch: set[str] | frozenset = frozenset()) -> dict:
    """Classify the current objects under ``{tenant}/`` (see the module docstring). ``watch``: keys
    whose listed size is also returned in ``watched_sizes``."""
    prefix = f"{tenant_slug}/"
    out = {"actual": 0, "object_count": 0, "fonts_bytes": 0, "orphan_bytes": 0, "other_bytes": 0,
           "unreferenced_bytes": 0, "newest_object_at": None, "orphan_site_ids": [], "watched_sizes": {}}
    newest, orphans = None, set()
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix, PaginationConfig={"PageSize": page_size}):
        for obj in page.get("Contents", []):
            key, size = obj["Key"], int(obj.get("Size") or 0)
            if key in watch:
                out["watched_sizes"][key] = size
            head, sep, _ = key[len(prefix):].partition("/")
            if not sep:
                out["other_bytes"] += size
            elif head == FONTS_DIR:
                out["fonts_bytes"] += size
            elif head in site_ids:
                out["actual"] += size
                out["object_count"] += 1
                if key not in refs:
                    out["unreferenced_bytes"] += size
                modified = obj.get("LastModified")
                if modified is not None and (newest is None or modified > newest):
                    newest = modified
            elif head.startswith("_"):
                out["other_bytes"] += size
            else:
                out["orphan_bytes"] += size
                orphans.add(head)
    out["newest_object_at"] = _iso(newest) if newest is not None else None
    out["orphan_site_ids"] = sorted(orphans)
    return out


def tenantless_prefixes(s3, bucket: str, tenant_slugs: Iterable[str]) -> list[str]:
    """Top-level bucket prefixes with no tenant row (informational)."""
    known = set(tenant_slugs)
    found = set()
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Delimiter="/"):
        for cp in page.get("CommonPrefixes", []):
            name = cp["Prefix"].rstrip("/")
            if name not in known:
                found.add(name)
    return sorted(found)


def reconcile_tenant(store, s3, bucket: str, tenant_slug: str, page_size: int = LIST_PAGE_SIZE) -> dict | None:
    """One report row, or None if the tenant row is gone. Counter first, then sites, then objects."""
    item = store.get_tenant(tenant_slug, consistent=True)
    if item is None:
        return None
    raw = item.get("storage_used_bytes")
    counter = int(raw) if raw is not None else None
    tier = str(item.get("tier") or "FREE").upper()
    quota = storage_quota_bytes(tier)
    site_ids, refs = read_sites(store, tenant_slug)
    res_rows = read_reservation_rows(store, tenant_slug)
    charged = read_reservations(store, tenant_slug, res_rows)
    objs = scan_objects(s3, bucket, tenant_slug, site_ids, refs, page_size, watch=set(charged))
    actual = objs["actual"]
    pending = sum(c - objs["watched_sizes"].get(k, 0) for k, c in charged.items())
    drift = (counter or 0) - actual
    return {
        "tenant": tenant_slug, "tier": tier, "quota": quota, "counter": counter, "actual": actual,
        "drift": drift, "object_count": objs["object_count"], "fonts_bytes": objs["fonts_bytes"],
        "orphan_bytes": objs["orphan_bytes"], "other_bytes": objs["other_bytes"],
        "unreferenced_bytes": objs["unreferenced_bytes"], "newest_object_at": objs["newest_object_at"],
        "pct_after": round(actual * 100 / quota, 1) if quota else None,
        "over_quota_after": actual > quota,
        "direction": "lower" if drift > 0 else "raise" if drift < 0 else "none",
        "open_reservations": len(charged), "reserved_pending_bytes": pending,
        "eligible_after": eligible_after(res_rows),
        "site_count": len(site_ids), "orphan_site_ids": objs["orphan_site_ids"],
    }


def build_report(store, s3, *, bucket: str, table_name: str, account_id: str,
                 tenants: Iterable[str] | None = None, now: datetime | None = None,
                 page_size: int = LIST_PAGE_SIZE) -> dict:
    """Dry run: the per-tenant report. Read-only."""
    now = now or datetime.now(timezone.utc)
    warnings = []
    if store._get(pk_tenant(PLATFORM_TENANT), BY_ENTITY_MIGRATION_SK) is None:
        warnings.append("byEntity backfill marker missing: tenant rows without gsi3pk are not listed "
                        "(their prefixes show as tenantless).")
    all_slugs = list_tenant_slugs(store)
    selected = sorted(set(tenants)) if tenants else all_slugs
    rows = []
    for slug in selected:
        if slug not in all_slugs:
            warnings.append(f"tenant {slug!r} is not in the byEntity index; skipped.")
            continue
        row = reconcile_tenant(store, s3, bucket, slug, page_size)
        if row is None:
            warnings.append(f"tenant {slug!r} was deleted during the run; skipped.")
            continue
        if row["open_reservations"]:
            warnings.append(f"tenant {slug!r} has {row['open_reservations']} open upload reservation(s): --apply "
                            f"skips it until a --sweep --apply after eligible_after={row['eligible_after']}.")
        rows.append(row)
    totals = {f: sum(int(r[f] or 0) for r in rows) for f in TOTAL_FIELDS}
    return {
        "kind": REPORT_KIND, "version": REPORT_VERSION, "account_id": account_id, "table": table_name,
        "bucket": bucket, "generated_at": _iso(now), "tenant_filter": sorted(set(tenants)) if tenants else None,
        "rows": rows, "totals": totals, "tenantless_prefixes": tenantless_prefixes(s3, bucket, all_slugs),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Apply (bound to an approved dry-run report)
# ---------------------------------------------------------------------------


def check_report(report: dict, *, account_id: str, table_name: str, bucket: str, now: datetime | None = None) -> None:
    """Raise ReportError unless ``report`` is a reconcile report for this target, MIN_REPORT_AGE (15 min)
    to 24 h old."""
    if not isinstance(report, dict) or report.get("kind") != REPORT_KIND or report.get("version") != REPORT_VERSION:
        raise ReportError("not a storage reconcile report (kind/version mismatch)")
    for field, want in (("account_id", account_id), ("table", table_name), ("bucket", bucket)):
        if str(report.get(field)) != str(want):
            raise ReportError(f"report {field} {report.get(field)!r} does not match {want!r}")
    try:
        generated = datetime.fromisoformat(str(report.get("generated_at")))
    except ValueError as e:
        raise ReportError("report generated_at is not an ISO timestamp") from e
    if generated.tzinfo is None:
        raise ReportError("report generated_at has no timezone")
    age = (now or datetime.now(timezone.utc)) - generated
    if age < MIN_REPORT_AGE:
        raise ReportError(f"report is {age} old; wait until it is at least {MIN_REPORT_AGE} old "
                          "(uploads reserved before it may still land)")
    if age > MAX_REPORT_AGE:
        raise ReportError(f"report is {age} old (max {MAX_REPORT_AGE}); run a fresh dry run")


def apply_report(report: dict, store, s3, *, account_id: str, table_name: str, bucket: str, report_sha256: str,
                 allow_increase: bool = False, tenants: Iterable[str] | None = None, now: datetime | None = None,
                 page_size: int = LIST_PAGE_SIZE, checkpoint: Callable[[dict], None] | None = None) -> dict:
    """Write each row's ``actual`` where everything still matches the report. Returns the rollback
    artifact; ``checkpoint(artifact)`` is called after every tenant so a crash keeps the record."""
    now = now or datetime.now(timezone.utc)
    check_report(report, account_id=account_id, table_name=table_name, bucket=bucket, now=now)
    only = set(tenants) if tenants else None
    artifact = {
        "kind": APPLY_KIND, "account_id": account_id, "table": table_name, "bucket": bucket, "ts": _iso(now),
        "report_sha256": report_sha256, "report_generated_at": report["generated_at"],
        "allow_increase": bool(allow_increase), "results": [],
    }
    for row in report.get("rows", []):
        slug = row["tenant"]
        if only is not None and slug not in only:
            continue
        old, new = row["counter"], int(row["actual"])
        status, reason, extra = SKIPPED, None, {}
        if new == (old or 0):
            status = UNCHANGED  # no drift (an absent counter reads as 0)
        elif new > (old or 0) and not allow_increase:
            reason = INCREASE_NOT_ALLOWED
        elif open_rows := read_reservation_rows(store, slug):
            # apply never sweeps: --sweep --apply after eligible_after, a fresh dry run, then apply
            reason, extra = OPEN_RESERVATIONS, {"eligible_after": eligible_after(open_rows)}
        else:
            current = reconcile_tenant(store, s3, bucket, slug, page_size)
            if current is None:
                reason = TENANT_GONE
            elif current["counter"] != old:
                reason = COUNTER_CHANGED
            elif current["actual"] != new or current["object_count"] != row["object_count"]:
                reason = OBJECTS_CHANGED
            elif store.set_storage_bytes_if(slug, old, new):
                status = APPLIED
            else:  # lost a race between the re-read and the write
                reason = TENANT_GONE if store.get_tenant(slug, consistent=True) is None else COUNTER_CHANGED
        artifact["results"].append({"tenant": slug, "old": old, "new": new, "status": status, "reason": reason,
                                    **extra})
        if checkpoint is not None:
            checkpoint(artifact)
    return artifact


# ---------------------------------------------------------------------------
# Sweep (JIN-297)
# ---------------------------------------------------------------------------


def sweep_tenants(store, s3, *, account_id: str, table_name: str, bucket: str, dry_run: bool,
                  tenants: Iterable[str] | None = None, now: datetime | None = None,
                  checkpoint: Callable[[dict], None] | None = None) -> dict:
    """Settle every due upload reservation of each tenant (no limit, no budget). Returns the artifact
    (per tenant: counter before and after, rows settled and each row's result); ``checkpoint`` is
    called after every tenant. ``dry_run``: read-only, reports what would be settled."""
    now = now or datetime.now(timezone.utc)
    epoch = int(now.timestamp())
    artifact = {"kind": SWEEP_KIND, "account_id": account_id, "table": table_name, "bucket": bucket,
                "ts": _iso(now), "dry_run": bool(dry_run), "results": []}
    all_slugs = list_tenant_slugs(store)
    for slug in (sorted(set(tenants) & set(all_slugs)) if tenants else all_slugs):
        before = store.get_tenant(slug, consistent=True)
        if before is None:
            continue
        summary = upload_reservations.settle_reservations(store, s3, slug, epoch, dry_run=dry_run, bucket=bucket)
        after = before if dry_run else (store.get_tenant(slug, consistent=True) or {})
        artifact["results"].append({
            "tenant": slug, "counter_before": _int_or_none(before.get("storage_used_bytes")),
            "counter_after": _int_or_none(after.get("storage_used_bytes")), "due": summary["due"],
            "settled": summary["settled"], "rows": summary["results"],
        })
        if checkpoint is not None:
            checkpoint(artifact)
    return artifact


def _int_or_none(v):
    return int(v) if v is not None else None
