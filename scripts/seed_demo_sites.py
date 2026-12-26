#!/usr/bin/env python3
"""Seed the template demo sites in tenant e9demo from demo-sites/content/*.json (JIN-440, JIN-457).

Makes each live site match its content file, through the public HTTP API only (the calls the editor
makes): create the site, pin it to its template's published version (template-update), write style,
header, footer and menu, upload media, write pages, posts and events, delete whatever the file no longer
has, then publish. The content JSON is the source of truth: edits made in the editor are overwritten.
Every step compares with what the API returns first, so a re-run with unchanged content changes nothing
and doesn't publish (JIN-482).
Format: demo-sites/README.md. Runbook: docs/BATCH_JOBS.md "Demo sites seed".

    .venv/bin/python scripts/seed_demo_sites.py                         # dry run, every site
    .venv/bin/python scripts/seed_demo_sites.py --site musician-band    # dry run, one site
    .venv/bin/python scripts/seed_demo_sites.py --site musician-band --apply
    .venv/bin/python scripts/seed_demo_sites.py --offline               # local checks only, no network

Credentials (never on the command line): E9DEMO_SEED_PASSWORD (and SEED_USERNAME, default
e9demo-seed@echo9.net), or a ready access token in NINEHOST_ACCESS_TOKEN. Logs in once per run (Cognito
locks a user out after repeated failures). The tenant is fixed to e9demo.

Exit status: 0 on success, 1 when any API call or upload fails, 2 on invalid content or usage.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cognito_srp import CognitoAuthError, srp_login  # noqa: E402

TENANT = "e9demo"  # fixed: this script never writes to another tenant
REPO = Path(__file__).resolve().parent.parent
DEFAULT_CONTENT_DIR = REPO / "demo-sites"
DEFAULT_API = "https://my4b1z5wdg.execute-api.us-east-1.amazonaws.com"  # 9host-api (API Gateway)
COGNITO_POOL = "us-east-1_pv7tjI5Fl"
COGNITO_CLIENT = "3irqkpenutbh82giap472t876p"
DEFAULT_USER = "e9demo-seed@echo9.net"
PRESETS_TS = REPO / "frontend" / "src" / "editor" / "style-presets.ts"

FOOTER_DISCLAIMER = "Demo site built on 9host by Echo9"
ECHO9_URL = "https://echo9.net/"
MAX_MEDIA_BYTES = 10 * 1024 * 1024
TOP_KEYS = {"schema", "site", "style", "header", "footer", "nav", "media", "pages", "posts", "events",
            "home_page", "page_order"}
SITE_KEYS = {"slug", "name", "template", "logo"}
PAGE_KEYS = {"path", "title", "seo", "blocks", "root"}
POST_KEYS = {"slug", "title", "body"}
EVENT_KEYS = {"title", "event_date", "venue", "location"}
MEDIA_KEYS = {"ref", "file", "caption", "sort_order", "in_gallery"}
STYLE_PRESET_KEYS = {"palette", "pairing"}
REF_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
FILE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,150}\.webp$")
# Page paths and post slugs: the server's SLUG_PATTERN (api/middleware.py), so no "_" and no trailing "-".
PATH_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,98}[a-z0-9])?$")
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
# Free-text caps the content API enforces (api/content_handler.py TEXT_CAPS; a test keeps them equal).
TEXT_CAPS = {"title": 200, "caption": 500, "venue": 200, "location": 200, "event_date": 40}
MODULE_PATHS = {"blog", "posts", "events", "gallery"}
SHOWCASE_PATH = "blocks"
# Block props that pick a look rather than carry content: printed in the coverage report.
VARIANT_PROPS = ("layout", "variant", "tone", "display", "height", "align", "side", "valign", "size", "style",
                 "columns", "per_row", "aspect", "greyscale", "provider", "source", "count")
RETRY_STATUSES = {429, 502, 503, 504}
# A POST that got a 502/504 or a dropped connection may have been applied (posts and events have no
# uniqueness check), so creates are retried only when the API says it did nothing: 429 and 503 busy.
RETRY_STATUSES_POST = {429, 503}
PUBLISHED = "PUBLISHED"
SITE_DOMAIN = "echo9.net"  # the API's DOMAINS: own-host links on <slug>.echo9.net become internal links


class ContentError(ValueError):
    """The content file is invalid (exit 2)."""


class ApiError(RuntimeError):
    """An API call or upload failed (exit 1)."""

    def __init__(self, method: str, path: str, status: int, body):
        self.status, self.body = status, body
        super().__init__(f"{method} {path} -> {status}: {json.dumps(body)[:500]}")


class UnsupportedApi(RuntimeError):
    """The API lacks a field the content needs (exit 1, every remaining site skipped: they share the API)."""


def gallery_flag(m: dict) -> bool:
    """A content media item's ``in_gallery``: true unless the file says false (JIN-550)."""
    return m.get("in_gallery", True)


# --- content loading and local checks --------------------------------------------------------------

def strip_notes(node):
    """Drop every key starting with "_" (author notes), at any depth."""
    if isinstance(node, dict):
        return {k: strip_notes(v) for k, v in node.items() if not (isinstance(k, str) and k.startswith("_"))}
    if isinstance(node, list):
        return [strip_notes(v) for v in node]
    return node


