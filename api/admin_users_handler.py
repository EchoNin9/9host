"""
Superadmin API — global user list and stats (Task 1.48).

GET /api/admin/users — list platform admins, all users across tenants grouped by tenant, orphaned Cognito users,
                        plus (JIN-269) one ``accounts`` entry per Cognito user and the ``site_logins`` list
PUT /api/admin/users/{sub}/memberships — JIN-269: set/remove a Cognito user's tenant memberships atomically
GET /api/admin/stats — platform stats: total_users, total_tenants, etc.
"""

import json
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import unquote

import boto3

from dynamodb_helpers import query_all_users_by_entity
from member_guard import conflict_body, guard_violations
from request_context import RequestContext, respond
from tenant_store import DynamoDBTenantStore

logger = logging.getLogger(__name__)


def _json_response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def _query_all_users(table) -> list[dict]:
    """All USER#/TUSER# items across tenants via GSI byEntity (superadmin bypass; no scan)."""
    params = query_all_users_by_entity()
    resp = table.query(**params)
    items = resp.get("Items", [])
    while "LastEvaluatedKey" in resp:
        resp = table.query(**params, ExclusiveStartKey=resp["LastEvaluatedKey"])
        items.extend(resp.get("Items", []))
    return items


def admin_users_handler(ctx: RequestContext) -> dict:
    """
    GET /api/admin/users — list all users across tenants.
    Returns: { platform_admins: [user, ...], users_by_tenant: { tenant_slug: [user, ...] },
               orphaned: [user, ...] }
    platform_admins are Cognito superadmin-group members; they are never listed as orphaned.
    """
    ctx.require_superadmin()

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    users_by_tenant = {}
    cognito_subs_in_db = set()
    memberships_by_sub: dict[str, list[dict]] = {}
    site_logins: list[dict] = []

    items = _query_all_users(table)

    for item in items:
        pk = item.get("pk", "")
        sk = item.get("sk", "")
        if not pk.startswith("TENANT#"):
            continue

        tenant_slug = pk.replace("TENANT#", "")
        if not tenant_slug:
            continue

        if sk.startswith("TUSER#"):
            username = sk.replace("TUSER#", "")
            user_obj = {
                "type": "tenant_user",
                "username": username,
                "display_name": item.get("display_name", ""),
                "email": None,
                "role": item.get("role", "member"),
            }
            site_logins.append({
                "tenant_slug": tenant_slug, "username": username,
                "display_name": item.get("display_name", ""), "role": item.get("role", "member"),
            })
        elif sk.endswith("#PROFILE"):
            sub = item.get("sub", "")
            cognito_subs_in_db.add(sub)
            memberships_by_sub.setdefault(sub, []).append({**item, "tenant_slug": tenant_slug})
            user_obj = {
                "type": "cognito",
                "sub": sub,
                "email": item.get("email", ""),
                "name": item.get("name", ""),
                "role": item.get("role", "member"),
            }
        else:
            continue

        if tenant_slug not in users_by_tenant:
            users_by_tenant[tenant_slug] = []
        users_by_tenant[tenant_slug].append(user_obj)

    # Platform admins: members of the Cognito ``superadmin`` group (the group RequestContext's
    # ``cognito:groups`` check uses). Listed separately and never treated as orphaned (T-20).
    platform_admins: list[dict] = []
    orphaned: list[dict] = []
    user_pool_id = os.environ.get("USER_POOL_ID", "")
    region = os.environ.get("AWS_REGION", "us-east-1")
    if user_pool_id:
        client = boto3.client("cognito-idp", region_name=region)
        superadmin_subs = _superadmin_users(client, user_pool_id, platform_admins)

        orphan_candidates: list[dict] = []
        try:
            paginator = client.get_paginator("list_users")
            for page in paginator.paginate(UserPoolId=user_pool_id):
                for u in page.get("Users", []):
                    sub, attrs = _cognito_identity(u)
                    if sub and sub not in cognito_subs_in_db:
                        orphan_candidates.append({
                            "type": "cognito",
                            "sub": sub,
                            "username": u.get("Username") or sub,
                            "email": attrs.get("email", ""),
                            "name": attrs.get("name", ""),
                            "role": None,
                        })
        except Exception:  # noqa: BLE001
            pass

        if superadmin_subs is None:
            # ListUsersInGroup unavailable (e.g. IAM not yet granted): fall back to per-candidate
            # group lookups, limited to the (few) users without a tenant profile.
            superadmin_subs = set()
            for cand in orphan_candidates:
                if _user_in_superadmin_group(client, user_pool_id, cand["username"]):
                    superadmin_subs.add(cand["sub"])
                    platform_admins.append(_platform_admin(cand["sub"], cand["email"], cand["name"]))

        for cand in orphan_candidates:
            if cand["sub"] not in superadmin_subs:
                cand.pop("username", None)
                orphaned.append(cand)

        # Flag platform admins who also hold tenant memberships.
        for users in users_by_tenant.values():
            for user in users:
                if user.get("type") == "cognito" and user.get("sub") in superadmin_subs:
                    user["is_superadmin"] = True

    tenant_names = {t["slug"]: t.get("name") or t["slug"] for t in DynamoDBTenantStore(table).list_all_tenants()}
    accounts = _accounts(memberships_by_sub, platform_admins, orphaned, tenant_names)

    return _json_response(200, {
        "platform_admins": platform_admins,
        "users_by_tenant": users_by_tenant,
        "orphaned": orphaned,
        "accounts": accounts,
        "site_logins": sorted(site_logins, key=lambda u: (u["tenant_slug"], u["username"])),
    })


