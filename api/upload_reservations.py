"""
Upload reservations (JIN-297): settle ``storage_used_bytes`` with what actually landed in 9host-media.

``POST .../upload-url`` writes one reservation row ``UPLOADRES#{s3_key}`` atomically with the counter
reservation (``TenantStore.reserve_upload``), ``charged_bytes = reserved_bytes = content_length``.

**Invariant.** While a reservation row exists for a key, that key's whole share of the counter is the
row's ``charged_bytes``. Every path that changes it (media create, media delete, site delete, sweep)
uses ``settle_charge``: **claim** (a conditional write on the row, ``charged_bytes = :old`` ->
``:new``) then **adjust** (a separate counter change by ``new - old``). A lost claim re-reads the row
and retries, or gives up because someone else won. Size-based releases (HEAD or listed size) apply only
to keys with no row. There is no transaction on the tenant row: a crash between claim and adjust
over-counts on a release (the safe direction) or under-counts by at most one file on a charge-back.

**Sweep** (``settle_reservations``), two passes per row:

- pass 1, once ``expires_at + 5 min < now`` (and not done): charge the object's current size (HEAD:
  200 -> its size, 404 -> 0), or 0 and delete the object when the site is gone; sets ``pass1_done``.
- pass 2, once ``expires_at + 24 h < now``: the same target, then the row is deleted (conditional on
  ``charged_bytes``), so a late lander between the passes is charged back. Unreferenced objects in live
  sites are counted, never deleted (logo uploads have no MEDIA row).

A HEAD error or timeout defers the row (``sweep_retry_at = now + 5 min``, best effort) and moves on; a
site under a delete lease is skipped. Triggers (best effort, never fail the request): ``upload-url`` on
a quota failure and ``GET /api/tenant`` (``sweep_best_effort``: at most ``SWEEP_LIMIT`` rows, about
``SWEEP_BUDGET_S`` of wall clock checked between rows, boto clients with short timeouts), and
``scripts/reconcile_storage_bytes.py --sweep`` (no limit).

Residuals (also in docs/BATCH_JOBS.md):

- No scheduled job: a dormant tenant settles on its next ``GET /api/tenant`` / quota failure, or ``--sweep``.
- A crash between claim and adjust over-counts on a release, or under-counts by one file on a charge-back.
- The site delete lease is advisory (``put_site`` ignores it); the reserve transaction checks it atomically.
- Unreferenced objects on live sites stay counted and are not user-deletable (a cancelled picker, a
  replaced logo, a media delete whose S3 delete failed).
- An upload landing more than 24 h after its URL expired is not accounted (S3's behaviour for a POST that
  spans the expiry is untested); an upload landing after a tenant delete stays in the bucket.
- Existing drift needs a separate approved reconcile run.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Callable

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from tenant_store import DynamoDBTenantStore

S3_MEDIA_BUCKET = "9host-media"
PASS1_GRACE_S = 300
PASS2_AFTER_S = 24 * 3600
RETRY_DELAY_S = 300
CLAIM_ATTEMPTS = 4
SWEEP_LIMIT = 10
SWEEP_BUDGET_S = 1.0
SWEEP_BOTO_CONFIG = Config(connect_timeout=2, read_timeout=2, retries={"max_attempts": 2})

# settle_charge outcomes
SETTLED, NO_ROW, GAVE_UP = "settled", "no_row", "gave_up"
# per-row sweep statuses
DEFERRED, SKIPPED_LEASED, WOULD_SETTLE = "deferred", "skipped_leased", "would_settle"

logger = logging.getLogger(__name__)


def now_epoch() -> int:
    """Wall clock in epoch seconds (patchable in tests)."""
    return int(time.time())


def head_size(s3, key: str) -> int | None:
    """Current size of ``key``: an int on 200, None on 404. Any other error (403, 500, timeout)
    raises: it is never read as "absent"."""
    try:
        return int(s3.head_object(Bucket=S3_MEDIA_BUCKET, Key=key).get("ContentLength") or 0)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def settle_charge(store, tenant_slug: str, s3_key: str, new: int, *, row: dict | None = None,
                  mark_pass1: bool = False, delete_row: bool = False,
                  still_wanted: Callable[[dict], bool] | None = None) -> tuple[str, int | None]:
    """Claim-then-adjust for one key (the invariant). ``row``: a recent read to start from (a lost
    claim re-reads it strongly consistent). ``delete_row``: the claim is a conditional delete (pass 2).
    ``still_wanted(row)``: after a re-read, False gives up (e.g. another sweep already did this pass).

    Returns ``(SETTLED, old charged)``, ``(NO_ROW, None)`` if there is no row (the caller decides) or
    ``(GAVE_UP, None)``."""
    new = int(new)
    for attempt in range(CLAIM_ATTEMPTS):
        if row is None or attempt:
            row = store.get_upload_reservation(tenant_slug, s3_key)
            if row is None:
                return NO_ROW, None
            if attempt and still_wanted is not None and not still_wanted(row):
                return GAVE_UP, None
        old = int(row["charged_bytes"])
        if old == new and not (mark_pass1 or delete_row):
            return SETTLED, old  # nothing to claim
        if delete_row:
            claimed = store.delete_upload_reservation_if(tenant_slug, s3_key, old)
        else:
            claimed = store.claim_upload_reservation(tenant_slug, s3_key, old, new, mark_pass1=mark_pass1)
        if claimed:
            if new != old:
                store.adjust_storage_bytes(tenant_slug, new - old)
            return SETTLED, old
    return GAVE_UP, None


def due_pass(row: dict, now: int) -> int | None:
    """2, 1 or None: which sweep pass ``row`` is due for at ``now``."""
    expires = int(row.get("expires_at") or 0)
    if expires + PASS2_AFTER_S < now:
        return 2
    if expires + PASS1_GRACE_S < now and not row.get("pass1_done"):
        return 1
    return None


def due_reservations(store, tenant_slug: str, now: int) -> list[dict]:
    """Rows due for a pass and not deferred past ``now``, oldest expiry first."""
    rows = [r for r in store.list_upload_reservations(tenant_slug)
            if due_pass(r, now) is not None and int(r.get("sweep_retry_at") or 0) <= now]
    return sorted(rows, key=lambda r: (int(r.get("expires_at") or 0), r["s3_key"]))


def _site_state(store, tenant_slug: str, site_id: str, now: int) -> str:
    site = store.peek_site(tenant_slug, site_id)
    if site is None:
        return "gone"
    return "leased" if int(site.get("deleting_until") or 0) > now else "live"


def _defer(store, tenant_slug: str, key: str, now: int) -> None:
    try:
        store.defer_upload_reservation(tenant_slug, key, now + RETRY_DELAY_S)
    except Exception:  # best effort: the row is retried on the next sweep either way
        logger.warning("could not defer reservation tenant=%s key=%s", tenant_slug, key)


def settle_row(store, s3, tenant_slug: str, row: dict, now: int, dry_run: bool = False) -> dict:
    """One due row (see the module docstring). Returns a result record; never raises for a HEAD or
    S3 delete error (the row is deferred)."""
    key, p = row["s3_key"], due_pass(row, now)
    out = {"key": key, "pass": p, "old": int(row["charged_bytes"]), "new": None, "status": None, "reason": None}
    if p is None:
        out["status"] = GAVE_UP
        return out
    try:
        size = head_size(s3, key)
    except Exception as e:  # 403 / 500 / timeout: never read as "absent"
        if not dry_run:
            _defer(store, tenant_slug, key, now)
        out.update(status=DEFERRED, reason=f"head_error: {type(e).__name__}")
        return out
    state = _site_state(store, tenant_slug, row.get("site_id") or key.split("/")[1], now)
    if state == "leased":
        out["status"] = SKIPPED_LEASED
        return out
    target = 0 if state == "gone" else int(size or 0)
    out["new"] = target
    if dry_run:
        out.update(status=WOULD_SETTLE, reason="site_gone" if state == "gone" else None)
        return out
    if state == "gone" and size is not None:
        try:  # a late lander (or leftover) of a deleted site: delete it, then charge 0
            s3.delete_object(Bucket=S3_MEDIA_BUCKET, Key=key)
        except Exception as e:
            _defer(store, tenant_slug, key, now)
            out.update(status=DEFERRED, reason=f"delete_error: {type(e).__name__}")
            return out
    status, old = settle_charge(store, tenant_slug, key, target, row=row, mark_pass1=(p == 1), delete_row=(p == 2),
                                still_wanted=lambda r: due_pass(r, now) == p)
    out.update(status=status, reason="site_gone" if state == "gone" else None)
    if old is not None:
        out["old"] = old
    return out


def settle_reservations(store, s3, tenant_slug: str, now: int, limit: int | None = None,
                        budget_s: float | None = None, *, rows: list[dict] | None = None, dry_run: bool = False,
                        clock: Callable[[], float] = time.monotonic) -> dict:
    """Sweep the tenant's due reservation rows (``rows``: an already-read due list). At most ``limit``
    rows; ``budget_s`` of wall clock, checked between rows. One failing row never blocks the next."""
    start = clock()
    due = due_reservations(store, tenant_slug, now) if rows is None else rows
    results = []
    for row in due if limit is None else due[:limit]:
        if budget_s is not None and results and clock() - start >= budget_s:
            break
        try:
            results.append(settle_row(store, s3, tenant_slug, row, now, dry_run=dry_run))
        except Exception as e:  # e.g. StorageBusyError: log, move on
            logger.exception("reservation settle failed tenant=%s key=%s", tenant_slug, row.get("s3_key"))
            results.append({"key": row.get("s3_key"), "status": "error", "reason": type(e).__name__})
    return {"tenant": tenant_slug, "due": len(due), "processed": len(results),
            "settled": sum(1 for r in results if r["status"] == SETTLED), "results": results}


def sweep_store() -> DynamoDBTenantStore:
    table = boto3.resource("dynamodb", config=SWEEP_BOTO_CONFIG).Table(os.environ.get("DYNAMODB_TABLE", "9host-main"))
    return DynamoDBTenantStore(table)


def sweep_s3():
    return boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1"), config=SWEEP_BOTO_CONFIG)


def sweep_best_effort(store, tenant_slug: str, *, limit: int = SWEEP_LIMIT, budget_s: float = SWEEP_BUDGET_S) -> dict | None:
    """Request-path trigger: settle up to ``limit`` due rows within about ``budget_s``. ``store`` (the
    handler's) only lists the rows; the settling uses short-timeout clients, created only when a row is
    due. Never raises: any failure is logged and returns None."""
    try:
        now = now_epoch()
        due = due_reservations(store, tenant_slug, now)
        if not due:
            return None
        return settle_reservations(sweep_store(), sweep_s3(), tenant_slug, now, limit, budget_s, rows=due)
    except Exception:
        logger.exception("reservation sweep failed tenant=%s", tenant_slug)
        return None
