"""
TenantStore — deep repository over the 9host-main single table (docs/SPEC.md §3 Module 3).

Hides all pk/sk formatting and GSI queries. Every base-table query uses a partition key
TENANT#{slug} (tenant isolation); the only global lookup is resolve_site_slug via the
bySiteSlug GSI.

Bug #3 (SITE# sort-key collision): site metadata is written to SK=SITE_META#{id} and
mirrored to legacy SK=SITE#{id} (expand-contract). list_sites reads SITE_META# only. Tenants
whose sites exist only as legacy SITE#{id} rows are backfilled once (lazily) on the first
list_sites call, after which a MIGRATION#SITE_META marker row skips the legacy read. New
tenants get the marker at creation (mark_site_meta_migrated), so they never read SITE#.

T-14: update_site writes changed fields only (DynamoDB UpdateItem SET on SITE_META# and its
SITE# mirror in one transaction), so concurrent writers to different fields never lose updates.

Bug #4: adjust_storage_bytes uses ADD / conditional SET instead of the invalid greatest().

T-17: tenant (sk=TENANT) and custom-domain (sk=DOMAIN#{d}) rows carry byEntity GSI keys
(gsi3pk ENTITY#TENANT / ENTITY#DOMAIN, see entity_keys_*), so the superadmin lists
(list_all_tenants, list_all_domains) are GSI Queries. Rows written before T-17 are indexed once
by backfill_by_entity: run by scripts/backfill_by_entity.py in CI and, as a safety net, lazily on
the first superadmin list when the MIGRATION#BY_ENTITY marker (platform partition) is absent.
That one-off backfill is the only Scan left in this module.

T-55b: put_content(..., expected_updated_at=...) is a conditional write (DynamoDB
ConditionExpression "updated_at = :expected"); a lost race raises StaleWriteError and writes nothing.

JIN-288: adjust_storage_bytes' clamp-to-0 fallback is conditional on the tenant row existing, so a
release for a deleted tenant never creates a phantom row; set_storage_bytes_if is the compare-and-set
used by scripts/reconcile_storage_bytes.py --apply.

JIN-264: touch_site bumps a site's updated_at after a content write, at most once per 60s per site
(conditional on the stored stamp), so the Overview's updated_at order can lag the last edit by up to 60s.
JIN-485: bump_site is the unthrottled form, for content deletes (a delete leaves no row of its own):
it always writes a stamp strictly newer than the stored one, so it lands after published_at. Except a
delete that lands while a publish is in flight: the publish's final write (updated_at = published_at = its
start time) stamps over it, so that delete still shows as no change (follow-up ticket).

JIN-297 (upload reservations, see upload_reservations.py):
- Upload reservation rows ``sk=UPLOADRES#{s3_key}`` in the tenant partition (no GSI attributes). While
  a row exists, the key's whole share of ``storage_used_bytes`` is its ``charged_bytes``.
  ``reserve_upload`` is one transaction: counter ADD (quota condition) + row Put
  (``attribute_not_exists``) + a ConditionCheck that the site row exists and holds no delete lease.
  ``settle_upload_reservation`` changes a row's charge (or deletes the row) and the counter in another
  (JIN-330, below).
- Site delete lease: ``deleting_until`` (epoch s) + ``delete_token`` on ``SITE_META#{id}`` (or the
  legacy ``SITE#{id}`` row of a legacy-only site). Advisory: ``put_site`` is unconditional.
- JIN-507 / JIN-520 site publish lease, taken by publish and rollback (``acquire_site_publish_lease``):
  its own item ``sk=SITELEASE#{id}#publish`` in the tenant partition (``site_id``, ``publishing_until``,
  ``publish_token``; no GSI attributes), so ``put_site``'s whole-row rewrite can neither drop a live
  lease nor restore a stale one. Acquire is one ``TransactWriteItems``: the site exists
  (``SITE_META#`` ConditionCheck), no live legacy lease on ``SITE_META#`` or ``SITE#`` (the JIN-520
  one-release compat read of JIN-507's on-row lease), and the lease item is absent or expired
  (conditional Put). ``holds`` is a consistent get of the item; ``release`` a conditional delete on its
  token; ``delete_site_cascade`` deletes it (the table TTL is ``purge_at`` only). ``put_site`` strips an
  expired ``publishing_until`` / ``publish_token`` from the site rows (for one release it keeps a live
  legacy copy, see ``_site_rows``). Separate from the delete lease on
  purpose: uploads check only the delete lease, so a publish never blocks an upload.
- Every counter write retries ``TransactionConflict`` with jitter (``retry_on_conflict``, or the settle's
  own budget) and raises StorageBusyError when it keeps losing. A positive ``adjust_storage_bytes`` is
  ``ADD`` conditional on ``attribute_exists(pk)``: no write ever upserts a phantom tenant row.

JIN-311: every ``upload-url`` holds the tenant row and ``SITE_META#`` in its reserve transaction (which
carries a ``ClientRequestToken``), so the other writers of those rows (``update_tenant``, ``put_site``,
``update_site``) retry a conflict too. JIN-313: so do the direct tenant-row writers outside this module
(the owner transfer and ``module_overrides`` PATCH in ``tenant_handler``, the Stripe webhook's
``_update_tenant``, ``billing_handler._update_tenant_stripe_customer`` and the superadmin tenant PATCH). A negative ``adjust_storage_bytes`` clamps at 0 only while the
counter is still below the decrement, so a concurrent ADD is never lost. ``adopt_upload_reservation``
gives a key with no row one (media delete, see upload_reservations.adopt_key).

JIN-313: ``adopt_upload_reservation`` is a two-item transaction, the row Put (``attribute_not_exists``)
plus the same ``SITE_META#`` ConditionCheck as the reserve (the site exists and holds no delete lease),
classified by ``classify_adopt_cancellation``. It is serializable against the site delete's lease
``UpdateItem``, so an adoption either commits before the lease (the site delete's consistent listing sees
the row) or answers SITE_UNAVAILABLE.

JIN-330: ``settle_upload_reservation(tenant, s3_key, old, new, mark_pass1=, delete_row=)`` is the only way
a reservation row's ``charged_bytes`` changes by a non-zero amount, or such a row is deleted: one
``TransactWriteItems`` of the row (``Update`` or, for pass 2, ``Delete``, conditional on ``charged_bytes =
:old``) and the tenant counter (A ``ADD`` on an existing row; B subtract while ``>= |delta|``; C clamp to 0
while ``< |delta|``). ``classify_settle_cancellation`` pins the precedence (row CCF -> LOST; counter CCF ->
shape switch or tenant check; conflict -> retry with a fresh token; else raise); classification affects
liveness only, never drift. One budget of ``SETTLE_ATTEMPTS`` (6) writes per call, no nested
``retry_on_conflict``; spent: StorageBusyError, nothing written. A gone tenant gets the plain single-item
row write (TENANT_GONE_CLAIMED, no counter created). TransactionInProgress is retried with the same token
and is ambiguous (AmbiguousWriteError) if the budget runs out on it; botocore transport errors are
ambiguous too (``AMBIGUOUS_WRITE_ERRORS``): the caller re-reads. Tokens are fresh per logical attempt and
not load-bearing (a replay fails the row condition and reads as LOST); moto ignores them. The other
reservation-row writers: ``reserve_upload`` (with the counter), ``_adopt_row`` (no counter, by design: the
key's size is already counted), ``defer_upload_reservation`` and ``make_upload_reservation_due`` (no charge
change) and ``delete_tenant_cascade``. A ``delta == 0`` settle stays the plain single-item write.
"""

from __future__ import annotations

import logging
import os
import random
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable, Protocol

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError, HTTPClientError
from botocore.exceptions import ConnectionError as BotoConnectionError

from dynamodb_helpers import (
    PLATFORM_TENANT,
    SITE_META_PREFIX,
    gsi1pk_user,
    gsi1sk_tenant_profile,
    gsi2pk_domain,
    gsi3pk_entity_user,
    gsi3sk_tuser,
    gsi3sk_user,
    gsi4pk_slug,
    gsi4sk_site,
    is_site_slug_entry,
    pk_tenant,
    query_by_site_slug,
    sk_domain,
    sk_role,
    sk_site,
    sk_site_meta,
    sk_template,
    sk_tenant,
    sk_tuser,
    sk_user_permissions,
    sk_user_profile,
)

CONTENT_TYPES = ("PAGE", "POST", "EVENT", "MEDIA")
SITE_META_MIGRATION_SK = "MIGRATION#SITE_META"
BY_ENTITY_MIGRATION_SK = "MIGRATION#BY_ENTITY"  # in the TENANT#_platform partition
ENTITY_TENANT = "ENTITY#TENANT"
ENTITY_DOMAIN = "ENTITY#DOMAIN"
# JIN-315: the DynamoDB TTL attribute (epoch seconds) of 9host-main (infra/dynamodb.tf). Only
# DELETED_USER# rows set it. Never TTL ``expires_at``: upload reservations still need it after expiry.
TTL_ATTR = "purge_at"
# AWS gives TTL no hard bound ("typically within a few days" of expiry), so 21 days leaves 9 days of
# slack for the policy's "deleted within 30 days of the closure". Far longer than the 1 h Cognito access
# token that request_context.is_deleted_user guards against.
DELETED_USER_PURGE_AFTER_S = 21 * 86400
_KEY_ATTRS = frozenset(
    {"pk", "sk", "gsi1pk", "gsi1sk", "gsi2pk", "gsi2sk", "gsi3pk", "gsi3sk", "gsi4pk", "gsi4sk"}
)
UPLOADRES_PREFIX = "UPLOADRES#"  # JIN-297 upload reservation rows
SITE_DELETE_LEASE_S = 45  # > the 30 s Lambda timeout, < the 60 s UI undo window
SITE_PUBLISH_LEASE_S = 120  # well above the 30 s Lambda timeout (infra/lambda.tf)
_DELETE_LEASE = ("deleting_until", "delete_token")
_PUBLISH_LEASE = ("publishing_until", "publish_token")  # JIN-520: on SITELEASE#{id}#publish only
SITELEASE_PREFIX = "SITELEASE#"  # JIN-520 site lease items (never under SITE#{id}#...: no site/content prefix matches)

# reserve_upload outcomes (adopt_upload_reservation: ADOPTED, KEY_TAKEN or SITE_UNAVAILABLE)
RESERVED, QUOTA_EXCEEDED, KEY_TAKEN, SITE_UNAVAILABLE = "reserved", "quota_exceeded", "key_taken", "site_unavailable"
ADOPTED = "adopted"
# acquire_site_delete_lease / acquire_site_publish_lease outcomes
LEASED, LEASE_HELD, SITE_MISSING = "leased", "lease_held", "site_missing"

CONFLICT_ATTEMPTS = 4
# JIN-330: settle_upload_reservation outcomes, and its one retry budget per call (shape switches,
# conflicts and TransactionInProgress retries alike).
CLAIMED, LOST, TENANT_GONE_CLAIMED = "claimed", "lost", "tenant_gone_claimed"
SETTLE_ATTEMPTS = 6
# classify_settle_cancellation results (besides LOST and None)
SETTLE_SWITCH_SHAPE, SETTLE_CONFLICT = "switch_shape", "conflict"
# JIN-313: the request-path due-row Query (list_due_upload_reservations). pass1_done is stored as False,
# so attribute_not_exists alone would miss every row due for pass 1; the outer parentheses are required.
DUE_RESERVATION_FILTER = (
    "(expires_at < :p2 OR (expires_at < :p1 AND (attribute_not_exists(pass1_done) OR pass1_done = :false))) "
    "AND (attribute_not_exists(sweep_retry_at) OR sweep_retry_at <= :now)"
)
DUE_RESERVATION_PROJECTION = "pk, sk, s3_key, site_id, charged_bytes, expires_at, pass1_done, sweep_retry_at"
DUE_RESERVATION_MAX_PAGES = 3
_sleep = time.sleep  # patchable in tests
logger = logging.getLogger(__name__)


class StaleWriteError(Exception):
    """A conditional content write found the row changed (or gone) since the caller read it."""


class StorageBusyError(Exception):
    """A storage-counter write kept losing to concurrent transactions (TransactionConflict)."""


class AmbiguousWriteError(Exception):
    """JIN-330: a settle write may or may not have committed (its last attempt was still
    TransactionInProgress when the retry budget ran out). Re-read the row; never re-apply a delta."""


# JIN-330: errors after which a settle write may or may not have committed: the settle transaction's
# ambiguous error and botocore's transport errors (a read timeout, a closed connection, a failed connect)
# once its own attempts are spent. ``upload_reservations.settle_charge`` re-reads the row on these.
AMBIGUOUS_WRITE_ERRORS = (AmbiguousWriteError, HTTPClientError, BotoConnectionError)


def _error_code(e: ClientError) -> str:
    return e.response.get("Error", {}).get("Code", "")


def _cancellation_codes(e: ClientError) -> list[str]:
    return [(r or {}).get("Code") or "None" for r in (e.response.get("CancellationReasons") or [])]


def is_transaction_conflict(e: ClientError) -> bool:
    """A plain write that hit an item locked by a transaction, or a transaction cancelled only because
    of a conflict (no item failed its condition)."""
    if _error_code(e) == "TransactionConflictException":
        return True
    codes = _cancellation_codes(e)
    return (_error_code(e) == "TransactionCanceledException" and "TransactionConflict" in codes
            and "ConditionalCheckFailed" not in codes)