def _display_name(rows: list[dict]) -> str:
    """JIN-269 M6: each membership row carries its own copy of the name; the most recently
    updated non-empty one wins."""
    named = [r for r in rows if (r.get("name") or "").strip()]
    named.sort(key=lambda r: str(r.get("updated_at") or r.get("created_at") or ""), reverse=True)
    return named[0]["name"].strip() if named else ""


def _accounts(memberships_by_sub: dict, platform_admins: list[dict], orphaned: list[dict],
              tenant_names: dict[str, str]) -> list[dict]:
    """One entry per Cognito user: tenant members, platform admins (with or without tenants), orphans."""
    admin_subs = {a["sub"] for a in platform_admins}
    cognito = {u["sub"]: u for u in [*orphaned, *platform_admins]}
    out = []
    for sub in sorted(set(memberships_by_sub) | set(cognito)):
        rows = memberships_by_sub.get(sub, [])
        c = cognito.get(sub, {})
        emails = [r.get("email") for r in rows if r.get("email")]
        memberships = [
            {"tenant_slug": r["tenant_slug"], "tenant_name": tenant_names.get(r["tenant_slug"], r["tenant_slug"]),
             "role": (r.get("role") or "member"), "tenant_exists": r["tenant_slug"] in tenant_names}
            for r in sorted(rows, key=lambda r: r["tenant_slug"])
        ]
        out.append({
            "sub": sub,
            "email": c.get("email") or (emails[0] if emails else ""),
            "name": _display_name(rows) or c.get("name") or "",
            "is_superadmin": sub in admin_subs,
            "memberships": memberships,
            "orphaned": not memberships and sub not in admin_subs,
        })
    return out


# ---------------------------------------------------------------------------
# PUT /api/admin/users/{sub}/memberships (JIN-269)
# ---------------------------------------------------------------------------

MEMBER_ROLES = ("admin", "manager", "member")
_SUB_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,127}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def _cognito_user_by_sub(sub: str) -> dict | None:
    """{"sub", "email", "name"} of the Cognito user with this sub; None if absent/unavailable."""
    pool = os.environ.get("USER_POOL_ID", "")
    if not pool:
        return None
    client = boto3.client("cognito-idp", region_name=os.environ.get("AWS_REGION", "us-east-1"))
    try:
        users = client.list_users(UserPoolId=pool, Filter=f'sub = "{sub}"', Limit=1).get("Users", [])
    except Exception:  # noqa: BLE001 - Cognito unavailable
        return None
    if not users:
        return None
    found, attrs = _cognito_identity(users[0])
    return {"sub": found, "email": attrs.get("email", ""), "name": attrs.get("name", "")}


def _bad(msg: str, status: int = 400) -> dict:
    return respond(status, {"error": msg})


def admin_user_routes(ctx: RequestContext) -> dict:
    """/api/admin/users/{sub}/memberships (PUT), /api/admin/users/{sub}/delete-check (GET),
    /api/admin/users/{sub} (DELETE)."""
    ctx.require_superadmin()
    parts = [unquote(p) for p in ctx.path[len("/api/admin/users/"):].split("/") if p]
    if len(parts) == 1:
        if ctx.method != "DELETE":
            return respond(405, {"error": "Method not allowed."})
        return _delete_user(ctx, parts[0])
    if len(parts) == 2 and parts[1] == "delete-check":
        if ctx.method != "GET":
            return respond(405, {"error": "Method not allowed."})
        return _delete_check(ctx, parts[0])
    if len(parts) != 2 or parts[1] != "memberships":
        return respond(404, {"error": "Not found."})
    if ctx.method != "PUT":
        return respond(405, {"error": "Method not allowed."})
    return _put_memberships(ctx, parts[0])


