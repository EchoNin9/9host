"""Cognito USER_SRP_AUTH login over HTTPS, standard library only (JIN-457).

The 9host app client allows only SRP (no USER_PASSWORD_AUTH), the same flow the SPA's Amplify login
uses. This module computes the SRP-6a exchange that Cognito expects and returns the tokens. It sends
the password to nobody: only ``SRP_A`` and the HMAC claim leave the process.

    tokens = srp_login("us-east-1_xxxx", "client-id", "user@example.com", password)
    tokens["AccessToken"]

Cognito locks a user out after repeated failed logins, so callers should log in once per run.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.request
from datetime import datetime, timezone

# RFC 3526 3072-bit MODP group, the group Cognito uses for SRP; g = 2.
N_HEX = (
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
    "15728E5A8AAAC42DAD33170D04507A33A85521ABDF1CBA64ECFB850458DBEF0A8AEA71575D060C7DB3970F85A6E1E4C7"
    "ABF5AE8CDB0933D71E8C94E04A25619DCEE3D2261AD2EE6BF12FFA06D98A0864D87602733EC86A64521F2B18177B200C"
    "BBE117577A615D6C770988C0BAD946E208E24FA074E5AB3143DB5BFCE0FD108E4B82D120A93AD2CAFFFFFFFFFFFFFFFF"
)
G_HEX = "2"
N = int(N_HEX, 16)
G = int(G_HEX, 16)
INFO_BITS = b"Caldera Derived Key"


class CognitoAuthError(RuntimeError):
    """Login failed (bad credentials, locked user, unexpected challenge, network)."""


def pad_hex(value: int | str) -> str:
    """Hex string of ``value`` as Cognito pads it: even length, and a leading 00 when the top bit is set."""
    h = value if isinstance(value, str) else format(value, "x")
    if len(h) % 2:
        return "0" + h
    if h[0] in "89abcdefABCDEF":
        return "00" + h
    return h


def hex_hash(hex_str: str) -> str:
    return hashlib.sha256(bytes.fromhex(hex_str)).hexdigest().rjust(64, "0")


K = int(hex_hash("00" + N_HEX + "0" + G_HEX), 16)


def hkdf16(ikm: bytes, salt: bytes) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, INFO_BITS + b"\x01", hashlib.sha256).digest()[:16]


def cognito_timestamp(now: datetime | None = None) -> str:
    """e.g. ``Thu Dec 4 05:06:07 UTC 2026``: the day of the month without a leading zero."""
    now = now or datetime.now(timezone.utc)
    return f"{now:%a %b} {now.day} {now:%H:%M:%S} UTC {now.year}"


def password_claim(pool_id: str, user_id: str, password: str, small_a: int, srp_b_hex: str,
                   salt_hex: str, secret_block_b64: str, timestamp: str) -> str:
    """PASSWORD_CLAIM_SIGNATURE for the PASSWORD_VERIFIER challenge (base64)."""
    large_a = pow(G, small_a, N)
    big_b = int(srp_b_hex, 16)
    if big_b % N == 0:
        raise CognitoAuthError("server sent an invalid SRP_B")
    u = int(hex_hash(pad_hex(large_a) + pad_hex(big_b)), 16)
    if u == 0:
        raise CognitoAuthError("SRP u is zero")
    pool_name = pool_id.split("_", 1)[1]
    up_hash = hashlib.sha256(f"{pool_name}{user_id}:{password}".encode()).hexdigest().rjust(64, "0")
    x = int(hex_hash(pad_hex(salt_hex) + up_hash), 16)
    s = pow((big_b - K * pow(G, x, N)) % N, small_a + u * x, N)
    key = hkdf16(bytes.fromhex(pad_hex(s)), bytes.fromhex(pad_hex(u)))
    msg = pool_name.encode() + user_id.encode() + base64.b64decode(secret_block_b64) + timestamp.encode()
    return base64.b64encode(hmac.new(key, msg, hashlib.sha256).digest()).decode()


def _call(region: str, target: str, payload: dict, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(
        f"https://cognito-idp.{region}.amazonaws.com/",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/x-amz-json-1.1",
                 "X-Amz-Target": f"AWSCognitoIdentityProviderService.{target}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read() or b"{}")
        except ValueError:
            err = {}
        kind = (err.get("__type") or "").split("#")[-1] or f"HTTP {e.code}"
        raise CognitoAuthError(f"{target}: {kind}: {err.get('message') or err.get('Message') or ''}".strip()) from None
    except urllib.error.URLError as e:
        raise CognitoAuthError(f"{target}: {e.reason}") from None


def srp_login(pool_id: str, client_id: str, username: str, password: str) -> dict:
    """Log in with USER_SRP_AUTH. Returns Cognito's AuthenticationResult (AccessToken, IdToken, …)."""
    region = pool_id.split("_", 1)[0]
    small_a = secrets.randbelow(N - 2) + 1
    large_a = pow(G, small_a, N)
    first = _call(region, "InitiateAuth", {
        "AuthFlow": "USER_SRP_AUTH", "ClientId": client_id,
        "AuthParameters": {"USERNAME": username, "SRP_A": format(large_a, "x")},
    })
    if first.get("ChallengeName") != "PASSWORD_VERIFIER":
        raise CognitoAuthError(f"unexpected challenge {first.get('ChallengeName')!r}")
    p = first["ChallengeParameters"]
    timestamp = cognito_timestamp()
    sig = password_claim(pool_id, p["USER_ID_FOR_SRP"], password, small_a, p["SRP_B"], p["SALT"],
                         p["SECRET_BLOCK"], timestamp)
    second = _call(region, "RespondToAuthChallenge", {
        "ChallengeName": "PASSWORD_VERIFIER", "ClientId": client_id,
        "ChallengeResponses": {"USERNAME": p["USER_ID_FOR_SRP"], "TIMESTAMP": timestamp,
                               "PASSWORD_CLAIM_SECRET_BLOCK": p["SECRET_BLOCK"],
                               "PASSWORD_CLAIM_SIGNATURE": sig},
    })
    result = second.get("AuthenticationResult")
    if not result:
        raise CognitoAuthError(f"unexpected challenge {second.get('ChallengeName')!r}")
    return result
