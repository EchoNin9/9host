"""T-48: site ``nav`` model (ADR-0004 §4): validation, auto_add, resolution, dropdown and mobile-menu
markup, the nav part of chrome-preview, and the site API.

Goldens: fixtures/chrome/nav_*.html hold the compiled <header> for one menu feature each. Regenerate
ONLY for an intended markup change:  UPDATE_CHROME_GOLDENS=1 ../.venv/bin/pytest tests/test_site_nav.py
"""

import json
import re

import pytest

from blocks import DocValidationError, RenderContext
from site_compiler import chrome_preview, compile_site
from site_nav import (
    MAX_NAV_BYTES, menu_entries, validate_nav,
)
from templates import TEMPLATE_RENDERERS
from templates.base_layout import nav_links
from templates.css_modules import CHROME_CSS
from tests.test_chrome import _collect, footer_of, golden, header_of, page, snap

TEMPLATES = sorted(TEMPLATE_RENDERERS)
HEADER_LAYOUTS = ("classic", "centered", "minimal", "split")


def nav(*items, auto_add=False):
    return {"auto_add": auto_add, "items": list(items)}


def page_link(path, **extra):
    return {"link": {"kind": "page", "path": path}, **extra}


def ext(label, url, new_tab=False):
    return {"label": label, "link": {"kind": "external", "url": url, "new_tab": new_tab}}


def menu_html(site_nav, **kw):
    """The desktop menu list of the compiled about page."""
    html = header_of(page(snap(site_extra={"nav": site_nav}), **kw))
    return re.search(r'<nav class="site-nav[^"]*" aria-label="Main">(.*?)</nav>', html, re.S).group(1)


def labels(html):
    return re.findall(r"<(?:a|summary)[^>]*>([^<]*)</(?:a|summary)>", html)


# --- validation ------------------------------------------------------------------------------


def test_validate_normalizes():
    out = validate_nav({"items": [
        page_link("about"),
        {"label": "  Services ", "children": [{"label": "Design", "link": {"kind": "page", "path": "design"}},
                                              ext("Shop", "https://shop.example.com", True)]},
        page_link("old", hidden=True),
        page_link("privacy", hidden=False),
    ]})
    assert out["auto_add"] is True  # default
    assert out["items"][0] == {"link": {"kind": "page", "path": "about", "url": "", "new_tab": False}}
    assert out["items"][1]["label"] == "Services" and "link" not in out["items"][1]
    assert out["items"][1]["children"][1]["link"]["new_tab"] is True
    assert out["items"][2]["hidden"] is True and "hidden" not in out["items"][3]  # false is the default
    assert validate_nav({}) == {"auto_add": True, "items": []}
    assert validate_nav({"auto_add": False, "items": None}) == {"auto_add": False, "items": []}
    # labels: stripped, runs of spaces collapsed
    assert validate_nav({"items": [page_link("a", label="  Our   team ")]})["items"][0]["label"] == "Our team"


def test_labels_optional_only_for_page_like_links():
    for kind in ("home", "blog", "events", "gallery"):
        assert validate_nav({"items": [{"link": {"kind": kind}}]})["items"][0]["link"]["kind"] == kind
    assert validate_nav({"items": [page_link("about")]})
    validate_nav({"items": [{"label": "Hi", "link": {"kind": "post", "path": "hello"}}]})


def test_limits_accept_the_maximum():
    full = [{"label": f"G{i}", "children": [page_link(f"p{i}-{j}") for j in range(4)]} for i in range(12)]
    out = validate_nav({"items": full})  # 12 top-level + 48 children = 60
    assert len(out["items"]) == 12
    validate_nav({"items": [page_link("a", label="x" * 60)]})
    validate_nav({"items": [{"label": "G", "children": [page_link(f"c{j}") for j in range(8)]}]})


