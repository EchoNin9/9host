"""ADR-0005 (JIN-127): X-9host-Origin-Verify check in front of the route registry."""

import hashlib
import json
import logging

import pytest

import handler
import origin_verify
import secrets_cache

KEY = "test-signing-key"
EXPECTED = hashlib.sha256(f"{KEY}:9host-origin-v1".encode()).hexdigest()


@pytest.fixture(autouse=True)
def signing_key(monkeypatch):
    monkeypatch.setattr(secrets_cache, "get_secret_string", lambda secret_id: KEY if secret_id else None)


def _event(path="/api/health", method="GET", headers=None):
    return {
        "rawPath": path,
        "headers": headers or {},
        "requestContext": {"http": {"method": method}},
    }


def _call(event):
    return handler.lambda_handler(event, None)


def test_derivation_matches_the_tofu_expression():
    # infra/api_edge.tf: sha256("${random_password.jwt_signing.result}:9host-origin-v1"), hex lowercase.
    assert origin_verify.expected_value() == EXPECTED


@pytest.mark.parametrize("value", [None, "", "OFF", "bogus"])
def test_off_unset_or_unknown_mode_does_no_check(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("API_ORIGIN_VERIFY", raising=False)
    else:
        monkeypatch.setenv("API_ORIGIN_VERIFY", value)
    called = []
    monkeypatch.setattr(secrets_cache, "get_secret_string", lambda s: called.append(s) or KEY)

    assert _call(_event())["statusCode"] == 200
    assert called == []  # no Secrets Manager read when the check is off


@pytest.mark.parametrize("mode", ["log", "enforce"])
def test_verified_request_is_routed_without_a_log_line(monkeypatch, caplog, mode):
    monkeypatch.setenv("API_ORIGIN_VERIFY", mode)
    with caplog.at_level(logging.WARNING, logger="origin_verify"):
        resp = _call(_event(headers={"x-9host-origin-verify": EXPECTED}))
    assert resp["statusCode"] == 200
    assert "origin_verify_miss" not in caplog.text


def test_header_name_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("API_ORIGIN_VERIFY", "enforce")
    assert _call(_event(headers={"X-9host-Origin-Verify": EXPECTED}))["statusCode"] == 200


@pytest.mark.parametrize("headers", [{}, {"x-9host-origin-verify": "forged"}, {"x-9host-origin-verify": EXPECTED.upper()}])
def test_log_mode_serves_and_logs_without_the_value(monkeypatch, caplog, headers):
    monkeypatch.setenv("API_ORIGIN_VERIFY", "log")
    with caplog.at_level(logging.WARNING, logger="origin_verify"):
        resp = _call(_event(path="/api/auth/site-login", method="POST", headers=headers))
    assert resp["statusCode"] != 403
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("origin_verify_miss ")]
    assert len(lines) == 1
    payload = json.loads(lines[0].split(" ", 1)[1])
    assert payload == {
        "mode": "log",
        "path": "/api/auth/site-login",
        "method": "POST",
        "header_present": bool(headers),
    }
    assert "forged" not in caplog.text and EXPECTED not in caplog.text


@pytest.mark.parametrize("method", ["GET", "POST", "OPTIONS"])
def test_enforce_mode_rejects_unverified_requests_before_routing(monkeypatch, method):
    monkeypatch.setenv("API_ORIGIN_VERIFY", "enforce")
    routed = []
    monkeypatch.setitem(handler._EXACT_LOOKUP, (method, "/api/health"), lambda e, c: routed.append(1))

    resp = _call(_event(method=method, headers={"x-9host-origin-verify": "forged"}))

    assert resp["statusCode"] == 403
    assert json.loads(resp["body"]) == {"error": "Forbidden"}
    assert "Access-Control-Allow-Origin" in resp["headers"]  # still CORS-wrapped
    assert routed == []


def test_missing_signing_key_fails_open_with_a_log_line(monkeypatch, caplog):
    monkeypatch.setenv("API_ORIGIN_VERIFY", "enforce")
    monkeypatch.setattr(secrets_cache, "get_secret_string", lambda s: None)
    with caplog.at_level(logging.WARNING, logger="origin_verify"):
        resp = _call(_event())
    assert resp["statusCode"] == 200
    assert "origin_verify_unavailable" in caplog.text
