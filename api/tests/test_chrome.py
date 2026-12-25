"""T-43: header/footer config and chrome v2 (ADR-0004 §3): schema (dense versions, sparse site
overrides), the mechanical v2 trigger, precedence, markup contract, goldens and the CSS module.

Goldens: fixtures/chrome/*.html (one per header layout x sticky, one per footer layout). Regenerate
ONLY for an intended chrome v2 markup change:  UPDATE_CHROME_GOLDENS=1 ../.venv/bin/pytest tests/test_chrome.py
"""

import os
import re
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path

import pytest

from blocks import DocValidationError
from site_chrome import (
    FOOTER_DEFAULTS, HEADER_DEFAULTS, chrome_v2_version, effective_footer, effective_header, settings_size,
    uses_chrome_v2, validate_site_footer, validate_site_header, validate_version_footer, validate_version_header,
)
from site_compiler import SiteSnapshot, chrome_preview, compile_site
from template_schema import validate_version
from templates import TEMPLATE_RENDERERS
from templates.base_layout import escape_html, nav_links
from templates.chrome import _esc
from templates.css_modules import CHROME_CSS, CSS_MODULES

GOLDENS = Path(__file__).parent / "fixtures" / "chrome"
TEMPLATES = sorted(TEMPLATE_RENDERERS)
HEADER_LAYOUTS = ("classic", "centered", "minimal", "split")
FOOTER_LAYOUTS = ("simple", "columns", "social")

FULL_FOOTER = {
    "text": "Made in Vancouver\nSince 2020",
    "links": [{"label": "Privacy", "link": {"kind": "page", "path": "privacy"}},
              {"label": "Shop", "link": {"kind": "external", "url": "https://shop.example.com", "new_tab": True}},
              {"label": "Gone", "link": {"kind": "page", "path": "deleted"}}],
    "columns": [{"heading": "Company", "links": [{"label": "About", "link": {"kind": "page", "path": "about"}},
                                                 {"label": "Blog", "link": {"kind": "blog"}}]},
                {"heading": "Help", "links": [{"label": "Contact", "link": {"kind": "external",
                                                                            "url": "mailto:hi@acme.test"}}]}],
    "social": [{"network": "instagram", "url": "https://instagram.com/acme"},
               {"network": "email", "url": "mailto:hi@acme.test"}],
}


def snap(site_extra=None, template_extra=None, slug="business-generic", editor="blocks", **kw) -> SiteSnapshot:
    site = {"name": "Acme <Co>", "slug": "acme", "branding": {"logo_s3_key": "acme/s1/logo.png"}, **(site_extra or {})}
    if editor:
        site["editor"] = editor
    data = dict(
        tenant_slug="acme", site_id="s1", site=site,
        template={"slug": slug, "base_renderer": slug, **(template_extra or {})},
        pages=[{"path": "about", "title": "About", "body": "<p>a</p>"},
               {"path": "privacy", "title": "Privacy", "body": "<p>p</p>"},
               {"path": "contact", "title": "Contact & us", "body": "<p>c</p>"}],
        posts=[{"slug": "hello", "title": "Hello", "body": "<p>h</p>", "excerpt": "", "featured_image_s3_key": ""}],
        events=[{"title": "Gig", "event_date": "2026-12-01", "venue": "Hall"}],
        media=[{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "c"}],
        generated_at="2026-12-08T00:00:00+00:00", media_base="/media/", base_domain="echo9.net",
    )
    data.update(kw)
    return SiteSnapshot(**data)


def page(snapshot, path="about/index.html", mode="live") -> str:
    return compile_site(snapshot, mode=mode).files[path].decode()


def header_of(html: str) -> str:
    return re.search(r"<header .*?</header>", html, re.S).group(0)


def footer_of(html: str) -> str:
    return re.search(r"<footer .*?</footer>", html, re.S).group(0)