def classify_reserve_cancellation(codes: list[str]) -> str | None:
    """JIN-297: the one place a cancelled reserve transaction is classified, per item (order: tenant
    counter, reservation row, site check). Counter condition failed: QUOTA_EXCEEDED (413). Site check
    failed: SITE_UNAVAILABLE (deleted or delete-leased). Row condition failed: KEY_TAKEN (regenerate the
    key). A TransactionConflict with no failed condition: "conflict" (retry, never 413). Anything else:
    None (the caller raises)."""
    codes = list(codes) + ["None"] * (3 - len(codes))
    if codes[0] == "ConditionalCheckFailed":
        return QUOTA_EXCEEDED
    if codes[2] == "ConditionalCheckFailed":
        return SITE_UNAVAILABLE
    if codes[1] == "ConditionalCheckFailed":
        return KEY_TAKEN
    if "TransactionConflict" in codes:
        return "conflict"
    return None


def classify_adopt_cancellation(codes: list[str]) -> str | None:
    """JIN-313: classify a cancelled adopt transaction, per item (order: reservation row Put, site
    check). Site check failed, with or without the Put: SITE_UNAVAILABLE (deleted or delete-leased).
    Only the Put failed: KEY_TAKEN (a row exists; use it). A TransactionConflict with no failed
    condition: "conflict" (retry). Anything else: None (the caller raises)."""
    codes = list(codes) + ["None"] * (2 - len(codes))
    if codes[1] == "ConditionalCheckFailed":
        return SITE_UNAVAILABLE
    if codes[0] == "ConditionalCheckFailed":
        return KEY_TAKEN
    if "TransactionConflict" in codes:
        return "conflict"
    return None


def classify_settle_cancellation(codes: list[str]) -> str | None:
    """JIN-330: classify a cancelled settle transaction, per item (order: reservation row, tenant counter),
    with a fixed precedence:

    1. the row's condition failed: LOST (the row changed or is gone), whatever the counter says;
    2. else the counter's condition failed: SETTLE_SWITCH_SHAPE (try the other counter shape, or check
       the tenant), whatever the row says (``[TransactionConflict, ConditionalCheckFailed]`` included);
    3. else any TransactionConflict: SETTLE_CONFLICT (retry the same shape with a fresh token);
    4. anything else: None (the caller raises).

    Classification affects liveness only: every commit carries both conditions, so a misread reason
    causes a retry or an error, never drift."""
    codes = list(codes) + ["None"] * (2 - len(codes))
    row, counter = codes[0], codes[1]
    if row == "ConditionalCheckFailed":
        return LOST
    if counter == "ConditionalCheckFailed":
        return SETTLE_SWITCH_SHAPE
    if "TransactionConflict" in (row, counter):
        return SETTLE_CONFLICT
    return None


_SITE_CHECK = "site_check"  # classify_publish_lease_cancellation: SITE_META#'s check failed (re-read)


def classify_publish_lease_cancellation(codes: list[str]) -> str | None:
    """JIN-520: classify a cancelled publish-lease acquire, per item (order: SITE_META# check, legacy
    SITE# check, lease item Put). The SITE_META# check failed: _SITE_CHECK (the site is gone, legacy-only,
    or SITE_META# holds a live legacy lease; the caller re-reads to tell which), whatever the others say,
    so a deleted site is SITE_MISSING even with a leftover lease item. Else the legacy SITE# check or the
    Put failed: LEASE_HELD. A TransactionConflict with no failed condition: "conflict" (retry). Anything
    else: None (the caller raises)."""
    codes = list(codes) + ["None"] * (3 - len(codes))
    if codes[0] == "ConditionalCheckFailed":
        return _SITE_CHECK
    if "ConditionalCheckFailed" in (codes[1], codes[2]):
        return LEASE_HELD
    if "TransactionConflict" in codes:
        return "conflict"
    return None


def _conflict_backoff(i: int) -> float:
    """The jittered backoff before conflict retry ``i`` (0-based), as in ``retry_on_conflict``."""
    return random.uniform(0.02, 0.08) * (2 ** i)


def retry_on_conflict(fn: Callable[[], Any], attempts: int = CONFLICT_ATTEMPTS) -> Any:
    """Run ``fn``; on a TransactionConflict retry with jittered backoff. StorageBusyError when every
    attempt conflicted. Any other error propagates at once."""
    for i in range(attempts):
        try:
            return fn()
        except ClientError as e:
            if not is_transaction_conflict(e):
                raise
            if i == attempts - 1:
                raise StorageBusyError("storage counter write kept conflicting") from e
            _sleep(_conflict_backoff(i))
    raise AssertionError("unreachable")  # pragma: no cover


def sk_upload_reservation(s3_key: str) -> str:
    return f"{UPLOADRES_PREFIX}{s3_key}"


def sk_site_publish_lease(site_id: str) -> str:
    """JIN-520: the site's publish lease item (tenant partition)."""
    return f"{SITELEASE_PREFIX}{site_id}#publish"


def _reservation_out(item: dict) -> dict:
    out = _strip(item)
    for k in ("reserved_bytes", "charged_bytes", "expires_at", "sweep_retry_at"):
        if out.get(k) is not None:
            out[k] = int(out[k])
    out["pass1_done"] = bool(out.get("pass1_done"))
    return out


def site_delete_leased(site: dict | None, now_epoch: int) -> bool:
    """True while a site delete lease (``deleting_until``) is active on this site row."""
    return bool(site) and int(site.get("deleting_until") or 0) > int(now_epoch)


class TenantStore(Protocol):
    # Tenant metadata & storage quota
    def get_tenant(self, tenant_slug: str) -> dict | None: ...
    def update_tenant(self, tenant_slug: str, updates: dict) -> dict: ...
    def adjust_storage_bytes(self, tenant_slug: str, delta_bytes: int) -> int: ...
    def set_storage_bytes_if(self, tenant_slug: str, expected: int | None, new: int) -> bool: ...

    # JIN-297 upload reservations and the site delete lease
    def reserve_upload(self, tenant_slug: str, site_id: str, s3_key: str, n: int, quota: int,
                       expires_at: int, created_at: str, now_epoch: int) -> str: ...
    def get_upload_reservation(self, tenant_slug: str, s3_key: str) -> dict | None: ...
    def list_upload_reservations(self, tenant_slug: str, site_id: str | None = None,
                                 consistent: bool = False) -> list[dict]: ...
    def list_due_upload_reservations(self, tenant_slug: str, now: int, limit: int,
                                     max_pages: int = DUE_RESERVATION_MAX_PAGES, **kw) -> list[dict]: ...
    def adopt_upload_reservation(self, tenant_slug: str, site_id: str, s3_key: str, size: int,
                                 expires_at: int, created_at: str, now_epoch: int) -> str: ...
    def settle_upload_reservation(self, tenant_slug: str, s3_key: str, old: int, new: int, *,
                                  mark_pass1: bool = False, delete_row: bool = False) -> str: ...
    def defer_upload_reservation(self, tenant_slug: str, s3_key: str, retry_at: int) -> None: ...
    def make_upload_reservation_due(self, tenant_slug: str, s3_key: str, old: int) -> bool: ...
    def acquire_site_delete_lease(self, tenant_slug: str, site_id: str, now_epoch: int,
                                  ttl_s: int = SITE_DELETE_LEASE_S) -> tuple[str, str | None]: ...
    def release_site_delete_lease(self, tenant_slug: str, site_id: str, token: str) -> None: ...
    def acquire_site_publish_lease(self, tenant_slug: str, site_id: str, now_epoch: int,
                                   ttl_s: int = SITE_PUBLISH_LEASE_S) -> tuple[str, str | None]: ...
    def release_site_publish_lease(self, tenant_slug: str, site_id: str, token: str) -> None: ...
    def holds_site_publish_lease(self, tenant_slug: str, site_id: str, token: str) -> bool: ...
    def peek_site(self, tenant_slug: str, site_id: str) -> dict | None: ...

    # Sites (fixes Bug #3: never scans PAGE/POST/EVENT/MEDIA items)
    def list_sites(self, tenant_slug: str) -> list[dict]: ...
    def get_site(self, tenant_slug: str, site_id: str) -> dict | None: ...
    def put_site(self, tenant_slug: str, site: dict) -> dict: ...
    def update_site(self, tenant_slug: str, site_id: str, updates: dict) -> dict: ...
    def touch_site(self, tenant_slug: str, site_id: str, now: str, min_interval_s: int = 60) -> bool: ...
    def bump_site(self, tenant_slug: str, site_id: str, now: str) -> bool: ...
    def mark_site_meta_migrated(self, tenant_slug: str) -> None: ...
    def delete_site_cascade(self, tenant_slug: str, site_id: str) -> None: ...
    def resolve_site_slug(self, site_slug: str) -> dict | None: ...

    # Content (PAGE, POST, EVENT, MEDIA)
    def list_content(self, tenant_slug: str, site_id: str, content_type: str, status: str | None = None) -> list[dict]: ...
    def get_content(self, tenant_slug: str, site_id: str, content_type: str, item_id: str) -> dict | None: ...
    def put_content(self, tenant_slug: str, site_id: str, content_type: str, item: dict,
                    expected_updated_at: str | None = None) -> dict: ...
    def delete_content(self, tenant_slug: str, site_id: str, content_type: str, item_id: str) -> dict | None: ...
    def claim_content_delete(self, tenant_slug: str, site_id: str, content_type: str, item_id: str) -> dict | None: ...

    # Hybrid Auth Entities (USER, TUSER, ROLE, PERMISSIONS)
    def get_member_role(self, tenant_slug: str, sub: str) -> str | None: ...
    def list_cognito_members(self, tenant_slug: str) -> list[dict]: ...
    def list_tusers(self, tenant_slug: str) -> list[dict]: ...
    def list_roles(self, tenant_slug: str) -> list[dict]: ...
    # Platform templates (T-32a): get_template, list_templates, put/update_template_head,
    # put/get/list_template_version(s), delete_template, list_sites_on_template.
    # get/put/delete_{member,tuser,role}, get/put_permissions, list/get_domain,
    # put_tenant, plus the explicit global lookups: domain_owner (byDomain GSI),
    # list_all_tenants / list_all_domains (byEntity GSI, superadmin), backfill_by_entity and
    # delete_tenant_cascade.


# --- pure key / item helpers -------------------------------------------------

def entity_keys_tenant(tenant_slug: str) -> dict:
    """byEntity GSI attributes for a tenant metadata row (sk=TENANT)."""
    return {"gsi3pk": ENTITY_TENANT, "gsi3sk": pk_tenant(tenant_slug)}


def is_domain_owner_row(item: dict) -> bool:
    """A DOMAIN# row that owns its domain: DNS ownership proven, or ACTIVE from before SEC-05."""
    return bool(item.get("ownership_verified")) or (item.get("status") or "").upper() == "ACTIVE"


def entity_keys_domain(tenant_slug: str, domain: str) -> dict:
    """byEntity GSI attributes for a custom-domain row (sk=DOMAIN#{domain})."""
    return {"gsi3pk": ENTITY_DOMAIN, "gsi3sk": f"{pk_tenant(tenant_slug)}#DOMAIN#{domain.lower()}"}


def _entity_keys_for_row(item: dict) -> dict | None:
    """byEntity keys a tenant or domain row should carry; None for any other row."""
    pk, sk = item.get("pk", ""), item.get("sk", "")
    if not pk.startswith("TENANT#"):
        return None
    slug = pk[len("TENANT#"):]
    if sk == sk_tenant():
        return entity_keys_tenant(slug)
    if sk.startswith("DOMAIN#"):
        return entity_keys_domain(slug, sk[len("DOMAIN#"):])
    return None


def _content_type(content_type: str) -> str:
    ct = (content_type or "").upper()
    if ct not in CONTENT_TYPES:
        raise ValueError(f"content_type must be one of {CONTENT_TYPES}, got {content_type!r}")
    return ct


def _content_sk(site_id: str, ct: str, item_id: str) -> str:
    return f"SITE#{site_id}#{ct}#{item_id}"


def _strip(item: dict) -> dict:
    """Drop key/GSI attributes so callers never see storage layout."""
    return {k: v for k, v in item.items() if k not in _KEY_ATTRS}


def sk_template_version(slug: str, n: int) -> str:
    return f"{sk_template(slug)}#V#{int(n):04d}"


def _int_or_none(v):
    return int(v) if v is not None else None


def _template_out(item: dict, slug: str) -> dict:
    out = {**_strip(item), "slug": item.get("slug") or slug}
    for k in ("latest_version", "published_version"):
        if k in out:
            out[k] = _int_or_none(out[k])
    return out


def _version_out(item: dict) -> dict:
    out = _strip(item)
    for k in ("version", "schema"):
        if k in out:
            out[k] = _int_or_none(out[k])
    return out


def _is_legacy_site_row(item: dict) -> bool:
    """Legacy site metadata: sk=SITE#{id} with no second '#' (content rows have one)."""
    sk = item.get("sk", "")
    return sk.startswith("SITE#") and sk.count("#") == 1 and item.get("entity_type", "SITE") == "SITE"


