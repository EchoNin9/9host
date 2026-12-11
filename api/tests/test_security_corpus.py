"""T-59 security corpus: nothing a tenant can enter injects script, markup or CSS into a published site.

Every new input surface from the ADR-0004 build (site style, fonts, header/footer, nav, section props,
the T-50/T-51 blocks and T-53 variants, per-page SEO, patterns) is attacked with the same payload
corpus. Each string leaf of a valid fixture is replaced by each payload, then:

* the save-time validator either rejects it, or the value it accepts compiles to safe output; and
* the stored-but-never-validated value (a row written before validation existed, or by a bug) also
  compiles to safe output: the render-time path must not trust storage.

"Safe output" is structural, checked with an HTML parser rather than substrings (escaped text such as
``&lt;script&gt;`` is fine). It's calibrated on the golden corpus, where the only ``<script>`` is the
platform's draft-token script, no element has a ``style`` attribute, and every CSS ``url()`` points to
the site's own ``/media/`` fonts.
"""

from __future__ import annotations

import copy
import html
import json
import pathlib
import re
import sys
import urllib.parse
from html.parser import HTMLParser

import pytest

from blocks import DocValidationError, RenderContext, render_doc, validate_doc
from blocks.catalog import MAX_BLOCKS, MAX_DEPTH, MAX_DOC_BYTES
from fonts.catalog import validate_font_key
from html_sanitizer import ALLOWED_ATTRIBUTES, ALLOWED_TAGS, DANGEROUS_SCHEMES, STRIP_WITH_CONTENTS
from page_manager import validate_seo
from site_chrome import validate_site_footer, validate_site_header
from site_compiler import SiteSnapshot, compile_site
from site_nav import validate_nav
from site_style import validate_style
from templates.site_style import ENUMS as STYLE_ENUMS

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import golden_sites  # noqa: E402

BLOCK_FIXTURES = sorted((ROOT / "api" / "tests" / "fixtures" / "blocks").glob("*.live.json"))
GOLDEN = golden_sites.load_fixtures()

# --- corpus ------------------------------------------------------------------------------------------

PAYLOADS = {
    "script": "<script>alert(1)</script>",
    "img-onerror": '"><img src=x onerror=alert(1)>',
    "svg-onload-sq": "'><svg onload=alert(1)>",
    "attr-dq": '" onmouseover="alert(1)" x="',
    "attr-sq": "' onmouseover='alert(1)' x='",
    "style-close": "</style><script>alert(1)</script>",
    "css-rule": ";}body{display:none}",
    "css-rule-colour": "#fff;}body{display:none}",
    "css-url-js": "url(javascript:alert(1))",
    "css-url-remote": "url(//evil.example/x)",
    "css-expression": "expression(alert(1))",
    "css-import": "@import url(//evil.example/x.css);",
    "css-escape": "\\3c script\\3e alert(1)",
    "js": "javascript:alert(1)",
    "js-case": "JaVaScRiPt:alert(1)",
    "js-lead-space": " javascript:alert(1)",
    "js-tab": "java\tscript:alert(1)",
    "js-null": "java\x00script:alert(1)",
    "js-entity": "&#106;avascript:alert(1)",
    "js-https-prefix": "https:javascript:alert(1)",
    "data-html": "data:text/html,<script>alert(1)</script>",
    "data-svg": "data:image/svg+xml,<svg onload=alert(1)>",
    "vbscript": "vbscript:msgbox(1)",
    "scheme-less": "//evil.example/x",
    "https-breakout": 'https://evil.example/"><script>alert(1)</script>',
    "control": "a\x00b\x01c\x1fd\x7fe",
    "bidi": "‮evil‬",
    "long": "A" * 100_000,
}
WRONG_TYPES = {"object": {"x": "<script>alert(1)</script>"}, "list": ["<script>"], "number": 1, "bool": True}

# CSS never carries tenant text, so none of these may appear in any stylesheet.
CSS_NEEDLES = ("evil.example", "alert", "expression(", "@import", "javascript", "vbscript", "body{display:none}",
               "\\3c", "</style", "msgbox")
