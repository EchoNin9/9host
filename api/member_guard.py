"""
JIN-269: membership-change guard shared by the platform users endpoint and the per-tenant users API.

A change is a *transition*: only a change that takes a tenant from "has an admin" to "has no admin",
or that removes the tenant's owner, is flagged. Tenants that already have no admin stay editable.
Superadmins can override after confirming (``allow_no_admin``).
"""

from __future__ import annotations

OVERRIDE_HINT = "Confirm to save anyway."


def guard_violations(store, sub: str, changes: dict[str, str | None]) -> list[dict]:
    """``changes`` maps tenant_slug -> new role (``None`` = removed). Returns one entry per tenant
    where the change would remove its last admin or its owner: {"tenant_slug", "reason"}."""
    out = []
    for slug, new_role in sorted(changes.items()):
        current = store.get_member_role(slug, sub)
        if current is None:
            continue
        tenant = store.get_tenant(slug) or {}
        if new_role is None and tenant.get("owner_sub") == sub:
            out.append({"tenant_slug": slug, "reason": "owner"})
            continue
        if current == "admin" and (new_role or "").lower() != "admin":
            others = [
                m for m in store.list_cognito_members(slug)
                if m.get("sub") != sub and (m.get("role") or "").lower() == "admin"
            ]
            if not others:
                out.append({"tenant_slug": slug, "reason": "last_admin"})
    return out


def violation_message(violations: list[dict]) -> str:
    parts = []
    for v in violations:
        what = "is the tenant owner" if v["reason"] == "owner" else "is its only admin"
        parts.append(f"{v['tenant_slug']} ({what})")
    return "This change would leave tenants without an admin or owner: " + ", ".join(parts) + ". " + OVERRIDE_HINT


def conflict_body(violations: list[dict]) -> dict:
    return {"error": violation_message(violations), "code": "admin_guard", "tenants": violations}