def _site_rows(tenant_slug: str, site_id: str, site: dict) -> tuple[dict, dict]:
    """Build (SITE_META# row, legacy SITE# mirror row). Only the legacy row carries the
    bySiteSlug GSI attrs so the GSI keeps exactly one entry per site during the migration. JIN-520: an
    expired legacy publish lease (the lease lives on SITELEASE#{id}#publish now) is scrubbed, never
    restored."""
    body = _strip(site)
    # JIN-520 compat: remove after one release (then strip unconditionally). A legacy lease still live at
    # write time is kept: it may belong to a previous-release publish still writing to S3 (its lease_check
    # only gates the prune), and dropping it would let a new publish start alongside. Re-writing it never
    # extends it past its own publishing_until, so it blocks for at most the rest of its 120 s.
    if int(body.get(_PUBLISH_LEASE[0]) or 0) <= int(time.time()):
        body = {k: v for k, v in body.items() if k not in _PUBLISH_LEASE}
    body.update(id=site_id, entity_type="SITE")
    pk = pk_tenant(tenant_slug)
    meta = {**body, "pk": pk, "sk": sk_site_meta(site_id)}
    legacy = {**body, "pk": pk, "sk": sk_site(site_id)}
    if body.get("slug"):
        legacy["gsi4pk"] = gsi4pk_slug(body["slug"])
        legacy["gsi4sk"] = gsi4sk_site(site_id)
    return meta, legacy


def _site_out(item: dict) -> dict:
    out = _strip(item)
    sk = item.get("sk", "")
    out["id"] = sk[len(SITE_META_PREFIX):] if sk.startswith(SITE_META_PREFIX) else sk[len("SITE#"):]
    return out