# The chrome module reads the derived colours, so style.css carries the §1.2 block (§5.4 item 7).
DERIVED_RE = re.compile(r"\n/\* Derived colours \(ADR-0004 §1\.2\) \*/\n:root\{[^}]*\}\n")


def derived_block(css: str) -> str:
    found = DERIVED_RE.findall(css)
    assert len(found) == 1, "style.css must carry exactly one derived-colour block"
    return found[0]


def golden(name: str, html: str, ext: str = "html"):
    path = GOLDENS / f"{name}.{ext}"
    if os.environ.get("UPDATE_CHROME_GOLDENS"):
        GOLDENS.mkdir(parents=True, exist_ok=True)
        path.write_text(html)
    assert html == path.read_text(), f"{name} differs from its golden"


# --- schema ----------------------------------------------------------------------------------


def test_version_header_is_dense_with_nav_style_alias():
    assert validate_version_header(None) == HEADER_DEFAULTS
    assert validate_version_header({"nav_style": "minimal"})["layout"] == "minimal"
    assert validate_version_header({"nav_style": "default"})["layout"] == "classic"
    assert validate_version_header({"nav_style": "centered", "layout": "split"})["layout"] == "split"  # layout wins
    assert "nav_style" not in validate_version_header({"nav_style": "minimal"})
    assert validate_version_header({"show_logo": False, "sticky": True}) == {
        "layout": "classic", "sticky": True, "show_logo": False, "show_title": True}
    assert validate_version_footer(None) == FOOTER_DEFAULTS
    v = validate_version({"header": {"nav_style": "centered"}, "footer": {"layout": "social"}})
    assert v["header"]["layout"] == "centered" and v["footer"]["layout"] == "social" and v["footer"]["links"] == []


def test_site_overrides_are_sparse():
    assert validate_site_header({"sticky": True}) == {"sticky": True}
    assert validate_site_header({"sticky": True, "layout": None}) == {"sticky": True}  # null drops the key
    assert validate_site_header({}) == {}
    assert validate_site_footer({"show_copyright": False}) == {"show_copyright": False}
    out = validate_site_footer(FULL_FOOTER)
    assert set(out) == {"text", "links", "columns", "social"}
    assert out["links"][1]["link"] == {"kind": "external", "path": "", "url": "https://shop.example.com", "new_tab": True}


@pytest.mark.parametrize("value,path,message", [
    ({"layout": "fancy"}, "header.layout", "must be one of"),
    ({"sticky": "yes"}, "header.sticky", "must be a boolean"),
    ({"color": "red"}, "header.color", "unknown field"),
    ({"style": "x"}, "header.style", "unknown field"),
    ({"nav_style": "minimal"}, "header.nav_style", "unknown field"),  # alias is version-only
    ({"show_logo": False, "show_title": False}, "header.show_title", "logo or title must be shown"),
    ("classic", "header", "must be an object"),
])
def test_site_header_rejects(value, path, message):
    with pytest.raises(DocValidationError) as e:
        validate_site_header(value)
    assert e.value.path == path and message in e.value.message


BAD_SOCIAL_URLS = ["javascript:alert(1)", "data:text/html,<script>x</script>", "instagram.com/acme",
                   "http://instagram.com/acme", "https://insta gram.com", "https://x.test/\"onmouseover=1",
                   "//instagram.com/acme", "", "mailto:me@x.test", "https://" + "a" * 2050]


@pytest.mark.parametrize("url", BAD_SOCIAL_URLS)
def test_bad_social_urls_rejected(url):
    with pytest.raises(DocValidationError) as e:
        validate_site_footer({"social": [{"network": "instagram", "url": url}]})
    assert e.value.path == "footer.social[0].url"


