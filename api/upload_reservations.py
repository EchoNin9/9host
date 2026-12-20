"""
Upload reservations (JIN-297): settle ``storage_used_bytes`` with what actually landed in 9host-media.

``POST .../upload-url`` writes one reservation row ``UPLOADRES#{s3_key}`` atomically with the counter
reservation (``TenantStore.reserve_upload``), ``charged_bytes = reserved_bytes = content_length``.

**Invariant.** While a reservation row exists for a key, that key's whole share of the counter is the
row's ``charged_bytes``. Every path that changes it (media create, media delete, site delete, sweep)
uses ``settle_charge``, which makes one ``TenantStore.settle_upload_reservation`` call (JIN-330): the row
change (``charged_bytes = :old`` -> ``:new``, or the pass-2 delete) and the counter change by ``new - old``
commit in **one** ``TransactWriteItems``, both conditional. A lost claim re-reads the row and retries, or
gives up because someone else won. A crash, a lost response, a timeout or a busy store at any point leaves
at worst a row that is still charged, which the sweep settles later: never drift that needs a reconcile.
``new == old`` stays a plain single-item write (no counter change): the common case, an object of exactly
the reserved size. A gone tenant gets the plain row write too (no counter is created).

**The settle transaction (JIN-330).** Counter shapes: A ``ADD`` (a charge-back, tenant row exists); B
subtract while the counter is at least ``|delta|``; C clamp to 0 while it is below (the clamp-at-0 release
of ``adjust_storage_bytes``, each step a whole transaction). A cancellation is classified by
``tenant_store.classify_settle_cancellation`` with a fixed precedence: row condition failed -> lost; else
counter condition failed -> the other shape (or a consistent tenant check); else a conflict -> retry with a
fresh token; else raise. Classification affects liveness only: every commit carries both conditions, so a
misread reason causes a retry or an error, never drift. One retry budget per call (6, ``SETTLE_ATTEMPTS``;
3 on the request-path sweep, ``SWEEP_SETTLE_ATTEMPTS``) covers every retry; when it is spent the store
raises StorageBusyError with nothing written. Each logical attempt sends a fresh ``ClientRequestToken``
(botocore's retries of that call reuse it); the tokens are not load-bearing: a replay of a committed
transaction fails the row condition, reads as lost, and the re-read finds the new charge (or no row).
An ambiguous error (a transport error after botocore's attempts, or a TransactionInProgress the store
could not resolve) is handled like a lost claim: re-read and decide again, never re-apply a delta.

**Window rule (JIN-311).** The presigned POST can be replayed until it expires, so a request path
(media create, media delete, site delete) never *lowers* a charge while ``now <= expires_at +
PASS1_GRACE_S``: ``settle_charge`` answers ``DEFERRED_TO_SWEEP`` and leaves the row as it is, and pass 1
settles it to what actually landed. Raising a charge is allowed at any time; the sweep is exempt (it
only runs once a pass is due). User-visible cost: deleting media within about 15 minutes of its upload
frees the quota at the next sweep, not at once.

**Keys with no row** (legacy uploads, rows already removed by pass 2): a media delete first *adopts* the
key (``adopt_key``: a conditional Put of a row charged the HEAD size, already expired and past pass 1),
then settles it to 0 like any row, so concurrent deletes of one key release it once. Site delete
releases the listed size of keys with no row (JIN-288).

**Adopted rows live 15 min (JIN-313).** ``expires_at = now - PASS2_AFTER_S + ADOPTED_ROW_LIFE_S`` with
``pass1_done`` set: outside the upload window at once, never due for pass 1, due for pass 2 900 s later.
Reconcile ``--apply`` still skips any tenant with an ``UPLOADRES#`` row (a row-aware target is unsafe);
its reports carry ``eligible_after`` (the latest pass-2 due time among the tenant's rows). Operator
order: ``--sweep --apply``, a fresh dry run, wait until ``eligible_after``, ``--sweep --apply`` again if
rows remain, then ``--apply --from-report`` (docs/BATCH_JOBS.md). JIN-330: pass 2 deletes the row in the
same transaction as its counter change, and the reconcile reads the rows strongly consistent, so "no
rows" proves that no reservation adjust is in flight.

**Media delete order (JIN-313, N1).** Every check comes before anything irreversible: read the MEDIA row,
read the key's reservation row; with none, HEAD the key and (200, size > 0) adopt it. The adoption is one
transaction with the site-lease ConditionCheck the reserve uses (``SITE_META#`` exists, no active
``deleting_until``), so it is serializable against the site delete's lease: an adoption that commits
first is seen by the site delete's consistent listing (which then settles the row instead of releasing the
listed size); one that comes after answers **409** ("Site delete in progress.") with nothing changed. A
persistent conflict answers **503** with nothing changed. Only then: claim the MEDIA row (a loser releases
nothing; a row it adopted stays charged until the winner or pass 2 settles it), delete the object (a
failure releases nothing: row and object both stay), settle the row to 0.

**Site delete lease after a failure (JIN-313).** Once the site delete has called the media
``delete_files``, a failure keeps the lease until it expires (45 s, longer than the 30 s Lambda timeout)
instead of releasing it, so no media delete that HEADed an object before the site delete removed it can
adopt that stale size and release it a second time. Cost: a retry of a failed site delete answers 409 for
up to 45 s.

**Sweep** (``settle_reservations``), two passes per row:

- pass 1, once ``expires_at + 5 min < now`` (and not done): charge the object's current size (HEAD:
  200 -> its size, 404 -> 0), or 0 and delete the object when the site is gone; sets ``pass1_done``.
- pass 2, once ``expires_at + 24 h < now``: the same target, then the row is deleted (conditional on
  ``charged_bytes``), so a late lander between the passes is charged back. Unreferenced objects in live
  sites are counted, never deleted (logo uploads have no MEDIA row).

A lost claim re-runs the whole row (HEAD and site check again), never re-claims with a stale target.
After a replay that reads as lost, the sweep report's ``old`` can be the new charge (cosmetic).
A HEAD error or timeout defers the row (``sweep_retry_at = now + 5 min``, best effort) and moves on; so
does a row whose settle raised (JIN-313 N3), so a row that keeps failing never blocks the request-path
sweep; a site under a delete lease is skipped. Triggers (best effort, never fail the request): ``upload-url`` on
a quota failure and ``GET /api/tenant`` (``sweep_best_effort``: at most ``SWEEP_LIMIT`` rows, about
``SWEEP_BUDGET_S`` of wall clock checked between rows, stops at the first deferred or failed row; the
row Query and every call use boto clients with 2 s timeouts, see N2 below), and
``scripts/reconcile_storage_bytes.py --sweep`` (no limit). The request-path clients are built once per
container and reused (JIN-313 N4; ``_reset_sweep_clients`` for tests). The request path reads only
due rows (JIN-313: ``list_due_upload_reservations``, a filtered and projected Query capped at ``limit``
rows or 3 pages; due rows past the cap wait until earlier ones are settled, which only matters at about
10,000 or more open rows, and the filter cuts the payload, not the read capacity).

**Request-path retries (JIN-313, N2; JIN-330).** The request-path sweep's DynamoDB calls (the row Query,
the GetItems, the settle transaction and the plain delta-0 claim / delete) get 2 attempts
(``SWEEP_DDB_CONFIG``): a retry of any of them is harmless (the transaction carries its token and, either
way, both of its conditions). S3 stays at one attempt. The one-attempt counter handle and its
proven-no-write retry are gone: there is no separate counter write to protect.

**Busy and ambiguous settles (JIN-330).** A settle is now a transaction on the tenant row, so it can lose to
(and cancel) other writers of that row; see docs/BATCH_JOBS.md for the analysis. What busy means: nothing
was written, the row stays charged, a sweep settles it later (a temporary over-count, never drift). Media
delete answers 204 anyway and makes the row due for pass 1 at its re-read charge (D4c, ``content_handler``);
media create answers 201 and, for a late lander (pass 1 already ran), makes the row due for pass 1 again
(D4d). Since JIN-352 both also do so for any other settle error (e.g. throttling, logged at ERROR). The
sweep defers the row; site delete keeps its lease (503, retry after 45 s) and its unsettled rows stay
charged until the sweep. ``GET /api/tenant``: one contended row adds at most 3 transaction calls
and 0.24 s of backoff (0.08 + 0.16 s) before it is deferred.

Residuals (also in docs/BATCH_JOBS.md):

- No scheduled job: a dormant tenant settles on its next ``GET /api/tenant`` / quota failure, or ``--sweep``.
- A busy settle (StorageBusyError) leaves the row charged until a sweep settles it: a temporary over-count
  on a release, or a temporary under-count of one file on a charge-back (JIN-330; no drift). If a media
  create's busy charge-back of a late lander is followed by a failed best-effort requeue too, that file
  stays uncounted until pass 2 (``expires_at + 24 h``).
- The site delete lease is advisory: ``put_site`` rewrites the whole site row from an earlier read, so a site
  update racing a site delete can erase the lease (and with it N1's protection for that delete). The
  reserve and adopt transactions check it atomically. A tiny race remains between ``get_site``'s lazy
  ``SITE_META#`` backfill and a lease placed on a legacy-only site's ``SITE#`` row (media requests call
  ``get_site`` first, so ``SITE_META#`` normally exists before any adoption).
- Unreferenced objects on live sites stay counted and are not user-deletable (a cancelled picker, a
  replaced logo, a media delete whose S3 delete failed).
- A media delete or site delete inside the window frees the quota at the next sweep, not at once.
- An upload landing more than 24 h after its URL expired is not accounted (S3's behaviour for a POST that
  spans the expiry is untested); an upload landing after a tenant delete stays in the bucket.
- Existing drift needs a separate approved reconcile run.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import Callable

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from tenant_store import AMBIGUOUS_WRITE_ERRORS, LOST, SITE_UNAVAILABLE, DynamoDBTenantStore

S3_MEDIA_BUCKET = "9host-media"
UPLOAD_URL_TTL_SECONDS = 600  # presigned POST lifetime (upload_handler); storage_reconcile.MIN_REPORT_AGE derives from it
PASS1_GRACE_S = 300
PASS2_AFTER_S = 24 * 3600
# JIN-313: an adopted row only has to outlive concurrent deletes of its key (at most the 30 s Lambda
# timeout) and the 45 s site delete lease; no upload URL exists for it (upload-url always writes a row).
ADOPTED_ROW_LIFE_S = 900
RETRY_DELAY_S = 300
CLAIM_ATTEMPTS = 4
SWEEP_LIMIT = 10
SWEEP_BUDGET_S = 1.0
# Request path, 2 s timeouts (JIN-313 N2): 2 attempts for every DynamoDB call (row Query, GetItems and, since
# JIN-330, the settle transaction, which carries a ClientRequestToken; the plain delta-0 claim / delete is
# conditional), one for S3. The CLI (--sweep) allows 2 attempts and longer timeouts.
SWEEP_DDB_CONFIG = Config(connect_timeout=2, read_timeout=2, retries={"total_max_attempts": 2})
SWEEP_S3_CONFIG = Config(connect_timeout=2, read_timeout=2, retries={"total_max_attempts": 1})
CLI_BOTO_CONFIG = Config(connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 2})
# JIN-330: the request-path sweep's settle budget (writes per settle_upload_reservation call; elsewhere
# tenant_store.SETTLE_ATTEMPTS = 6). 3 covers a release whose tenant is gone (B, C, the plain write) and caps
# the conflict sleeps one contended row adds to GET /api/tenant at 0.08 + 0.16 s (6 would allow 2.48 s).
# A busy row there costs nothing: it is deferred 5 min and settled by a later sweep.
SWEEP_SETTLE_ATTEMPTS = 3

# settle_charge outcomes
SETTLED, NO_ROW, GAVE_UP, DEFERRED_TO_SWEEP = "settled", "no_row", "gave_up", "deferred_to_sweep"
# per-row sweep statuses
DEFERRED, SKIPPED_LEASED, WOULD_SETTLE = "deferred", "skipped_leased", "would_settle"

logger = logging.getLogger(__name__)


def now_epoch() -> int:
    """Wall clock in epoch seconds (patchable in tests)."""
    return int(time.time())


def head_size(s3, key: str, bucket: str = S3_MEDIA_BUCKET) -> int | None:
    """Current size of ``key``: an int on 200, None on 404. Any other error (403, 500, timeout)
    raises: it is never read as "absent"."""
    try:
        return int(s3.head_object(Bucket=bucket, Key=key).get("ContentLength") or 0)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def in_upload_window(row: dict, now: int) -> bool:
    """True while the row's presigned POST may still land: ``now <= expires_at + PASS1_GRACE_S``."""
    return now <= int(row.get("expires_at") or 0) + PASS1_GRACE_S