def load_presets(path: Path = PRESETS_TS) -> tuple[dict, dict]:
    """PALETTES and PAIRINGS from style-presets.ts (one entry per line), so presets have one source."""
    text = path.read_text(encoding="utf-8")
    palettes, pairings = {}, {}
    for m in re.finditer(r'\{\s*id:\s*"([^"]+)".*?colors:\s*\{([^}]*)\}', text):
        palettes[m.group(1)] = dict(re.findall(r'(\w+):\s*"(#[0-9a-fA-F]{3,6})"', m.group(2)))
    for m in re.finditer(r'\{\s*id:\s*"([^"]+)"[^\n]*?heading_font:\s*"([^"]+)",\s*body_font:\s*"([^"]+)"', text):
        pairings[m.group(1)] = {"heading_font": m.group(2), "body_font": m.group(3)}
    if not palettes or not pairings:
        raise ContentError(f"could not read the style presets from {path}")
    return palettes, pairings


def expand_style(style: dict | None, presets: tuple[dict, dict]) -> dict | None:
    """``palette``/``pairing`` ids -> style keys; explicit keys win."""
    if style is None:
        return None
    palettes, pairings = presets
    out: dict = {}
    if "palette" in style:
        if style["palette"] not in palettes:
            raise ContentError(f"style.palette: unknown palette {style['palette']!r}")
        out.update(palettes[style["palette"]])
    if "pairing" in style:
        if style["pairing"] not in pairings:
            raise ContentError(f"style.pairing: unknown pairing {style['pairing']!r}")
        out.update(pairings[style["pairing"]])
    out.update({k: v for k, v in style.items() if k not in STYLE_PRESET_KEYS})
    return out


def _unique(items: list, key: str, where: str) -> None:
    seen = set()
    for i, it in enumerate(items):
        v = it.get(key)
        if v in seen:
            raise ContentError(f"{where}[{i}].{key}: {v!r} is listed twice")
        seen.add(v)


def _check_text(obj: dict, fields: tuple, where: str) -> None:
    """Free-text fields: strings within the API's caps (``TEXT_CAPS``)."""
    for f in fields:
        v = obj.get(f)
        if v is None:
            continue
        if not isinstance(v, str):
            raise ContentError(f"{where}.{f}: must be a string")
        if len(v) > TEXT_CAPS[f]:
            raise ContentError(f"{where}.{f}: longer than {TEXT_CAPS[f]} characters")


def _check_keys(obj, allowed: set, where: str, required: tuple = ()) -> None:
    if not isinstance(obj, dict):
        raise ContentError(f"{where}: must be an object")
    for k in obj:
        if k not in allowed:
            raise ContentError(f"{where}.{k}: unknown key")
    for k in required:
        if obj.get(k) in (None, ""):
            raise ContentError(f"{where}.{k}: required")


def iter_blocks(blocks):
    """Every block, nested Columns children included."""
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        yield b
        props = b.get("props") or {}
        for slot in ("col_0", "col_1", "col_2"):
            yield from iter_blocks(props.get(slot))


def media_refs(node) -> set[str]:
    """Every "@ref" used as a media_id."""
    found = set()
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "media_id" and isinstance(v, str) and v.startswith("@"):
                found.add(v[1:])
            else:
                found |= media_refs(v)
    elif isinstance(node, list):
        for v in node:
            found |= media_refs(v)
    return found