REJECTIONS = [
    ({"items": [ext("x", "javascript:alert(1)")]}, "nav.items[0].link.url", "external links"),
    ({"items": [ext("x", "JavaScript:alert(1)")]}, "nav.items[0].link.url", "external links"),
    ({"items": [ext("x", "data:text/html,<script>x</script>")]}, "nav.items[0].link.url", "external links"),
    ({"items": [ext("x", "vbscript:x")]}, "nav.items[0].link.url", "external links"),
    ({"items": [ext("x", "shop.example.com")]}, "nav.items[0].link.url", "external links"),
    ({"items": [ext("x", "//shop.example.com")]}, "nav.items[0].link.url", "external links"),
    ({"items": [ext("x", "https://shop.example.com/\x00a")]}, "nav.items[0].link.url", "control characters"),
    ({"items": [ext("x", "https://shop.example.com/\na")]}, "nav.items[0].link.url", "control characters"),
    ({"items": [ext("x", "java\tscript:alert(1)")]}, "nav.items[0].link.url", "control characters"),
    ({"items": [page_link("ab\x00out")]}, "nav.items[0].link.path", "control characters"),
    ({"items": [page_link("a", label="Our\x00team")]}, "nav.items[0].label", "control characters"),
    ({"items": [page_link("a", label="Two\nlines")]}, "nav.items[0].label", "control characters"),
    ({"items": [page_link("a", label="\x1b[31mred")]}, "nav.items[0].label", "control characters"),
    ({"items": [ext("x", "https://a.test/" + "p" * 2040)]}, "nav.items[0].link.url", "longer than 2048"),
    ({"items": [{"label": "G", "children": [ext("x", "javascript:1")]}]},
     "nav.items[0].children[0].link.url", "external links"),
    ({"items": [{"label": "G", "children": [{"label": "S", "children": [page_link("a")]}]}]},
     "nav.items[0].children[0].children", "only one dropdown level"),
    ({"items": [page_link(f"p{i}") for i in range(13)]}, "nav.items", "more than 12 items"),
    ({"items": [{"label": "G", "children": [page_link(f"c{j}") for j in range(9)]}]},
     "nav.items[0].children", "more than 8 items"),
    ({"items": [{"label": f"G{i}", "children": [page_link(f"p{i}-{j}") for j in range(5)]} for i in range(11)]},
     "nav.items", "more than 60 items in total"),
    ({"items": [page_link("a", label="x" * 61)]}, "nav.items[0].label", "longer than 60"),
    ({"items": [page_link("a", label="   ")]}, "nav.items[0].label", "must not be empty"),
    ({"items": [page_link("a", label=5)]}, "nav.items[0].label", "must be a string"),
    ({"items": [{"link": {"kind": "external", "url": "https://a.test"}}]}, "nav.items[0].label", "required"),
    ({"items": [{"link": {"kind": "post", "path": "hello"}}]}, "nav.items[0].label", "required"),
    ({"items": [{"children": [page_link("a")]}]}, "nav.items[0].label", "required"),
    ({"items": [{"label": "G", "link": {"kind": "home"}, "children": []}]}, "nav.items[0].link",
     "a group has no link"),
    ({"items": [{"label": "No link"}]}, "nav.items[0].link", "required"),
    ({"items": [page_link("../etc")]}, "nav.items[0].link.path", "invalid path"),
    ({"items": [{"link": {"kind": "shop"}}]}, "nav.items[0].link.kind", "must be one of"),
    ({"items": [page_link("a", hidden="yes")]}, "nav.items[0].hidden", "must be a boolean"),
    ({"items": [page_link("a", id="dnd-1")]}, "nav.items[0].id", "unknown field"),
    ({"items": [page_link("a", style="color:red")]}, "nav.items[0].style", "unknown field"),
    ({"items": [{"label": "G", "children": [page_link("a", id="x")]}]}, "nav.items[0].children[0].id",
     "unknown field"),
    ({"items": [{"link": {"kind": "home", "class": "x"}}]}, "nav.items[0].link.class", "unknown field"),
    ({"items": [], "html": "<b>"}, "nav.html", "unknown field"),
    ({"auto_add": "yes"}, "nav.auto_add", "must be a boolean"),
    ({"items": {}}, "nav.items", "must be a list"),
    ({"items": ["about"]}, "nav.items[0]", "must be an object"),
    ("menu", "nav", "must be an object"),
]