@pytest.mark.parametrize("value,path", [
    ({"social": [{"network": "email", "url": "https://x.test"}]}, "footer.social[0].url"),
    ({"social": [{"network": "email", "url": "javascript:x"}]}, "footer.social[0].url"),
    ({"social": [{"network": "myspace", "url": "https://myspace.com/a"}]}, "footer.social[0].network"),
    ({"social": [{"network": "x", "url": "https://x.com/a"}, {"network": "x", "url": "https://x.com/b"}]},
     "footer.social[1].network"),
    ({"social": [{"network": "x", "url": "https://x.com/a", "icon": "<svg>"}]}, "footer.social[0].icon"),
    ({"social": [{"network": "x", "url": f"https://x.com/{i}"} for i in range(13)]}, "footer.social"),
    ({"layout": "mega"}, "footer.layout"),
    ({"text": "x" * 501}, "footer.text"),
    ({"links": [{"label": "x", "link": {"kind": "external", "url": "javascript:alert(1)"}}]}, "footer.links[0].link.url"),
    ({"links": [{"label": "x", "link": {"kind": "external", "url": "data:text/html,x"}}]}, "footer.links[0].link.url"),
    ({"links": [{"label": "x", "link": {"kind": "page", "path": "../etc"}}]}, "footer.links[0].link.path"),
    ({"links": [{"label": "x" * 101}]}, "footer.links[0].label"),
    ({"links": [{"label": "x"}] * 21}, "footer.links"),
    ({"columns": [{"heading": "h"}] * 5}, "footer.columns"),
    ({"columns": [{"heading": "h" * 61}]}, "footer.columns[0].heading"),
    ({"columns": [{"links": [{"label": "x"}] * 9}]}, "footer.columns[0].links"),
    ({"columns": [{"links": [{"label": "x", "link": {"kind": "external", "url": "javascript:1"}}]}]},
     "footer.columns[0].links[0].link.url"),
    ({"columns": [{"heading": "h", "class": "x"}]}, "footer.columns[0].class"),
    ({"html": "<b>"}, "footer.html"),
])
def test_site_footer_rejects(value, path):
    with pytest.raises(DocValidationError) as e:
        validate_site_footer(value)
    assert e.value.path == path


def test_good_social_urls_accepted():
    out = validate_site_footer({"social": [{"network": "mastodon", "url": "https://mastodon.social/@acme"},
                                           {"network": "email", "url": "mailto:hi@acme.test"}]})
    assert [s["network"] for s in out["social"]] == ["mastodon", "email"]


# --- trigger and precedence ------------------------------------------------------------------


def test_v2_trigger_is_mechanical():
    # Pre-T-43 stored fields alone (any values) never switch a site.
    assert not chrome_v2_version({"show_logo": False, "nav_style": "minimal"}, {"text": "t", "links": [{"label": "x"}]})
    assert not chrome_v2_version(None, None)
    for key in ("layout", "sticky", "show_title"):
        assert chrome_v2_version({key: None}, {})
    for key in ("columns", "social", "show_copyright", "layout"):
        assert chrome_v2_version({}, {key: None})
    dense = validate_version({})
    assert chrome_v2_version(dense["header"], dense["footer"])  # every version written from T-43 on
    tpl_v2 = {"chrome_v2_version": True}
    assert uses_chrome_v2({"header": {}}, {}, blocks=False)
    assert uses_chrome_v2({"footer": {}}, {}, blocks=True)
    assert uses_chrome_v2({"nav": {"items": []}}, {}, blocks=True)
    assert uses_chrome_v2({}, tpl_v2, blocks=True)
    assert not uses_chrome_v2({}, tpl_v2, blocks=False)  # the version reaches blocks sites only
    assert not uses_chrome_v2({"header": None}, {"chrome_v2_version": False}, blocks=True)