def settle_charge(store, tenant_slug: str, s3_key: str, new: int, *, row: dict | None = None,
                  mark_pass1: bool = False, delete_row: bool = False, sweep: bool = False,
                  now: int | None = None, attempts: int = CLAIM_ATTEMPTS) -> tuple[str, int | None]:
    """Settle one key's charge to ``new`` (the invariant): one ``store.settle_upload_reservation`` call,
    which changes the row and the counter in one transaction (JIN-330). ``row``: a recent read to start
    from (a lost claim re-reads it strongly consistent). ``delete_row``: the row is deleted (pass 2).
    ``sweep``: exempt from the window rule (only the sweep passes it). ``attempts``: settles to try.

    Returns ``(SETTLED, old charged)``, ``(DEFERRED_TO_SWEEP, charged)`` when it would lower a charge
    inside the upload window (the row is left as it is), ``(NO_ROW, None)`` if there is no row (the
    caller decides) or ``(GAVE_UP, None)`` when every attempt lost the row's condition.

    An ambiguous error (``tenant_store.AMBIGUOUS_WRITE_ERRORS``: a read timeout or other transport error
    after botocore's attempts, or a TransactionInProgress the store could not resolve) is treated like a
    lost claim: row and counter agree either way, so re-read and decide again, never re-apply the delta;
    re-raised once ``attempts`` are spent. StorageBusyError (nothing written) propagates. After a replay
    that reads as lost, the "old" charge reported can be the new one (cosmetic, the sweep report only)."""
    new = int(new)
    now = now_epoch() if now is None else int(now)
    for attempt in range(attempts):
        if row is None or attempt:
            row = store.get_upload_reservation(tenant_slug, s3_key)
            if row is None:
                return NO_ROW, None
        old = int(row["charged_bytes"])
        if new < old and not sweep and in_upload_window(row, now):
            return DEFERRED_TO_SWEEP, old  # the URL may still be replayed: pass 1 settles it
        if old == new and not (mark_pass1 or delete_row):
            return SETTLED, old  # nothing to claim
        try:
            outcome = store.settle_upload_reservation(tenant_slug, s3_key, old, new, mark_pass1=mark_pass1,
                                                      delete_row=delete_row)
        except AMBIGUOUS_WRITE_ERRORS as e:
            if attempt + 1 >= attempts:
                raise
            logger.warning("reservation settle outcome unknown tenant=%s key=%s old=%s new=%s (%s); re-reading",
                           tenant_slug, s3_key, old, new, type(e).__name__)
            continue
        if outcome != LOST:  # CLAIMED, or TENANT_GONE_CLAIMED (plain row write, no counter)
            return SETTLED, old
    return GAVE_UP, None