@pytest.mark.parametrize("value,path,message", REJECTIONS)
def test_validate_rejects(value, path, message):
    with pytest.raises(DocValidationError) as e:
        validate_nav(value)
    assert e.value.path == path and message in e.value.message, (e.value.path, e.value.message)


def test_serialized_size_limit():
    long_url = "https://example.com/" + "p" * 1900
    items = [ext(f"L{i}", f"{long_url}{i}") for i in range(9)]  # ~17.5 KB
    with pytest.raises(DocValidationError) as e:
        validate_nav({"items": items})
    assert e.value.path == "nav" and "16 KB" in e.value.message
    out = validate_nav({"items": items[:8]})
    assert len(json.dumps(out, separators=(",", ":"), ensure_ascii=False).encode()) <= MAX_NAV_BYTES


# --- resolution and auto_add -----------------------------------------------------------------


def test_nav_unset_renders_exactly_the_auto_nav():
    """No ``nav``: the v2 menu is today's nav_links() list (only aria-current differs)."""
    s = snap(site_extra={"header": {}})
    items = re.search(r'<nav class="site-nav" aria-label="Main"><ul>(.*?)</ul></nav>', header_of(page(s)), re.S).group(1)
    assert items.replace(' aria-current="page"', "") == nav_links(s.pages, True, True, True).replace("\n      ", "")


def test_listed_items_then_auto_add_in_auto_order():
    html = menu_html(nav(page_link("contact"), {"link": {"kind": "blog"}, "label": "News"}, auto_add=True))
    assert labels(html) == ["Contact &amp; us", "News", "About", "Privacy", "Events", "Gallery"]
    # auto_add off: exactly the listed items
    assert labels(menu_html(nav(page_link("contact"), {"link": {"kind": "home"}}))) == ["Contact &amp; us", "Home"]


def test_hidden_counts_as_referenced_and_is_not_rendered():
    html = menu_html(nav(page_link("privacy", hidden=True), {"link": {"kind": "gallery"}, "hidden": True},
                         auto_add=True))
    assert labels(html) == ["About", "Contact &amp; us", "Blog", "Events"]
    # a hidden group keeps its children out of auto_add too
    html = menu_html(nav({"label": "More", "hidden": True, "children": [page_link("about")]}, auto_add=True))
    assert "More" not in html and "About" not in labels(html)
    # hidden child inside a visible group
    html = menu_html(nav({"label": "More", "children": [page_link("about"), page_link("privacy", hidden=True)]}))
    assert labels(html) == ["More", "About"]


def test_children_count_as_referenced():
    html = menu_html(nav({"label": "Company", "children": [page_link("about"), {"link": {"kind": "events"}}]},
                         auto_add=True))
    assert labels(html) == ["Company", "About", "Events", "Privacy", "Contact &amp; us", "Blog", "Gallery"]


def test_default_labels_follow_page_titles():
    html = menu_html(nav(page_link("about"), {"link": {"kind": "home"}}, {"link": {"kind": "blog"}},
                         {"link": {"kind": "events"}}, {"link": {"kind": "gallery"}}))
    assert labels(html) == ["About", "Home", "Blog", "Events", "Gallery"]
    s = snap(site_extra={"nav": nav(page_link("about"))}, pages=[{"path": "about", "title": "", "body": ""}])
    assert ">about</a>" in header_of(page(s))  # no title: the path, as auto-nav does