class _StoreBase:
    """Shared logic over four storage primitives implemented per backend."""

    def _get(self, pk: str, sk: str, consistent: bool = False) -> dict | None:
        raise NotImplementedError

    def _put(self, item: dict) -> None:
        raise NotImplementedError

    def _delete(self, pk: str, sk: str) -> dict | None:
        raise NotImplementedError

    def _put_if_absent(self, item: dict) -> bool:
        """Conditional create. False (nothing written) if the row already exists."""
        raise NotImplementedError

    def _put_if_updated_at(self, item: dict, expected: str) -> bool:
        """Conditional replace: write only if the stored row exists and its updated_at equals
        `expected`. False (nothing written) otherwise."""
        raise NotImplementedError

    def _query_prefix(self, pk: str, sk_prefix: str, consistent: bool = False) -> list[dict]:
        raise NotImplementedError

    def _update_site_rows(self, pk: str, site_id: str, updates: dict) -> bool:
        """Atomically SET `updates` on SITE_META#{id} and SITE#{id}. False if either row is missing."""
        raise NotImplementedError

    def _touch_site_rows(self, pk: str, site_id: str, now: str, threshold: str) -> bool:
        """Atomically SET updated_at = `now` on SITE_META#{id} and SITE#{id} when both exist and
        neither has an updated_at at or after `threshold`. False (nothing written) otherwise."""
        raise NotImplementedError

    def _query_entity(self, entity: str) -> list[dict]:
        """All rows in byEntity partition `entity`, ordered by gsi3sk."""
        raise NotImplementedError

    def _scan_unindexed_entity_rows(self) -> list[dict]:
        """Tenant/domain rows lacking gsi3pk (one-off backfill only; the sole Scan)."""
        raise NotImplementedError

    def _set_attrs_if_exists(self, pk: str, sk: str, attrs: dict) -> None:
        """SET `attrs` on an existing row; silently skip a row deleted meanwhile."""
        raise NotImplementedError

    def _delete_if_exists(self, pk: str, sk: str) -> dict | None:
        """Conditional delete (attribute_exists). The old row, or None if it was already gone."""
        raise NotImplementedError

    def _claim_charge(self, pk: str, sk: str, old: int, new: int, mark_pass1: bool) -> bool:
        """SET charged_bytes = new (and pass1_done, REMOVE sweep_retry_at with mark_pass1) only if the
        row exists with charged_bytes == old."""
        raise NotImplementedError

    def _delete_charge_if(self, pk: str, sk: str, old: int) -> bool:
        """Delete the row only if it exists with charged_bytes == old."""
        raise NotImplementedError

    def _reset_pass1(self, pk: str, sk: str, old: int) -> bool:
        """SET pass1_done = false and REMOVE sweep_retry_at, only if the row exists with charged_bytes == old."""
        raise NotImplementedError

    def _set_lease(self, pk: str, sk: str, now: int, until: int, token: str,
                   attrs: tuple[str, str] = _DELETE_LEASE) -> bool:
        """SET the lease's (until, token) attributes (default deleting_until/delete_token) if the row
        exists and holds no unexpired lease of that kind."""
        raise NotImplementedError

    def _clear_lease(self, pk: str, sk: str, token: str, attrs: tuple[str, str] = _DELETE_LEASE) -> None:
        """REMOVE the lease's attributes if its token still equals ``token``; else no-op."""
        raise NotImplementedError

    # JIN-297: upload reservations (rows sk=UPLOADRES#{s3_key}; s3_key = {tenant}/{site_id}/...)
    @staticmethod
    def _reservation_row(tenant_slug: str, site_id: str, s3_key: str, n: int, expires_at: int,
                         created_at: str) -> dict:
        return {
            "pk": pk_tenant(tenant_slug), "sk": sk_upload_reservation(s3_key), "site_id": site_id,
            "s3_key": s3_key, "reserved_bytes": int(n), "charged_bytes": int(n), "expires_at": int(expires_at),
            "created_at": created_at, "pass1_done": False,
        }

    def get_upload_reservation(self, tenant_slug: str, s3_key: str) -> dict | None:
        """The key's reservation row (strongly consistent), or None."""
        item = self._get(pk_tenant(tenant_slug), sk_upload_reservation(s3_key), consistent=True)
        return _reservation_out(item) if item else None

    def list_upload_reservations(self, tenant_slug: str, site_id: str | None = None,
                                 consistent: bool = False) -> list[dict]:
        """The tenant's reservation rows, or one site's (prefix UPLOADRES#{tenant}/{site_id}/).
        ``consistent``: a strongly consistent Query (site delete)."""
        if site_id is not None and (not site_id or "/" in site_id):
            raise ValueError("site_id must be a non-empty path segment")
        prefix = UPLOADRES_PREFIX + (f"{tenant_slug}/{site_id}/" if site_id else "")
        return [_reservation_out(r) for r in self._query_prefix(pk_tenant(tenant_slug), prefix, consistent=consistent)]

    def list_due_upload_reservations(self, tenant_slug: str, now: int, limit: int,
                                     max_pages: int = DUE_RESERVATION_MAX_PAGES, *, pass1_grace_s: int = 300,
                                     pass2_after_s: int = 24 * 3600, page_size: int | None = None) -> list[dict]:
        """JIN-313: only the rows due for a sweep pass at ``now`` and not deferred past it (the request
        path; the CLI and site delete keep ``list_upload_reservations``). A Query on the ``UPLOADRES#``
        prefix with ``DUE_RESERVATION_FILTER`` and a projection of the attributes the sweep reads. Stops
        at ``limit`` due rows or ``max_pages`` pages (``page_size`` items each, default DynamoDB's 1 MB),
        whichever comes first. Rows come in key order; the caller re-checks each in Python
        (``upload_reservations.due_pass``).

        Notes: due rows beyond the page cap wait until earlier rows are settled, which only matters at
        about 10,000 or more open rows; a FilterExpression cuts the payload, not the read capacity."""
        cutoffs = {":p1": int(now) - int(pass1_grace_s), ":p2": int(now) - int(pass2_after_s), ":now": int(now)}
        rows = self._query_due_reservations(pk_tenant(tenant_slug), cutoffs, int(limit), int(max_pages), page_size)
        return [_reservation_out(r) for r in rows[:int(limit)]]

    def _query_due_reservations(self, pk: str, cutoffs: dict, limit: int, max_pages: int,
                                page_size: int | None) -> list[dict]:
        raise NotImplementedError

    def adopt_upload_reservation(self, tenant_slug: str, site_id: str, s3_key: str, size: int,
                                 expires_at: int, created_at: str, now_epoch: int) -> str:
        """JIN-311/JIN-313: create a row for a key that has none, charged ``size``, with ``pass1_done``
        and ``adopted`` set, in one transaction with a check that ``SITE_META#{site_id}`` exists and holds
        no delete lease at ``now_epoch``. ADOPTED; KEY_TAKEN if a row already exists; SITE_UNAVAILABLE if
        the site is gone or leased (with or without a row). Nothing is written unless ADOPTED. The counter
        is never touched (the key's size is already in it)."""
        row = self._reservation_row(tenant_slug, site_id, s3_key, size, expires_at, created_at)
        row.update(pass1_done=True, adopted=True)
        return self._adopt_row(row, site_id, int(now_epoch))

    def _adopt_row(self, row: dict, site_id: str, now: int) -> str:
        """Put ``row`` (absent) and check the site row (present, no active lease) atomically."""
        raise NotImplementedError

    def _claim_upload_reservation(self, tenant_slug: str, s3_key: str, old: int, new: int,
                                  mark_pass1: bool = False) -> bool:
        """The plain single-item claim (no counter change): charged_bytes old -> new. False if the row
        changed or is gone. Only for ``new == old`` (JIN-330: any other change goes through
        ``settle_upload_reservation``'s transaction)."""
        return self._claim_charge(pk_tenant(tenant_slug), sk_upload_reservation(s3_key), int(old), int(new), mark_pass1)

    def _delete_upload_reservation_if(self, tenant_slug: str, s3_key: str, old: int) -> bool:
        """The plain single-item pass-2 delete (no counter change), only while charged_bytes == old."""
        return self._delete_charge_if(pk_tenant(tenant_slug), sk_upload_reservation(s3_key), int(old))

    def settle_upload_reservation(self, tenant_slug: str, s3_key: str, old: int, new: int, *,
                                  mark_pass1: bool = False, delete_row: bool = False) -> str:
        """JIN-330: move the row's ``charged_bytes`` from ``old`` to ``new`` (``mark_pass1``: also set
        ``pass1_done`` and remove ``sweep_retry_at``; ``delete_row``: delete the row instead, pass 2) and
        change ``storage_used_bytes`` by ``new - old`` in **one** ``TransactWriteItems``, both conditional
        (the row on ``charged_bytes = :old``). With ``new == old`` it is the plain single-item claim or
        delete (no counter change, no transaction).

        Returns CLAIMED; LOST (the row changed or is gone: nothing written); or TENANT_GONE_CLAIMED (the
        tenant row is gone, so the row was settled with a plain single-item write and no counter was
        created). Raises StorageBusyError when the retry budget (``SETTLE_ATTEMPTS``) is spent, with
        nothing written, and AmbiguousWriteError (or a botocore transport error) when the last attempt
        may have committed: re-read, never re-apply."""
        pk, sk, old, new = pk_tenant(tenant_slug), sk_upload_reservation(s3_key), int(old), int(new)
        if new == old:
            done = (self._delete_upload_reservation_if(tenant_slug, s3_key, old) if delete_row
                    else self._claim_upload_reservation(tenant_slug, s3_key, old, new, mark_pass1=mark_pass1))
            return CLAIMED if done else LOST
        return self._settle_with_counter(tenant_slug, pk, sk, old, new, mark_pass1, delete_row)

    def _settle_with_counter(self, tenant_slug: str, pk: str, sk: str, old: int, new: int,
                             mark_pass1: bool, delete_row: bool) -> str:
        """The row change and the counter change by ``new - old`` (``!= 0``), atomically."""
        raise NotImplementedError

    def defer_upload_reservation(self, tenant_slug: str, s3_key: str, retry_at: int) -> None:
        """Best effort: the sweep skips the row until ``retry_at`` (epoch s)."""
        self._set_attrs_if_exists(pk_tenant(tenant_slug), sk_upload_reservation(s3_key), {"sweep_retry_at": int(retry_at)})

    def make_upload_reservation_due(self, tenant_slug: str, s3_key: str, old: int) -> bool:
        """JIN-330 D4c: make the row due for pass 1 on the next sweep (``pass1_done = false``, no
        ``sweep_retry_at``), only while ``charged_bytes == old``; the charge and ``expires_at`` are left
        as they are. False if the row changed or is gone. A row-only write: no counter change."""
        return self._reset_pass1(pk_tenant(tenant_slug), sk_upload_reservation(s3_key), int(old))

    # JIN-297: site delete lease
    def acquire_site_delete_lease(self, tenant_slug: str, site_id: str, now_epoch: int,
                                  ttl_s: int = SITE_DELETE_LEASE_S) -> tuple[str, str | None]:
        """(LEASED, token), (LEASE_HELD, None) or (SITE_MISSING, None). The lease goes on SITE_META#,
        or on the SITE# row of a legacy-only site."""
        return self._acquire_site_lease(tenant_slug, site_id, now_epoch, ttl_s, _DELETE_LEASE)

    def release_site_delete_lease(self, tenant_slug: str, site_id: str, token: str) -> None:
        """Drop the lease from both site rows, only where ``delete_token`` is still ours."""
        self._release_site_lease(tenant_slug, site_id, token, _DELETE_LEASE)

    # JIN-507 / JIN-520: site publish lease (publish + rollback), on its own SITELEASE#{id}#publish item
    def acquire_site_publish_lease(self, tenant_slug: str, site_id: str, now_epoch: int,
                                   ttl_s: int = SITE_PUBLISH_LEASE_S) -> tuple[str, str | None]:
        """(LEASED, token), (LEASE_HELD, None) or (SITE_MISSING, None), as acquire_site_delete_lease.
        One atomic write (``_try_publish_lease``): SITE_META# exists, no live legacy on-row lease on
        SITE_META# or SITE#, and the lease item is absent or expired (``publishing_until <= now``: taken
        over). When the SITE_META# check fails, a consistent re-read decides: SITE_META# present -> its
        legacy lease is live -> LEASE_HELD; a legacy-only site -> ``get_site`` backfills SITE_META# and
        the acquire is retried once; else SITE_MISSING."""
        pk, token, now = pk_tenant(tenant_slug), str(uuid.uuid4()), int(now_epoch)
        for attempt in range(2):
            outcome = self._try_publish_lease(pk, site_id, now, now + int(ttl_s), token)
            if outcome == LEASED:
                return LEASED, token
            if outcome == LEASE_HELD:
                return LEASE_HELD, None
            # _SITE_CHECK. JIN-520 compat: remove after one release (with the legacy-lease checks, the
            # SITE_META# check becomes attribute_exists(pk) only, so this re-read only tells legacy-only
            # sites from missing ones).
            if self._get(pk, sk_site_meta(site_id), consistent=True) is not None:
                return LEASE_HELD, None
            legacy = self._get(pk, sk_site(site_id), consistent=True)
            if attempt or legacy is None or not _is_legacy_site_row(legacy):
                break
            if self.get_site(tenant_slug, site_id) is None:  # lazy SITE_META# backfill, then retry once
                break
        return SITE_MISSING, None

    def _try_publish_lease(self, pk: str, site_id: str, now: int, until: int, token: str) -> str:
        """Atomically: (a) SITE_META#{id} exists with no live ``publishing_until``, (b) SITE#{id} has no
        live ``publishing_until`` (passes when absent), (c) Put the lease item if absent or expired.
        LEASED; LEASE_HELD ((b) or (c) failed); or _SITE_CHECK ((a) failed). Nothing written unless
        LEASED."""
        raise NotImplementedError

    @staticmethod
    def _publish_lease_item(pk: str, site_id: str, until: int, token: str) -> dict:
        return {"pk": pk, "sk": sk_site_publish_lease(site_id), "site_id": site_id,
                "publishing_until": int(until), "publish_token": token}

    def release_site_publish_lease(self, tenant_slug: str, site_id: str, token: str) -> None:
        """Delete the lease item, only while ``publish_token`` is still ours (else a no-op)."""
        self._delete_publish_lease_if(pk_tenant(tenant_slug), sk_site_publish_lease(site_id), token)

    def _delete_publish_lease_if(self, pk: str, sk: str, token: str) -> None:
        """Delete the row if its ``publish_token`` equals ``token``; else no-op."""
        raise NotImplementedError

    def holds_site_publish_lease(self, tenant_slug: str, site_id: str, token: str) -> bool:
        """True while the lease item (strongly consistent read) carries ``publish_token == token``. False
        once another publisher took over an expired lease, after the release, or once the site was
        deleted (``delete_site_cascade`` deletes the item)."""
        item = self._get(pk_tenant(tenant_slug), sk_site_publish_lease(site_id), consistent=True)
        return item is not None and item.get(_PUBLISH_LEASE[1]) == token

    def _acquire_site_lease(self, tenant_slug: str, site_id: str, now_epoch: int, ttl_s: int,
                            attrs: tuple[str, str]) -> tuple[str, str | None]:
        pk, token, now = pk_tenant(tenant_slug), str(uuid.uuid4()), int(now_epoch)
        meta_sk, legacy_sk = sk_site_meta(site_id), sk_site(site_id)
        if self._set_lease(pk, meta_sk, now, now + int(ttl_s), token, attrs):
            return LEASED, token
        if self._get(pk, meta_sk, consistent=True) is not None:
            return LEASE_HELD, None
        legacy = self._get(pk, legacy_sk, consistent=True)
        if legacy is None or not _is_legacy_site_row(legacy):
            return SITE_MISSING, None
        if self._set_lease(pk, legacy_sk, now, now + int(ttl_s), token, attrs):
            return LEASED, token
        return (LEASE_HELD if self._get(pk, legacy_sk, consistent=True) is not None else SITE_MISSING), None

    def _release_site_lease(self, tenant_slug: str, site_id: str, token: str, attrs: tuple[str, str]) -> None:
        pk = pk_tenant(tenant_slug)
        for sk in (sk_site_meta(site_id), sk_site(site_id)):
            self._clear_lease(pk, sk, token, attrs)

    def peek_site(self, tenant_slug: str, site_id: str) -> dict | None:
        """The site, strongly consistent and with no lazy SITE_META# backfill (the sweep's check).
        ``deleting_until`` is the later lease of the two rows. None if the site is gone."""
        pk = pk_tenant(tenant_slug)
        meta = self._get(pk, sk_site_meta(site_id), consistent=True)
        legacy = self._get(pk, sk_site(site_id), consistent=True)
        if legacy is not None and not _is_legacy_site_row(legacy):
            legacy = None
        if meta is None and legacy is None:
            return None
        out = _site_out(meta or legacy)
        until = max(int((r or {}).get("deleting_until") or 0) for r in (meta, legacy))
        if until:
            out["deleting_until"] = until
        return out

    # Tenant
    def get_tenant(self, tenant_slug: str, consistent: bool = False) -> dict | None:
        """Tenant metadata row. ``consistent``: strongly consistent read (JIN-288 reconcile)."""
        item = self._get(pk_tenant(tenant_slug), sk_tenant(), consistent)
        return {**_strip(item), "slug": tenant_slug} if item else None

    def put_tenant(self, tenant_slug: str, tenant: dict) -> dict:
        """Write the tenant metadata row with its byEntity GSI keys."""
        body = {k: v for k, v in _strip(tenant).items() if k != "slug"}
        self._put({**body, "pk": pk_tenant(tenant_slug), "sk": sk_tenant(), **entity_keys_tenant(tenant_slug)})
        return {**body, "slug": tenant_slug}

    def create_tenant(self, tenant_slug: str, tenant: dict) -> bool:
        """SEC-15: like put_tenant, but False (nothing written) if the slug was taken meanwhile."""
        body = {k: v for k, v in _strip(tenant).items() if k != "slug"}
        return self._put_if_absent({**body, "pk": pk_tenant(tenant_slug), "sk": sk_tenant(), **entity_keys_tenant(tenant_slug)})

    # Superadmin cross-tenant lists (explicit bypass; byEntity GSI, no Scan once backfilled)
    def backfill_by_entity(self, dry_run: bool = False) -> dict:
        """Index pre-T-17 tenant/domain rows in byEntity and write the migration marker.
        Idempotent. Returns {"tenants": n, "domains": n} rows (to be) updated."""
        counts = {"tenants": 0, "domains": 0}
        for row in self._scan_unindexed_entity_rows():
            keys = _entity_keys_for_row(row)
            if keys is None:
                continue
            counts["tenants" if row["sk"] == sk_tenant() else "domains"] += 1
            if not dry_run:
                self._set_attrs_if_exists(row["pk"], row["sk"], keys)
        if not dry_run:
            self._put({"pk": pk_tenant(PLATFORM_TENANT), "sk": BY_ENTITY_MIGRATION_SK})
        return counts

    def _ensure_by_entity_backfill(self) -> None:
        if self._get(pk_tenant(PLATFORM_TENANT), BY_ENTITY_MIGRATION_SK) is None:
            self.backfill_by_entity()

    def list_all_tenants(self) -> list[dict]:
        """Every tenant metadata row (stripped, plus "slug"), ordered by slug."""
        self._ensure_by_entity_backfill()
        rows = self._query_entity(ENTITY_TENANT)
        return [{**_strip(r), "slug": r["pk"][len("TENANT#"):]} for r in rows if r.get("sk") == sk_tenant()]

    def list_all_domains(self) -> list[dict]:
        """Every custom-domain row across tenants, with pk/sk (see list_domains)."""
        self._ensure_by_entity_backfill()
        return [r for r in self._query_entity(ENTITY_DOMAIN) if r.get("sk", "").startswith("DOMAIN#")]

    # Sites
    def list_sites(self, tenant_slug: str) -> list[dict]:
        pk = pk_tenant(tenant_slug)
        rows = {r["sk"][len(SITE_META_PREFIX):]: r for r in self._query_prefix(pk, SITE_META_PREFIX)}
        if self._get(pk, SITE_META_MIGRATION_SK) is None:
            # One-time lazy backfill: the only read of the SITE# range (includes content rows).
            for legacy in self._query_prefix(pk, "SITE#"):
                if not _is_legacy_site_row(legacy):
                    continue
                site_id = legacy["sk"][len("SITE#"):]
                if site_id not in rows:
                    meta, _ = _site_rows(tenant_slug, site_id, legacy)  # JIN-520: same lease rule as put_site
                    self._put(meta)
                    rows[site_id] = meta
            self._put({"pk": pk, "sk": SITE_META_MIGRATION_SK})
        return [_site_out(rows[site_id]) for site_id in sorted(rows)]

    def get_site(self, tenant_slug: str, site_id: str) -> dict | None:
        pk = pk_tenant(tenant_slug)
        item = self._get(pk, sk_site_meta(site_id))
        if item is None:
            legacy = self._get(pk, sk_site(site_id))
            if legacy is None or not _is_legacy_site_row(legacy):
                return None
            item, _ = _site_rows(tenant_slug, site_id, legacy)
            self._put(item)  # lazy backfill
        return _site_out(item)

    def put_site(self, tenant_slug: str, site: dict) -> dict:
        site_id = site.get("id") or str(uuid.uuid4())
        meta, legacy = _site_rows(tenant_slug, site_id, site)
        # JIN-311: upload-url holds SITE_META# in its reserve transaction, so retry a conflict.
        retry_on_conflict(lambda: self._put(meta))
        retry_on_conflict(lambda: self._put(legacy))
        return _site_out(meta)

    def update_site(self, tenant_slug: str, site_id: str, updates: dict) -> dict:
        """Field-level update of an existing site (no read-modify-write). Raises KeyError if the
        site does not exist. Slug changes need the bySiteSlug GSI attrs: use put_site."""
        updates = {k: v for k, v in updates.items() if k not in _KEY_ATTRS and k not in ("id", "entity_type")}
        if "slug" in updates:
            raise ValueError("update_site cannot change slug; use put_site")
        pk = pk_tenant(tenant_slug)
        if updates and not self._update_site_rows(pk, site_id, updates):
            # Legacy-only site: get_site backfills SITE_META#, then retry once.
            if self.get_site(tenant_slug, site_id) is None or not self._update_site_rows(pk, site_id, updates):
                raise KeyError(site_id)
        site = self.get_site(tenant_slug, site_id)
        if site is None:
            raise KeyError(site_id)
        return site

    def touch_site(self, tenant_slug: str, site_id: str, now: str, min_interval_s: int = 60) -> bool:
        """JIN-264: bump the site's updated_at to `now` after a content write, unless it was set less
        than `min_interval_s` before `now` (editor autosave fires every 2s). True if both site rows were
        written; False if throttled or the site (either row) is missing, e.g. deleted or legacy-only.
        No re-read and no legacy backfill. Throttling means the site's updated_at can lag the true last
        edit by up to `min_interval_s` (60s)."""
        threshold = (datetime.fromisoformat(now) - timedelta(seconds=min_interval_s)).isoformat()
        return self._touch_site_rows(pk_tenant(tenant_slug), site_id, now, threshold)

    def bump_site(self, tenant_slug: str, site_id: str, now: str) -> bool:
        """JIN-485: bump the site's updated_at with no throttle, after a content delete. A delete leaves
        no row of its own, so this stamp is the only trace that the draft changed since the last publish.

        Writes `now` when both rows hold an older updated_at. Otherwise a stored stamp is at or after `now`:
        a publish or rollback in the same microsecond, a Lambda clock behind the publisher's, or a
        throttled touch raced in. Then it re-reads both rows and writes 1 microsecond past the newest
        updated_at or published_at on either, so the result is strictly newer than published_at.
        True if both rows were written. False if the site (either row) is missing, or after 3 lost
        races (logged as a WARNING). No legacy backfill, like touch_site."""
        pk = pk_tenant(tenant_slug)
        stamp = now
        for attempt in range(3):
            if self._touch_site_rows(pk, site_id, stamp, stamp):  # SET updated_at = stamp IF < stamp
                return True
            if attempt == 2:
                break  # no re-read after the last attempt
            rows = [self._get(pk, sk, consistent=True) for sk in (sk_site_meta(site_id), sk_site(site_id))]
            if any(r is None for r in rows):
                return False  # site gone (or legacy-only): expected, not logged
            newest = max(str(r.get(f) or "") for r in rows for f in ("updated_at", "published_at"))
            stamp = (datetime.fromisoformat(newest) + timedelta(microseconds=1)).isoformat(timespec="microseconds")
        logger.warning("bump_site: gave up after 3 lost races (tenant=%s site=%s)", tenant_slug, site_id)
        return False

    def mark_site_meta_migrated(self, tenant_slug: str) -> None:
        """Write the MIGRATION#SITE_META marker (new tenants have no legacy SITE# rows)."""
        self._put({"pk": pk_tenant(tenant_slug), "sk": SITE_META_MIGRATION_SK})

    def delete_site_cascade(self, tenant_slug: str, site_id: str) -> None:
        pk = pk_tenant(tenant_slug)
        for row in self._query_prefix(pk, f"SITE#{site_id}#"):
            self._delete(pk, row["sk"])
        self._delete(pk, sk_site(site_id))
        self._delete(pk, sk_site_meta(site_id))
        # JIN-520: last, after SITE_META#: no acquire can succeed once SITE_META# is gone, so no lease
        # item outlives the site (nothing expires it: the table TTL is purge_at only).
        self._delete(pk, sk_site_publish_lease(site_id))

    # Content
    def list_content(self, tenant_slug: str, site_id: str, content_type: str, status: str | None = None) -> list[dict]:
        ct = _content_type(content_type)
        items = [_strip(i) for i in self._query_prefix(pk_tenant(tenant_slug), f"SITE#{site_id}#{ct}#")]
        if status is not None:
            items = [i for i in items if str(i.get("status", "")).upper() == status.upper()]
        return items

    def get_content(self, tenant_slug: str, site_id: str, content_type: str, item_id: str) -> dict | None:
        item = self._get(pk_tenant(tenant_slug), _content_sk(site_id, _content_type(content_type), item_id))
        return _strip(item) if item else None

    def put_content(self, tenant_slug: str, site_id: str, content_type: str, item: dict,
                    expected_updated_at: str | None = None) -> dict:
        """Write a content row. With `expected_updated_at`, the write is atomic compare-and-set on
        the stored row's updated_at and raises StaleWriteError (nothing written) on a mismatch or
        a missing row."""
        ct = _content_type(content_type)
        body = _strip(item)
        if ct == "PAGE":
            if not body.get("path"):
                raise ValueError("PAGE content requires 'path'")
            item_id = body["path"]
        else:
            item_id = body.setdefault("id", str(uuid.uuid4()))
        row = {**body, "pk": pk_tenant(tenant_slug), "sk": _content_sk(site_id, ct, item_id)}
        if expected_updated_at is None:
            self._put(row)
        elif not self._put_if_updated_at(row, expected_updated_at):
            raise StaleWriteError(f"{ct} {item_id} changed since {expected_updated_at}")
        return body

    def delete_content(self, tenant_slug: str, site_id: str, content_type: str, item_id: str) -> dict | None:
        old = self._delete(pk_tenant(tenant_slug), _content_sk(site_id, _content_type(content_type), item_id))
        return _strip(old) if old else None

    def claim_content_delete(self, tenant_slug: str, site_id: str, content_type: str, item_id: str) -> dict | None:
        """JIN-297: conditional delete (attribute_exists, ALL_OLD). The deleted row for the one caller
        that removed it; None for every other caller (who must then release nothing)."""
        old = self._delete_if_exists(pk_tenant(tenant_slug), _content_sk(site_id, _content_type(content_type), item_id))
        return _strip(old) if old else None

    # Hybrid auth entities
    def get_member_role(self, tenant_slug: str, sub: str) -> str | None:
        item = self._get(pk_tenant(tenant_slug), sk_user_profile(sub))
        return (item.get("role") or "member").lower() if item else None

    def get_member(self, tenant_slug: str, sub: str) -> dict | None:
        item = self._get(pk_tenant(tenant_slug), sk_user_profile(sub))
        return {**_strip(item), "sub": sub} if item else None

    @staticmethod
    def _member_row(tenant_slug: str, member: dict) -> dict:
        sub = member["sub"]
        return {
            **_strip(member), "sub": sub, "pk": pk_tenant(tenant_slug), "sk": sk_user_profile(sub),
            "gsi1pk": gsi1pk_user(sub), "gsi1sk": gsi1sk_tenant_profile(tenant_slug),
            "gsi3pk": gsi3pk_entity_user(), "gsi3sk": gsi3sk_user(tenant_slug, sub),
        }

    def put_member(self, tenant_slug: str, member: dict) -> dict:
        """Cognito member profile (USER#{sub}#PROFILE) + byUser/byEntity GSI attributes."""
        row = self._member_row(tenant_slug, member)
        self._put(row)
        return _strip(row)

    def list_user_memberships(self, sub: str) -> list[dict]:
        """Every tenant membership of Cognito user ``sub`` (byUser GSI): member rows plus "tenant_slug"."""
        out = []
        for r in self._query_user(sub):
            gsi1sk = r.get("gsi1sk", "")
            if r.get("sk", "").endswith("#PROFILE") and gsi1sk.startswith("TENANT#") and gsi1sk.endswith("#PROFILE"):
                out.append({**_strip(r), "sub": sub, "tenant_slug": gsi1sk[len("TENANT#"):-len("#PROFILE")]})
        return sorted(out, key=lambda m: m["tenant_slug"])

    def apply_member_changes(self, sub: str, puts: dict[str, dict], removes: list[str]) -> None:
        """JIN-269: atomically upsert ``puts`` ({tenant_slug: member}) and delete the memberships
        (profile + permissions rows) of ``sub`` in ``removes``. All-or-nothing."""
        rows = [self._member_row(slug, {**m, "sub": sub}) for slug, m in puts.items()]
        keys = [(pk_tenant(s), sk) for s in removes for sk in (sk_user_profile(sub), sk_user_permissions(sub))]
        self._transact(rows, keys)

    def _query_user(self, sub: str) -> list[dict]:
        """Rows in byUser partition USER#{sub}."""
        raise NotImplementedError

    def _transact(self, puts: list[dict], deletes: list[tuple[str, str]]) -> None:
        """Write ``puts`` and delete ``deletes`` keys all-or-nothing."""
        raise NotImplementedError

    def delete_member(self, tenant_slug: str, sub: str) -> None:
        self._delete(pk_tenant(tenant_slug), sk_user_profile(sub))
        self._delete(pk_tenant(tenant_slug), sk_user_permissions(sub))

    def list_cognito_members(self, tenant_slug: str) -> list[dict]:
        rows = self._query_prefix(pk_tenant(tenant_slug), "USER#")
        return [
            {"sub": r["sk"][len("USER#"):-len("#PROFILE")], **_strip(r)}
            for r in rows if r["sk"].endswith("#PROFILE")
        ]

    def get_permissions(self, tenant_slug: str, principal_id: str) -> dict:
        """Per-user module permissions (Cognito sub or TUSER username); {} when unset."""
        item = self._get(pk_tenant(tenant_slug), sk_user_permissions(principal_id)) or {}
        perms = item.get("permissions")
        return dict(perms) if isinstance(perms, dict) else {}

    def put_permissions(self, tenant_slug: str, principal_id: str, permissions: dict, updated_at: str) -> None:
        self._put({
            "pk": pk_tenant(tenant_slug), "sk": sk_user_permissions(principal_id),
            "permissions": permissions, "updated_at": updated_at,
        })

    def get_tuser(self, tenant_slug: str, username: str) -> dict | None:
        """TenantUser row including password_hash (login / password change only)."""
        item = self._get(pk_tenant(tenant_slug), sk_tuser(username))
        return {**_strip(item), "username": username} if item else None

    def put_tuser(self, tenant_slug: str, tuser: dict) -> dict:
        username = tuser["username"]
        body = {**_strip(tuser), "username": username}
        self._put({
            **body, "pk": pk_tenant(tenant_slug), "sk": sk_tuser(username),
            "gsi3pk": gsi3pk_entity_user(), "gsi3sk": gsi3sk_tuser(tenant_slug, username),
        })
        return body

    def delete_tuser(self, tenant_slug: str, username: str) -> None:
        """Delete a site login and its module permissions (JIN-269: a recreated login with the same
        username must not inherit the old permissions)."""
        self._delete(pk_tenant(tenant_slug), sk_tuser(username))
        self._delete(pk_tenant(tenant_slug), sk_user_permissions(username))

    # JIN-269: deleting Cognito users
    def owned_tenants(self, sub: str) -> list[str]:
        """Slugs of tenants whose owner_sub is ``sub`` (byEntity tenant list; no scan)."""
        return [t["slug"] for t in self.list_all_tenants() if t.get("owner_sub") == sub]

    def clear_owner_if(self, tenant_slug: str, sub: str) -> None:
        """REMOVE owner_sub on the tenant only while it still equals ``sub``."""
        self._remove_attr_if_equals(pk_tenant(tenant_slug), sk_tenant(), "owner_sub", sub)

    def put_deleted_user(self, sub: str, record: dict, now_epoch: int | None = None) -> None:
        """Write the deletion marker. ``purge_at`` (the table's TTL attribute, JIN-315) lets DynamoDB
        remove it, and its snapshot, ``DELETED_USER_PURGE_AFTER_S`` after the write."""
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        self._put({**record, "pk": pk_tenant(PLATFORM_TENANT), "sk": f"DELETED_USER#{sub}", "sub": sub,
                   TTL_ATTR: now + DELETED_USER_PURGE_AFTER_S})

    def drop_deleted_user(self, sub: str) -> None:
        self._delete(pk_tenant(PLATFORM_TENANT), f"DELETED_USER#{sub}")

    def _remove_attr_if_equals(self, pk: str, sk: str, attr: str, expected: Any) -> None:
        raise NotImplementedError

    def list_tusers(self, tenant_slug: str) -> list[dict]:
        rows = self._query_prefix(pk_tenant(tenant_slug), "TUSER#")
        return [
            {k: v for k, v in {"username": r["sk"][len("TUSER#"):], **_strip(r)}.items() if k != "password_hash"}
            for r in rows
        ]

    def get_role(self, tenant_slug: str, name: str) -> dict | None:
        item = self._get(pk_tenant(tenant_slug), sk_role(name))
        return {**_strip(item), "name": name} if item else None

    def put_role(self, tenant_slug: str, role: dict) -> dict:
        body = _strip(role)
        self._put({**body, "pk": pk_tenant(tenant_slug), "sk": sk_role(body["name"])})
        return body

    def delete_role(self, tenant_slug: str, name: str) -> None:
        self._delete(pk_tenant(tenant_slug), sk_role(name))

    def list_roles(self, tenant_slug: str) -> list[dict]:
        return [{"name": r["sk"][len("ROLE#"):], **_strip(r)} for r in self._query_prefix(pk_tenant(tenant_slug), "ROLE#")]

    # Custom domains. Rows are returned *with* pk/sk because custom_domain_handler (the
    # Cloudflare + KVS lifecycle service) addresses them by key.
    def list_domains(self, tenant_slug: str) -> list[dict]:
        return self._query_prefix(pk_tenant(tenant_slug), "DOMAIN#")

    def get_domain(self, tenant_slug: str, domain: str) -> dict | None:
        return self._get(pk_tenant(tenant_slug), sk_domain(domain))

    # Templates (ADR-0003 §5, T-32a). Platform partition TENANT#_platform:
    #   head    SK=TEMPLATE#{slug}            name, description, tier_required, base_renderer,
    #                                         latest_version, published_version, deprecated
    #   version SK=TEMPLATE#{slug}#V#{0000n}  immutable: schema, tokens, allowed_blocks,
    #                                         page_presets, header, footer, created_at
    # A TEMPLATE# prefix query returns heads *and* versions; heads are the rows whose SK has
    # exactly one '#' (slugs never contain '#').
    def get_template(self, template_id: str, tenant_slug: str | None = None) -> dict | None:
        """Template head. tenant_slug: legacy tenant fork row (TENANT#{slug}/TEMPLATE#) first,
        kept read-only for pre-T-32a data (forks were dropped, rows were not deleted)."""
        item = self._get(pk_tenant(tenant_slug), sk_template(template_id)) if tenant_slug else None
        item = item or self._get(pk_tenant(PLATFORM_TENANT), sk_template(template_id))
        return _template_out(item, template_id) if item else None

    def list_templates(self) -> list[dict]:
        """Platform template heads (no version rows), ordered by slug."""
        rows = self._query_prefix(pk_tenant(PLATFORM_TENANT), "TEMPLATE#")
        return [_template_out(r, r["sk"][len("TEMPLATE#"):]) for r in rows if r["sk"].count("#") == 1]

    def put_template_head(self, slug: str, head: dict, create_only: bool = False) -> dict:
        """Write a platform template head. create_only: conditional create (KeyError if it exists)."""
        body = {k: v for k, v in _strip(head).items() if k != "versions"}
        item = {**body, "slug": slug, "pk": pk_tenant(PLATFORM_TENANT), "sk": sk_template(slug)}
        if create_only:
            if not self._put_if_absent(item):
                raise KeyError(slug)
        else:
            self._put(item)
        return _template_out(item, slug)

    def update_template_head(self, slug: str, updates: dict) -> dict | None:
        """Field-level SET on an existing head (no read-modify-write). None if the head is missing."""
        updates = {k: v for k, v in updates.items() if k not in _KEY_ATTRS and k != "slug"}
        if updates:
            self._set_attrs_if_exists(pk_tenant(PLATFORM_TENANT), sk_template(slug), updates)
        return self.get_template(slug)

    def put_template_version(self, slug: str, version: dict, n: int | None = None) -> int:
        """Write an immutable version (conditional put: an existing version is never overwritten).
        n=None appends V{latest_version+1} and advances the head's latest_version; an explicit n
        (seed migration) leaves the head to the caller. Raises KeyError if the head is missing or
        the version already exists (concurrent create / re-seed)."""
        head = self.get_template(slug)
        if head is None:
            raise KeyError(slug)
        append = n is None
        if append:
            n = int(head.get("latest_version") or 0) + 1
        item = {**_strip(version), "slug": slug, "version": n,
                "pk": pk_tenant(PLATFORM_TENANT), "sk": sk_template_version(slug, n)}
        if not self._put_if_absent(item):
            raise KeyError(f"{slug} v{n}")
        if append:
            self.update_template_head(slug, {"latest_version": n})
        return n

    def get_template_version(self, slug: str, n: int) -> dict | None:
        item = self._get(pk_tenant(PLATFORM_TENANT), sk_template_version(slug, int(n)))
        return _version_out(item) if item else None

    def list_template_versions(self, slug: str) -> list[dict]:
        """Every version of `slug`, ascending."""
        rows = self._query_prefix(pk_tenant(PLATFORM_TENANT), f"{sk_template(slug)}#V#")
        return [_version_out(r) for r in rows]

    def delete_template(self, slug: str) -> None:
        """Delete a head and all its versions (caller ensures no site pins it)."""
        pk = pk_tenant(PLATFORM_TENANT)
        for row in self._query_prefix(pk, f"{sk_template(slug)}#V#"):
            self._delete(pk, row["sk"])
        self._delete(pk, sk_template(slug))

    def list_sites_on_template(self, slug: str) -> list[dict]:
        """Every site (all tenants) whose template_id is `slug`, each with "tenant_slug".
        ponytail: no template GSI, so this is one byEntity query plus one SITE_META# query per
        tenant (O(tenants)). Fine for the superadmin bulk upgrade / delete guard at today's tenant
        count; add a byTemplate GSI if it gets slow."""
        out = []
        for tenant in self.list_all_tenants():
            out += [{**s, "tenant_slug": tenant["slug"]} for s in self.list_sites(tenant["slug"])
                    if (s.get("template_id") or "") == slug]
        return out


