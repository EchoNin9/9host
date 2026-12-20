"""
Origin-verify check for API requests (ADR-0005, JIN-127).

CloudFront adds ``X-9host-Origin-Verify`` on its 9host-api-edge origin. The value is
``sha256("<jwt signing key>:9host-origin-v1")`` (hex), derived the same way in
``infra/api_edge.tf``, so there is no separate secret. A request without the right value did not
come through CloudFront and the WAF, for example a direct call to the public execute-api host.

``API_ORIGIN_VERIFY`` selects the mode:

- ``off`` (also unset or unknown): no check.
- ``log``: unverified requests are served; one ``origin_verify_miss`` line is logged (path, method
  and whether the header was present; never a header value).
- ``enforce``: unverified requests get ``403``.

If the signing key can't be read the check fails open and logs ``origin_verify_unavailable``:
the check protects availability, and the routes that need that key fail on their own.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os

import secrets_cache
from request_context import respond

logger = logging.getLogger(__name__)

HEADER = "x-9host-origin-verify"
MODES = ("off", "log", "enforce")
_DERIVATION_SUFFIX = ":9host-origin-v1"


def mode() -> str:
    value = (os.environ.get("API_ORIGIN_VERIFY") or "off").strip().lower()
    return value if value in MODES else "off"


def expected_value() -> str | None:
    """The header value CloudFront sends, or ``None`` if the signing key is unavailable."""
    key = secrets_cache.get_secret_string(os.environ.get("JWT_SECRET_ARN"))
    if not key:
        return None
    return hashlib.sha256(f"{key}{_DERIVATION_SUFFIX}".encode()).hexdigest()


def _header(event: dict) -> str | None:
    for name, value in (event.get("headers") or {}).items():
        if name.lower() == HEADER:
            return value
    return None


def check(event: dict, path: str, method: str) -> dict | None:
    """Return a 403 response to send instead of routing, or ``None`` to continue."""
    current = mode()
    if current == "off":
        return None

    expected = expected_value()
    if expected is None:
        logger.warning("origin_verify_unavailable %s", json.dumps({"path": path, "method": method}))
        return None

    supplied = _header(event)
    if supplied is not None and hmac.compare_digest(supplied.encode(), expected.encode()):
        return None

    logger.warning(
        "origin_verify_miss %s",
        json.dumps({"mode": current, "path": path, "method": method, "header_present": supplied is not None}),
    )
    if current == "enforce":
        return respond(403, {"error": "Forbidden"})
    return None