def test_missing_targets_are_skipped_not_errors():
    s = snap(site_extra={"nav": nav(
        page_link("deleted", label="Old page"),
        {"label": "Ghost post", "link": {"kind": "post", "path": "gone"}},
        {"link": {"kind": "gallery"}},
        {"label": "All gone", "children": [page_link("nope"), page_link("nada")]},
        {"label": "Partly", "children": [page_link("nope"), page_link("about")]},
        page_link("privacy"),
    )}, gallery=False, posts=[], events=[])
    html = header_of(page(s, "privacy/index.html"))
    assert labels(re.search(r'<nav class="site-nav".*?</nav>', html, re.S).group(0)) == ["Partly", "About", "Privacy"]
    for gone in ("Old page", "Ghost post", "Gallery", "All gone", "/blog/", "/events/"):
        assert gone not in html


def test_gallery_gate_uses_render_context():
    """The menu never links to a gallery page compile_site doesn't write (SEC-08)."""
    rctx = RenderContext.build(media=[{"id": "m1", "s3_key": "k"}], gallery=False)
    assert rctx.gallery is False and RenderContext.build().gallery is False
    entries = menu_entries({"auto_add": True, "items": [{"link": {"kind": "gallery"}}]}, rctx, [])
    assert [(e.label, e.resolved) for e in entries] == [("Gallery", False)]
    rctx = RenderContext.build(media=[{"id": "m1", "s3_key": "k"}], gallery=True)
    entries = menu_entries({"auto_add": True, "items": []}, rctx, [])
    assert [(e.label, e.href, e.source) for e in entries] == [("Gallery", "/gallery/", "auto")]
    s = snap(site_extra={"nav": nav(auto_add=True)}, gallery=False)
    bundle = compile_site(s)
    assert "gallery/index.html" not in bundle.files and "/gallery/" not in bundle.files["about/index.html"].decode()


def test_invalid_stored_nav_falls_back_to_auto_nav():
    """Stored data that no longer validates (e.g. after a rollback) renders the auto menu, never fails."""
    s = snap(site_extra={"nav": {"items": [{"link": {"kind": "future-kind"}}]}})
    assert labels(menu_html(s.site["nav"])) == ["About", "Privacy", "Contact &amp; us", "Blog", "Events", "Gallery"]


def test_draft_and_live_hrefs():
    n = nav(page_link("about"), {"link": {"kind": "home"}, "label": "Start"},
            {"label": "More", "children": [{"link": {"kind": "blog"}}, ext("Shop", "https://shop.example.com", True)]})
    live = header_of(page(snap(site_extra={"nav": n})))
    draft = header_of(page(snap(site_extra={"nav": n}), mode="draft"))
    assert '<a href="/about/" aria-current="page">About</a>' in live and '<a href="/">Start</a>' in live
    assert '<a href="/blog/">Blog</a>' in live
    assert '<a href="/preview/about/" aria-current="page">About</a>' in draft
    assert '<a href="/preview/">Start</a>' in draft and '<a href="/preview/blog/">Blog</a>' in draft
    shop = '<a href="https://shop.example.com" target="_blank" rel="noopener noreferrer">Shop</a>'
    assert shop in live and shop in draft  # external links are never prefixed
    assert 'href="/preview/https' not in draft


def test_aria_current_inside_dropdown_and_home_and_post():
    n = nav({"link": {"kind": "home"}}, {"label": "More", "children": [page_link("privacy")]},
            {"label": "Hello", "link": {"kind": "post", "path": "hello"}})
    files = {p: b.decode() for p, b in compile_site(snap(site_extra={"nav": n})).files.items()}
    assert '<a href="/" aria-current="page">Home</a>' in header_of(files["index.html"])
    privacy = header_of(files["privacy/index.html"])
    assert privacy.count('<a href="/privacy/" aria-current="page">Privacy</a>') == 2  # desktop + mobile copy
    assert '<a href="/posts/hello/" aria-current="page">Hello</a>' in header_of(files["posts/hello/index.html"])
    assert "aria-current" not in header_of(files["about/index.html"])
    assert '.site-nav__group:has([aria-current="page"]) > details > summary' in CHROME_CSS