# ---------------------------------------------------------------------------
# Delete a Cognito user (JIN-269 follow-up)
# ---------------------------------------------------------------------------

DELETE_FLAGS = ("allow_no_admin", "confirm_superadmin")


class CognitoUnavailable(Exception):
    pass


def _cognito_client():
    return boto3.client("cognito-idp", region_name=os.environ.get("AWS_REGION", "us-east-1"))


def _error_code(e: Exception) -> str:
    return (getattr(e, "response", None) or {}).get("Error", {}).get("Code", "")


def _cognito_target(sub: str) -> dict:
    """{"exists": bool, "is_superadmin": bool}. Raises CognitoUnavailable on any error other than
    UserNotFoundException (never guess "gone" from a failed call)."""
    pool = os.environ.get("USER_POOL_ID", "")
    if not pool:
        raise CognitoUnavailable("USER_POOL_ID not configured")
    try:
        groups = _cognito_client().admin_list_groups_for_user(UserPoolId=pool, Username=sub).get("Groups", [])
    except Exception as e:  # noqa: BLE001
        if _error_code(e) == "UserNotFoundException":
            return {"exists": False, "is_superadmin": False}
        raise CognitoUnavailable(str(e)) from e
    return {"exists": True,
            "is_superadmin": any((g.get("GroupName") or "").lower() == SUPERADMIN_GROUP for g in groups)}


def _deletion_facts(store, sub: str) -> dict:
    memberships = store.list_user_memberships(sub)
    member_slugs = [m["tenant_slug"] for m in memberships]
    owned = store.owned_tenants(sub)
    violations = guard_violations(store, sub, {s: None for s in member_slugs})
    flagged = {v["tenant_slug"] for v in violations}
    violations += [{"tenant_slug": s, "reason": "owner"} for s in owned if s not in flagged]
    return {"memberships": memberships, "owned": owned, "violations": sorted(violations, key=lambda v: v["tenant_slug"])}


def _delete_check(ctx: RequestContext, sub: str) -> dict:
    """Read-only preview for the confirm dialog: what a delete would remove and which guards apply."""
    if not _SUB_RE.match(sub):
        return _bad("Invalid user id.")
    store = DynamoDBTenantStore()
    facts = _deletion_facts(store, sub)
    try:
        target = _cognito_target(sub)
    except CognitoUnavailable:
        return _bad("Cognito is unavailable; try again.", 502)
    if not target["exists"] and not facts["memberships"] and not facts["owned"]:
        return _bad("User not found.", 404)
    return respond(200, {
        "sub": sub,
        "is_self": ctx.principal.identifier == sub,
        "cognito_exists": target["exists"],
        "is_superadmin": target["is_superadmin"],
        "memberships": [{"tenant_slug": m["tenant_slug"], "role": m.get("role") or "member"} for m in facts["memberships"]],
        "owned_tenants": facts["owned"],
        "violations": facts["violations"],
    })


def _flag(ctx: RequestContext, name: str) -> bool:
    return ctx.query(name).lower() in ("1", "true")


