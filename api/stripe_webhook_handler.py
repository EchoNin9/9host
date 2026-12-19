"""
Stripe webhook route — POST /api/webhooks/stripe (Task 1.19, 3.1).

Verifies Stripe-Signature and processes subscription events.
No Cognito auth — Stripe authenticates via webhook signing secret.
"""

import json
import logging
import os
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

from dynamodb_helpers import get_tenant_item
from tenant_store import retry_on_conflict
from stripe_helpers import _get_stripe_config, get_stripe_api_key, get_stripe_webhook_secret

logger = logging.getLogger(__name__)


def _json_response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def _get_header(event: dict, name: str) -> str:
    headers = event.get("headers") or {}
    key_lower = name.lower()
    if isinstance(headers, dict):
        for k, v in headers.items():
            if (k or "").lower() == key_lower:
                return (v or "").strip()
        return ""
    for h in headers:
        k = (h.get("key") or h.get("Key") or "").lower()
        if k == key_lower:
            return (h.get("value") or h.get("Value") or "").strip()
    return ""


def _tier_from_price_id(price_id: str) -> str:
    """Map Stripe Price ID to tier (PRO, BUSINESS)."""
    cfg = _get_stripe_config()
    if not cfg:
        return "FREE"
    if price_id == cfg.get("price_pro"):
        return "PRO"
    if price_id == cfg.get("price_business"):
        return "BUSINESS"
    return "FREE"


def _update_tenant(table, tenant_slug: str, expr: str, values: dict, created: int | None = None) -> None:
    """SEC-22: never recreate a deleted tenant; with ``created``, skip events older than the
    last one applied (Stripe doesn't guarantee delivery order)."""
    cond = "attribute_exists(pk)"
    if created is not None:
        cond += " AND (attribute_not_exists(stripe_event_created) OR stripe_event_created <= :ec)"
        expr = expr.replace("SET ", "SET stripe_event_created = :ec, ", 1)
        values = {**values, ":ec": int(created)}
    try:  # JIN-313: a conflict with an upload-url reserve on the tenant row is retried
        retry_on_conflict(lambda: table.update_item(Key=get_tenant_item(tenant_slug), UpdateExpression=expr,
                                                    ConditionExpression=cond, ExpressionAttributeValues=values))
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
            raise
        logger.info("stripe webhook: skipped stale event or missing tenant %s", tenant_slug)


def _handle_subscription_event(subscription: dict, table, created: int | None = None) -> None:
    """
    Update tenant from subscription. metadata.tenant_slug required.
    """
    metadata = subscription.get("metadata") or {}
    tenant_slug = metadata.get("tenant_slug")
    if not tenant_slug:
        return

    customer_id = subscription.get("customer")
    if isinstance(customer_id, dict):
        customer_id = customer_id.get("id")
    status = (subscription.get("status") or "").lower()

    now = datetime.now(timezone.utc).isoformat()

    if status in ("active", "trialing"):
        price_id = None
        items = subscription.get("items") or {}
        data = items.get("data") or []
        if data:
            price = (data[0] or {}).get("price") or {}
            price_id = price.get("id") if isinstance(price, dict) else None
        tier = _tier_from_price_id(price_id) if price_id else "PRO"

        updates = ["tier = :tier", "updated_at = :u"]
        values = {":tier": tier, ":u": now}
        if customer_id:
            updates.append("stripe_customer_id = :cid")
            values[":cid"] = customer_id
        sub_id = subscription.get("id")
        if sub_id:
            updates.append("stripe_subscription_id = :subid")
            values[":subid"] = sub_id

        _update_tenant(table, tenant_slug, "SET " + ", ".join(updates), values, created)
    else:
        # Before downgrading, check if tenant is VIP (Bug #6b)
        resp = table.get_item(Key=get_tenant_item(tenant_slug))
        tenant = resp.get("Item")
        if tenant and (tenant.get("tier") or "FREE").upper() == "VIP":
            return

        _update_tenant(table, tenant_slug, "SET tier = :tier, updated_at = :u REMOVE stripe_subscription_id",
                       {":tier": "FREE", ":u": now}, created)


def _handle_checkout_completed(session: dict, table) -> None:
    """Set stripe_customer_id and tier from completed checkout."""
    tenant_slug = (
        (session.get("metadata") or {}).get("tenant_slug")
        or session.get("client_reference_id")
    )
    if not tenant_slug:
        return

    customer_id = session.get("customer")
    if isinstance(customer_id, dict):
        customer_id = customer_id.get("id")
    subscription_id = session.get("subscription")

    if not customer_id:
        return

    now = datetime.now(timezone.utc).isoformat()
    _update_tenant(table, tenant_slug, "SET stripe_customer_id = :cid, updated_at = :u", {":cid": customer_id, ":u": now})
    if subscription_id:
        _update_tenant(table, tenant_slug, "SET stripe_subscription_id = :subid, updated_at = :u",
                       {":subid": subscription_id, ":u": now})


def stripe_webhook_handler(event: dict, context: dict) -> dict:
    """
    POST /api/webhooks/stripe — Stripe webhook endpoint.

    Verifies Stripe-Signature, processes subscription events, updates tenant tier.
    """
    if event.get("requestContext", {}).get("http", {}).get("method") != "POST":
        return _json_response(405, {"error": "Method not allowed."})

    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        import base64
        if isinstance(body, str):
            body = base64.b64decode(body.encode("utf-8")).decode("utf-8")
        elif isinstance(body, bytes):
            body = base64.b64decode(body).decode("utf-8")

    sig_header = _get_header(event, "Stripe-Signature")
    secret = get_stripe_webhook_secret()

    if not secret or secret == "REPLACE_ME":
        return _json_response(200, {"received": True, "skipped": "webhook not configured"})

    try:
        import stripe

        stripe.api_key = get_stripe_api_key()
        evt = stripe.Webhook.construct_event(body, sig_header, secret)
    except ValueError as e:
        logger.warning("Stripe webhook invalid payload: %s", e)
        return _json_response(400, {"error": "Invalid payload"})
    except Exception as e:
        logger.warning("Stripe webhook invalid signature: %s", e)
        return _json_response(400, {"error": "Invalid signature"})

    event_type = evt.get("type", "")
    data = evt.get("data") or {}
    obj = data.get("object") or {}

    table_name = os.environ.get("DYNAMODB_TABLE")
    if not table_name:
        return _json_response(500, {"error": "DYNAMODB_TABLE not configured"})

    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    if event_type == "checkout.session.completed":
        mode = (obj.get("mode") or "").lower()
        if mode == "subscription":
            _handle_checkout_completed(obj, table)
    elif event_type in (
        "customer.subscription.created",
        "customer.subscription.updated",
    ):
        _handle_subscription_event(obj, table, evt.get("created"))
    elif event_type == "customer.subscription.deleted":
        _handle_subscription_event(obj, table, evt.get("created"))

    return _json_response(200, {"received": True})