def test_precedence_template_only_site_only_both():
    version = validate_version({"header": {"layout": "split", "sticky": True}, "footer": FULL_FOOTER})
    # template only
    h, f = effective_header(version["header"], None), effective_footer(version["footer"], None)
    assert (h["layout"], h["sticky"], h["show_logo"]) == ("split", True, True)
    assert len(f["links"]) == 3 and f["show_copyright"] is True
    # site only
    h, f = effective_header(None, {"layout": "minimal"}), effective_footer(None, {"show_copyright": False})
    assert h == {**HEADER_DEFAULTS, "layout": "minimal"} and f == {**FOOTER_DEFAULTS, "show_copyright": False}
    # both: site wins key by key; lists replace whole lists only when the site sent them
    h = effective_header(version["header"], {"sticky": False})
    assert (h["layout"], h["sticky"]) == ("split", False)
    f = effective_footer(version["footer"], {"links": [{"label": "Only", "link": {"kind": "home"}}]})
    assert [x["label"] for x in f["links"]] == ["Only"] and len(f["columns"]) == 2 and f["text"] == FULL_FOOTER["text"]
    # a pre-T-43 stored version's alias still applies once the site is on v2
    assert effective_header({"show_logo": False, "nav_style": "minimal"}, {})["layout"] == "minimal"
    # stored data that no longer validates is ignored, never fatal
    assert effective_header({"layout": "gone"}, {"sticky": True}) == {**HEADER_DEFAULTS, "sticky": True}


def test_precedence_in_compiled_output():
    version = {"header": {"layout": "centered", "sticky": True}, "footer": {"layout": "columns", **FULL_FOOTER},
               "chrome_v2_version": True}
    html = page(snap(template_extra=version))  # template only
    assert 'class="site-header site-header--centered site-header--sticky"' in html
    assert 'class="site-footer site-footer--columns"' in html
    html = page(snap(site_extra={"header": {"layout": "split"}}))  # site only
    assert 'class="site-header site-header--split"' in html and "site-footer--simple" in html
    html = page(snap(site_extra={"header": {"sticky": False}, "footer": {"layout": "social"}},
                     template_extra=version))  # both
    assert 'class="site-header site-header--centered"' in html and "site-footer--social" in html
    # a richtext site ignores the version's header/footer but honours its own
    html = page(snap(editor=None, site_extra={"header": {"sticky": True}}, template_extra=version))
    assert 'class="site-header site-header--classic site-header--sticky"' in html


def test_pre_t43_version_stays_on_legacy_chrome():
    old = {"header": {"show_logo": False, "nav_style": "minimal"}, "footer": {"text": "Hi", "links": []},
           "chrome_v2_version": False}
    for editor in ("blocks", None):
        html = page(snap(editor=editor, template_extra=old))
        assert '<h1 class="site-title">' in html and "skip-link" not in html and "Hi" not in html
        css = compile_site(snap(editor=editor, template_extra=old)).files["style.css"].decode()
        assert "Chrome v2" not in css


# --- goldens ---------------------------------------------------------------------------------


@pytest.mark.parametrize("layout", HEADER_LAYOUTS)
@pytest.mark.parametrize("sticky", [False, True])
def test_header_layout_goldens(layout, sticky):
    html = page(snap(site_extra={"header": {"layout": layout, "sticky": sticky}}))
    golden(f"header_{layout}{'_sticky' if sticky else ''}", html)


@pytest.mark.parametrize("layout", FOOTER_LAYOUTS)
def test_footer_layout_goldens(layout):
    html = page(snap(site_extra={"footer": {"layout": layout, **FULL_FOOTER}}))
    golden(f"footer_{layout}", html)


def test_draft_golden():
    html = page(snap(site_extra={"header": {"layout": "split", "sticky": True}, "footer": FULL_FOOTER}), mode="draft")
    golden("draft_split_full_footer", html)


def test_chrome_css_golden():
    golden("chrome_module", CHROME_CSS, "css")


# --- every template x every layout -----------------------------------------------------------