def _delete_user(ctx: RequestContext, sub: str) -> dict:
    """DELETE /api/admin/users/{sub}[?allow_no_admin=1&confirm_superadmin=1].

    Order: guards -> deleted-user marker -> Cognito AdminDeleteUser -> membership rows (one
    transaction) -> clear owner_sub. A Cognito failure removes the marker and changes nothing else."""
    if not _SUB_RE.match(sub):
        return _bad("Invalid user id.")
    unknown = set((ctx.event.get("queryStringParameters") or {})) - set(DELETE_FLAGS)
    if unknown:
        return _bad(f"Unknown parameter: {sorted(unknown)[0]}")
    if ctx.principal.identifier == sub:
        return _bad("You cannot delete your own account.", 403)

    store = DynamoDBTenantStore()
    facts = _deletion_facts(store, sub)
    try:
        target = _cognito_target(sub)
    except CognitoUnavailable:
        return _bad("Cognito is unavailable; nothing was deleted.", 502)
    if not target["exists"] and not facts["memberships"] and not facts["owned"]:
        return _bad("User not found.", 404)
    if target["is_superadmin"] and not _flag(ctx, "confirm_superadmin"):
        return respond(409, {"error": "This user is a platform admin. Confirm to delete them.",
                             "code": "superadmin_target"})
    if facts["violations"] and not _flag(ctx, "allow_no_admin"):
        return respond(409, conflict_body(facts["violations"]))

    member_slugs = [m["tenant_slug"] for m in facts["memberships"]]
    snapshot = {
        "deleted_at": datetime.now(timezone.utc).isoformat(),
        "deleted_by": ctx.principal.identifier,
        "was_superadmin": target["is_superadmin"],
        "memberships": [
            {**{k: v for k, v in m.items() if k != "sub"}, "permissions": store.get_permissions(m["tenant_slug"], sub)}
            for m in facts["memberships"]
        ],
        "owned_tenants": facts["owned"],
    }
    store.put_deleted_user(sub, snapshot)  # before Cognito: its token stays valid for up to an hour
    if target["exists"]:
        try:
            _cognito_client().admin_delete_user(UserPoolId=os.environ.get("USER_POOL_ID", ""), Username=sub)
        except Exception as e:  # noqa: BLE001
            if _error_code(e) != "UserNotFoundException":
                store.drop_deleted_user(sub)
                logger.error("admin_delete_user failed for %s: %s", sub, e)
                return _bad("Cognito could not delete the user; nothing was deleted.", 502)

    store.apply_member_changes(sub, {}, member_slugs)
    for slug in facts["owned"]:
        store.clear_owner_if(slug, sub)

    logger.warning("audit: %s", json.dumps({
        "event": "admin_user_deleted", "actor": ctx.principal.identifier, "target": sub,
        "cognito_existed": target["exists"], "snapshot": snapshot,
        "allow_no_admin": _flag(ctx, "allow_no_admin"),
        "request_id": (ctx.event.get("requestContext") or {}).get("requestId"),
    }, default=str))
    return respond(200, {"deleted": sub, "removed_from": member_slugs, "cleared_owner": facts["owned"]})


def _put_memberships(ctx: RequestContext, sub: str) -> dict:
    """Body: {"set": [{"tenant_slug", "role"}], "remove": [tenant_slug], "name"?: str, "allow_no_admin"?: bool}.
    ``set`` adds a membership or changes its role; ``remove`` deletes it (and its permissions).
    Memberships not mentioned are left alone. All writes happen in one transaction."""
    if not _SUB_RE.match(sub):
        return _bad("Invalid user id.")
    body = ctx.json_body()
    sets, removes, name = body.get("set", []), body.get("remove", []), body.get("name")
    if not isinstance(sets, list) or not isinstance(removes, list):
        return _bad("set and remove must be lists.")
    if name is not None and (not isinstance(name, str) or len(name.strip()) > 200):
        return _bad("name must be a string of at most 200 characters.")
    if not sets and not removes and name is None:
        return _bad("Nothing to change.")

    want: dict[str, str] = {}
    for entry in sets:
        if not isinstance(entry, dict):
            return _bad("Each set entry must be an object with tenant_slug and role.")
        slug = str(entry.get("tenant_slug") or "").strip().lower()
        role = str(entry.get("role") or "").strip().lower()
        if not _SLUG_RE.match(slug):
            return _bad(f"Invalid tenant: {slug or '(empty)'}")
        if slug in want:
            return _bad(f"Tenant listed twice: {slug}")
        want[slug] = role
    drop = []
    for slug in removes:
        slug = str(slug or "").strip().lower()
        if not _SLUG_RE.match(slug) or slug in want or slug in drop:
            return _bad(f"Invalid or duplicate tenant in remove: {slug or '(empty)'}")
        drop.append(slug)

    store = DynamoDBTenantStore()
    current = {m["tenant_slug"]: m for m in store.list_user_memberships(sub)}
    for slug in drop:
        if slug not in current:
            return _bad(f"User is not a member of {slug}.", 404)

    adds = [s for s in want if s not in current]
    changed = [s for s in want if s in current and (current[s].get("role") or "member").lower() != want[s]]
    for slug in [*adds, *changed]:  # M3: only roles being written are validated
        if want[slug] not in MEMBER_ROLES:
            return _bad("role must be admin, manager, or member.")
    for slug in adds:
        if not store.get_tenant(slug):
            return _bad(f"Tenant not found: {slug}", 404)

    remaining = (set(current) - set(drop)) | set(want)
    if name is not None and not remaining:
        return _bad("A display name is stored on tenant memberships; add a tenant first.")

    if body.get("allow_no_admin") is not True:
        violations = guard_violations(store, sub, {**{s: want[s] for s in changed}, **{s: None for s in drop}})
        if violations:
            return respond(409, conflict_body(violations))

    cognito_user = None
    if adds:
        cognito_user = _cognito_user_by_sub(sub)
        if not cognito_user:
            return _bad("No Cognito user with that id.", 404)

    now = datetime.now(timezone.utc).isoformat()
    puts: dict[str, dict] = {}
    for slug in adds:
        puts[slug] = {
            "email": cognito_user["email"],
            "name": (name.strip() if name is not None else "") or cognito_user["name"] or cognito_user["email"] or sub[:8],
            "role": want[slug], "created_at": now, "updated_at": now,
        }
    for slug in remaining - set(adds):
        row = {k: v for k, v in current[slug].items() if k != "tenant_slug"}
        touched = False
        if slug in changed:
            row["role"], touched = want[slug], True
        if name is not None and (row.get("name") or "") != name.strip():
            row["name"], touched = name.strip(), True
        if touched:
            puts[slug] = {**row, "updated_at": now}

    try:
        store.apply_member_changes(sub, puts, drop)
    except ValueError as e:
        return _bad(str(e))

    logger.warning("audit: %s", json.dumps({
        "event": "admin_user_memberships", "actor": ctx.principal.identifier, "target": sub,
        "added": {s: want[s] for s in adds}, "role_changed": {s: want[s] for s in changed},
        "removed": drop, "name_changed": name is not None,
        "allow_no_admin": body.get("allow_no_admin") is True,
        "request_id": (ctx.event.get("requestContext") or {}).get("requestId"),
    }))
    memberships = [
        {"tenant_slug": m["tenant_slug"], "role": m.get("role") or "member"}
        for m in store.list_user_memberships(sub)
    ]
    return respond(200, {"sub": sub, "memberships": memberships})