def resolve_refs(node, ids: dict[str, str]):
    """Replace each {"media_id": "@ref"} with the server's media id."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "media_id" and isinstance(v, str) and v.startswith("@"):
                if v[1:] not in ids:
                    raise ContentError(f"unknown media ref {v!r}")
                out[k] = ids[v[1:]]
            else:
                out[k] = resolve_refs(v, ids)
        return out
    if isinstance(node, list):
        return [resolve_refs(v, ids) for v in node]
    return node


def page_doc(page: dict) -> dict:
    return {"schema": 1, "root": {"props": page.get("root") or {}}, "content": page.get("blocks") or []}


def check_content(content: dict, slug: str, assets_dir: Path, presets: tuple[dict, dict]) -> dict:
    """Structural checks that need no server. Returns the content with notes stripped and style expanded."""
    content = strip_notes(content)
    _check_keys(content, TOP_KEYS, "$", ("schema", "site"))
    if content["schema"] != 1:
        raise ContentError("schema: must be 1")
    site = content["site"]
    _check_keys(site, SITE_KEYS, "site", ("slug", "name", "template"))
    if site["slug"] != slug:
        raise ContentError(f"site.slug: {site['slug']!r} must match the file name {slug!r}")
    if not SLUG_RE.match(slug):
        raise ContentError(f"site.slug: invalid slug {slug!r}")
    content["style"] = expand_style(content.get("style"), presets)

    media = content.get("media") or []
    if not isinstance(media, list):
        raise ContentError("media: must be a list")
    for i, m in enumerate(media):
        _check_keys(m, MEDIA_KEYS, f"media[{i}]", ("ref", "file", "caption"))
        if not REF_RE.match(m["ref"]):
            raise ContentError(f"media[{i}].ref: use [a-z0-9-]")
        if not FILE_RE.match(m["file"]):
            raise ContentError(f"media[{i}].file: use lower-case [a-z0-9-] and .webp")
        f = assets_dir / slug / m["file"]
        if not f.is_file():
            raise ContentError(f"media[{i}].file: {f.relative_to(assets_dir.parent) if f.is_relative_to(assets_dir.parent) else f} not found")
        if f.stat().st_size > MAX_MEDIA_BYTES:
            raise ContentError(f"media[{i}].file: larger than 10 MB")
        if m.get("sort_order") is not None and (isinstance(m["sort_order"], bool) or not isinstance(m["sort_order"], int)):
            raise ContentError(f"media[{i}].sort_order: must be a whole number")
        if "in_gallery" in m and not isinstance(m["in_gallery"], bool):  # the API's strict bool (JIN-550)
            raise ContentError(f"media[{i}].in_gallery: must be true or false")
        _check_text(m, ("caption",), f"media[{i}]")
    _unique(media, "ref", "media")
    _unique(media, "file", "media")

    pages = content.get("pages") or []
    if not isinstance(pages, list) or not pages:
        raise ContentError("pages: at least one page is required")
    for i, p in enumerate(pages):
        _check_keys(p, PAGE_KEYS, f"pages[{i}]", ("path", "title", "blocks"))
        path = p["path"]
        if path != "_home" and (not PATH_RE.match(path) or path in MODULE_PATHS):
            raise ContentError(f"pages[{i}].path: {path!r} is not a valid page path")
        if not isinstance(p["blocks"], list):
            raise ContentError(f"pages[{i}].blocks: must be a list")
        _check_text(p, ("title",), f"pages[{i}]")
        seo = p.get("seo")
        if not isinstance(seo, dict) or not seo.get("title") or not seo.get("description"):
            raise ContentError(f"pages[{i}].seo: title and description are required")
        if path == SHOWCASE_PATH and seo.get("noindex") is not True:
            raise ContentError(f"pages[{i}].seo.noindex: the /{SHOWCASE_PATH}/ showcase page must be noindex")
    _unique(pages, "path", "pages")
    paths = [p["path"] for p in pages]
    order = content.get("page_order")
    if order is not None and (not isinstance(order, list) or not all(isinstance(x, str) for x in order)
                              or sorted(order) != sorted(paths)):
        raise ContentError("page_order: must be a list of every page path, each exactly once")
    if content.get("home_page") not in (None, *paths):
        raise ContentError(f"home_page: {content['home_page']!r} is not a page in this file")

    for kind, keys, key in (("posts", POST_KEYS, "slug"), ("events", EVENT_KEYS, "title")):
        items = content.get(kind) or []
        if not isinstance(items, list):
            raise ContentError(f"{kind}: must be a list")
        for i, it in enumerate(items):
            _check_keys(it, keys, f"{kind}[{i}]", (key, "title"))
            if kind == "posts" and (not isinstance(it["slug"], str) or not PATH_RE.match(it["slug"])):
                raise ContentError(f"posts[{i}].slug: use lower-case letters, digits and single hyphens")
            _check_text(it, ("title", "event_date", "venue", "location"), f"{kind}[{i}]")
        _unique(items, key, kind)

    footer = content.get("footer") or {}
    links = [l for l in footer.get("links") or []]
    links += [l for col in footer.get("columns") or [] for l in col.get("links") or []]
    # The disclaimer shows exactly once (JIN-497): in footer.text, or as the label of a link to echo9.net.
    # Count every occurrence, not just presence, so a duplicated link or sentence is caught (Codex P2).
    labelled = [l for l in links if l.get("label") == FOOTER_DISCLAIMER]
    for l in labelled:
        if (l.get("link") or {}).get("url", "").rstrip("/") != ECHO9_URL.rstrip("/"):
            raise ContentError(f'footer: a link labelled "{FOOTER_DISCLAIMER}" must point to {ECHO9_URL}')
    in_text = (footer.get("text") or "").count("9host by Echo9")
    as_link = len(labelled)
    if in_text and as_link:
        raise ContentError("footer: the disclaimer must show once; it is in both footer.text and the echo9.net link")
    if not in_text and not as_link:
        raise ContentError(f'footer: must show "{FOOTER_DISCLAIMER}" once, in footer.text or as the label '
                           f"of a link to {ECHO9_URL}")
    if in_text + as_link > 1:
        where = "footer.text" if in_text else "the footer links"
        raise ContentError(f"footer: the disclaimer must show once; it appears {in_text + as_link} times in {where}")
    if in_text and FOOTER_DISCLAIMER not in footer["text"]:
        raise ContentError(f'footer.text: use the exact wording "{FOOTER_DISCLAIMER}"')

    known = {m["ref"] for m in media}
    used = media_refs({k: content.get(k) for k in ("pages", "header", "footer", "nav")})
    if site.get("logo"):
        used.add(site["logo"])
    missing = sorted(used - known)
    if missing:
        raise ContentError(f"unknown media refs: {', '.join('@' + r for r in missing)}")
    return content


def server_validators():
    """The API's own validators (api/), imported for a preflight check before anything is sent.
    Local code only, no data access. Run from the repo venv; without them nothing is sent (exit 2),
    so a content error can't surface half-way through an --apply."""
    api_dir = str(REPO / "api")
    if api_dir not in sys.path:
        sys.path.insert(0, api_dir)
    try:
        from blocks import normalize_own_links, validate_doc
        from page_manager import validate_seo
        from reserved_slugs import RESERVED_PAGE_PATHS
        from site_chrome import validate_site_footer, validate_site_header
        from site_nav import validate_nav
        from site_style import validate_style
    except Exception as e:  # noqa: BLE001
        raise ContentError(f"can't import the API validators from api/ ({e}); run with the repo venv") from None
    return {"doc": validate_doc, "header": validate_site_header, "footer": validate_site_footer,
            "nav": validate_nav, "style": validate_style, "seo": validate_seo, "reserved": RESERVED_PAGE_PATHS,
            "own_links": normalize_own_links}