class DynamoDBTenantStore(_StoreBase):
    """boto3-backed store over the 9host-main table."""

    def __init__(self, table=None, settle_attempts: int = SETTLE_ATTEMPTS):
        """``settle_attempts``: the retry budget of one ``settle_upload_reservation`` call (JIN-330; the
        request-path sweep passes a smaller one, see upload_reservations.sweep_store)."""
        if table is None:
            table = boto3.resource("dynamodb").Table(os.environ.get("DYNAMODB_TABLE", "9host-main"))
        self.table = table
        self.settle_attempts = int(settle_attempts)

    def _get(self, pk: str, sk: str, consistent: bool = False) -> dict | None:
        kwargs = {"ConsistentRead": True} if consistent else {}
        return self.table.get_item(Key={"pk": pk, "sk": sk}, **kwargs).get("Item")

    def _put(self, item: dict) -> None:
        self.table.put_item(Item=item)

    def _put_if_absent(self, item: dict) -> bool:
        assert item["pk"].startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        try:
            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def _put_if_updated_at(self, item: dict, expected: str) -> bool:
        assert item["pk"].startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        try:
            # A missing row has no updated_at, so the condition also fails for a deleted page.
            self.table.put_item(Item=item, ConditionExpression="updated_at = :expected",
                                ExpressionAttributeValues={":expected": expected})
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def _delete(self, pk: str, sk: str) -> dict | None:
        return self.table.delete_item(Key={"pk": pk, "sk": sk}, ReturnValues="ALL_OLD").get("Attributes")

    def _query(self, **kwargs: Any) -> list[dict]:
        resp = self.table.query(**kwargs)
        items = resp.get("Items", [])
        while "LastEvaluatedKey" in resp:
            resp = self.table.query(**kwargs, ExclusiveStartKey=resp["LastEvaluatedKey"])
            items.extend(resp.get("Items", []))
        return items

    def _query_prefix(self, pk: str, sk_prefix: str, consistent: bool = False) -> list[dict]:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        kwargs = {"ConsistentRead": True} if consistent else {}
        return self._query(KeyConditionExpression=Key("pk").eq(pk) & Key("sk").begins_with(sk_prefix), **kwargs)

    def _query_entity(self, entity: str) -> list[dict]:
        return self._query(IndexName="byEntity", KeyConditionExpression=Key("gsi3pk").eq(entity))

    def _query_due_reservations(self, pk: str, cutoffs: dict, limit: int, max_pages: int,
                                page_size: int | None) -> list[dict]:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": Key("pk").eq(pk) & Key("sk").begins_with(UPLOADRES_PREFIX),
            "FilterExpression": DUE_RESERVATION_FILTER,
            "ProjectionExpression": DUE_RESERVATION_PROJECTION,
            "ExpressionAttributeValues": {**cutoffs, ":false": False},
        }
        if page_size:
            kwargs["Limit"] = int(page_size)
        items: list[dict] = []
        for _ in range(max_pages):
            resp = self.table.query(**kwargs)
            items.extend(resp.get("Items", []))
            if len(items) >= limit or "LastEvaluatedKey" not in resp:
                break
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        return items

    def _query_user(self, sub: str) -> list[dict]:
        return self._query(IndexName="byUser", KeyConditionExpression=Key("gsi1pk").eq(gsi1pk_user(sub)))

    def _remove_attr_if_equals(self, pk: str, sk: str, attr: str, expected: Any) -> None:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        try:
            self.table.update_item(
                Key={"pk": pk, "sk": sk}, UpdateExpression="REMOVE #a", ConditionExpression="#a = :e",
                ExpressionAttributeNames={"#a": attr}, ExpressionAttributeValues={":e": expected},
            )
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def _transact(self, puts: list[dict], deletes: list[tuple[str, str]]) -> None:
        items = [{"Put": {"TableName": self.table.name, "Item": row}} for row in puts]
        items += [{"Delete": {"TableName": self.table.name, "Key": {"pk": pk, "sk": sk}}} for pk, sk in deletes]
        for it in items:
            key = it.get("Put", {}).get("Item") or it["Delete"]["Key"]
            assert key["pk"].startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        if len(items) > 100:
            raise ValueError("Too many changes in one request (DynamoDB transaction limit is 100 rows).")
        if items:
            self.table.meta.client.transact_write_items(TransactItems=items)

    def _scan_unindexed_entity_rows(self) -> list[dict]:
        kwargs: dict[str, Any] = {
            "FilterExpression": "begins_with(pk, :t) AND (sk = :tenant OR begins_with(sk, :d)) "
                                "AND attribute_not_exists(gsi3pk)",
            "ExpressionAttributeValues": {":t": "TENANT#", ":tenant": sk_tenant(), ":d": "DOMAIN#"},
        }
        resp = self.table.scan(**kwargs)
        items = resp.get("Items", [])
        while "LastEvaluatedKey" in resp:
            resp = self.table.scan(**kwargs, ExclusiveStartKey=resp["LastEvaluatedKey"])
            items.extend(resp.get("Items", []))
        return items

    def _set_attrs_if_exists(self, pk: str, sk: str, attrs: dict) -> None:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        try:
            self.table.update_item(
                Key={"pk": pk, "sk": sk},
                UpdateExpression="SET " + ", ".join(f"#k{i} = :v{i}" for i in range(len(attrs))),
                ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeNames={f"#k{i}": k for i, k in enumerate(attrs)},
                ExpressionAttributeValues={f":v{i}": v for i, v in enumerate(attrs.values())},
            )
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def _conditional(self, write: Callable[[], Any]) -> bool:
        """Run a conditional write with conflict retry. False on ConditionalCheckFailed."""
        def attempt() -> bool:
            try:
                write()
            except ClientError as e:
                if _error_code(e) == "ConditionalCheckFailedException":
                    return False
                raise
            return True
        return retry_on_conflict(attempt)

    def _delete_if_exists(self, pk: str, sk: str) -> dict | None:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        try:
            return self.table.delete_item(Key={"pk": pk, "sk": sk}, ConditionExpression="attribute_exists(pk)",
                                          ReturnValues="ALL_OLD").get("Attributes")
        except ClientError as e:
            if _error_code(e) == "ConditionalCheckFailedException":
                return None
            raise

    def _claim_charge(self, pk: str, sk: str, old: int, new: int, mark_pass1: bool) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        expr, values = "SET charged_bytes = :new", {":new": new, ":old": old}
        if mark_pass1:
            expr, values[":t"] = expr + ", pass1_done = :t REMOVE sweep_retry_at", True
        return self._conditional(lambda: self.table.update_item(
            Key={"pk": pk, "sk": sk}, UpdateExpression=expr, ConditionExpression="charged_bytes = :old",
            ExpressionAttributeValues=values))

    def _delete_charge_if(self, pk: str, sk: str, old: int) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        return self._conditional(lambda: self.table.delete_item(
            Key={"pk": pk, "sk": sk}, ConditionExpression="charged_bytes = :old", ExpressionAttributeValues={":old": old}))

    def _reset_pass1(self, pk: str, sk: str, old: int) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        return self._conditional(lambda: self.table.update_item(
            Key={"pk": pk, "sk": sk}, UpdateExpression="SET pass1_done = :false REMOVE sweep_retry_at",
            ConditionExpression="charged_bytes = :old", ExpressionAttributeValues={":false": False, ":old": old}))

    @staticmethod
    def _settle_row_op(pk: str, sk: str, old: int, new: int, mark_pass1: bool, delete_row: bool) -> tuple[str, dict]:
        """The row half of a settle: ("Delete" | "Update", its parameters), conditional on ``charged_bytes = :old``."""
        key = {"pk": pk, "sk": sk}
        if delete_row:
            return "Delete", {"Key": key, "ConditionExpression": "charged_bytes = :old",
                              "ExpressionAttributeValues": {":old": old}}
        expr, values = "SET charged_bytes = :new", {":new": new, ":old": old}
        if mark_pass1:
            expr, values[":t"] = expr + ", pass1_done = :t REMOVE sweep_retry_at", True
        return "Update", {"Key": key, "UpdateExpression": expr, "ConditionExpression": "charged_bytes = :old",
                          "ExpressionAttributeValues": values}

    @staticmethod
    def _settle_counter_op(pk: str, shape: str, delta: int) -> dict:
        """The counter half of a settle, always conditional. A: ADD (``delta > 0``) on an existing tenant
        row. B: subtract ``|delta|`` while the counter is at least that. C: clamp to 0 while the tenant row
        exists and the counter is below ``|delta|`` (or absent). B and C are exact complements while the
        tenant row exists: today's adjust_storage_bytes clamp, each step a whole transaction."""
        key = {"pk": pk, "sk": sk_tenant()}
        if shape == "A":
            return {"Key": key, "UpdateExpression": "ADD storage_used_bytes :d",
                    "ConditionExpression": "attribute_exists(pk)", "ExpressionAttributeValues": {":d": delta}}
        if shape == "B":
            return {"Key": key, "UpdateExpression": "SET storage_used_bytes = storage_used_bytes - :abs",
                    "ConditionExpression": "storage_used_bytes >= :abs", "ExpressionAttributeValues": {":abs": -delta}}
        return {"Key": key, "UpdateExpression": "SET storage_used_bytes = :zero",
                "ConditionExpression": "attribute_exists(pk) AND (attribute_not_exists(storage_used_bytes) "
                                       "OR storage_used_bytes < :abs)",
                "ExpressionAttributeValues": {":zero": 0, ":abs": -delta}}

    def _settle_with_counter(self, tenant_slug: str, pk: str, sk: str, old: int, new: int,
                             mark_pass1: bool, delete_row: bool) -> str:
        """JIN-330: TransactWriteItems [row, tenant counter] (see ``settle_upload_reservation``).

        Shapes: A for a charge-back; B then C (clamp) for a release. A cancellation is classified by
        ``classify_settle_cancellation``: row condition failed -> LOST; counter condition failed -> the
        other shape (B <-> C), or the tenant check after A, or after B and C both failed with no commit in
        between; a conflict -> the same shape again with a fresh token after a jittered backoff; anything
        else raises. Tenant check: one strongly consistent read; gone -> the plain single-item row write
        (today's semantics: the counter is never created) -> TENANT_GONE_CLAIMED, or LOST if it loses its
        condition. ``TransactionInProgressException`` (botocore already retries it) is retried with the
        **same** token; if the budget runs out on it the outcome is unknown: AmbiguousWriteError.

        One budget of ``self.settle_attempts`` writes per call covers every retry (no nested
        ``retry_on_conflict``); when it is spent: StorageBusyError, nothing written. Each logical attempt
        sends a fresh ``ClientRequestToken`` (botocore's own retries of it reuse it). Tokens are not
        load-bearing: a replay of a committed transaction fails the row condition, reads as LOST, and the
        caller's re-read finds the new charge (or no row). No ``ReturnValuesOnConditionCheckFailure``."""
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        name, delta = self.table.name, new - old
        row_kind, row_op = self._settle_row_op(pk, sk, old, new, mark_pass1, delete_row)
        shape = "A" if delta > 0 else "B"
        failed: set[str] = set()   # counter shapes whose condition failed since the last tenant check
        token: str | None = None
        backoffs = 0
        in_progress = False
        for attempt in range(self.settle_attempts):
            last = attempt == self.settle_attempts - 1   # no backoff after the last attempt (as retry_on_conflict)
            if shape == "plain":   # the tenant is gone: today's single-item claim / delete, one attempt
                write = self.table.delete_item if row_kind == "Delete" else self.table.update_item
                try:
                    write(**row_op)
                except ClientError as e:
                    if _error_code(e) == "ConditionalCheckFailedException":
                        return LOST
                    if _error_code(e) != "TransactionConflictException":
                        raise
                    if not last:
                        _sleep(_conflict_backoff(backoffs))
                    backoffs += 1
                    continue
                return TENANT_GONE_CLAIMED
            token = token or str(uuid.uuid4())
            items = [{row_kind: {"TableName": name, **row_op}},
                     {"Update": {"TableName": name, **self._settle_counter_op(pk, shape, delta)}}]
            try:
                self.table.meta.client.transact_write_items(TransactItems=items, ClientRequestToken=token)
                return CLAIMED
            except ClientError as e:
                code = _error_code(e)
                in_progress = code == "TransactionInProgressException"
                if in_progress:   # the same transaction is still running: ask again with the same token
                    if not last:
                        _sleep(_conflict_backoff(backoffs))
                    backoffs += 1
                    continue
                if code == "TransactionConflictException":
                    kind = SETTLE_CONFLICT
                elif code == "TransactionCanceledException":
                    kind = classify_settle_cancellation(_cancellation_codes(e))
                else:
                    kind = None   # e.g. IdempotentParameterMismatchException: a bug
                if kind is None:
                    raise
                token = None      # this transaction is settled (cancelled): the next attempt is a new one
                if kind == LOST:
                    return LOST
                if kind == SETTLE_CONFLICT:
                    if not last:
                        _sleep(_conflict_backoff(backoffs))
                    backoffs += 1
                    continue
                failed.add(shape)
                if shape == "A" or failed >= {"B", "C"}:
                    failed.clear()
                    if self.get_tenant(tenant_slug, consistent=True) is None:
                        shape = "plain"
                        continue
                if shape != "A":
                    shape = "C" if shape == "B" else "B"
        if in_progress:
            raise AmbiguousWriteError(f"settle of {sk} still in progress after {self.settle_attempts} attempts")
        raise StorageBusyError("storage settle kept conflicting")

    def _set_lease(self, pk: str, sk: str, now: int, until: int, token: str,
                   attrs: tuple[str, str] = _DELETE_LEASE) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        until_attr, token_attr = attrs  # module constants, never request input
        return self._conditional(lambda: self.table.update_item(
            Key={"pk": pk, "sk": sk}, UpdateExpression=f"SET {until_attr} = :until, {token_attr} = :tok",
            ConditionExpression=f"attribute_exists(pk) AND (attribute_not_exists({until_attr}) OR {until_attr} <= :now)",
            ExpressionAttributeValues={":until": until, ":tok": token, ":now": now}))

    def _clear_lease(self, pk: str, sk: str, token: str, attrs: tuple[str, str] = _DELETE_LEASE) -> None:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        until_attr, token_attr = attrs
        self._conditional(lambda: self.table.update_item(
            Key={"pk": pk, "sk": sk}, UpdateExpression=f"REMOVE {until_attr}, {token_attr}",
            ConditionExpression=f"{token_attr} = :tok", ExpressionAttributeValues={":tok": token}))

    def _try_publish_lease(self, pk: str, site_id: str, now: int, until: int, token: str) -> str:
        """JIN-520: TransactWriteItems [(a) SITE_META# ConditionCheck, (b) SITE# ConditionCheck, (c) lease
        item Put], classified by ``classify_publish_lease_cancellation``. A TransactionConflict (upload-url
        holds SITE_META# in its reserve transaction) is retried with a fresh ClientRequestToken per attempt,
        as the reserve does (StorageBusyError when it persists)."""
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        name, values = self.table.name, {":now": int(now)}
        no_live_lease = "attribute_not_exists(publishing_until) OR publishing_until <= :now"
        items = [
            # JIN-520 compat: remove after one release. (a) and (b) read JIN-507's on-row lease, still
            # written by the previous release mid-deploy; afterwards (a) is attribute_exists(pk) only and
            # (b) goes.
            {"ConditionCheck": {"TableName": name, "Key": {"pk": pk, "sk": sk_site_meta(site_id)},
                                "ConditionExpression": f"attribute_exists(pk) AND ({no_live_lease})",
                                "ExpressionAttributeValues": values}},
            {"ConditionCheck": {"TableName": name, "Key": {"pk": pk, "sk": sk_site(site_id)},
                                "ConditionExpression": no_live_lease, "ExpressionAttributeValues": values}},
            {"Put": {"TableName": name, "Item": self._publish_lease_item(pk, site_id, until, token),
                     "ConditionExpression": "attribute_not_exists(pk) OR publishing_until <= :now",
                     "ExpressionAttributeValues": values}},
        ]

        def attempt() -> str:
            try:
                self.table.meta.client.transact_write_items(TransactItems=items, ClientRequestToken=str(uuid.uuid4()))
            except ClientError as e:
                if _error_code(e) != "TransactionCanceledException":
                    raise
                outcome = classify_publish_lease_cancellation(_cancellation_codes(e))
                if outcome in (None, "conflict"):
                    raise  # "conflict": retry_on_conflict retries it
                return outcome
            return LEASED
        return retry_on_conflict(attempt)

    def _delete_publish_lease_if(self, pk: str, sk: str, token: str) -> None:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        self._conditional(lambda: self.table.delete_item(
            Key={"pk": pk, "sk": sk}, ConditionExpression="publish_token = :tok",
            ExpressionAttributeValues={":tok": token}))

    def reserve_upload(self, tenant_slug: str, site_id: str, s3_key: str, n: int, quota: int,
                       expires_at: int, created_at: str, now_epoch: int) -> str:
        """JIN-297: one transaction: counter ADD under the quota + the reservation row Put + a check that
        the site row exists with no active delete lease. Returns RESERVED, QUOTA_EXCEEDED, KEY_TAKEN or
        SITE_UNAVAILABLE (classify_reserve_cancellation); a TransactionConflict is retried
        (StorageBusyError when it persists); any other failure raises."""
        pk, name = pk_tenant(tenant_slug), self.table.name
        row = self._reservation_row(tenant_slug, site_id, s3_key, n, expires_at, created_at)
        items = [
            {"Update": {"TableName": name, "Key": {"pk": pk, "sk": sk_tenant()},
                        "UpdateExpression": "ADD storage_used_bytes :n",
                        "ConditionExpression": "attribute_exists(pk) AND (attribute_not_exists(storage_used_bytes) "
                                               "OR storage_used_bytes <= :max)",
                        "ExpressionAttributeValues": {":n": int(n), ":max": int(quota) - int(n)}}},
            {"Put": {"TableName": name, "Item": row, "ConditionExpression": "attribute_not_exists(pk)"}},
            {"ConditionCheck": {"TableName": name, "Key": {"pk": pk, "sk": sk_site_meta(site_id)},
                                "ConditionExpression": "attribute_exists(pk) AND (attribute_not_exists(deleting_until) "
                                                       "OR deleting_until <= :now)",
                                "ExpressionAttributeValues": {":now": int(now_epoch)}}},
        ]
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"

        def attempt() -> str:
            # JIN-311: a fresh token per attempt; botocore's own retries of this call reuse it, so a retry
            # after a lost response is idempotent (success) instead of KEY_TAKEN on our own row.
            try:
                self.table.meta.client.transact_write_items(TransactItems=items, ClientRequestToken=str(uuid.uuid4()))
            except ClientError as e:
                if _error_code(e) != "TransactionCanceledException":
                    raise
                outcome = classify_reserve_cancellation(_cancellation_codes(e))
                if outcome in (None, "conflict"):
                    raise  # "conflict": retry_on_conflict retries it
                return outcome
            return RESERVED
        return retry_on_conflict(attempt)

    def _adopt_row(self, row: dict, site_id: str, now: int) -> str:
        """JIN-313: TransactWriteItems [row Put, SITE_META# ConditionCheck], retried on a conflict with a
        fresh ClientRequestToken per attempt (StorageBusyError when it persists)."""
        pk, name = row["pk"], self.table.name
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        items = [
            {"Put": {"TableName": name, "Item": row, "ConditionExpression": "attribute_not_exists(pk)"}},
            {"ConditionCheck": {"TableName": name, "Key": {"pk": pk, "sk": sk_site_meta(site_id)},
                                "ConditionExpression": "attribute_exists(pk) AND (attribute_not_exists(deleting_until) "
                                                       "OR deleting_until <= :now)",
                                "ExpressionAttributeValues": {":now": int(now)}}},
        ]

        def attempt() -> str:
            try:
                self.table.meta.client.transact_write_items(TransactItems=items, ClientRequestToken=str(uuid.uuid4()))
            except ClientError as e:
                if _error_code(e) != "TransactionCanceledException":
                    raise
                outcome = classify_adopt_cancellation(_cancellation_codes(e))
                if outcome in (None, "conflict"):
                    raise  # "conflict": retry_on_conflict retries it
                return outcome
            return ADOPTED
        return retry_on_conflict(attempt)

    def _update_site_rows(self, pk: str, site_id: str, updates: dict) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        update = {
            "TableName": self.table.name,
            "UpdateExpression": "SET " + ", ".join(f"#k{i} = :v{i}" for i in range(len(updates))),
            "ConditionExpression": "attribute_exists(pk)",
            "ExpressionAttributeNames": {f"#k{i}": k for i, k in enumerate(updates)},
            "ExpressionAttributeValues": {f":v{i}": v for i, v in enumerate(updates.values())},
        }
        items = [{"Update": {**update, "Key": {"pk": pk, "sk": sk}}} for sk in (sk_site_meta(site_id), sk_site(site_id))]

        def attempt() -> bool:
            try:
                self.table.meta.client.transact_write_items(TransactItems=items)
            except ClientError as e:
                reasons = e.response.get("CancellationReasons") or []
                if any(r.get("Code") == "ConditionalCheckFailed" for r in reasons):
                    return False
                raise  # a TransactionConflict (upload-url's reserve holds SITE_META#): retried
            return True
        return retry_on_conflict(attempt)

    def _touch_site_rows(self, pk: str, site_id: str, now: str, threshold: str) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        update = {
            "TableName": self.table.name,
            "UpdateExpression": "SET updated_at = :now",
            "ConditionExpression": "attribute_exists(pk) AND "
                                   "(attribute_not_exists(updated_at) OR updated_at < :threshold)",
            "ExpressionAttributeValues": {":now": now, ":threshold": threshold},
        }

        def attempt() -> bool:
            try:
                self.table.meta.client.transact_write_items(TransactItems=[
                    {"Update": {**update, "Key": {"pk": pk, "sk": sk}}} for sk in (sk_site_meta(site_id), sk_site(site_id))
                ])
            except ClientError as e:
                reasons = e.response.get("CancellationReasons") or []
                if any(r.get("Code") == "ConditionalCheckFailed" for r in reasons):
                    return False
                raise  # JIN-485: a TransactionConflict (upload-url's reserve holds SITE_META#): retried
            return True
        return retry_on_conflict(attempt)

    def update_tenant(self, tenant_slug: str, updates: dict) -> dict:
        updates = {k: v for k, v in updates.items() if k not in _KEY_ATTRS}
        if not updates:
            tenant = self.get_tenant(tenant_slug)
            if tenant is None:
                raise KeyError(tenant_slug)
            return tenant
        updates.update(entity_keys_tenant(tenant_slug))  # self-heal byEntity index on every update
        names = {f"#k{i}": k for i, k in enumerate(updates)}
        values = {f":v{i}": v for i, v in enumerate(updates.values())}
        try:  # JIN-311: upload-url holds the tenant row in its reserve transaction, so retry a conflict
            resp = retry_on_conflict(lambda: self.table.update_item(
                Key={"pk": pk_tenant(tenant_slug), "sk": sk_tenant()},
                UpdateExpression="SET " + ", ".join(f"#k{i} = :v{i}" for i in range(len(updates))),
                ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ReturnValues="ALL_NEW",
            ))
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise KeyError(tenant_slug) from e
            raise
        return {**_strip(resp["Attributes"]), "slug": tenant_slug}

    def adjust_storage_bytes(self, tenant_slug: str, delta_bytes: int) -> int:
        """Add ``delta_bytes`` (either sign) to the counter; a decrement clamps at 0. Never creates the
        tenant row (JIN-288 for releases, JIN-297 for charge-backs): 0 if the tenant is gone. Retries a
        TransactionConflict (StorageBusyError when it persists)."""
        key = {"pk": pk_tenant(tenant_slug), "sk": sk_tenant()}
        delta = int(delta_bytes)
        result: dict = {}

        def update(**kw) -> bool:
            def write():
                result["resp"] = self.table.update_item(Key=key, **kw)
            return self._conditional(write)

        if delta >= 0:
            if update(UpdateExpression="ADD storage_used_bytes :delta", ConditionExpression="attribute_exists(pk)",
                      ExpressionAttributeValues={":delta": delta}, ReturnValues="UPDATED_NEW"):
                return int(result["resp"]["Attributes"]["storage_used_bytes"])
            return 0  # the tenant is gone
        for _ in range(CONFLICT_ATTEMPTS):
            if update(UpdateExpression="SET storage_used_bytes = storage_used_bytes - :abs_delta",
                      ConditionExpression="storage_used_bytes >= :abs_delta",
                      ExpressionAttributeValues={":abs_delta": -delta}, ReturnValues="UPDATED_NEW"):
                return int(result["resp"]["Attributes"]["storage_used_bytes"])
            # Clamp at 0, only while the counter is still below the decrement (JIN-311: a concurrent ADD
            # in between is never overwritten; the decrement is retried instead). Conditional on the row
            # so a release for a deleted tenant never upserts a phantom tenant row (JIN-288).
            if update(UpdateExpression="SET storage_used_bytes = :zero",
                      ConditionExpression="attribute_exists(pk) AND (attribute_not_exists(storage_used_bytes) "
                                          "OR storage_used_bytes < :abs_delta)",
                      ExpressionAttributeValues={":zero": 0, ":abs_delta": -delta}):
                return 0
            if self.get_tenant(tenant_slug, consistent=True) is None:
                return 0  # the tenant is gone
        logger.warning("storage release kept racing tenant=%s delta=%s; not applied", tenant_slug, delta)
        return 0  # over-count (the safe direction); reconcile corrects it

    def set_storage_bytes_if(self, tenant_slug: str, expected: int | None, new: int) -> bool:
        """JIN-288: SET storage_used_bytes = ``new`` only if the tenant row exists and its counter
        still equals ``expected`` (``None``: the attribute is absent). False (nothing written) if
        the counter moved or the tenant is gone."""
        if expected is None:
            cond, values = "attribute_exists(pk) AND attribute_not_exists(storage_used_bytes)", {":new": int(new)}
        else:
            cond, values = "attribute_exists(pk) AND storage_used_bytes = :expected", {":new": int(new), ":expected": int(expected)}
        return self._conditional(lambda: self.table.update_item(
            Key={"pk": pk_tenant(tenant_slug), "sk": sk_tenant()}, UpdateExpression="SET storage_used_bytes = :new",
            ConditionExpression=cond, ExpressionAttributeValues=values))

    def resolve_site_slug(self, site_slug: str) -> dict | None:
        slug = (site_slug or "").strip().lower()
        if not slug:
            return None
        for item in self._query(**query_by_site_slug(slug)):
            pk, gsk = item.get("pk", ""), item.get("gsi4sk", "")
            if pk.startswith("TENANT#") and is_site_slug_entry(item):
                return {"tenant_slug": pk[len("TENANT#"):], "site_id": gsk[len("SITE#"):]}
        return None


    def domain_owner(self, domain: str) -> str | None:
        """Global custom-domain uniqueness via the byDomain GSI. Returns the owning tenant.

        SEC-05: only a row whose DNS ownership is proven (or ACTIVE, pre-proof) owns the
        domain, so an unverified claim can't squat it."""
        resp = self.table.query(IndexName="byDomain", KeyConditionExpression=Key("gsi2pk").eq(gsi2pk_domain(domain)))
        for item in resp.get("Items", []):
            if is_domain_owner_row(item):
                return item["pk"][len("TENANT#"):]
        return None

    def delete_tenant_cascade(self, tenant_slug: str) -> None:
        """Delete every row in the TENANT#{slug} partition (superadmin tenant delete)."""
        rows = self._query(KeyConditionExpression=Key("pk").eq(pk_tenant(tenant_slug)))
        with self.table.batch_writer() as batch:
            for row in rows:
                batch.delete_item(Key={"pk": row["pk"], "sk": row["sk"]})