@pytest.mark.parametrize("slug", TEMPLATES)
def test_every_template_supports_every_layout(slug):
    for layout in HEADER_LAYOUTS:
        for f_layout in FOOTER_LAYOUTS:
            bundle = compile_site(snap(slug=slug, site_extra={"header": {"layout": layout, "sticky": True},
                                                               "footer": {"layout": f_layout, **FULL_FOOTER}}))
            html = bundle.files["about/index.html"].decode()
            assert f"site-header--{layout}" in html and f"site-footer--{f_layout}" in html
            css = bundle.files["style.css"].decode()
            renderer = TEMPLATE_RENDERERS[slug]()
            derived = derived_block(css)
            # T-60d: chrome v2 is an opt-in trigger, so the a11y module comes too (sorted before chrome).
            assert css == renderer.render_site_css(blocks=True, css_features=("a11y", "chrome"),
                                                   derived_colors_css=derived)
            assert css.endswith(CHROME_CSS + derived) and css.count("Chrome v2") == 1


def test_split_with_fewer_than_two_items_renders_centered():
    s = snap(site_extra={"header": {"layout": "split"}}, pages=[{"path": "about", "title": "About", "body": ""}],
             posts=[], events=[], media=[])
    assert "site-header--centered" in page(s) and "site-nav__start" not in page(s)
    html = page(snap(site_extra={"header": {"layout": "split"}}))
    start = re.search(r'<ul class="site-nav__start">(.*?)</ul>', html).group(1)
    end = re.search(r'<ul class="site-nav__end">(.*?)</ul>', html).group(1)
    assert start.count("<li>") == 3 and end.count("<li>") == 3  # 6 items: first ceil(n/2) at the start
    assert re.search(r'site-nav__start">.*</ul>\s*<a class="site-brand"', html, re.S)


# --- markup contract and accessibility -------------------------------------------------------