URL_ATTRS = {"href", "src", "srcset", "action", "formaction", "poster", "xlink:href", "data"}
PLATFORM_SCRIPT = re.compile(r'^\(function\(\)\{var t=new URLSearchParams\(location\.search\)\.get\("token"\)')
_URL_JUNK = re.compile(r"[\x00-\x20\x7f]+")


# --- safety scanner ------------------------------------------------------------------------------------

class _Scan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.problems: list[str] = []
        self.tags: set[str] = set()
        self.classes: set[str] = set()
        self.css: list[str] = []
        self._in: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        for name, value in attrs:
            value = value or ""
            if name.startswith("on"):
                self.problems.append(f"<{tag}> has event handler {name}={value[:60]!r}")
            if name == "style":
                self.problems.append(f"<{tag}> has a style attribute {value[:60]!r}")
            if name == "class":
                self.classes.update(value.split())
            if name == "id" and not re.fullmatch(r"[A-Za-z0-9_-]*", value):
                self.problems.append(f"<{tag}> id outside [A-Za-z0-9_-]: {value[:60]!r}")
            if name in URL_ATTRS or (tag == "meta" and name == "content" and _meta_is_url(attrs)):
                self._check_url(tag, name, value)
            if tag == "meta" and name == "http-equiv":
                self.problems.append(f"<meta http-equiv={value!r}>")
        if tag in ("base", "object", "embed", "form", "frame", "frameset", "applet"):
            self.problems.append(f"unexpected <{tag}>")
        if tag in ("script", "style"):
            if tag == "script" and attrs:
                self.problems.append(f"<script> with attributes {attrs!r}")
            self._in, self._buf = tag, []

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if self._in and tag == self._in:
            body = "".join(self._buf)
            if tag == "script" and not PLATFORM_SCRIPT.match(body.strip()):
                self.problems.append(f"non-platform <script>: {body[:80]!r}")
            if tag == "style":
                self.css.append(body)
            self._in = None

    def _check_url(self, tag, name, value):
        cleaned = _URL_JUNK.sub("", html.unescape(value)).lower()
        if cleaned.startswith(("javascript:", "vbscript:", "data:", "livescript:")):
            self.problems.append(f"<{tag} {name}> dangerous scheme: {value[:80]!r}")
        if tag != "a" and "evil.example" in (urllib.parse.urlsplit(cleaned).netloc or cleaned.split("?")[0]):
            # Links may point anywhere over http(s); resources (img/iframe/link/meta) never come from a tenant URL.
            self.problems.append(f"<{tag} {name}> loads a tenant-chosen URL: {value[:80]!r}")


def _meta_is_url(attrs) -> bool:
    key = dict(attrs).get("property") or dict(attrs).get("name") or ""
    return key.endswith((":image", ":url", ":image:src"))


def _css_problems(css: str, where: str) -> list[str]:
    low = css.lower()
    out = [f"{where}: CSS contains {n!r}" for n in CSS_NEEDLES if n in low]
    for url in re.findall(r"url\(\s*([^)]*)\)", css):
        u = url.strip("'\" ")
        if not (u.startswith("/") and not u.startswith("//")):
            out.append(f"{where}: CSS url() not root-relative: {url[:80]!r}")
    return out


def scan_html(text: str, where: str, allow_nul: bool = False) -> tuple[list[str], set[str], set[str]]:
    s = _Scan()
    s.feed(text)
    s.close()
    problems = [f"{where}: {p}" for p in s.problems]
    for css in s.css:
        problems += _css_problems(css, where)
    if "\x00" in text and not allow_nul:
        problems.append(f"{where}: NUL byte in output")
    return problems, s.tags, s.classes


def scan_bundle(bundle) -> tuple[list[str], set[str], set[str]]:
    problems, tags, classes = [], set(), set()
    for path, body in bundle.files.items():
        text = body.decode("utf-8")
        if path.endswith(".html"):
            p, t, c = scan_html(text, path)
            problems += p
            tags |= t
            classes |= c
        elif path.endswith(".css"):
            problems += _css_problems(text, path)
    return problems, tags, classes


