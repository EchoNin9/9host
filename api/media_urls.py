"""
Presigned S3 URL stripping (JIN-561).

Rich text could store presigned S3 GET URLs (the editor inserted the preview URL), and those carry
``AWSAccessKeyId`` / ``X-Amz-Credential``, a signature and an STS session token. Published HTML must
never contain them. One helper serves the save path (content_handler), the render path
(templates.base_layout.rewrite_body_media_urls), the publish guard (site_compiler) and the migration
script (scripts/migrate_presigned_media_urls.py). The TypeScript port is
frontend/src/editor/block-env.ts ``stripPresignedUrls``; keep the two in step (block goldens).

A URL is *signed* when its query has one of SIGNING_PARAMS as a parameter name (case-insensitive;
the query may be ``&amp;``-encoded, as stored HTML attributes are). For a signed URL:

- own-site media (any host, or a relative path, whose path holds ``/{tenant}/{site}/<file>``) becomes
  ``{media_base}/{tenant}/{site}/<file>``: the stable URL, since S3 media keys are
  ``{tenant}/{site}/{8hex}-{name}`` and CloudFront ``/media/*`` ignores query strings;
- any other signed URL keeps its path and loses its whole query (the fragment stays).

URLs without a signing parameter, and their queries, are left alone. Prose that merely mentions a
marker word (no ``?name=`` URL shape) is never touched. Pure: no I/O.
"""

from __future__ import annotations

import html
import json
import re
from typing import Any
from urllib.parse import unquote

SIGNING_PARAMS = ("x-amz-signature", "x-amz-credential", "x-amz-security-token", "awsaccesskeyid")

# A signing parameter name at the start of a (decoded) query or after a separator.
_SIGNED_QUERY_RE = re.compile(r"(?:^|[?&;])(?:" + "|".join(SIGNING_PARAMS) + r")=", re.IGNORECASE)

# Characters that end a URL in HTML, CSS, JSON-ish text or prose. Signed query values are base64 or
# percent-encoded, so none of them occurs inside a real presigned query.
_STOP = r"\s\"'<>`()\\"
# An HTML entity that closes the surrounding text rather than continuing the query.
_ENTITY_STOP = r"&(?:quot|apos|lt|gt|#0*3[49]|#x0*2[27]|#0*6[02]|#x0*3[ce]);"
# path ? query [# fragment]. ``path`` is everything since the last stop character; only the query is
# decided on, and only own-site paths are rewritten (see _rewrite).
# The lookbehind starts a path only after a stop character (or at the start), which keeps the scan
# linear on long runs without a "?" (a data: URI, say).
_URL_QUERY_RE = re.compile(
    rf"(?<![^{_STOP}?#])(?P<path>[^{_STOP}?#]*)\?(?P<query>(?:(?!{_ENTITY_STOP})[^{_STOP}#])*)",
    re.IGNORECASE,
)


_URL_CHAR_RE = re.compile(r"[A-Za-z0-9_.~%+/-]")


def is_signed_query(query: str) -> bool:
    """True when ``query`` (without the ``?``; raw, ``&amp;``-encoded or percent-encoded) names a
    signing parameter."""
    if not query:
        return False
    decoded = html.unescape(query)
    return bool(_SIGNED_QUERY_RE.search(decoded) or _SIGNED_QUERY_RE.search(unquote(decoded)))


def has_presigned_url(text: str) -> bool:
    """True when ``text`` holds at least one URL-shaped token with a signing parameter."""
    if not text or not isinstance(text, str) or "?" not in text:
        return False
    return any(is_signed_query(m.group("query")) for m in _URL_QUERY_RE.finditer(text))


def _own_site_re(tenant_slug: str, site_id: str) -> re.Pattern | None:
    if not tenant_slug or not site_id:
        return None
    return re.compile(
        r"(?:https?://[^/" + _STOP + r"?#]+|//[^/" + _STOP + r"?#]+)?(?:/[^" + _STOP + r"?#]*?)?/"
        + re.escape(f"{tenant_slug}/{site_id}/") + r"(?P<file>[^" + _STOP + r"?#]+)\Z",
        re.IGNORECASE,
    )


def strip_presigned_urls(text: str, tenant_slug: str = "", site_id: str = "", media_base: str = "/media/") -> str:
    """``text`` with every signed URL made stable (own-site media) or query-less (anything else).
    Returns ``text`` unchanged (same object) when it holds no signed URL."""
    if not has_presigned_url(text):
        return text if isinstance(text, str) else (text or "")
    own = _own_site_re(tenant_slug, site_id)
    base = (media_base or "/media").rstrip("/")

    def repl(m: re.Match) -> str:
        path, query = m.group("path"), m.group("query")
        if not is_signed_query(query):
            return m.group(0)
        hit = own.search(path) if own else None
        # Own-site only when the match starts the URL (not mid-word: "foo/{tenant}/{site}/x").
        if hit and not (hit.start() and _URL_CHAR_RE.match(path[hit.start() - 1])):
            return f"{path[:hit.start()]}{base}/{tenant_slug}/{site_id}/{hit.group('file')}"
        return path

    return _URL_QUERY_RE.sub(repl, text)


def count_presigned_urls(text: str) -> int:
    """Number of signed URL-shaped tokens in ``text`` (for reports; never returns the URLs)."""
    if not text or not isinstance(text, str) or "?" not in text:
        return 0
    return sum(1 for m in _URL_QUERY_RE.finditer(text) if is_signed_query(m.group("query")))


def strip_presigned_in_value(value: Any, tenant_slug: str = "", site_id: str = "", media_base: str = "/media/") -> Any:
    """Deep copy of a parsed JSON value with every string passed through strip_presigned_urls.
    Keys are left alone (block docs keep URLs in values only)."""
    if isinstance(value, str):
        return strip_presigned_urls(value, tenant_slug, site_id, media_base)
    if isinstance(value, list):
        return [strip_presigned_in_value(v, tenant_slug, site_id, media_base) for v in value]
    if isinstance(value, dict):
        return {k: strip_presigned_in_value(v, tenant_slug, site_id, media_base) for k, v in value.items()}
    return value


def dump_doc(doc: Any) -> str:
    """A page ``doc`` serialized exactly as content_handler stores it."""
    return json.dumps(doc, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


def strip_presigned_in_doc_json(raw: str, tenant_slug: str = "", site_id: str = "",
                                media_base: str = "/media/") -> str:
    """A stored page ``doc`` (JSON text) with its string values cleaned: parsed, walked and
    re-serialized, never regex-edited as text (that could eat escape backslashes). Returns ``raw``
    unchanged when it holds no signed URL or does not parse."""
    if not isinstance(raw, str) or "?" not in raw:
        return raw
    try:
        doc = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    cleaned = strip_presigned_in_value(doc, tenant_slug, site_id, media_base)
    if cleaned == doc:
        return raw
    return dump_doc(cleaned)


def strip_presigned_in_item(item: dict, tenant_slug: str, site_id: str, media_base: str = "/media/") -> bool:
    """Clean a content row's rich-text fields in place: ``body`` (POST / PAGE) and ``doc`` (PAGE).
    Returns True when anything changed."""
    changed = False
    body = item.get("body")
    if isinstance(body, str):
        new = strip_presigned_urls(body, tenant_slug, site_id, media_base)
        if new != body:
            item["body"] = new
            changed = True
    doc = item.get("doc")
    if isinstance(doc, str) and doc:
        new = strip_presigned_in_doc_json(doc, tenant_slug, site_id, media_base)
        if new != doc:
            item["doc"] = new
            changed = True
    return changed