def adopt_key(store, tenant_slug: str, site_id: str, s3_key: str, size: int,
              now: int | None = None) -> tuple[str, dict | None]:
    """Give a key with no reservation row one, charged ``size`` (its HEAD size, already in the counter),
    so its release goes through ``settle_charge`` and happens once however many callers race. The row
    is already expired and past pass 1 (no window); JIN-313: pass 2 is due ``ADOPTED_ROW_LIFE_S``
    (15 min) later, so reconcile ``--apply`` skips the tenant for about that long, not a day.

    JIN-313: the Put is one transaction with a check that the site exists and holds no delete lease.
    Returns ``(ADOPTED, our row)``, ``(KEY_TAKEN, the existing row)`` (a concurrent adopter or an
    upload wrote it; None if it is already gone again: nothing left to release) or
    ``(SITE_UNAVAILABLE, None)`` (nothing written: the site delete owns the key). A persistent
    conflict raises StorageBusyError, with nothing written."""
    now = now_epoch() if now is None else int(now)
    expires_at = now - PASS2_AFTER_S + ADOPTED_ROW_LIFE_S
    created_at = datetime.fromtimestamp(now, timezone.utc).isoformat()
    outcome = store.adopt_upload_reservation(tenant_slug, site_id, s3_key, int(size), expires_at, created_at, now)
    if outcome == SITE_UNAVAILABLE:
        return outcome, None
    return outcome, store.get_upload_reservation(tenant_slug, s3_key)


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