def test_labels_are_escaped():
    evil = '<script>alert(1)</script>"\'&'
    n = nav(page_link("about", label=evil), {"label": evil, "children": [ext(evil, "https://a.test/?q=1&r=2")]})
    html = header_of(page(snap(site_extra={"nav": n})))
    assert "<script>alert" not in html
    assert html.count("&lt;script&gt;alert(1)&lt;/script&gt;&quot;&#39;&amp;") == 6  # 3 labels x 2 copies
    assert 'href="https://a.test/?q=1&amp;r=2"' in html


def test_no_script_style_or_handlers_from_this_feature():
    n = nav(page_link("about"), {"label": "More", "children": [page_link("privacy"), ext("S", "https://s.test", True)]},
            auto_add=True)
    for layout in HEADER_LAYOUTS:
        s = snap(site_extra={"nav": n, "header": {"layout": layout}})
        for mode in ("live", "draft"):
            for path, body in compile_site(s, mode=mode).files.items():
                if not path.endswith(".html"):
                    continue
                c = _collect(body.decode())
                assert c.handlers == [] and set(c.ids) <= {"main"}, path
                assert c.scripts == (0 if mode == "live" else 1), path  # draft: only the token script
                assert c.styles == (0 if mode == "live" else 1), path


# --- markup: dropdowns and the no-JS mobile menu ---------------------------------------------


def test_dropdown_markup():
    html = menu_html(nav({"label": "Services", "children": [page_link("about"), page_link("privacy")]}))
    assert html == ('<ul><li class="site-nav__group"><details name="site-nav"><summary>Services</summary>'
                    '<ul><li><a href="/about/" aria-current="page">About</a></li>'
                    '<li><a href="/privacy/">Privacy</a></li></ul></details></li></ul>')


@pytest.mark.parametrize("layout", HEADER_LAYOUTS)
def test_every_layout_has_a_no_js_mobile_menu(layout):
    n = nav(page_link("about"), {"label": "More", "children": [page_link("privacy"), page_link("contact")]},
            {"link": {"kind": "blog"}})
    header = header_of(page(snap(site_extra={"nav": n, "header": {"layout": layout}})))
    assert header.count('<details class="site-menu"><summary class="site-menu__toggle"><svg') == 1, header
    assert header.endswith("</ul></nav></details>\n  </header>")
    mobile = re.search(r'<nav class="site-menu__nav" aria-label="Main">(.*?)</nav>', header, re.S).group(1)
    assert labels(mobile) == ["About", "More", "Privacy", "Contact &amp; us", "Blog"]
    if layout == "minimal":
        assert header.count("<nav") == 1  # the toggle menu at every width
    else:
        assert header.count("<nav") == 2
        desktop = re.search(r'<nav class="site-nav[^"]*" aria-label="Main">(.*?)</nav>', header, re.S).group(1)
        assert labels(desktop) == labels(mobile)
    assert "<script" not in header


def test_mobile_menu_css_shows_exactly_one_copy():
    assert "@media (min-width: 769px) {\n  .site-header:not(.site-header--minimal) .site-menu { display: none; }" \
        in CHROME_CSS
    assert ".site-header .site-nav:not(.site-nav--split), .site-nav--split .site-nav__start, " \
           ".site-nav--split .site-nav__end { display: none; }" in CHROME_CSS
    assert ".site-nav .site-nav__group ul { position: absolute;" in CHROME_CSS  # no layout shift
    assert "url(" not in CHROME_CSS and "@import" not in CHROME_CSS


def test_split_counts_visible_top_level_items():
    n = nav(page_link("about"), {"label": "More", "children": [page_link("privacy")]}, page_link("gone"))
    header = header_of(page(snap(site_extra={"nav": n, "header": {"layout": "split"}})))
    start = re.search(r'<ul class="site-nav__start">(.*?)</ul>\s*<a class="site-brand"', header, re.S).group(1)
    assert labels(start) == ["About"] and "site-nav__end" in header
    one = header_of(page(snap(site_extra={"nav": nav(page_link("about")), "header": {"layout": "split"}})))
    assert "site-header--centered" in one  # fewer than 2 visible items