def preflight(content: dict, validators) -> None:
    """Run the server's validators on every doc, setting and page SEO, with placeholder media ids."""
    fake = {m["ref"]: f"preflight-{m['ref']}" for m in content.get("media") or []}
    for p in content["pages"]:
        if p["path"] in validators["reserved"]:
            raise ContentError(f"pages[{p['path']}].path: reserved page path")
    checks = [(key, validators[key], content[key]) for key in ("header", "footer", "nav", "style")
              if content.get(key) is not None]
    checks += [(f"pages[{p['path']}]", validators["doc"], page_doc(p)) for p in content["pages"]]
    checks += [(f"pages[{p['path']}]", lambda v: validators["seo"](v, set(fake.values())), p["seo"])
               for p in content["pages"]]
    for where, validate, value in checks:
        try:
            validate(resolve_refs(value, fake))
        except ValueError as e:
            raise ContentError(f"{where}: {getattr(e, 'path', '')}: {getattr(e, 'message', e)}") from None


def coverage(content: dict, allowed: dict | None) -> list[str]:
    """Blocks and variants used per page, then the allowed blocks the site doesn't use."""
    lines, used = [], set()
    for p in content["pages"]:
        parts = []
        for b in iter_blocks(p["blocks"]):
            t = b.get("type")
            used.add(t)
            props = b.get("props") or {}
            var = ",".join(f"{k}={props[k]}" for k in VARIANT_PROPS if k in props)
            sec = props.get("section") or {}
            if sec:
                var = ",".join(filter(None, [var, "section." + "/".join(f"{k}={v}" for k, v in sec.items()
                                                                       if k != "bg_image")]))
            parts.append(f"{t}({var})" if var else t)
        lines.append(f"  /{'' if p['path'] == '_home' else p['path'] + '/'}: {', '.join(parts) or '(no blocks)'}")
    if allowed is None:
        lines.append("  allowed_blocks: unknown (the site doesn't exist yet or has no template version)")
        return lines
    allowed_set = set(allowed)
    lines.append(f"  used {len(used & allowed_set)}/{len(allowed_set)} allowed blocks")
    if unused := sorted(allowed_set - used):
        lines.append(f"  NOT USED: {', '.join(unused)}")
    if extra := sorted(used - allowed_set):
        lines.append(f"  NOT ALLOWED (the API would still save them, but the editor won't offer them): {', '.join(extra)}")
    return lines


# --- HTTP ------------------------------------------------------------------------------------------