class _Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.styles, self.scripts, self.handlers, self.ids = [], 0, 0, [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        names = dict(attrs)
        self.scripts += tag == "script"
        self.styles += "style" in names or tag == "style"
        self.handlers += [n for n in names if n.startswith("on")]
        if "id" in names:
            self.ids.append(names["id"])


def _collect(html):
    c = _Collector()
    c.feed(html)
    return c


def test_markup_contract_skip_link_main_and_brand():
    html = page(snap(site_extra={"header": {}}))
    assert '<a class="skip-link" href="#main">Skip to content</a>' in html
    assert '<main class="main-content" id="main">' in html
    assert ('<a class="site-brand" href="/"><img class="site-logo" src="/media/acme/s1/logo.png" alt="">'
            '<span class="site-title">Acme &lt;Co&gt;</span></a>') in html
    assert "<h1 class=\"site-title\">" not in html
    assert '<nav class="site-nav" aria-label="Main">' in html
    draft = page(snap(site_extra={"header": {}}), mode="draft")
    assert '<a class="site-brand" href="/preview/">' in draft and 'href="/preview/about/"' in draft


def test_logo_alt_names_the_link_when_title_hidden():
    html = header_of(page(snap(site_extra={"header": {"show_title": False}})))
    assert '<img class="site-logo" src="/media/acme/s1/logo.png" alt="Acme &lt;Co&gt;">' in html
    assert "site-title" not in html
    # no logo to show: the title is always rendered, so the home link is never empty
    no_logo = header_of(page(snap(site_extra={"header": {"show_title": False}, "branding": {}})))
    assert '<span class="site-title">' in no_logo and "<img" not in no_logo
    hidden_logo = header_of(page(snap(site_extra={"header": {"show_logo": False}})))
    assert "<img" not in hidden_logo and '<span class="site-title">' in hidden_logo


def test_aria_current_per_page_and_home_nav_equals_inner_nav():
    bundle = compile_site(snap(site_extra={"header": {}}))
    files = {p: b.decode() for p, b in bundle.files.items()}
    for path, href in (("about/index.html", "/about/"), ("blog/index.html", "/blog/"),
                       ("events/index.html", "/events/"), ("gallery/index.html", "/gallery/")):
        current = re.findall(r'<a href="([^"]+)" aria-current="page">', header_of(files[path]))
        assert current == [href, href], path  # desktop list + the no-JS mobile copy (T-48)
    for path in ("index.html", "posts/hello/index.html", "404.html"):
        assert 'aria-current' not in header_of(files[path]), path

    def nav(path):
        return re.search(r"<nav .*?</nav>", files[path], re.S).group(0).replace(' aria-current="page"', "")
    assert nav("index.html") == nav("about/index.html") == nav("404.html")


def test_v2_nav_items_match_legacy_nav_links():
    s = snap(site_extra={"header": {}})
    legacy = nav_links(s.pages, True, True, True)
    items = re.search(r'<ul>(.*?)</ul></nav>', header_of(page(s))).group(1)
    assert items.replace(' aria-current="page"', "") == legacy.replace("\n      ", "")


def test_minimal_layout_uses_details_menu_without_js():
    html = header_of(page(snap(site_extra={"header": {"layout": "minimal"}})))
    assert '<details class="site-menu"><summary class="site-menu__toggle"><svg aria-hidden="true"' in html
    assert "<span>Menu</span></summary>" in html and '<nav class="site-menu__nav" aria-label="Main">' in html
    assert html.count("<nav") == 1  # minimal: the toggle menu is the only copy, at every width


def test_footer_resolves_links_and_omits_broken_ones():
    s = snap(site_extra={"footer": {**FULL_FOOTER, "links": FULL_FOOTER["links"] + [
        {"label": "Pics", "link": {"kind": "gallery"}}, {"label": "", "link": {"kind": "home"}}]}}, gallery=False)
    f = footer_of(page(s))
    assert '<a href="/privacy/">Privacy</a>' in f
    assert '<a href="https://shop.example.com" target="_blank" rel="noopener noreferrer">Shop</a>' in f
    assert "Gone" not in f and "Pics" not in f  # deleted page; gallery off for this tier
    assert '<h2 class="site-footer__heading">Company</h2>' in f and '<a href="/blog/">Blog</a>' in f
    assert ('<a class="site-footer__social-link" href="https://instagram.com/acme" aria-label="Instagram">'
            '<svg aria-hidden="true"') in f
    assert '<p class="site-footer__text">Made in Vancouver\nSince 2020</p>' in f
    assert '<p class="site-footer__copy">&copy; 2026 Acme &lt;Co&gt;</p>' in f
    assert "site-footer__copy" not in footer_of(page(snap(site_extra={"footer": {"show_copyright": False}})))


def test_text_is_escaped_everywhere():
    evil = '<script>alert(1)</script>"\'&'
    s = snap(site_extra={"name": evil, "footer": {"text": evil, "columns": [{"heading": evil, "links": [
        {"label": evil, "link": {"kind": "home"}}]}], "links": [{"label": evil, "link": {"kind": "home"}}]}},
        pages=[{"path": "about", "title": evil, "body": ""}])
    html = page(s)
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;&quot;&#39;&amp;" in html
    assert _esc(evil) == escape_html(evil)


def test_no_inline_style_or_script_from_this_feature():
    s = snap(site_extra={"header": {"layout": "minimal", "sticky": True}, "footer": {"layout": "social", **FULL_FOOTER}})
    for mode in ("live", "draft"):
        for path, body in compile_site(s, mode=mode).files.items():
            if not path.endswith(".html"):
                continue
            c = _collect(body.decode())
            assert c.handlers == [], path
            if mode == "live":
                assert c.scripts == 0 and c.styles == 0, path  # live: no <style>, no style=, no script
            else:
                assert c.scripts == 1 and c.styles == 1, path  # draft: only the existing inlined CSS + token script
            assert set(c.ids) <= {"main"}, path
    assert "<script" not in CHROME_CSS and "url(" not in CHROME_CSS and "@import" not in CHROME_CSS


def test_chrome_module_only_when_v2():
    plain = compile_site(snap()).files["style.css"].decode()
    v2 = compile_site(snap(site_extra={"footer": {}})).files["style.css"].decode()
    assert "Chrome v2" not in plain and not DERIVED_RE.search(plain)
    assert "Accessibility (T-60d)" not in plain
    assert v2 == plain + CSS_MODULES["a11y"] + CSS_MODULES["chrome"] + derived_block(v2)  # T-60d: a11y with v2
    assert v2.index(".b-hero") < v2.index("Chrome v2")


def test_sticky_css_keeps_anchor_targets_visible():
    assert "html:has(.site-header--sticky) { scroll-padding-top: 5rem; }" in CHROME_CSS
    assert ".site-header--sticky { position: sticky; top: 0;" in CHROME_CSS
    assert "@media (max-width: 768px)" in CHROME_CSS and "@media (max-width: 480px)" in CHROME_CSS


def test_settings_size_counts_header_footer():
    site = {"name": "x", "header": {"sticky": True}, "footer": {"text": "é" * 10}}
    assert settings_size(site) == len('{"header":{"sticky":true},"footer":{"text":"'.encode()) + 20 + 3
    assert settings_size({"name": "x"}) == 2


# --- chrome-preview (pure part) --------------------------------------------------------------


def test_chrome_preview_matches_compiled_chrome():
    s = snap(site_extra={"header": {"layout": "split", "sticky": True}, "footer": {"layout": "columns", **FULL_FOOTER}})
    out = chrome_preview(s)
    html = page(s, "index.html")
    assert out["header_html"] == header_of(html) and out["footer_html"] == footer_of(html)
    assert out["nav"][0] == {"label": "About", "href": "/about/", "source": "auto", "resolved": True, "hidden": False,
                             "children": []}
    assert [n["label"] for n in out["nav"]] == ["About", "Privacy", "Contact & us", "Blog", "Events", "Gallery"]
    # A site with no header/footer yet previews the v2 chrome it would get (defaults).
    assert "site-header--classic" in chrome_preview(snap())["header_html"]


def test_per_page_chrome_is_immutable():
    from site_chrome import build_chrome
    from blocks import RenderContext
    c = build_chrome({}, {}, blocks=True, rctx=RenderContext.build(), pages=[])
    assert replace(c, current_href="/x/").current_href == "/x/" and c.current_href == ""


# --- JIN-499 / JIN-506: footer.social is site-only on live sites -------------------------------

PLACEHOLDERS = ("https://instagram.com/example", "https://youtube.com/@example", "mailto:studio@example.com")
OWN_SOCIAL = [{"network": "github", "url": "https://github.com/acme"}]


def _social_version():
    return validate_version({"footer": {"layout": "social", "text": "Tagline", "show_copyright": False,
                                        "links": [{"label": "Privacy", "link": {"kind": "page", "path": "privacy"}}],
                                        "columns": [{"heading": "Co", "links": []}],
                                        "social": [{"network": "instagram", "url": PLACEHOLDERS[0]}]}})["footer"]


@pytest.mark.parametrize("site_footer,social,text", [
    (None, [], "Tagline"),
    ({"text": "x"}, [], "x"),
    ({"social": OWN_SOCIAL}, OWN_SOCIAL, "Tagline"),
    ({"social": []}, [], "Tagline"),
])
def test_effective_footer_social_is_site_only(site_footer, social, text):
    f = effective_footer(_social_version(), site_footer)
    assert f["social"] == social and f["text"] == text
    # every other key still inherits from the version, key by key
    assert (f["layout"], f["show_copyright"]) == ("social", False)
    assert [x["label"] for x in f["links"]] == ["Privacy"] and f["columns"] == [{"heading": "Co", "links": []}]


def test_social_only_version_keeps_the_v2_trigger():
    """The version's social never renders, but its presence still switches sites to chrome v2."""
    assert chrome_v2_version(None, {"social": [{"network": "instagram", "url": PLACEHOLDERS[0]}]})
    assert chrome_v2_version(None, {"text": "t", "social": []})
    assert uses_chrome_v2({}, {"chrome_v2_version": True}, blocks=True)


def _creative_portfolio_v1():
    import sys
    scripts = str(Path(__file__).resolve().parents[2] / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import seed_templates
    t = next(x for x in seed_templates.V2_TEMPLATES if x["slug"] == "creative-portfolio")
    return seed_templates._modern_v1_version(t, "2026-01-01T00:00:00+00:00")


def _pinned_template(version):
    from site_chrome import pinned_chrome
    from templates.tokens_v2 import pinned_tokens
    return {**pinned_tokens(version), **pinned_chrome(version)}


def test_seeded_creative_portfolio_placeholders_never_reach_a_pinned_site():
    version = _creative_portfolio_v1()
    assert [s["url"] for s in version["footer"]["social"]] == list(PLACEHOLDERS)  # the seed data is unchanged
    template = _pinned_template(version)
    footer = footer_of(page(snap(slug="creative-portfolio", template_extra=template), "index.html"))
    assert "site-footer--social" in footer and escape_html(version["footer"]["text"]) in footer  # still inherits
    assert not any(url in footer for url in PLACEHOLDERS) and "site-footer__social" not in footer
    own = footer_of(page(snap(slug="creative-portfolio", template_extra=template,
                              site_extra={"footer": {"social": OWN_SOCIAL}}), "index.html"))
    assert 'href="https://github.com/acme"' in own and not any(url in own for url in PLACEHOLDERS)


class _OneVersionStore:
    def __init__(self, version):
        self.version = version

    def get_template_version(self, slug, n):
        return self.version if n == 1 else None


def _admin_preview(version) -> str:
    import json
    from admin_templates_handler import _preview
    head = {"slug": "creative-portfolio", "base_renderer": "creative-portfolio", "published_version": 1}
    out = _preview(_OneVersionStore(version), head, {})
    assert out["statusCode"] == 200, out
    return json.loads(out["body"])["html"]


def test_template_preview_shows_the_version_social_and_a_pinned_site_does_not():
    """Split pin: one version, two renders. The superadmin preview keeps the template's example
    icons (as the sample site's own); a site pinned to the same version shows none."""
    version = _creative_portfolio_v1()
    preview_footer = footer_of(_admin_preview(version))
    assert preview_footer.count("site-footer__social-link") == 3
    assert all(f'href="{url}"' in preview_footer for url in PLACEHOLDERS)
    site_footer = footer_of(page(snap(slug="creative-portfolio", template_extra=_pinned_template(version)),
                                 "index.html"))
    assert not any(url in site_footer for url in PLACEHOLDERS) and "site-footer__social" not in site_footer


def test_template_preview_with_invalid_stored_social_sets_no_site_footer():
    from admin_templates_handler import _sample_snapshot
    head = {"slug": "creative-portfolio"}
    bad = {"layout": "social", "text": "Hi", "social": [{"network": "instagram", "url": "javascript:alert(1)"}]}
    for version in ({"tokens": {}, "header": {"layout": "minimal"}, "footer": bad},
                    {"tokens": {}, "header": {"show_logo": True}, "footer": {"text": "", "links": []}}):  # pre-T-43
        sample = _sample_snapshot(head, version)
        assert "footer" not in sample.site
        # same chrome v1/v2 as before JIN-506: decided by the version alone
        assert uses_chrome_v2(sample.site, sample.template, blocks=True) == chrome_v2_version(
            version["header"], version["footer"])
        html = _admin_preview(version)
        assert "javascript:" not in html
        assert ("site-footer--" in html) == chrome_v2_version(version["header"], version["footer"])


def test_legacy_editor_site_keeps_its_own_social():
    template = _pinned_template(_creative_portfolio_v1())
    footer = footer_of(page(snap(editor=None, slug="creative-portfolio", template_extra=template,
                                 site_extra={"footer": {"layout": "social", "social": OWN_SOCIAL}}), "index.html"))
    assert 'href="https://github.com/acme"' in footer and not any(url in footer for url in PLACEHOLDERS)