def test_empty_menu_renders_no_nav():
    header = header_of(page(snap(site_extra={"nav": nav()})))
    assert "<nav" not in header and "site-menu" not in header and '<a class="site-brand"' in header


@pytest.mark.parametrize("slug", TEMPLATES)
def test_every_template_renders_the_menu(slug):
    n = nav(page_link("about"), {"label": "More", "children": [page_link("privacy")]})
    for layout in HEADER_LAYOUTS:
        bundle = compile_site(snap(slug=slug, site_extra={"nav": n, "header": {"layout": layout}}))
        html = bundle.files["about/index.html"].decode()
        assert '<details name="site-nav"><summary>More</summary>' in html and '<details class="site-menu">' in html
        assert CHROME_CSS in bundle.files["style.css"].decode()


# --- goldens ---------------------------------------------------------------------------------

GOLDEN_MENUS = {
    "reordered": nav(page_link("contact"), {"link": {"kind": "events"}}, page_link("about"), {"link": {"kind": "home"}}),
    "custom_labels": nav(page_link("about", label="Who we are"), {"link": {"kind": "blog"}, "label": "News"},
                         {"link": {"kind": "home"}, "label": "Start"}),
    "hidden_page": nav(page_link("privacy", hidden=True), auto_add=True),
    "external": nav(page_link("about"), ext("Shop", "https://shop.example.com", True),
                    ext("Email us", "mailto:hi@acme.test")),
    "dropdown": nav({"link": {"kind": "home"}}, {"label": "Company", "children": [
        page_link("about"), page_link("privacy"), ext("Careers", "https://jobs.example.com")]}, auto_add=True),
    "missing_target": nav(page_link("about"), page_link("deleted", label="Deleted"),
                          {"label": "Gone post", "link": {"kind": "post", "path": "gone"}}, page_link("privacy")),
}


@pytest.mark.parametrize("name", sorted(GOLDEN_MENUS))
def test_menu_goldens(name):
    golden(f"nav_{name}", header_of(page(snap(site_extra={"nav": GOLDEN_MENUS[name]}))))


def test_menu_golden_draft_split():
    s = snap(site_extra={"nav": GOLDEN_MENUS["dropdown"], "header": {"layout": "split", "sticky": True}})
    golden("nav_dropdown_split_draft", header_of(page(s, mode="draft")))


# --- chrome-preview (pure part) --------------------------------------------------------------


def test_chrome_preview_lists_listed_auto_and_broken_items():
    n = nav(page_link("deleted"), {"label": "More", "children": [page_link("about"), page_link("gone", label="Gone")]},
            page_link("privacy", hidden=True), auto_add=True)
    s = snap(site_extra={"nav": n})
    out = chrome_preview(s)
    assert out["nav"] == [
        {"label": "deleted", "href": "", "source": "listed", "resolved": False, "hidden": False, "children": []},
        {"label": "More", "href": "", "source": "listed", "resolved": True, "hidden": False, "children": [
            {"label": "About", "href": "/about/", "source": "listed", "resolved": True, "hidden": False,
             "children": []},
            {"label": "Gone", "href": "", "source": "listed", "resolved": False, "hidden": False, "children": []}]},
        {"label": "Privacy", "href": "/privacy/", "source": "listed", "resolved": True, "hidden": True,
         "children": []},
        {"label": "Contact & us", "href": "/contact/", "source": "auto", "resolved": True, "hidden": False,
         "children": []},
        {"label": "Blog", "href": "/blog/", "source": "auto", "resolved": True, "hidden": False, "children": []},
        {"label": "Events", "href": "/events/", "source": "auto", "resolved": True, "hidden": False, "children": []},
        {"label": "Gallery", "href": "/gallery/", "source": "auto", "resolved": True, "hidden": False,
         "children": []},
    ]
    html = page(s, "index.html")
    assert out["header_html"] == header_of(html) and out["footer_html"] == footer_of(html)