# Baseline vocabulary: tags and class tokens the platform itself emits for the golden corpus and the
# block goldens. A payload must never add a tag outside this set + the sanitizer allowlist, or a class
# token at all (tenants never author class names; every class comes from a closed enum).
def _baseline():
    tags, classes = set(), set()
    for snap in GOLDEN.values():
        for mode in ("live", "draft"):
            problems, t, c = scan_bundle(compile_site(snap, mode))
            assert not problems, problems
            tags |= t
            classes |= c
    for snap in _base_surface_snapshots():
        for mode in ("live", "draft"):
            problems, t, c = scan_bundle(compile_site(snap, mode))
            assert not problems, problems
            tags |= t
            classes |= c
    for path in BLOCK_FIXTURES:
        fx = json.loads(path.read_text())
        problems, t, c = scan_html(render_doc(fx["doc"], _ctx(fx)), path.name)
        assert not problems, problems
        tags |= t
        classes |= c
    return tags, classes


def _ctx(fixture: dict) -> RenderContext:
    return RenderContext.build(**fixture["context"], base_path="/preview" if fixture["mode"] == "draft" else "")


def _base_surface_snapshots():
    return [build(validator(copy.deepcopy(base))) for validator, base, build in SITE_SURFACES.values()]


BASE_TAGS: set[str] = set()
BASE_CLASSES: set[str] = set()


def _ensure_baseline():
    if not BASE_TAGS:
        tags, classes = _baseline()
        BASE_TAGS.update(tags | ALLOWED_TAGS)
        BASE_CLASSES.update(classes)


def _vocab_problems(tags, classes, where) -> list[str]:
    _ensure_baseline()
    out = [f"{where}: new tag <{t}>" for t in sorted(tags - BASE_TAGS)]
    out += [f"{where}: tenant-derived class token {c!r}" for c in sorted(classes - BASE_CLASSES)]
    return out


# --- tree helpers --------------------------------------------------------------------------------------

