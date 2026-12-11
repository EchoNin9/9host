#!/usr/bin/env python3
"""
Read-only CSP scan of published tenant sites (JIN-135, CSP rollout plan rev 3, §4 Phase 0).

Reads every published live page of every site in s3://9host-sites and reports what the planned
`site` Content-Security-Policy (§3.2) would block, plus the inline styles it still allows:

  default-src 'self'; script-src 'none'; style-src 'self' 'unsafe-inline';
  img-src 'self' data: https:; font-src 'self'; media-src 'self';
  frame-src <three embed hosts>; object-src 'none'; base-uri 'self'; form-action 'self';
  frame-ancestors 'self'

READ-ONLY: the only S3 calls are list_objects_v2 and get_object (no paginator, no resource API,
no other client method). api/tests/test_csp_scan_sites.py runs the scan against a stub client that
has only those two methods, so any other call fails the test.

Objects scanned: {tenant}/{site_id}/published/current/**.html and **.css (layout per
api/site_storage.py; style.css is the only CSS a compile writes today).

Usage (needs read access to the bucket):
  python scripts/csp_scan_sites.py --profile echo9 > scan.txt
  python scripts/csp_scan_sites.py --profile echo9 --tenant acme --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from html.parser import HTMLParser
from urllib.parse import urlsplit

EMBED_HOSTS = frozenset({"www.youtube-nocookie.com", "player.vimeo.com", "www.google.com"})
LIVE_MARKER = "/published/current/"
SCANNED_SUFFIXES = (".html", ".htm", ".css")

# Finding kinds. BLOCKING ones would be blocked (or break) under the §3.2 `site` policy;
# INFO ones are allowed by it but listed because the plan asks for them.
BLOCKING = (
    "script",            # <script> element (script-src 'none')
    "event_handler",     # on*= attribute
    "javascript_url",    # javascript: URL in any attribute
    "external_script",   # <script src> on another host
    "external_style",    # stylesheet or @import from another host
    "external_font",     # url() inside @font-face on another host
    "http_image",        # http: image (img-src allows only https: and data:)
    "external_media",    # <video>/<audio>/<source>/<track> on another host (media-src 'self')
    "iframe_host",       # <iframe> host outside the three embed hosts (frame-src)
    "external_other",    # any other external fetch (default-src 'self')
    "form",              # <form> (form-action 'self')
    "object",            # <object> (object-src 'none')
    "embed",             # <embed> (object-src 'none')
    "base",              # <base> (base-uri 'self')
)
INFO = (
    "inline_style_element",  # <style> block ('unsafe-inline' keeps it working)
    "style_attribute",       # style="..." ('unsafe-inline' keeps it working)
    "external_image",        # https: image on another host (allowed, decision 2)
    "link_host",             # <a>/<area> href to another host (navigation, not CSP)
)

_CSS_URL = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.I | re.S)
_CSS_IMPORT = re.compile(r"""@import\s+(?:url\(\s*)?(['"]?)([^'")\s;]+)\1""", re.I)
_IMPORT_STMT = re.compile(r"@import[^;]*;?", re.I)
_FONT_FACE =re.compile(r"@font-face\s*\{[^}]*\}", re.I | re.S)
_MEDIA_TAGS = frozenset({"video", "audio", "source", "track"})
_NAV_TAGS = frozenset({"a", "area"})
_URL_ATTRS = ("src", "href", "poster", "data", "action", "formaction", "background")


def _host(url: str) -> str | None:
    """Host of an absolute or protocol-relative URL; None for same-origin, data: and fragments."""
    url = (url or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    parts = urlsplit(url)
    if parts.scheme in ("http", "https") and parts.netloc:
        return parts.hostname
    return None


def _scheme(url: str) -> str:
    url = (url or "").strip().lower()
    if url.startswith("//"):
        return "https"
    return urlsplit(url).scheme


def _srcset_urls(value: str) -> list[str]:
    return [c.strip().split()[0] for c in (value or "").split(",") if c.strip()]


def scan_css(css: str, add) -> None:
    """Report external hosts in CSS: @import (style), url() in @font-face (font), other url() (image)."""
    for m in _CSS_IMPORT.finditer(css):
        host = _host(m.group(2))
        if host:
            add("external_style", f"@import {host}")
    css = _IMPORT_STMT.sub("", css)  # their url()s are reported above
    font_spans = [m.span() for m in _FONT_FACE.finditer(css)]
    for m in _CSS_URL.finditer(css):
        url = m.group(2)
        host = _host(url)
        in_font = any(a <= m.start() < b for a, b in font_spans)
        if in_font:
            if host:
                add("external_font", f"url() {host}")
        elif _scheme(url) == "http":
            add("http_image", f"css url() {url}")
        elif host:
            add("external_image", f"css url() {host}")


class _PageScanner(HTMLParser):
    def __init__(self, add):
        super().__init__(convert_charrefs=True)
        self._add = add
        self._in_style = False
        self._style_buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        add = self._add
        a = {k.lower(): (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower().split()

        if tag == "script":
            add("script", f"<script src={a['src']}>" if a.get("src") else "<script> inline")
            if _host(a.get("src", "")):
                add("external_script", _host(a["src"]))
        elif tag == "style":
            self._in_style = True
            self._style_buf = []
            add("inline_style_element", "<style>")
        elif tag in ("form", "object", "embed", "base"):
            add(tag, f"<{tag}>")

        for name, value in a.items():
            if name.startswith("on"):
                add("event_handler", f"<{tag} {name}>")
            if value.strip().lower().startswith("javascript:"):
                add("javascript_url", f"<{tag} {name}>")
        if "style" in a:
            add("style_attribute", f"<{tag} style>")
            scan_css(a["style"], add)

        urls = [(n, a[n]) for n in _URL_ATTRS if a.get(n)]
        urls += [("srcset", u) for u in _srcset_urls(a.get("srcset", ""))]
        for name, url in urls:
            host = _host(url)
            if tag == "iframe" and name == "src":
                if host not in EMBED_HOSTS:
                    add("iframe_host", host or f"same-origin {url[:80]}")
                continue
            if tag in _NAV_TAGS and name == "href":
                if host:
                    add("link_host", host)
                continue
            if tag == "form" and name == "action":
                continue  # the <form> itself is already a finding
            if tag == "img" or (tag == "input" and a.get("type", "").lower() == "image") \
                    or name in ("poster", "background") or (tag == "source" and name == "srcset"):
                if _scheme(url) == "http":
                    add("http_image", f"<{tag} {name}> {url[:120]}")
                elif host:
                    add("external_image", host)
                continue
            if not host or tag == "script":
                continue
            if tag == "link":
                if "stylesheet" in rel or a.get("as") == "style":
                    add("external_style", f"<link> {host}")
                elif "icon" in rel or "apple-touch-icon" in rel or a.get("as") == "image":
                    add("http_image" if _scheme(url) == "http" else "external_image", host)
                elif "preconnect" in rel or "dns-prefetch" in rel or "canonical" in rel \
                        or "alternate" in rel:
                    continue  # no fetch subject to CSP
                elif a.get("as") == "font":
                    add("external_font", f"<link preload> {host}")
                else:
                    add("external_other", f"<link rel={' '.join(rel)}> {host}")
            elif tag in _MEDIA_TAGS:
                add("external_media", f"<{tag}> {host}")
            else:
                add("external_other", f"<{tag} {name}> {host}")

    def handle_endtag(self, tag):
        if tag == "style" and self._in_style:
            self._in_style = False
            scan_css("".join(self._style_buf), self._add)

    def handle_data(self, data):
        if self._in_style:
            self._style_buf.append(data)


def scan_object(key: str, body: str) -> dict[str, list[str]]:
    findings: dict[str, list[str]] = defaultdict(list)

    def add(kind: str, detail: str) -> None:
        findings[kind].append(detail)

    if key.lower().endswith(".css"):
        scan_css(body, add)
    else:
        parser = _PageScanner(add)
        parser.feed(body)
        parser.close()
    return dict(findings)


def _site_of(key: str) -> str | None:
    """'{tenant}/{site_id}' for a live published object, else None."""
    idx = key.find(LIVE_MARKER)
    if idx <= 0 or not key.lower().endswith(SCANNED_SUFFIXES):
        return None
    prefix = key[:idx].split("/")
    return "/".join(prefix) if len(prefix) == 2 else None


def iter_keys(s3, bucket: str, prefix: str = ""):
    """All keys under prefix, using list_objects_v2 with continuation tokens (no paginator)."""
    kwargs = {"Bucket": bucket, "Prefix": prefix}
    while True:
        resp = s3.list_objects_v2(**kwargs)
        for obj in resp.get("Contents", []) or []:
            yield obj["Key"]
        if not resp.get("IsTruncated"):
            return
        kwargs["ContinuationToken"] = resp["NextContinuationToken"]


def scan(s3, bucket: str, tenant: str | None = None) -> dict:
    """Scan the bucket. `s3` needs only list_objects_v2 and get_object."""
    sites: dict[str, dict] = {}
    prefix = f"{tenant}/" if tenant else ""
    for key in iter_keys(s3, bucket, prefix):
        site = _site_of(key)
        if site is None:
            continue
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8", "replace")
        entry = sites.setdefault(site, {"objects": 0, "findings": defaultdict(lambda: defaultdict(int))})
        entry["objects"] += 1
        rel = key.split(LIVE_MARKER, 1)[1]
        for kind, details in scan_object(key, body).items():
            for d in details:
                entry["findings"][kind][f"{d}  [{rel}]" if kind in BLOCKING else d] += 1
    return {"bucket": bucket, "sites": sites}


def _plain(result: dict) -> dict:
    out = {"bucket": result["bucket"], "sites": {}, "totals": defaultdict(int)}
    for site, entry in sorted(result["sites"].items()):
        out["sites"][site] = {
            "objects": entry["objects"],
            "findings": {k: dict(v) for k, v in entry["findings"].items()},
        }
        for kind, details in entry["findings"].items():
            out["totals"][kind] += sum(details.values())
    out["totals"] = dict(out["totals"])
    out["site_count"] = len(out["sites"])
    out["object_count"] = sum(s["objects"] for s in out["sites"].values())
    out["sites_with_blocking"] = sorted(
        s for s, e in out["sites"].items() if any(k in BLOCKING for k in e["findings"]))
    return out


def render_text(result: dict) -> str:
    p = _plain(result)
    lines = [f"CSP scan of s3://{p['bucket']} (live pages only; read-only)",
             f"sites: {p['site_count']}  objects: {p['object_count']}  "
             f"sites with findings the §3.2 policy would block: {len(p['sites_with_blocking'])}", ""]
    for site, entry in p["sites"].items():
        blocking = {k: v for k, v in entry["findings"].items() if k in BLOCKING}
        info = {k: v for k, v in entry["findings"].items() if k in INFO}
        lines.append(f"== {site}  ({entry['objects']} objects)  "
                     f"{'BLOCKING' if blocking else 'clean'}")
        for kind in BLOCKING + INFO:
            details = entry["findings"].get(kind)
            if not details:
                continue
            lines.append(f"  {kind}: {sum(details.values())}")
            for d, n in sorted(details.items())[:20]:
                lines.append(f"    {n:>4}  {d}")
            if len(details) > 20:
                lines.append(f"    ... {len(details) - 20} more")
        lines.append("")
    lines.append("TOTAL")
    for kind in BLOCKING + INFO:
        if p["totals"].get(kind):
            tag = "block" if kind in BLOCKING else "info"
            lines.append(f"  {kind:<22} {p['totals'][kind]:>6}  ({tag})")
    if not p["totals"]:
        lines.append("  no findings")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="AWS profile (e.g. echo9)")
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--bucket", default="9host-sites")
    ap.add_argument("--tenant", help="scan one tenant only")
    ap.add_argument("--json", action="store_true", help="JSON output instead of text")
    args = ap.parse_args(argv)

    import boto3  # imported here so the tests need no AWS SDK setup

    s3 = boto3.Session(profile_name=args.profile, region_name=args.region).client("s3")
    result = scan(s3, args.bucket, args.tenant)
    sys.stdout.write(json.dumps(_plain(result), indent=2, sort_keys=True) + "\n" if args.json
                     else render_text(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