class Api:
    """JSON calls to the 9host API as the seed user, scoped to tenant e9demo."""

    def __init__(self, base: str, token: str, opener=urllib.request.urlopen, sleep=time.sleep):
        self.base, self.token, self.opener, self.sleep = base.rstrip("/"), token, opener, sleep

    def call(self, method: str, path: str, body=None, ok=(200, 201, 204)):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self.token}", "X-Tenant-Slug": TENANT}
        if data is not None:
            headers["Content-Type"] = "application/json"
        create = method == "POST"
        retry_on = RETRY_STATUSES_POST if create else RETRY_STATUSES
        for attempt in range(5):
            req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
            try:
                with self.opener(req, timeout=60) as resp:
                    raw = resp.read()
                    status = resp.status
            except urllib.error.HTTPError as e:
                raw, status = e.read(), e.code
            except (urllib.error.URLError, OSError) as e:  # timeouts and dropped connections
                if create or attempt == 4:  # a POST may have been applied: never resend it blind
                    raise ApiError(method, path, 0, {"error": str(getattr(e, "reason", e))}) from None
                self.sleep(2 ** attempt)
                continue
            try:
                parsed = json.loads(raw) if raw else {}
            except ValueError:
                parsed = {"raw": raw[:200].decode(errors="replace")}
            if status in ok:
                return parsed
            if status in retry_on and attempt < 4:
                self.sleep(2 ** attempt)
                continue
            raise ApiError(method, path, status, parsed)
        raise AssertionError("unreachable")

    def upload(self, presigned: dict, file: Path) -> None:
        """Multipart POST of ``file`` to the presigned S3 form (fields first, file last)."""
        boundary = uuid.uuid4().hex
        parts = []
        for k, v in presigned["fields"].items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file.name}"\r\n'
                     f"Content-Type: {ctype}\r\n\r\n".encode() + file.read_bytes() + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
        for attempt in range(3):  # same key every time, so a retry can't duplicate anything
            req = urllib.request.Request(presigned["url"], data=body, method="POST",
                                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
            try:
                with self.opener(req, timeout=120) as resp:
                    if resp.status in (200, 201, 204):
                        return
                    status, detail = resp.status, {}
            except urllib.error.HTTPError as e:
                status, detail = e.code, {"raw": e.read()[:300].decode(errors="replace")}
                if status < 500:
                    raise ApiError("POST", "s3 upload", status, detail) from None
            except (urllib.error.URLError, OSError) as e:
                status, detail = 0, {"error": str(getattr(e, "reason", e))}
            if attempt < 2:
                self.sleep(2 ** attempt)
        raise ApiError("POST", "s3 upload", status, detail)


# --- the seeder ------------------------------------------------------------------------------------

def canon(value) -> str:
    """Canonical JSON: key order and spacing never count as a difference."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def same(wanted, remote, norm=lambda v: v) -> bool:
    """``wanted`` equals ``remote`` once both went through the server's save-time normalisation ``norm``
    (stored values are already normalised, and normalising again leaves them as they are). A value
    ``norm`` rejects is compared as is, so a surprise can only cause a write, never hide one."""
    def n(v):
        try:
            return norm(v)
        except (TypeError, ValueError):
            return v
    return canon(n(wanted)) == canon(n(remote))


def _branding(value) -> dict:
    """Site PUT ``branding``: None values dropped, nothing left = no branding (sites_handler)."""
    return {k: v for k, v in (value or {}).items() if v is not None} if isinstance(value, dict) else {}


class Seeder:
    """Converge one site. In a dry run it only reads, and prints what --apply would do.

    Every write is diffed against the site as the API returns it, so a re-run with unchanged content
    makes no change and doesn't publish (JIN-482)."""

    def __init__(self, api: Api | None, content: dict, assets_dir: Path, apply: bool, out=print,
                 validators: dict | None = None):
        self.api, self.c, self.apply, self.out = api, content, apply, out
        self.v = validators or server_validators()
        self.slug = content["site"]["slug"]
        self.assets = assets_dir / self.slug
        self.changes = 0
        self.after_publish: list = []  # media deletes, run only once the publish succeeded
        self.last_edit = ""  # newest updated_at of the remote pages, posts, events and media
        self.paths = {p["path"] for p in content["pages"]}

    def _seen(self, rows: list) -> None:
        self.last_edit = max([self.last_edit, *(str(r.get("updated_at") or "") for r in rows)])

    def _own(self, value):
        """Links to the site's own host become internal links on save (normalize_own_links)."""
        return self.v["own_links"](value, {f"{self.slug}.{SITE_DOMAIN}"}, self.paths)

    def act(self, symbol: str, what: str, fn=None):
        """Record one change; perform it only on --apply."""
        self.changes += 1
        self.out(f"  {symbol} {what}")
        return fn() if (self.apply and fn) else None

    def sp(self, site_id: str, rest: str = "") -> str:
        return f"/api/tenant/sites/{site_id}{rest}"

    def run(self) -> dict:
        c, api = self.c, self.api
        sites = api.call("GET", "/api/tenant/sites").get("sites", [])
        site = next((s for s in sites if s.get("slug") == self.slug), None)
        if site is None:
            body = {"name": c["site"]["name"], "slug": self.slug, "status": "draft", "template_id": c["site"]["template"]}
            created = self.act("+", f"site {self.slug} (template {c['site']['template']})",
                               lambda: api.call("POST", "/api/tenant/sites", body)["site"])
            if not self.apply:
                self.out("  (site doesn't exist yet: everything below would be created)")
                self._plan_new()
                return {"site": None, "allowed_blocks": None}
            site = created
        site_id = site["id"]
        detail = api.call("GET", self.sp(site_id))["site"]
        if detail.get("template_id") != c["site"]["template"]:
            raise ContentError(f"site {self.slug} uses template {detail.get('template_id')!r}, the file says "
                               f"{c['site']['template']!r}; fix one of them (the script never switches templates)")
        before = detail  # the site as it was before this run wrote anything
        remote_media = api.call("GET", self.sp(site_id, "/media")).get("media", [])
        self._probe_media(remote_media)  # before the first write to an existing site
        # template_update_available: the template's published version is newer than the site's pin
        # (sites_handler._site_to_response), which is exactly when template-update would change it.
        if detail.get("template_update_available"):
            detail = self.act("~", f"template-update (pinned v{detail.get('template_version')}; pin the "
                                   "template's published version)",
                              lambda: api.call("POST", self.sp(site_id, "/template-update"))["site"]) or detail
        allowed = detail.get("allowed_blocks")
        if allowed is not None:
            bad = sorted({b.get("type") for p in c["pages"] for b in iter_blocks(p["blocks"])} - set(allowed))
            if bad:
                raise ContentError(f"blocks not in the template's allowed_blocks: {', '.join(bad)}")

        ids, keys = self._media(site_id, remote_media)
        settings = {"name": c["site"]["name"], "editor": "blocks", "style": c.get("style"),
                    "header": c.get("header"), "footer": resolve_refs(c.get("footer"), ids),
                    "nav": c.get("nav"),
                    "branding": {"logo_s3_key": keys[c["site"]["logo"]]} if c["site"].get("logo") else {}}
        if diff := self._settings_diff(settings, detail):
            self.act("~", f"site settings ({', '.join(diff)})", lambda: api.call("PUT", self.sp(site_id), settings))
        self._pages(site_id, ids)
        self._items(site_id, "posts", "slug", ("title", "body"))
        self._items(site_id, "events", "title", ("title", "event_date", "venue", "location"))
        order = {"page_order": c.get("page_order") or [p["path"] for p in c["pages"]],
                 "home_page": c.get("home_page")}
        # home_page: "_home" is the default, stored as no pointer (page_manager.validate_home_page)
        if order["page_order"] != detail.get("page_order") or \
                (order["home_page"] or "_home") != (detail.get("home_page") or "_home"):
            self.act("~", f"page order {order['page_order']}, home page {order['home_page'] or '_home'}",
                     lambda: api.call("PUT", self.sp(site_id), order))
        stale = self._unpublished(before)
        if not (self.changes or self.after_publish or stale):
            self.out("  = up to date: nothing to write or publish")
            return {"site": site_id, "allowed_blocks": allowed, "template_version": detail.get("template_version")}
        why = "" if (self.changes or self.after_publish) else f" ({stale})"
        result = self.act("*", f"publish{why}", lambda: api.call("POST", self.sp(site_id, "/publish")))
        if result:
            self.out(f"  published: {json.dumps(result.get('publish', result))[:300]}")
        # Media goes last: the S3 object disappears at once, and until this publish the live pages
        # still pointed at it. A failure above leaves the old media in place for the old pages.
        for what, fn in self.after_publish:
            self.act("-", f"{what} (after publish)", fn)
        if self.after_publish:  # media has no draft state: the gallery lists every row, so drop the deleted ones
            self.act("*", "publish again (the gallery lists every media item)",
                     lambda: api.call("POST", self.sp(site_id, "/publish")))
        return {"site": site_id, "allowed_blocks": allowed, "template_version": detail.get("template_version")}

    def _unpublished(self, detail: dict) -> str:
        """Why the live site may not match its draft even though this run changes nothing, or "".
        A publish stamps the site's published_at and updated_at with the same time; any later write to
        the site, a page, post, event or media row has a newer updated_at."""
        if detail.get("published_version") is None:
            return "never published"
        if detail.get("rolled_back_to") is not None:
            return f"live site rolled back to v{detail['rolled_back_to']}"
        published = str(detail.get("published_at") or "")
        if max(str(detail.get("updated_at") or ""), self.last_edit) > published:
            return "unpublished edits"
        return ""

    def _settings_diff(self, wanted: dict, detail: dict) -> list[str]:
        """The site PUT fields whose saved value differs from ``wanted``, normalised as the site PUT does."""
        v = self.v

        def chrome(key):
            def norm(x):
                if x is None:  # null removes the field; the detail then leaves it out
                    return None
                out = v[key](x)
                return self._own(out) if key in ("footer", "nav") else out
            return norm
        norms = {"name": lambda x: str(x or "").strip(), "editor": lambda x: x or "richtext",
                 "style": lambda x: None if x is None else v["style"](x),
                 "header": chrome("header"), "footer": chrome("footer"), "nav": chrome("nav"),
                 "branding": _branding}
        return [k for k in wanted if not same(wanted[k], detail.get(k), norms[k])]

    def _plan_new(self):
        c = self.c
        self.act("~", "template-update, site settings")
        for m in c.get("media") or []:
            self.act("+", f"media {m['file']}")
        for p in c["pages"]:
            self.act("+", f"page {p['path']}")
        for kind, key in (("posts", "slug"), ("events", "title")):
            for it in c.get(kind) or []:
                self.act("+", f"{kind[:-1]} {it[key]}")
        self.act("*", "publish")

    def _hides_media(self) -> list[str]:
        """Files the content keeps out of the gallery (``in_gallery: false``)."""
        return [m["file"] for m in self.c.get("media") or [] if gallery_flag(m) is False]

    def _probe_media(self, rows: list) -> None:
        """Capability probe (JIN-550): an API without the media ``in_gallery`` field ignores it, so the
        hidden logos would stay in the gallery and every run would see a difference and republish. When
        the file hides any media, every row the API returns must carry the field. Reads only."""
        hidden = self._hides_media()
        old = [r.get("s3_key") or r.get("id") for r in rows if "in_gallery" not in r]
        if hidden and old:
            raise UnsupportedApi(
                f"the media API doesn't return in_gallery (e.g. {old[0]}): it predates JIN-552, and the file "
                f"sets in_gallery: false on {len(hidden)} media ({', '.join(hidden[:3])}"
                f"{', …' if len(hidden) > 3 else ''}). Nothing was written for this site; deploy the API first")

    def _media(self, site_id: str, remote: list) -> tuple[dict, dict]:
        """Upload missing files, update caption, order, status and ``in_gallery``, delete media not in the
        file. ``remote`` is the site's media list. Returns ref -> id, ref -> s3_key."""
        api, ids, keys = self.api, {}, {}
        self._seen(remote)
        by_file: dict[str, list] = {}
        for r in remote:
            by_file.setdefault(_file_of(r.get("s3_key") or ""), []).append(r)
        wanted = {m["file"] for m in self.c.get("media") or []}
        hides = bool(self._hides_media())
        for m in self.c.get("media") or []:
            # in_gallery always explicit, so the file wins over the editor's "show in gallery" toggle
            fields = {"caption": m["caption"], "sort_order": m.get("sort_order"), "status": PUBLISHED,
                      "in_gallery": gallery_flag(m)}
            rows = sorted(by_file.get(m["file"], []), key=lambda r: r.get("created_at") or "")
            if rows:
                row = rows[0]
                for dup in rows[1:]:
                    self.after_publish.append((f"media {m['file']} (duplicate {dup['id']})",
                                               lambda d=dup: api.call("DELETE", self.sp(site_id, f"/media/{d['id']}"))))
                # a row without the key is from an API that has no in_gallery (the probe allowed it: the
                # file hides nothing), where every row shows: true
                diff = [k for k, differs in (
                    ("caption", (row.get("caption") or "") != m["caption"]),
                    ("status", row.get("status") != PUBLISHED),
                    ("sort_order", _num(row.get("sort_order")) != _num(m.get("sort_order"))),
                    ("in_gallery", row.get("in_gallery", True) is not fields["in_gallery"])) if differs]
                if diff:
                    self.act("~", f"media {m['file']} ({', '.join(diff)})",
                             lambda r=row, f=fields: api.call("PUT", self.sp(site_id, f"/media/{r['id']}"), f))
                ids[m["ref"]], keys[m["ref"]] = row["id"], row["s3_key"]
                continue
            path = self.assets / m["file"]

            def create(m=m, path=path, fields=fields):
                up = api.call("POST", self.sp(site_id, "/upload-url"),
                              {"content_length": path.stat().st_size, "filename": m["file"]})
                api.upload(up, path)
                row = api.call("POST", self.sp(site_id, "/media"), {"s3_key": up["key"], **fields})["media"]
                if hides and "in_gallery" not in row:  # the probe for a site that had no media yet
                    raise UnsupportedApi(
                        f"the media API doesn't return in_gallery: it predates JIN-552, and the file sets "
                        f"in_gallery: false. Stopped after uploading {m['file']}; deploy the API, then re-run")
                return row
            row = self.act("+", f"media {m['file']} ({path.stat().st_size} bytes)", create)
            ids[m["ref"]] = row["id"] if row else f"@{m['ref']}"
            keys[m["ref"]] = row["s3_key"] if row else f"@{m['ref']}"
        for f, rows in sorted(by_file.items()):
            if f not in wanted:
                for r in rows:
                    self.after_publish.append((f"media {r.get('s3_key')}",
                                               lambda r=r: api.call("DELETE", self.sp(site_id, f"/media/{r['id']}"))))
        if not self.apply:  # dry run: refs of media not uploaded yet stay symbolic
            ids = {**{m["ref"]: f"@{m['ref']}" for m in self.c.get("media") or []}, **ids}
        return ids, keys

    def _pages(self, site_id: str, ids: dict) -> None:
        api = self.api
        rows = api.call("GET", self.sp(site_id, "/pages")).get("pages", [])
        self._seen(rows)
        remote = {p["path"]: p for p in rows}
        for p in self.c["pages"]:
            # In a dry run, media not uploaded yet keeps its "@ref" id, so its pages show as changed.
            body = {"title": p["title"], "doc": resolve_refs(page_doc(p), ids),
                    "seo": resolve_refs(p.get("seo"), ids), "status": PUBLISHED}
            if p["path"] in remote:
                if diff := self._page_diff(site_id, body, remote[p["path"]], set(ids.values())):
                    self.act("~", f"page {p['path']} ({', '.join(diff)})",
                             lambda p=p, b=body: api.call("PUT", self.sp(site_id, f"/pages/{p['path']}"), b))
            else:
                self.act("+", f"page {p['path']}",
                         lambda b=body, p=p: api.call("POST", self.sp(site_id, "/pages"), {"path": p["path"], **b}))
        wanted = {p["path"] for p in self.c["pages"]}
        for path in sorted(set(remote) - wanted):
            self.act("-", f"page {path}", lambda path=path: api.call("DELETE", self.sp(site_id, f"/pages/{path}")))

    def _page_diff(self, site_id: str, body: dict, row: dict, media_ids: set) -> list[str]:
        """The page PUT fields whose saved value differs from ``body``. The page list has no ``doc``, so
        it is read per page, and only when the listed fields already match."""
        v = self.v
        diff = [k for k, norm in (("title", lambda x: x or ""), ("status", lambda x: x or "DRAFT"),
                                  ("seo", lambda x: v["seo"](x, media_ids)))
                if not same(body[k], row.get(k), norm)]
        if diff:
            return diff
        saved = self.api.call("GET", self.sp(site_id, f"/pages/{row['path']}")).get("page", {})
        # validate_doc fills defaults and sanitises rich text; own-host links become internal links
        if not same(body["doc"], saved.get("doc"), lambda d: self._own(v["doc"](d))):
            return ["doc"]
        return []

    def _items(self, site_id: str, kind: str, key: str, fields: tuple) -> None:
        """Posts (by slug) and events (by title): create, update when a field differs, delete the rest."""
        api = self.api
        remote: dict[str, list] = {}
        rows_now = api.call("GET", self.sp(site_id, f"/{kind}")).get(kind, [])
        self._seen(rows_now)
        for r in rows_now:
            remote.setdefault(r.get(key), []).append(r)
        for it in self.c.get(kind) or []:
            body = {f: it.get(f, "") for f in fields} | {"status": PUBLISHED}
            rows = sorted(remote.pop(it[key], []), key=lambda r: r.get("created_at") or "")
            if rows:
                for dup in rows[1:]:
                    self.act("-", f"{kind[:-1]} {it[key]} (duplicate)",
                             lambda d=dup: api.call("DELETE", self.sp(site_id, f"/{kind}/{d['id']}")))
                if any((rows[0].get(f) or "") != (body[f] or "") for f in body):
                    self.act("~", f"{kind[:-1]} {it[key]}",
                             lambda r=rows[0], b=body: api.call("PUT", self.sp(site_id, f"/{kind}/{r['id']}"), b))
            else:
                create = {**body, key: it[key]} if key not in body else body
                self.act("+", f"{kind[:-1]} {it[key]}",
                         lambda b=create: api.call("POST", self.sp(site_id, f"/{kind}"), b))
        for k, rows in sorted(remote.items(), key=lambda kv: str(kv[0])):
            for r in rows:
                self.act("-", f"{kind[:-1]} {k}", lambda r=r: api.call("DELETE", self.sp(site_id, f"/{kind}/{r['id']}")))


def _file_of(s3_key: str) -> str:
    """``e9demo/{site}/{8 hex}-{file}`` -> ``{file}`` (the upload prefix is stripped)."""
    name = s3_key.rsplit("/", 1)[-1]
    return name.split("-", 1)[1] if re.match(r"^[0-9a-f]{8}-", name) else name


def _num(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return v


# --- CLI -------------------------------------------------------------------------------------------

def content_files(content_dir: Path, sites: list[str] | None) -> list[Path]:
    files = sorted(p for p in (content_dir / "content").glob("*.json") if not p.name.startswith("_"))
    if sites:
        by_slug = {p.stem: p for p in files}
        missing = [s for s in sites if s not in by_slug]
        if missing:
            raise ContentError(f"no content file for: {', '.join(missing)}")
        files = [by_slug[s] for s in sites]
    return files


def login(env=os.environ) -> str:
    if env.get("NINEHOST_ACCESS_TOKEN"):
        return env["NINEHOST_ACCESS_TOKEN"]
    password = env.get("E9DEMO_SEED_PASSWORD")
    if not password:
        raise ContentError("set E9DEMO_SEED_PASSWORD (or NINEHOST_ACCESS_TOKEN); never pass it as an argument")
    return srp_login(COGNITO_POOL, COGNITO_CLIENT, env.get("SEED_USERNAME") or DEFAULT_USER, password)["AccessToken"]


def git_commit() -> str:
    try:
        sha = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--", "demo-sites", "scripts"],
                               capture_output=True, text=True).stdout.strip()
        return sha + (" (+ uncommitted changes in demo-sites/ or scripts/)" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main(argv=None, env=os.environ, api_factory=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write to prod (default: dry run, reads only)")
    ap.add_argument("--site", action="append", metavar="SLUG", help="only this site (repeatable)")
    ap.add_argument("--offline", action="store_true", help="local checks and coverage only, no network")
    ap.add_argument("--content-dir", type=Path, default=DEFAULT_CONTENT_DIR)
    ap.add_argument("--api", default=env.get("NINEHOST_API_URL") or DEFAULT_API)
    args = ap.parse_args(argv)
    if args.apply and args.offline:
        ap.error("--apply and --offline are mutually exclusive")

    mode = "OFFLINE" if args.offline else ("APPLY" if args.apply else "DRY RUN")
    print(f"seed_demo_sites: {mode}, tenant {TENANT}, commit {git_commit()}")
    try:
        files = content_files(args.content_dir, args.site)
        if not files:
            print("no content files")
            return 0
        presets = load_presets()
        validators = server_validators()
        contents = []
        for f in files:
            try:
                raw = json.loads(f.read_text(encoding="utf-8"))
            except ValueError as e:
                raise ContentError(f"{f.name}: invalid JSON: {e}") from None
            try:
                c = check_content(raw, f.stem, args.content_dir / "assets", presets)
                preflight(c, validators)
            except ContentError as e:
                raise ContentError(f"{f.name}: {e}") from None
            contents.append(c)
    except ContentError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if args.offline:
        for c in contents:
            print(f"\n{c['site']['slug']} (offline): content OK")
            for line in coverage(c, None):
                print(line)
        return 0

    try:
        api = api_factory() if api_factory else Api(args.api, login(env))
    except (ContentError, CognitoAuthError) as e:
        print(f"error: login failed: {e}", file=sys.stderr)
        return 1 if isinstance(e, CognitoAuthError) else 2

    failed = []
    for n, c in enumerate(contents):
        slug = c["site"]["slug"]
        print(f"\n{slug} -> https://{slug}.echo9.net ({c['site']['template']})")
        seeder = Seeder(api, c, args.content_dir / "assets", args.apply, validators=validators)
        try:
            info = seeder.run()
        except UnsupportedApi as e:  # the same API serves every site: stop the run
            print(f"  FAILED: {e}", file=sys.stderr)
            rest = [x["site"]["slug"] for x in contents[n + 1:]]
            print(f"\nstopped: the API lacks a field the content uses"
                  + (f"; not run: {', '.join(rest)}" if rest else "")
                  + (f"; failed earlier: {', '.join(failed)}" if failed else ""), file=sys.stderr)
            return 1
        except (ApiError, ContentError) as e:
            print(f"  FAILED: {e}", file=sys.stderr)
            failed.append(slug)
            continue
        except Exception as e:  # noqa: BLE001 - one site's surprise must not stop the others
            print(f"  FAILED: unexpected {type(e).__name__}: {e}", file=sys.stderr)
            failed.append(slug)
            continue
        print(f"  {seeder.changes} change(s) {'applied' if args.apply else 'planned'}"
              + (f"; template version {info['template_version']}" if info.get("template_version") else ""))
        print("  coverage:")
        for line in coverage(c, info.get("allowed_blocks")):
            print("  " + line)
    if failed:
        print(f"\nfailed: {', '.join(failed)}", file=sys.stderr)
        return 1
    print("\nDone." if args.apply else "\nDry run only: nothing was written. Re-run with --apply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
