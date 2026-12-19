"""
Billing handler — Stripe Checkout and Customer Portal (Task 3.1).

POST /api/tenant/billing/checkout — create Checkout Session for subscription
POST /api/tenant/billing/portal — create Customer Portal session
"""

import json
import logging
import os
from datetime import datetime, timezone

import boto3

from dynamodb_helpers import get_tenant_item
from request_context import RequestContext
from stripe_helpers import get_stripe_api_key, get_stripe_price_id, stripe_configured
from tenant_store import retry_on_conflict
from tier_config import billing_enabled

logger = logging.getLogger(__name__)



def _allowed_redirect(url: str) -> bool:
    """SEC-23: Stripe redirects only back to our own admin app (https://app.|stage.<DOMAINS>)."""
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    domains = [d.strip().lower() for d in (os.environ.get("DOMAINS") or "echo9.net").split(",") if d.strip()]
    return parts.scheme == "https" and (parts.hostname or "") in {f"{p}.{d}" for d in domains for p in ("app", "stage")}

def is_billing_enabled() -> bool:
    """Check if billing is enabled via BILLING_ENABLED environment variable.

    Same rule as ``tier_config.billing_enabled`` (the single source), which also drives the
    billing-off grant of custom_domains + media_gallery (JIN-168).
    """
    return billing_enabled()


def _json_response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def _get_tenant(table, tenant_slug: str) -> dict | None:
    resp = table.get_item(Key=get_tenant_item(tenant_slug))
    return resp.get("Item")


def _update_tenant_stripe_customer(table, tenant_slug: str, stripe_customer_id: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    # JIN-313: upload-url holds the tenant row in its reserve transaction, so retry a conflict.
    retry_on_conflict(lambda: table.update_item(
        Key=get_tenant_item(tenant_slug),
        UpdateExpression="SET stripe_customer_id = :cid, updated_at = :u",
        ExpressionAttributeValues={":cid": stripe_customer_id, ":u": now},
    ))


def billing_checkout_handler(ctx: RequestContext) -> dict:
    """
    POST /api/tenant/billing/checkout — create Stripe Checkout Session for subscription.

    Body: { "tier": "pro"|"business", "success_url": "...", "cancel_url": "..." }
    Requires: tenant_slug, Cognito auth, admin/manager role.
    """
    if not is_billing_enabled():
        return _json_response(403, {"error": "Billing is disabled"})

    if not stripe_configured():
        return _json_response(503, {"error": "Billing is not configured."})

    tenant_slug, _ = ctx.require_tenant_member(("admin", "manager"))

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    # VIP tier excluded from billing (Task 1.82 / Bug #6a)
    tenant = _get_tenant(table, tenant_slug)
    if tenant and (tenant.get("tier") or "FREE").upper() == "VIP":
        return _json_response(
            400,
            {"error": "VIP tier does not require billing. You already have full features."},
        )

    body = ctx.event.get("body") or "{}"
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except json.JSONDecodeError:
            return _json_response(400, {"error": "Invalid JSON body."})

    tier = (body.get("tier") or "").lower()
    if tier not in ("pro", "business"):
        return _json_response(400, {"error": "tier must be pro or business."})

    price_id = get_stripe_price_id(tier)
    if not price_id:
        return _json_response(503, {"error": f"Price for tier {tier} is not configured."})

    success_url = (body.get("success_url") or "").strip()
    cancel_url = (body.get("cancel_url") or "").strip()
    if not success_url or not cancel_url:
        return _json_response(400, {"error": "success_url and cancel_url are required."})
    if not (_allowed_redirect(success_url) and _allowed_redirect(cancel_url)):
        return _json_response(400, {"error": "success_url and cancel_url must be on the 9host app."})

    import stripe

    stripe.api_key = get_stripe_api_key()
    tenant = _get_tenant(table, tenant_slug)
    stripe_customer_id = (tenant or {}).get("stripe_customer_id")

    session_params = {
        "mode": "subscription",
        "line_items": [{"price": price_id, "quantity": 1}],
        "success_url": success_url,
        "cancel_url": cancel_url,
        "client_reference_id": tenant_slug,
        "metadata": {"tenant_slug": tenant_slug},
        "subscription_data": {"metadata": {"tenant_slug": tenant_slug}},
    }

    if stripe_customer_id:
        session_params["customer"] = stripe_customer_id
    else:
        session_params["customer_creation"] = "always"

    try:
        session = stripe.checkout.Session.create(**session_params)
        return _json_response(200, {"url": session.url, "session_id": session.id})
    except stripe.StripeError as e:
        logger.error("Stripe error: %s", e)
        return _json_response(502, {"error": "Payment provider error"})


def billing_portal_handler(ctx: RequestContext) -> dict:
    """
    POST /api/tenant/billing/portal — create Stripe Customer Portal session.

    Body: { "return_url": "..." }
    Requires: tenant_slug, Cognito auth, admin/manager role.
    """
    if not is_billing_enabled():
        return _json_response(403, {"error": "Billing is disabled"})

    if not stripe_configured():
        return _json_response(503, {"error": "Billing is not configured."})

    tenant_slug, _ = ctx.require_tenant_member(("admin", "manager"))

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    tenant = _get_tenant(table, tenant_slug)
    # VIP tier excluded from billing (Task 1.82 / Bug #6a)
    if tenant and (tenant.get("tier") or "FREE").upper() == "VIP":
        return _json_response(
            400,
            {"error": "VIP tier does not require billing. You already have full features."},
        )
    stripe_customer_id = (tenant or {}).get("stripe_customer_id")
    if not stripe_customer_id:
        return _json_response(
            400,
            {"error": "No billing account. Subscribe first via checkout."},
        )

    body = ctx.event.get("body") or "{}"
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except json.JSONDecodeError:
            return _json_response(400, {"error": "Invalid JSON body."})

    return_url = (body.get("return_url") or "").strip()
    if not return_url:
        return _json_response(400, {"error": "return_url is required."})
    if not _allowed_redirect(return_url):
        return _json_response(400, {"error": "return_url must be on the 9host app."})

    import stripe

    stripe.api_key = get_stripe_api_key()
    try:
        session = stripe.billing_portal.Session.create(
            customer=stripe_customer_id,
            return_url=return_url,
        )
        return _json_response(200, {"url": session.url})
    except stripe.StripeError as e:
        logger.error("Stripe error: %s", e)
        return _json_response(502, {"error": "Payment provider error"})