def request_path_due(store, tenant_slug: str, now: int, limit: int) -> list[dict]:
    """JIN-313: the request path's due rows, read with ``list_due_upload_reservations`` (a filtered,
    projected, page-capped Query) instead of every row; re-checked with ``due_pass`` and ordered like
    ``due_reservations``. Due rows past the page cap wait until earlier ones are settled."""
    rows = store.list_due_upload_reservations(tenant_slug, now, limit, pass1_grace_s=PASS1_GRACE_S,
                                              pass2_after_s=PASS2_AFTER_S)
    rows = [r for r in rows if due_pass(r, now) is not None and int(r.get("sweep_retry_at") or 0) <= now]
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


def settle_row(store, s3, tenant_slug: str, row: dict, now: int, dry_run: bool = False,
               bucket: str = S3_MEDIA_BUCKET) -> dict:
    """One due row (see the module docstring). Returns a result record; never raises for a HEAD or
    S3 delete error (the row is deferred). A lost claim re-reads the row and, while it is still due
    for the same pass, re-runs it from the HEAD."""
    key, p = row["s3_key"], due_pass(row, now)
    out = {"key": key, "pass": p, "old": int(row["charged_bytes"]), "new": None, "status": None, "reason": None}
    if p is None:
        out["status"] = GAVE_UP
        return out
    for _ in range(CLAIM_ATTEMPTS):
        try:
            size = head_size(s3, key, bucket)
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
        out.update(new=target, reason="site_gone" if state == "gone" else None)
        if dry_run:
            out["status"] = WOULD_SETTLE
            return out
        if state == "gone" and size is not None:
            try:  # a late lander (or leftover) of a deleted site: delete it, then charge 0
                s3.delete_object(Bucket=bucket, Key=key)
            except Exception as e:
                _defer(store, tenant_slug, key, now)
                out.update(status=DEFERRED, reason=f"delete_error: {type(e).__name__}")
                return out
        status, old = settle_charge(store, tenant_slug, key, target, row=row, mark_pass1=(p == 1),
                                    delete_row=(p == 2), sweep=True, now=now, attempts=1)
        if status != GAVE_UP:
            out["status"] = status
            if old is not None:
                out["old"] = old
            return out
        # Lost the claim: someone changed the row after our HEAD. Start over from a fresh read.
        row = store.get_upload_reservation(tenant_slug, key)
        if row is None:
            out["status"] = NO_ROW
            return out
        if due_pass(row, now) != p:  # e.g. another sweep already did this pass
            out["status"] = GAVE_UP
            return out
        out["old"] = int(row["charged_bytes"])
    out["status"] = GAVE_UP
    return out