SUPERADMIN_GROUP = "superadmin"  # infra/cognito.tf aws_cognito_user_group.superadmin


def _cognito_identity(u: dict) -> tuple[str, dict]:
    attrs = {a.get("Name"): a.get("Value") for a in u.get("Attributes", [])}
    return attrs.get("sub") or u.get("Username") or "", attrs


def _platform_admin(sub: str, email: str, name: str) -> dict:
    return {
        "type": "cognito",
        "sub": sub,
        "email": email,
        "name": name,
        "role": SUPERADMIN_GROUP,
        "is_superadmin": True,
    }


def _superadmin_users(client, user_pool_id: str, out: list[dict]) -> set[str] | None:
    """Members of the superadmin group via ListUsersInGroup (paginated). None if the call fails."""
    found: list[dict] = []
    try:
        paginator = client.get_paginator("list_users_in_group")
        for page in paginator.paginate(UserPoolId=user_pool_id, GroupName=SUPERADMIN_GROUP):
            for u in page.get("Users", []):
                sub, attrs = _cognito_identity(u)
                if sub:
                    found.append(_platform_admin(sub, attrs.get("email", ""), attrs.get("name", "")))
    except Exception:  # noqa: BLE001
        return None
    out.extend(found)
    return {u["sub"] for u in found}


def _user_in_superadmin_group(client, user_pool_id: str, username: str) -> bool:
    try:
        resp = client.admin_list_groups_for_user(UserPoolId=user_pool_id, Username=username)
    except Exception:  # noqa: BLE001
        return False
    return any((g.get("GroupName") or "").lower() == SUPERADMIN_GROUP for g in resp.get("Groups", []))


def admin_stats_handler(ctx: RequestContext) -> dict:
    """
    GET /api/admin/stats — platform stats.
    Returns: { total_users, total_tenants, total_cognito_users, total_tenant_users }
    """
    ctx.require_superadmin()

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    # Count tenants via the byEntity GSI (ENTITY#TENANT); superadmin cross-tenant bypass, no Scan (T-17).
    total_tenants = len(DynamoDBTenantStore(table).list_all_tenants())

    # Count users (USER# and TUSER#)
    total_cognito = 0
    total_tenant_users = 0
    for item in _query_all_users(table):
        if item.get("sk", "").startswith("TUSER#"):
            total_tenant_users += 1
        elif item.get("sk", "").endswith("#PROFILE"):
            total_cognito += 1

    total_users = total_cognito + total_tenant_users

    return _json_response(200, {
        "total_users": total_users,
        "total_tenants": total_tenants,
        "total_cognito_users": total_cognito,
        "total_tenant_users": total_tenant_users,
    })