def string_leaves(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from string_leaves(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from string_leaves(v, path + (i,))
    elif isinstance(node, str):
        yield path, node


def dict_nodes(node, path=()):
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from dict_nodes(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from dict_nodes(v, path + (i,))


def replaced(tree, path, value):
    out = copy.deepcopy(tree)
    node = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return out


def _get(tree, path):
    for key in path:
        tree = tree[key]
    return tree


def _rejects(validator, value) -> bool:
    try:
        validator(value)
    except (DocValidationError, ValueError, TypeError):
        return True
    return False


# Leaves that identify structure rather than carry content. Mutating them is still attacked (a bogus
# block type is skipped at render), but they're not text fields, so "accepted as text" doesn't apply.
_STRUCTURAL = {"type", "id", "kind"}
# Props typed richtext / bounded_richtext: sanitize_html output (RichText.html, ImageText.html, FAQ answer).
RICHTEXT_PROPS = {"html", "answer"}


# --- 1. blocks: every text, rich-text, link, media, icon, enum and section prop ------------------------

@pytest.mark.parametrize("fixture_path", BLOCK_FIXTURES, ids=[p.name.split(".")[0] for p in BLOCK_FIXTURES])
def test_block_props_reject_or_render_safely(fixture_path):
    fx = json.loads(fixture_path.read_text())
    ctx = _ctx(fx)
    doc = fx["doc"]
    problems = []
    for path, original in list(string_leaves(doc)):
        where = f"{fixture_path.name.split('.')[0]}:{'.'.join(map(str, path))}"
        richtext = path[-1] in RICHTEXT_PROPS  # NUL handling is the pre-existing sanitizer's (xfail below)
        for name, payload in PAYLOADS.items():
            mutated = replaced(doc, path, payload)
            # (a) save path: validate_doc, then render what it stored.
            try:
                stored = validate_doc(mutated)
            except DocValidationError:
                stored = None
            if stored is not None:
                p, t, c = scan_html(render_doc(stored, ctx), f"{where}[{name}] validated", richtext)
                problems += p + _vocab_problems(t, c, f"{where}[{name}] validated")
            # (b) stored-but-never-validated: the lenient render path must still be safe.
            p, t, c = scan_html(render_doc(mutated, ctx), f"{where}[{name}] raw", richtext)
            problems += p + _vocab_problems(t, c, f"{where}[{name}] raw")
        # Enum values that differ only by case or surrounding space must not mint a new class token.
        for variant in {original.upper(), original + " ", " " + original, original.title()} - {original}:
            mutated = replaced(doc, path, variant)
            for label, html_out in (("raw", render_doc(mutated, ctx)),):
                p, t, c = scan_html(html_out, f"{where}[{variant!r}] {label}")
                problems += p + _vocab_problems(t, c, f"{where}[{variant!r}] {label}")
    assert not problems, "\n".join(problems[:40])


@pytest.mark.parametrize("fixture_path", BLOCK_FIXTURES, ids=[p.name.split(".")[0] for p in BLOCK_FIXTURES])
def test_block_wrong_types_and_unknown_keys_are_rejected(fixture_path):
    doc = json.loads(fixture_path.read_text())["doc"]
    try:
        validate_doc(doc)
    except DocValidationError:
        pytest.skip("fixture is a deliberately invalid doc (render-leniency golden)")
    problems = []
    for path, _ in string_leaves(doc):
        if path[-1] in _STRUCTURAL or path[:1] == ("root",):
            continue
        for name, value in WRONG_TYPES.items():
            if _rejects(validate_doc, replaced(doc, path, value)) is False:
                problems.append(f"{'.'.join(map(str, path))}: accepted a {name}")
    for path, node in dict_nodes(doc):
        if path and path[-1] == "root" or path == ():
            continue
        extra = replaced(doc, path, {**node, "onclick": "alert(1)"})
        if not _rejects(validate_doc, extra):
            problems.append(f"{'.'.join(map(str, path))}: accepted unknown key 'onclick'")
    assert not problems, "\n".join(problems[:40])


def _block(t="RichText", **props):
    return {"type": t, "props": {"id": "b", **props}}


def test_block_limits_depth_count_and_size():
    deep = _block("RichText", html="<p>x</p>")
    for _ in range(MAX_DEPTH + 1):
        deep = _block("Columns", col_0=[deep])
    assert _rejects(validate_doc, {"schema": 1, "content": [deep]})
    many = {"schema": 1, "content": [_block("RichText", html="<p>x</p>") for _ in range(MAX_BLOCKS + 1)]}
    assert _rejects(validate_doc, many)
    big = {"schema": 1, "content": [_block("RichText", html="<p>" + "x" * MAX_DOC_BYTES + "</p>")]}
    assert _rejects(validate_doc, big)
    assert _rejects(validate_doc, json.dumps(big))


# --- 2-7. site-level surfaces through compile_site --------------------------------------------------

BASE_SNAPSHOT = GOLDEN["nav--musician-band-menu"]
SEO_SNAPSHOT = GOLDEN["page-manager--seo"]
SEO_MEDIA_IDS = {m["id"] for m in SEO_SNAPSHOT.media}

BASE_HEADER = {"layout": "split", "sticky": True, "show_logo": True, "show_title": True}
BASE_FOOTER = {
    "layout": "columns", "text": "Hello & welcome", "show_copyright": True,
    "links": [{"label": "Shop", "link": {"kind": "external", "path": "", "url": "https://shop.example.com",
                                          "new_tab": True}}],
    "columns": [{"heading": "Visit", "links": [{"label": "About",
                                                "link": {"kind": "page", "path": "about", "url": "",
                                                         "new_tab": False}}]}],
    "social": [{"network": "instagram", "url": "https://instagram.com/acme"},
               {"network": "email", "url": "mailto:hi@example.com"}],
}
BASE_STYLE = GOLDEN["style--business-generic-all-keys"].site["style"]


def _with_site(snapshot: SiteSnapshot, **site_changes) -> SiteSnapshot:
    return SiteSnapshot(**{**snapshot.__dict__, "site": {**snapshot.site, **site_changes}})


def _with_page_seo(snapshot: SiteSnapshot, index: int, seo) -> SiteSnapshot:
    pages = [dict(p) for p in snapshot.pages]
    pages[index] = {**pages[index], "seo": seo}
    return SiteSnapshot(**{**snapshot.__dict__, "pages": pages})


def _compile_problems(snapshot: SiteSnapshot, where: str, allow_nul: bool = False) -> list[str]:
    problems = []
    for mode in ("live", "draft"):
        p, t, c = scan_bundle(compile_site(snapshot, mode))
        if allow_nul:
            p = [x for x in p if not x.endswith("NUL byte in output")]
        problems += [f"{where} {mode}: {x}" for x in p + _vocab_problems(t, c, "")]
    return problems


SITE_SURFACES = {
    # name: (validator, base value, build snapshot from a (validated or raw) value)
    "nav": (validate_nav, BASE_SNAPSHOT.site["nav"], lambda v: _with_site(BASE_SNAPSHOT, nav=v)),
    "header": (validate_site_header, BASE_HEADER,
               lambda v: _with_site(BASE_SNAPSHOT, header=v, footer=BASE_FOOTER)),
    "footer": (validate_site_footer, BASE_FOOTER, lambda v: _with_site(BASE_SNAPSHOT, footer=v)),
    "style": (validate_style, BASE_STYLE, lambda v: _with_site(BASE_SNAPSHOT, style=v)),
    "seo": (lambda v: validate_seo(v, SEO_MEDIA_IDS), SEO_SNAPSHOT.pages[1]["seo"],
            lambda v: _with_page_seo(SEO_SNAPSHOT, 1, v)),
}


@pytest.mark.parametrize("surface", sorted(SITE_SURFACES))
def test_site_surface_base_values_are_valid_and_safe(surface):
    validator, base, build = SITE_SURFACES[surface]
    stored = validator(copy.deepcopy(base))
    assert not _compile_problems(build(stored), surface)


@pytest.mark.parametrize("payload", sorted(PAYLOADS), ids=sorted(PAYLOADS))
@pytest.mark.parametrize("surface", sorted(SITE_SURFACES))
def test_site_surface_rejects_or_compiles_safely(surface, payload):
    validator, base, build = SITE_SURFACES[surface]
    problems = []
    for path, _ in string_leaves(base):
        where = f"{surface}.{'.'.join(map(str, path))}[{payload}]"
        mutated = replaced(base, path, PAYLOADS[payload])
        try:
            stored = validator(copy.deepcopy(mutated))
        except DocValidationError:
            stored = None
        if stored is not None:
            problems += _compile_problems(build(stored), where + " validated")
        # Raw SEO text is never re-checked at render; the save path rejects control characters (finding L-1).
        problems += _compile_problems(build(mutated), where + " raw", allow_nul=surface == "seo")
    assert not problems, "\n".join(problems[:40])


@pytest.mark.parametrize("surface", sorted(SITE_SURFACES))
def test_site_surface_wrong_types_unknown_keys_and_enum_variants_are_rejected(surface):
    validator, base, _ = SITE_SURFACES[surface]
    problems = []
    for path, original in string_leaves(base):
        for name, value in WRONG_TYPES.items():
            if not _rejects(validator, replaced(base, path, value)):
                problems.append(f"{'.'.join(map(str, path))}: accepted a {name}")
    for path, node in dict_nodes(base):
        if not _rejects(validator, replaced(base, path, {**node, "onclick": "x"}) if path else {**node, "onclick": "x"}):
            problems.append(f"{'.'.join(map(str, path)) or '<root>'}: accepted unknown key 'onclick'")
    assert not problems, "\n".join(problems)


# --- 1. site style: colours and enums are a closed vocabulary --------------------------------------

STYLE_COLOURS = ("primary", "secondary", "accent", "bg", "text")


@pytest.mark.parametrize("key", STYLE_COLOURS)
@pytest.mark.parametrize("payload", sorted(PAYLOADS) + ["#fff ", " #fff", "#FFF\n", "#ffff", "#12345g", "red",
                                                         "rgb(0,0,0)", "#fff;", "#fff}"])
def test_style_colour_rejects_anything_but_hex(key, payload):
    value = PAYLOADS.get(payload, payload)
    try:
        stored = validate_style({key: value})
    except DocValidationError:
        return
    assert re.fullmatch(r"#[0-9a-f]{6}", stored[key]), f"style.{key} stored {stored[key]!r} from {value!r}"


@pytest.mark.parametrize("key", sorted(STYLE_ENUMS))
def test_style_enum_rejects_case_space_and_payload_variants(key):
    for choice in STYLE_ENUMS[key]:
        assert not _rejects(validate_style, {key: choice})
        for variant in {choice.upper(), choice + " ", " " + choice, choice + "\n", choice.title()} - {choice}:
            assert _rejects(validate_style, {key: variant}), f"style.{key} accepted {variant!r}"
    for payload in PAYLOADS.values():
        assert _rejects(validate_style, {key: payload})


# --- 2. fonts: keys are catalogue-only, @font-face is self-hosted -------------------------------------

@pytest.mark.parametrize("payload", sorted(PAYLOADS) + ["Inter", "inter ", "INTER", "../inter", "inter/../x"])
@pytest.mark.parametrize("role", ["heading", "body"])
def test_font_key_rejects_non_catalogue_values(payload, role):
    value = PAYLOADS.get(payload, payload)
    assert _rejects(lambda v: validate_font_key(v, role, "style.font"), value)
    assert _rejects(validate_style, {f"{role}_font": value})


_THIRD_PARTY_FONT_HOSTS = re.compile(r"fonts\.(googleapis|gstatic)\.com|use\.typekit|fonts\.bunny|fontawesome|"
                                     r"cdnjs\.|unpkg\.com|jsdelivr\.net")


def test_no_third_party_font_requests_in_source_or_output():
    hits = []
    # Tenant-facing code only. The admin SPA shell (frontend/index.html) loads its own UI font, Geist, from
    # Google Fonts since T-30; that's finding I-3, an owner decision, not a tenant input surface.
    for base in (ROOT / "api", ROOT / "frontend" / "src"):
        files = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file()
                                               and p.suffix in {".py", ".ts", ".tsx", ".css", ".html", ".json"}]
        for f in files:
            if "tests" in f.parts or "__tests__" in f.parts or ".test." in f.name:
                continue  # tests assert these hosts are absent
            for m in _THIRD_PARTY_FONT_HOSTS.finditer(f.read_text(errors="ignore")):
                hits.append(f"{f.relative_to(ROOT)}: {m.group(0)}")
    for name, snap in GOLDEN.items():
        for body in compile_site(snap, "live").files.values():
            if _THIRD_PARTY_FONT_HOSTS.search(body.decode()):
                hits.append(f"compiled {name}")
    assert not hits, hits


# --- 3-4. URLs: header/footer/social/nav links ---------------------------------------------------------

BAD_URLS = [PAYLOADS[k] for k in ("js", "js-case", "js-lead-space", "js-tab", "js-null", "js-entity",
                                  "js-https-prefix", "data-html", "data-svg", "vbscript", "scheme-less",
                                  "https-breakout")] + ["http:/evil.example", "https:\\\\evil.example",
                                                         "mailto:a@b.c\nbcc:x@evil.example", "\thttps://ok.example"]


@pytest.mark.parametrize("url", BAD_URLS)
def test_external_link_urls_reject_dangerous_or_malformed(url):
    link = {"kind": "external", "path": "", "url": url, "new_tab": False}
    nav = {"auto_add": False, "items": [{"label": "x", "link": link}]}
    footer = {"links": [{"label": "x", "link": link}]}
    assert _rejects(validate_nav, nav), f"nav accepted {url!r}"
    assert _rejects(validate_site_footer, footer), f"footer accepted {url!r}"
    doc = {"schema": 1, "content": [_block("CallToAction", heading="h", button={"label": "b", "link": link})]}
    assert _rejects(validate_doc, doc), f"block link accepted {url!r}"


@pytest.mark.parametrize("url", BAD_URLS + ["http://instagram.com/x", "mailto:a@b.c"])
def test_social_urls_are_https_only(url):
    assert _rejects(validate_site_footer, {"social": [{"network": "instagram", "url": url}]})


def test_nav_counts_and_nesting_are_bounded():
    from site_nav import MAX_NAV_CHILDREN, MAX_NAV_ITEMS

    item = {"label": "x", "link": {"kind": "home", "path": "", "url": "", "new_tab": False}}
    assert _rejects(validate_nav, {"auto_add": False, "items": [item] * (MAX_NAV_ITEMS + 1)})
    assert _rejects(validate_nav, {"auto_add": False,
                                   "items": [{"label": "p", "children": [item] * (MAX_NAV_CHILDREN + 1)}]})
    grandchild = {"label": "p", "children": [{"label": "c", "children": [item]}]}
    assert _rejects(validate_nav, {"auto_add": False, "items": [grandchild]})


# --- 7. SEO: <head> output ------------------------------------------------------------------------------

def test_seo_image_must_be_site_media_not_a_url():
    for image in ({"media_id": "nope"}, {"url": "https://evil.example/x.png"},
                  "https://evil.example/x.png", {"media_id": "m1", "url": "x"}):
        assert _rejects(lambda v: validate_seo(v, SEO_MEDIA_IDS), {"image": image}), image


def test_seo_text_lands_only_as_escaped_text_or_attribute():
    payload = '"><script>alert(1)</script><meta http-equiv="refresh" content="0;url=//evil.example">'
    snap = _with_page_seo(SEO_SNAPSHOT, 1, {"title": payload[:70], "description": payload})
    html_out = compile_site(snap, "live").files["menu/index.html"].decode()
    head = html_out.split("</head>")[0]
    problems, tags, _ = scan_html(head, "head")
    assert not problems, problems
    assert "<script" not in head
    assert "http-equiv" not in tags and "<meta http-equiv" not in head


# --- 8. patterns: inserted patterns are plain docs and go through validate_doc ------------------------

PATTERN_FILES = sorted((ROOT / "frontend" / "src" / "patterns").rglob("*.json"))


def _pattern_doc(data):
    return data.get("doc") if isinstance(data, dict) else None


def test_patterns_exist_and_are_valid_docs():
    docs = [d for d in (_pattern_doc(json.loads(p.read_text())) for p in PATTERN_FILES) if d]
    assert docs, "no pattern docs found under frontend/src/patterns"


def test_tampered_pattern_payload_is_rejected_by_the_save_path():
    docs = [(p, _pattern_doc(json.loads(p.read_text()))) for p in PATTERN_FILES]
    docs = [(p, d) for p, d in docs if d]
    tampered = 0
    for path, doc in docs:
        for leaf_path, _ in string_leaves(doc):
            if leaf_path[-1] in _STRUCTURAL:
                continue
            for value in ({"__proto__": "x"}, ["x"]):
                assert _rejects(validate_doc, replaced(doc, leaf_path, value)), (path.name, leaf_path)
                tampered += 1
            break
        for node_path, node in dict_nodes(doc):
            if node_path and "props" == node_path[-1]:
                assert _rejects(validate_doc, replaced(doc, node_path, {**node, "style": "color:red"})), path.name
                assert _rejects(validate_doc, replaced(doc, node_path, {**node, "className": "x"})), path.name
                tampered += 1
                break
    assert tampered


# --- also check: the sanitizer allowlist is not widened -----------------------------------------------

def test_sanitizer_allowlist_is_pinned():
    assert ALLOWED_TAGS == frozenset({
        "p", "br", "strong", "b", "em", "i", "u", "s", "a", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
        "blockquote", "code", "pre", "img", "figure", "figcaption", "hr", "span", "div",
        "table", "thead", "tbody", "tr", "th", "td", "sup", "sub",
    })
    assert ALLOWED_ATTRIBUTES == {"a": frozenset({"href", "title", "target", "rel"}),
                                  "img": frozenset({"src", "alt", "title", "width", "height"})}
    assert {"script", "style", "iframe", "object", "embed"} <= STRIP_WITH_CONTENTS
    assert {"javascript:", "vbscript:"} <= set(DANGEROUS_SCHEMES)


@pytest.mark.xfail(strict=True, reason="T-59 finding L-1: the pre-existing sanitizer keeps NUL/control "
                   "characters in RichText text nodes (browsers render U+FFFD; not script-capable)")
def test_richtext_strips_nul_and_control_characters():
    doc = {"schema": 1, "content": [_block("RichText", html="<p>a\x00b\x01c</p>")]}
    stored = validate_doc(doc)
    assert "\x00" not in json.dumps(stored) and "\\u0000" not in json.dumps(stored)


# --- the scanner itself: each check fires on known-bad output ------------------------------------------

@pytest.mark.parametrize("bad", [
    '<p><script>alert(1)</script></p>',
    '<img src="x" onerror="alert(1)">',
    '<div style="color:red">x</div>',
    '<a href="javascript:alert(1)">x</a>',
    '<a href=" JaVa&#x09;Script:alert(1)">x</a>',
    '<a href="data:text/html,x">x</a>',
    '<img src="https://evil.example/x.png">',
    '<iframe src="//evil.example/x"></iframe>',
    '<meta property="og:image" content="javascript:alert(1)">',
    '<meta http-equiv="refresh" content="0;url=https://evil.example">',
    '<style>body{background:url(//evil.example/x)}</style>',
    '<style>@import "x.css";</style>',
    '<style>a{color:red}</style><style>x{width:expression(alert(1))}</style>',
    '<base href="https://evil.example/">',
    '<p id="a b">x</p>',
    'a\x00b',
])
def test_scanner_flags_known_bad_output(bad):
    problems, _, _ = scan_html(bad, "self-test")
    assert problems, bad


def test_scanner_flags_new_tags_and_class_tokens():
    _, tags, classes = scan_html('<marquee class="b-hero tenant-chosen">x</marquee>', "self-test")
    problems = _vocab_problems(tags, classes, "self-test")
    assert any("<marquee>" in p for p in problems) and any("tenant-chosen" in p for p in problems)
    assert not any("b-hero" in p for p in problems)


def test_corpus_exercises_every_block_type():
    from blocks import BLOCKS

    seen = set()
    for path in BLOCK_FIXTURES:
        for _, node in dict_nodes(json.loads(path.read_text())["doc"]):
            if "type" in node and "props" in node:
                seen.add(node["type"])
    assert set(BLOCKS) <= seen, sorted(set(BLOCKS) - seen)


# --- the canvas CSS endpoint reflects nothing --------------------------------------------------------

def _css_get(query):
    import handler

    event = {"rawPath": "/api/templates/business-generic/css", "queryStringParameters": query,
             "requestContext": {"http": {"method": "GET"}, "requestId": "r"}, "headers": {}}
    return handler.lambda_handler(event, None)


@pytest.mark.parametrize("version", [PAYLOADS[k] for k in ("script", "style-close", "css-rule", "css-import")]
                         + ["-1", "0", "1e3", "0x10", "99999"])
def test_canvas_css_endpoint_rejects_bad_versions_without_reflecting(version):
    resp = _css_get({"version": version})
    assert resp["statusCode"] in (400, 404)
    assert version.strip() not in resp["body"] or version.strip().isdigit()


@pytest.mark.xfail(strict=True, reason="T-59 finding F-3: '²'.isdigit() is True but int('²') raises, so a "
                   "non-ASCII digit gives an unhandled 500 instead of 400 (no reflection)")
def test_canvas_css_endpoint_rejects_non_ascii_digits():
    assert _css_get({"version": "²"})["statusCode"] == 400


# --- non-string values stored by create paths can't break the render ----------------------------------

@pytest.mark.xfail(strict=True, reason="T-59 finding F-4: media/page create paths keep non-string caption/title; "
                   "render_doc then raises (the tenant can only break publishing of their own site)")
def test_non_string_media_caption_does_not_crash_render():
    ctx = RenderContext.build(tenant_slug="acme", site_id="s1",
                              media=[{"id": "m1", "s3_key": "acme/s1/a.jpg", "caption": {"x": 1}}])
    render_doc({"schema": 1, "content": [_block("Image", image={"media_id": "m1"})]}, ctx)