def settle_reservations(store, s3, tenant_slug: str, now: int, limit: int | None = None,
                        budget_s: float | None = None, *, rows: list[dict] | None = None, dry_run: bool = False,
                        clock: Callable[[], float] = time.monotonic, stop_on_failure: bool = False,
                        bucket: str = S3_MEDIA_BUCKET) -> dict:
    """Sweep the tenant's due reservation rows (``rows``: an already-read due list). At most ``limit``
    rows; ``budget_s`` of wall clock, checked between rows. One failing row never blocks the next,
    unless ``stop_on_failure`` (the request path): then a deferred or failed row ends the sweep. A failed
    row is deferred like a HEAD error (not on a dry run), so the next sweep starts past it."""
    start = clock()
    due = due_reservations(store, tenant_slug, now) if rows is None else rows
    results = []
    for row in due if limit is None else due[:limit]:
        if budget_s is not None and results and clock() - start >= budget_s:
            break
        try:
            results.append(settle_row(store, s3, tenant_slug, row, now, dry_run=dry_run, bucket=bucket))
        except Exception as e:  # e.g. StorageBusyError: log, defer (JIN-313 N3), move on
            logger.exception("reservation settle failed tenant=%s key=%s", tenant_slug, row.get("s3_key"))
            if not dry_run and row.get("s3_key"):
                _defer(store, tenant_slug, row["s3_key"], now)  # so it cannot block the request-path sweep
            results.append({"key": row.get("s3_key"), "status": "error", "reason": type(e).__name__})
        if stop_on_failure and results[-1]["status"] in (DEFERRED, "error"):
            break
    return {"tenant": tenant_slug, "due": len(due), "processed": len(results),
            "settled": sum(1 for r in results if r["status"] == SETTLED), "results": results}


