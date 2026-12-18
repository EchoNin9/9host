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
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta
from typing import Any, Protocol

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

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
_KEY_ATTRS = frozenset(
    {"pk", "sk", "gsi1pk", "gsi1sk", "gsi2pk", "gsi2sk", "gsi3pk", "gsi3sk", "gsi4pk", "gsi4sk"}
)


class StaleWriteError(Exception):
    """A conditional content write found the row changed (or gone) since the caller read it."""


class TenantStore(Protocol):
    # Tenant metadata & storage quota
    def get_tenant(self, tenant_slug: str) -> dict | None: ...
    def update_tenant(self, tenant_slug: str, updates: dict) -> dict: ...
    def adjust_storage_bytes(self, tenant_slug: str, delta_bytes: int) -> int: ...
    def set_storage_bytes_if(self, tenant_slug: str, expected: int | None, new: int) -> bool: ...
    def reserve_storage_bytes(self, tenant_slug: str, n: int, quota: int) -> bool: ...

    # Sites (fixes Bug #3: never scans PAGE/POST/EVENT/MEDIA items)
    def list_sites(self, tenant_slug: str) -> list[dict]: ...
    def get_site(self, tenant_slug: str, site_id: str) -> dict | None: ...
    def put_site(self, tenant_slug: str, site: dict) -> dict: ...
    def update_site(self, tenant_slug: str, site_id: str, updates: dict) -> dict: ...
    def touch_site(self, tenant_slug: str, site_id: str, now: str, min_interval_s: int = 60) -> bool: ...
    def mark_site_meta_migrated(self, tenant_slug: str) -> None: ...
    def delete_site_cascade(self, tenant_slug: str, site_id: str) -> None: ...
    def resolve_site_slug(self, site_slug: str) -> dict | None: ...

    # Content (PAGE, POST, EVENT, MEDIA)
    def list_content(self, tenant_slug: str, site_id: str, content_type: str, status: str | None = None) -> list[dict]: ...
    def get_content(self, tenant_slug: str, site_id: str, content_type: str, item_id: str) -> dict | None: ...
    def put_content(self, tenant_slug: str, site_id: str, content_type: str, item: dict,
                    expected_updated_at: str | None = None) -> dict: ...
    def delete_content(self, tenant_slug: str, site_id: str, content_type: str, item_id: str) -> dict | None: ...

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
    bySiteSlug GSI attrs so the GSI keeps exactly one entry per site during the migration."""
    body = {**_strip(site), "id": site_id, "entity_type": "SITE"}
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

    def _query_prefix(self, pk: str, sk_prefix: str) -> list[dict]:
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
                    meta = {**legacy, "id": site_id, "entity_type": "SITE", "sk": sk_site_meta(site_id)}
                    for gsi in ("gsi4pk", "gsi4sk"):
                        meta.pop(gsi, None)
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
        self._put(meta)
        self._put(legacy)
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

    def mark_site_meta_migrated(self, tenant_slug: str) -> None:
        """Write the MIGRATION#SITE_META marker (new tenants have no legacy SITE# rows)."""
        self._put({"pk": pk_tenant(tenant_slug), "sk": SITE_META_MIGRATION_SK})

    def delete_site_cascade(self, tenant_slug: str, site_id: str) -> None:
        pk = pk_tenant(tenant_slug)
        for row in self._query_prefix(pk, f"SITE#{site_id}#"):
            self._delete(pk, row["sk"])
        self._delete(pk, sk_site(site_id))
        self._delete(pk, sk_site_meta(site_id))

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

    def put_deleted_user(self, sub: str, record: dict) -> None:
        self._put({**record, "pk": pk_tenant(PLATFORM_TENANT), "sk": f"DELETED_USER#{sub}", "sub": sub})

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

    def __init__(self, table=None):
        if table is None:
            table = boto3.resource("dynamodb").Table(os.environ.get("DYNAMODB_TABLE", "9host-main"))
        self.table = table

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

    def _query_prefix(self, pk: str, sk_prefix: str) -> list[dict]:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        return self._query(KeyConditionExpression=Key("pk").eq(pk) & Key("sk").begins_with(sk_prefix))

    def _query_entity(self, entity: str) -> list[dict]:
        return self._query(IndexName="byEntity", KeyConditionExpression=Key("gsi3pk").eq(entity))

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

    def _update_site_rows(self, pk: str, site_id: str, updates: dict) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        update = {
            "TableName": self.table.name,
            "UpdateExpression": "SET " + ", ".join(f"#k{i} = :v{i}" for i in range(len(updates))),
            "ConditionExpression": "attribute_exists(pk)",
            "ExpressionAttributeNames": {f"#k{i}": k for i, k in enumerate(updates)},
            "ExpressionAttributeValues": {f":v{i}": v for i, v in enumerate(updates.values())},
        }
        try:
            self.table.meta.client.transact_write_items(TransactItems=[
                {"Update": {**update, "Key": {"pk": pk, "sk": sk}}} for sk in (sk_site_meta(site_id), sk_site(site_id))
            ])
        except ClientError as e:
            reasons = e.response.get("CancellationReasons") or []
            if any(r.get("Code") == "ConditionalCheckFailed" for r in reasons):
                return False
            raise
        return True

    def _touch_site_rows(self, pk: str, site_id: str, now: str, threshold: str) -> bool:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        update = {
            "TableName": self.table.name,
            "UpdateExpression": "SET updated_at = :now",
            "ConditionExpression": "attribute_exists(pk) AND "
                                   "(attribute_not_exists(updated_at) OR updated_at < :threshold)",
            "ExpressionAttributeValues": {":now": now, ":threshold": threshold},
        }
        try:
            self.table.meta.client.transact_write_items(TransactItems=[
                {"Update": {**update, "Key": {"pk": pk, "sk": sk}}} for sk in (sk_site_meta(site_id), sk_site(site_id))
            ])
        except ClientError as e:
            reasons = e.response.get("CancellationReasons") or []
            if any(r.get("Code") == "ConditionalCheckFailed" for r in reasons):
                return False
            raise
        return True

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
        try:
            resp = self.table.update_item(
                Key={"pk": pk_tenant(tenant_slug), "sk": sk_tenant()},
                UpdateExpression="SET " + ", ".join(f"#k{i} = :v{i}" for i in range(len(updates))),
                ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ReturnValues="ALL_NEW",
            )
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise KeyError(tenant_slug) from e
            raise
        return {**_strip(resp["Attributes"]), "slug": tenant_slug}

    def reserve_storage_bytes(self, tenant_slug: str, n: int, quota: int) -> bool:
        """SEC-09: atomically add ``n`` to storage_used_bytes unless that would exceed ``quota``."""
        try:
            self.table.update_item(
                Key={"pk": pk_tenant(tenant_slug), "sk": sk_tenant()},
                UpdateExpression="ADD storage_used_bytes :n",
                ConditionExpression="attribute_exists(pk) AND (attribute_not_exists(storage_used_bytes) OR storage_used_bytes <= :max)",
                ExpressionAttributeValues={":n": int(n), ":max": int(quota) - int(n)},
            )
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def adjust_storage_bytes(self, tenant_slug: str, delta_bytes: int) -> int:
        key = {"pk": pk_tenant(tenant_slug), "sk": sk_tenant()}
        delta = int(delta_bytes)
        if delta >= 0:
            resp = self.table.update_item(
                Key=key,
                UpdateExpression="ADD storage_used_bytes :delta",
                ExpressionAttributeValues={":delta": delta},
                ReturnValues="UPDATED_NEW",
            )
            return int(resp["Attributes"]["storage_used_bytes"])
        try:
            resp = self.table.update_item(
                Key=key,
                UpdateExpression="SET storage_used_bytes = storage_used_bytes - :abs_delta",
                ConditionExpression="storage_used_bytes >= :abs_delta",
                ExpressionAttributeValues={":abs_delta": -delta},
                ReturnValues="UPDATED_NEW",
            )
            return int(resp["Attributes"]["storage_used_bytes"])
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
        try:
            # Clamp at 0. Conditional on the row so a release for a deleted tenant (e.g. a site
            # delete racing a tenant delete) never upserts a phantom tenant row (JIN-288).
            self.table.update_item(
                Key=key,
                UpdateExpression="SET storage_used_bytes = :zero",
                ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeValues={":zero": 0},
            )
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
        return 0  # clamped, or the tenant is gone

    def set_storage_bytes_if(self, tenant_slug: str, expected: int | None, new: int) -> bool:
        """JIN-288: SET storage_used_bytes = ``new`` only if the tenant row exists and its counter
        still equals ``expected`` (``None``: the attribute is absent). False (nothing written) if
        the counter moved or the tenant is gone."""
        if expected is None:
            cond, values = "attribute_exists(pk) AND attribute_not_exists(storage_used_bytes)", {":new": int(new)}
        else:
            cond, values = "attribute_exists(pk) AND storage_used_bytes = :expected", {":new": int(new), ":expected": int(expected)}
        try:
            self.table.update_item(
                Key={"pk": pk_tenant(tenant_slug), "sk": sk_tenant()},
                UpdateExpression="SET storage_used_bytes = :new",
                ConditionExpression=cond,
                ExpressionAttributeValues=values,
            )
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        return True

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

    def _query_prefix(self, pk: str, sk_prefix: str) -> list[dict]:
        assert pk.startswith("TENANT#"), "tenant isolation: partition key must start with TENANT#"
        return [dict(v) for (p, s), v in sorted(self.items.items()) if p == pk and s.startswith(sk_prefix)]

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

    def reserve_storage_bytes(self, tenant_slug: str, n: int, quota: int) -> bool:
        item = self.items.get((pk_tenant(tenant_slug), sk_tenant()))
        if not item or int(item.get("storage_used_bytes") or 0) + n > quota:
            return False
        item["storage_used_bytes"] = int(item.get("storage_used_bytes") or 0) + n
        return True

    def adjust_storage_bytes(self, tenant_slug: str, delta_bytes: int) -> int:
        pk, sk = pk_tenant(tenant_slug), sk_tenant()
        delta = int(delta_bytes)
        if delta >= 0:
            item = self.items.setdefault((pk, sk), {"pk": pk, "sk": sk})  # ADD upserts, like DynamoDB
        else:
            item = self.items.get((pk, sk))
            if item is None:
                return 0  # the conditional decrement / clamp never creates a row (JIN-288)
        item["storage_used_bytes"] = max(int(item.get("storage_used_bytes") or 0) + delta, 0)
        return item["storage_used_bytes"]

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