class InMemoryTenantStore(_StoreBase):
    """Zero-AWS store for tests. Same key layout as DynamoDB, held in a dict."""

    def __init__(self):
        self.items: dict[tuple[str, str], dict] = {}

    def _get(self, pk: str, sk: str, consistent: bool = False) -> dict | None:
        item = self.items.get((pk, sk))
        return dict(item) if item else None

    def _put(self, item: dict) -> None:
        self.items[(item["pk"], item["sk"])] = dict(item)

    def _delete(self, pk: str, sk: str) -> dict | None:
        return self.items.pop((pk, sk), None)

    def _put_if_absent(self, item: dict) -> bool:
        assert item["pk"].startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        if (item["pk"], item["sk"]) in self.items:
            return False
        self._put(item)
        return True

    def _put_if_updated_at(self, item: dict, expected: str) -> bool:
        assert item["pk"].startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        current = self.items.get((item["pk"], item["sk"]))
        if current is None or current.get("updated_at") != expected:
            return False
        self._put(item)
        return True

    def _query_prefix(self, pk: str, sk_prefix: str, consistent: bool = False) -> list[dict]:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        return [dict(v) for (p, s), v in sorted(self.items.items()) if p == pk and s.startswith(sk_prefix)]

    def _query_due_reservations(self, pk: str, cutoffs: dict, limit: int, max_pages: int,
                                page_size: int | None) -> list[dict]:
        """Same semantics as the DynamoDB filter, projection and page cap (pages of ``page_size`` rows)."""
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        rows = self._query_prefix(pk, UPLOADRES_PREFIX)
        size = int(page_size) if page_size else max(len(rows), 1)
        fields = [f.strip() for f in DUE_RESERVATION_PROJECTION.split(",")]

        def due(r: dict) -> bool:
            exp, retry = int(r["expires_at"]), r.get("sweep_retry_at")
            p1_open = "pass1_done" not in r or r["pass1_done"] is False
            return ((exp < cutoffs[":p2"] or (exp < cutoffs[":p1"] and p1_open))
                    and (retry is None or int(retry) <= cutoffs[":now"]))

        items: list[dict] = []
        for page in range(max_pages):
            chunk = rows[page * size:(page + 1) * size]
            items.extend({f: r[f] for f in fields if f in r} for r in chunk if due(r))
            if len(items) >= limit or (page + 1) * size >= len(rows):
                break
        return items

    def _query_entity(self, entity: str) -> list[dict]:
        rows = [dict(v) for v in self.items.values() if v.get("gsi3pk") == entity]
        return sorted(rows, key=lambda r: r.get("gsi3sk", ""))

    def _query_user(self, sub: str) -> list[dict]:
        rows = [dict(v) for v in self.items.values() if v.get("gsi1pk") == gsi1pk_user(sub)]
        return sorted(rows, key=lambda r: r.get("gsi1sk", ""))

    def _remove_attr_if_equals(self, pk: str, sk: str, attr: str, expected: Any) -> None:
        row = self.items.get((pk, sk))
        if row is not None and row.get(attr) == expected:
            row.pop(attr)

    def _transact(self, puts: list[dict], deletes: list[tuple[str, str]]) -> None:
        assert all(k[0].startswith("TENANT#") for k in [*((r["pk"], r["sk"]) for r in puts), *deletes])
        if len(puts) + len(deletes) > 100:
            raise ValueError("Too many changes in one request (DynamoDB transaction limit is 100 rows).")
        for pk, sk in deletes:
            self.items.pop((pk, sk), None)
        for row in puts:
            self._put(row)

    def _scan_unindexed_entity_rows(self) -> list[dict]:
        return [
            dict(v) for (p, s), v in sorted(self.items.items())
            if p.startswith("TENANT#") and (s == sk_tenant() or s.startswith("DOMAIN#")) and "gsi3pk" not in v
        ]

    def _set_attrs_if_exists(self, pk: str, sk: str, attrs: dict) -> None:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        if (pk, sk) in self.items:
            self.items[(pk, sk)].update(attrs)

    def _update_site_rows(self, pk: str, site_id: str, updates: dict) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        rows = [self.items.get((pk, sk)) for sk in (sk_site_meta(site_id), sk_site(site_id))]
        if any(r is None for r in rows):
            return False
        for row in rows:
            row.update(updates)
        return True

    def _touch_site_rows(self, pk: str, site_id: str, now: str, threshold: str) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        rows = [self.items.get((pk, sk)) for sk in (sk_site_meta(site_id), sk_site(site_id))]
        # Check both rows before mutating either, as the DynamoDB transaction does.
        if any(r is None or ("updated_at" in r and not r["updated_at"] < threshold) for r in rows):
            return False
        for row in rows:
            row["updated_at"] = now
        return True

    def update_tenant(self, tenant_slug: str, updates: dict) -> dict:
        item = self.items.get((pk_tenant(tenant_slug), sk_tenant()))
        if item is None:
            raise KeyError(tenant_slug)
        updates = {k: v for k, v in updates.items() if k not in _KEY_ATTRS}
        if updates:
            item.update({**updates, **entity_keys_tenant(tenant_slug)})  # mirror DynamoDB self-heal
        return {**_strip(item), "slug": tenant_slug}

    def adjust_storage_bytes(self, tenant_slug: str, delta_bytes: int) -> int:
        item = self.items.get((pk_tenant(tenant_slug), sk_tenant()))
        if item is None:
            return 0  # conditional on the row either way: never creates one (JIN-288, JIN-297)
        item["storage_used_bytes"] = max(int(item.get("storage_used_bytes") or 0) + int(delta_bytes), 0)
        return item["storage_used_bytes"]

    def _delete_if_exists(self, pk: str, sk: str) -> dict | None:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        return self.items.pop((pk, sk), None)

    def _charged_is(self, pk: str, sk: str, old: int) -> dict | None:
        row = self.items.get((pk, sk))
        return row if row is not None and "charged_bytes" in row and int(row["charged_bytes"]) == old else None

    def _claim_charge(self, pk: str, sk: str, old: int, new: int, mark_pass1: bool) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        row = self._charged_is(pk, sk, old)
        if row is None:
            return False
        row["charged_bytes"] = new
        if mark_pass1:
            row["pass1_done"] = True
            row.pop("sweep_retry_at", None)
        return True

    def _delete_charge_if(self, pk: str, sk: str, old: int) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        if self._charged_is(pk, sk, old) is None:
            return False
        del self.items[(pk, sk)]
        return True

    def _reset_pass1(self, pk: str, sk: str, old: int) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        row = self._charged_is(pk, sk, old)
        if row is None:
            return False
        row["pass1_done"] = False
        row.pop("sweep_retry_at", None)
        return True

    def _settle_with_counter(self, tenant_slug: str, pk: str, sk: str, old: int, new: int,
                             mark_pass1: bool, delete_row: bool) -> str:
        """Same semantics as the DynamoDB transaction, atomically: LOST unless ``charged_bytes == old``; a
        gone tenant gets the plain row write (TENANT_GONE_CLAIMED, no counter created); otherwise the row
        change and the counter change by ``new - old``, a release clamped at 0."""
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        if self._charged_is(pk, sk, old) is None:
            return LOST
        tenant = self.items.get((pk, sk_tenant()))
        if delete_row:
            self._delete_charge_if(pk, sk, old)
        else:
            self._claim_charge(pk, sk, old, new, mark_pass1)
        if tenant is None:
            return TENANT_GONE_CLAIMED
        tenant["storage_used_bytes"] = max(int(tenant.get("storage_used_bytes") or 0) + (new - old), 0)
        return CLAIMED

    def _set_lease(self, pk: str, sk: str, now: int, until: int, token: str,
                   attrs: tuple[str, str] = _DELETE_LEASE) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        until_attr, token_attr = attrs
        row = self.items.get((pk, sk))
        if row is None or int(row.get(until_attr) or 0) > now:
            return False
        row.update({until_attr: until, token_attr: token})
        return True

    def _clear_lease(self, pk: str, sk: str, token: str, attrs: tuple[str, str] = _DELETE_LEASE) -> None:
        until_attr, token_attr = attrs
        row = self.items.get((pk, sk))
        if row is not None and row.get(token_attr) == token:
            row.pop(until_attr, None)
            row.pop(token_attr, None)

    def _try_publish_lease(self, pk: str, site_id: str, now: int, until: int, token: str) -> str:
        """Same checks and outcomes as the DynamoDB transaction, atomically."""
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"

        def live(row: dict | None) -> bool:
            return row is not None and int(row.get("publishing_until") or 0) > now
        meta, legacy = self.items.get((pk, sk_site_meta(site_id))), self.items.get((pk, sk_site(site_id)))
        if meta is None or live(meta):  # JIN-520 compat: remove after one release (the live(meta) half)
            return _SITE_CHECK
        if live(legacy):  # JIN-520 compat: remove after one release
            return LEASE_HELD
        if live(self.items.get((pk, sk_site_publish_lease(site_id)))):
            return LEASE_HELD
        self._put(self._publish_lease_item(pk, site_id, until, token))
        return LEASED

    def _delete_publish_lease_if(self, pk: str, sk: str, token: str) -> None:
        row = self.items.get((pk, sk))
        if row is not None and row.get("publish_token") == token:
            del self.items[(pk, sk)]

    def reserve_upload(self, tenant_slug: str, site_id: str, s3_key: str, n: int, quota: int,
                       expires_at: int, created_at: str, now_epoch: int) -> str:
        pk = pk_tenant(tenant_slug)
        tenant = self.items.get((pk, sk_tenant()))
        if tenant is None or int(tenant.get("storage_used_bytes") or 0) + int(n) > int(quota):
            return QUOTA_EXCEEDED
        site = self.items.get((pk, sk_site_meta(site_id)))
        if site is None or int(site.get("deleting_until") or 0) > int(now_epoch):
            return SITE_UNAVAILABLE
        row = self._reservation_row(tenant_slug, site_id, s3_key, n, expires_at, created_at)
        if (pk, row["sk"]) in self.items:
            return KEY_TAKEN
        tenant["storage_used_bytes"] = int(tenant.get("storage_used_bytes") or 0) + int(n)
        self._put(row)
        return RESERVED

    def _adopt_row(self, row: dict, site_id: str, now: int) -> str:
        pk = row["pk"]
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        site = self.items.get((pk, sk_site_meta(site_id)))
        if site is None or int(site.get("deleting_until") or 0) > now:
            return SITE_UNAVAILABLE
        if (pk, row["sk"]) in self.items:
            return KEY_TAKEN
        self._put(row)
        return ADOPTED

    def set_storage_bytes_if(self, tenant_slug: str, expected: int | None, new: int) -> bool:
        item = self.items.get((pk_tenant(tenant_slug), sk_tenant()))
        if item is None:
            return False
        current = item.get("storage_used_bytes")
        if (current is None) != (expected is None) or (expected is not None and int(current) != int(expected)):
            return False
        item["storage_used_bytes"] = int(new)
        return True

    def resolve_site_slug(self, site_slug: str) -> dict | None:
        slug = (site_slug or "").strip().lower()
        if not slug:
            return None
        for (pk, _), item in sorted(self.items.items()):
            if item.get("gsi4pk") == gsi4pk_slug(slug) and str(item.get("gsi4sk", "")).startswith("SITE#"):
                return {"tenant_slug": pk[len("TENANT#"):], "site_id": item["gsi4sk"][len("SITE#"):]}
        return None

    def domain_owner(self, domain: str) -> str | None:
        for (pk, _), item in sorted(self.items.items()):
            if item.get("gsi2pk") == gsi2pk_domain(domain) and is_domain_owner_row(item):
                return pk[len("TENANT#"):]
        return None

    def delete_tenant_cascade(self, tenant_slug: str) -> None:
        for key in [k for k in self.items if k[0] == pk_tenant(tenant_slug)]:
            del self.items[key]