# JIN-313 N4: the request-path sweep's clients, built once per container (lazily) and reused, so
# GET /api/tenant does not open new connections on every call. A connection the server closed while the
# container idled costs one failed attempt: the idempotent DynamoDB calls have a second (N2).
_sweep_clients: dict = {}


def _reset_sweep_clients() -> None:
    """Forget the cached sweep clients (tests: an autouse fixture, so each test's moto gets fresh ones)."""
    _sweep_clients.clear()


def sweep_store() -> DynamoDBTenantStore:
    """The request-path sweep's store, cached: 2 attempts per DynamoDB call (JIN-313 N2), the settle
    transaction included, and a settle budget of ``SWEEP_SETTLE_ATTEMPTS`` (JIN-330)."""
    store = _sweep_clients.get("store")
    if store is None:
        table = boto3.resource("dynamodb", config=SWEEP_DDB_CONFIG).Table(os.environ.get("DYNAMODB_TABLE", "9host-main"))
        store = _sweep_clients["store"] = DynamoDBTenantStore(table, settle_attempts=SWEEP_SETTLE_ATTEMPTS)
    return store


def sweep_s3():
    """The request-path sweep's S3 client, cached (one attempt, 2 s timeouts)."""
    s3 = _sweep_clients.get("s3")
    if s3 is None:
        s3 = _sweep_clients["s3"] = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1"),
                                                 config=SWEEP_S3_CONFIG)
    return s3


def sweep_best_effort(tenant_slug: str, *, limit: int = SWEEP_LIMIT, budget_s: float = SWEEP_BUDGET_S) -> dict | None:
    """Request-path trigger: settle up to ``limit`` due rows within about ``budget_s``, stopping at the
    first deferred or failed row. Everything, including the due-row Query, uses the short-timeout
    clients (N2: 2 attempts for the DynamoDB calls, one for S3; the S3 one is created only when a row is
    due). Never raises: any failure is logged and returns None."""
    try:
        now = now_epoch()
        store = sweep_store()
        due = request_path_due(store, tenant_slug, now, limit)
        if not due:
            return None
        return settle_reservations(store, sweep_s3(), tenant_slug, now, limit, budget_s, rows=due,
                                   stop_on_failure=True)
    except Exception:
        logger.exception("reservation sweep failed tenant=%s", tenant_slug)
        return None
