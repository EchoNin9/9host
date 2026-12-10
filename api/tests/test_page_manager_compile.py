"""T-56 Part 1: compile_site with page order, the home pointer, a demoted ``_home`` and per-page SEO.

Byte-identity for sites that set none of these is the golden corpus (test_golden_sites.py); the
``page-manager--*`` fixtures pin the new output."""

import json
import re

import pytest

from site_compiler import _DRAFT_TOKEN_SCRIPT, SiteSnapshot, chrome_preview, compile_site


def _doc(*blocks, title="", meta=""):
    props = {"title": title, **({"meta_description": meta} if meta else {})}
    return json.dumps({"schema": 1, "root": {"props": props}, "content": list(blocks)})


def _rt(html, bid="b1"):
    return {"type": "RichText", "props": {"id": bid, "html": html}}


def _links(*links):
    return {"type": "LinkList", "props": {"id": "l1", "heading": "Go",
                                          "items": [{"label": lab, "link": lk} for lab, lk in links]}}


def page(path, title=None, html=None, **kw):
    return {"path": path, "title": title or path.title(), "body": f"<p>{html or path}</p>",
            "doc": _doc(_rt(f"<p>{html or path}</p>")), **kw}


def snap(pages, editor="blocks", media=(), **site):
    return SiteSnapshot(
        tenant_slug="acme", site_id="s1",
        site={"id": "s1", "name": "Acme", "slug": "acme", "editor": editor, **site},
        template={"slug": "business-generic"}, pages=list(pages), posts=[], events=[], media=list(media),
        generated_at="2026-01-01T00:00:00+00:00",
    )


def html(bundle, path):
    return bundle.files[path].decode()


def head(text):
    return text.split("<head>", 1)[1].split("</head>", 1)[0]


def nav_hrefs(text):
    nav = text.split('<nav class="site-nav"><ul>', 1)[1].split("</ul></nav>", 1)[0]
    return re.findall(r'href="([^"]+)"', nav)


PAGES = [page("_home", "Welcome", "home doc"), page("about"), page("contact"), page("team")]


# --- page order ------------------------------------------------------------------------------

@pytest.mark.parametrize("editor", ["blocks", "richtext"])
def test_no_or_empty_order_is_byte_identical(editor):
    base = compile_site(snap(PAGES, editor))
    assert compile_site(snap(PAGES, editor, page_order=[])).files == base.files
    assert compile_site(snap(PAGES, editor, page_order=["ghost"])).files == base.files


def test_order_drives_legacy_nav_index_list_and_sitemap():
    s = snap(PAGES, "richtext", page_order=["team", "contact"])
    out = compile_site(s)
    assert nav_hrefs(html(out, "about/index.html")) == ["/team/", "/contact/", "/_home/", "/about/"]
    index = html(out, "index.html").split('class="page-nav"', 1)[1]
    assert re.findall(r'href="([^"]+)"', index) == ["/team/", "/contact/", "/_home/", "/about/"]
    locs = re.findall(r"<loc>([^<]+)</loc>", html(out, "sitemap.xml"))
    assert locs[1:] == [f"https://acme.echo9.net/{p}/" for p in ("team", "contact", "_home", "about")]


def test_order_drives_chrome_v2_auto_nav_and_auto_add():
    nav = {"auto_add": True, "items": [{"label": "Hi", "link": {"kind": "page", "path": "contact"}}]}
    s = snap(PAGES, page_order=["team", "contact", "about"], nav=nav)
    preview = chrome_preview(s)["nav"]
    assert [(e["label"], e["source"]) for e in preview] == [("Hi", "listed"), ("Team", "auto"), ("About", "auto")]
    out = compile_site(s)
    menu = html(out, "about/index.html").split('<nav class="site-nav"', 1)[1].split("</nav>", 1)[0]
    assert re.findall(r'href="([^"]+)"', menu) == ["/contact/", "/team/", "/about/"]
    # no custom nav: the whole auto-nav follows the order
    auto = chrome_preview(snap(PAGES, page_order=["team", "contact"], header={"sticky": True}))["nav"]
    assert [e["href"] for e in auto] == ["/team/", "/contact/", "/about/"]


# --- home pointer ----------------------------------------------------------------------------

def test_home_pointer_serves_the_page_at_root_and_keeps_its_path():
    out = compile_site(snap(PAGES, home_page="about"))
    index = html(out, "index.html")
    assert "<p>about</p>" in index and "home doc" not in index
    assert "<p>about</p>" in html(out, "about/index.html")
    assert "<title>Acme — Acme</title>" in index  # the home head, as for _home


def test_home_pointer_on_a_richtext_site_renders_the_body():
    rows = [page("about", html="rich about"), page("contact")]
    base = compile_site(snap(rows, "richtext"))
    assert 'class="hero"' in html(base, "index.html")
    out = compile_site(snap(rows, "richtext", home_page="about"))
    index = html(out, "index.html")
    assert "rich about" in index and 'class="hero"' not in index
    # unchanged at its own path apart from the canonical link to /
    assert html(out, "about/index.html") == html(base, "about/index.html").replace(
        '  <link rel="stylesheet"', '  <link rel="canonical" href="https://acme.echo9.net/">\n  <link rel="stylesheet"', 1)


def test_home_links_resolve_to_the_new_home():
    rows = [page("_home"), page("about"), {**page("contact"), "doc": _doc(_links(("Start", {"kind": "home"})))}]
    out = compile_site(snap(rows, home_page="about"))
    assert '<a class="b-linklist__link" href="/">Start</a>' in html(out, "contact/index.html")
    assert "<p>about</p>" in html(out, "index.html")


def test_pointer_to_a_missing_page_falls_back():
    base = compile_site(snap(PAGES))
    assert compile_site(snap(PAGES, home_page="gone")).files == base.files


def test_demoted_home_is_served_at_its_slug_and_page_links_resolve():
    rows = [page("_home", "Welcome", "home doc", public_path="welcome"),
            {**page("about"), "doc": _doc(_links(("Old home", {"kind": "page", "path": "welcome"})))},
            page("contact")]
    nav = {"auto_add": False, "items": [{"link": {"kind": "page", "path": "welcome"}}]}
    footer = {"links": [{"label": "Was home", "link": {"kind": "page", "path": "welcome"}}]}
    out = compile_site(snap(rows, home_page="contact", nav=nav, footer=footer))
    assert "<p>contact</p>" in html(out, "index.html")
    assert "home doc" in html(out, "welcome/index.html")
    about = html(out, "about/index.html")
    assert 'href="/welcome/">Old home</a>' in about           # block doc link
    assert 'href="/welcome/">Welcome</a>' in about            # site.nav page link (label = title)
    assert 'href="/welcome/">Was home</a>' in about           # site.footer page link
    assert "_home" not in "".join(out.files.keys())
    assert "https://acme.echo9.net/welcome/" in html(out, "sitemap.xml")


def test_unpublished_pointer_page_on_live_keeps_the_old_home():
    """Live snapshots hold published pages only; a draft home page is home in the preview only."""
    rows = [page("_home", html="home doc"), page("about")]
    draft = compile_site(snap(rows, home_page="new"), "draft")
    assert "home doc" in html(draft, "index.html")
    draft = compile_site(snap(rows + [page("new")], home_page="new"), "draft")
    assert "<p>new</p>" in html(draft, "index.html")


# --- SEO -------------------------------------------------------------------------------------

MEDIA = [{"id": "m1", "s3_key": "acme/s1/card.png", "caption": ""}]
FULL = {"title": 'Best "Tacos" <in> town', "description": "Fresh & <hot> 'daily'",
        "image": {"media_id": "m1"}, "noindex": True}


def test_page_without_seo_keeps_todays_head_exactly():
    base = compile_site(snap(PAGES, media=MEDIA))
    rows = [{**p, "seo": None} for p in PAGES]  # stray falsy values change nothing either
    assert compile_site(snap(rows, media=MEDIA)).files == base.files
    rows = [{**p, "seo": {}} for p in PAGES]
    assert compile_site(snap(rows, media=MEDIA)).files == base.files


def test_every_seo_field_is_rendered_and_escaped():
    rows = [page("_home"), {**page("about"), "seo": FULL}, page("contact")]
    out = compile_site(snap(rows, media=MEDIA))
    h = head(html(out, "about/index.html"))
    t = "Best &quot;Tacos&quot; &lt;in&gt; town"
    d = "Fresh &amp; &lt;hot&gt; &#39;daily&#39;"
    img = "/media/acme/s1/card.png"
    assert f"<title>{t}</title>" in h
    for tag in (
        f'<meta name="description" content="{d}">',
        '<meta name="robots" content="noindex">',
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="Acme">',
        '<meta property="og:url" content="https://acme.echo9.net/about/">',
        f'<meta property="og:title" content="{t}">',
        f'<meta property="og:description" content="{d}">',
        f'<meta property="og:image" content="https://acme.echo9.net{img}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{t}">',
        f'<meta name="twitter:description" content="{d}">',
        f'<meta name="twitter:image" content="https://acme.echo9.net{img}">',
    ):
        assert tag in h, tag
    assert "<in>" not in h and "<hot>" not in h and '"Tacos"' not in h
    assert '<link rel="stylesheet" href="/style.css">' in h
    # noindex keeps the page out of the sitemap; other pages are unaffected
    sitemap = html(out, "sitemap.xml")
    assert "/about/" not in sitemap and "/contact/" in sitemap
    assert head(html(out, "contact/index.html")) == head(html(compile_site(snap(PAGES, media=MEDIA)), "contact/index.html"))


def test_partial_seo_falls_back_to_todays_title_and_description():
    rows = [{**page("about"), "seo": {"noindex": True}}]
    h = head(html(compile_site(snap(rows, media=MEDIA)), "about/index.html"))
    assert "<title>About — Acme</title>" in h and '<meta property="og:title" content="About — Acme">' in h
    assert "description" not in h and "og:image" not in h
    assert '<meta name="twitter:card" content="summary">' in h


def test_absolute_media_base_is_kept():
    s = snap([{**page("about"), "seo": {"image": {"media_id": "m1"}}}], media=MEDIA)
    s = SiteSnapshot(**{**s.__dict__, "media_base": "https://cdn.example.com/m/"})
    h = head(html(compile_site(s), "about/index.html"))
    assert '<meta property="og:image" content="https://cdn.example.com/m/acme/s1/card.png">' in h


def test_home_page_seo_at_root_with_logo_fallback():
    rows = [{**page("_home"), "seo": {"title": "Home!"}}, page("about")]
    out = compile_site(snap(rows, branding={"logo_s3_key": "acme/s1/logo.png"}))
    h = head(html(out, "index.html"))
    assert "<title>Home!</title>" in h
    assert '<meta property="og:url" content="https://acme.echo9.net/">' in h
    assert '<meta property="og:image" content="https://acme.echo9.net/media/acme/s1/logo.png">' in h
    # the pointer home uses its own page's seo at / and at its path
    rows = [page("_home"), {**page("about"), "seo": {"title": "About us", "noindex": True}}]
    out = compile_site(snap(rows, home_page="about"))
    assert "<title>About us</title>" in html(out, "index.html")
    assert '<meta property="og:url" content="https://acme.echo9.net/about/">' in html(out, "about/index.html")
    locs = re.findall(r"<loc>([^<]+)</loc>", html(out, "sitemap.xml"))
    assert locs == []  # / and /about/ are the noindex page; _home is not public


@pytest.mark.parametrize("settings", [
    {"seo": FULL}, {"home_page": "about"}, {"page_order": ["contact", "about"]},
])
def test_draft_and_live_agree(settings):
    seo = settings.get("seo")
    rows = [page("_home"), {**page("about"), **({"seo": seo} if seo else {})}, page("contact")]
    site = {k: v for k, v in settings.items() if k != "seo"}
    live = compile_site(snap(rows, media=MEDIA, **site), "live")
    draft = compile_site(snap(rows, media=MEDIA, **site), "draft")
    pages = sorted(p for p in live.files if p.endswith(".html"))
    assert pages == sorted(draft.files)
    for p in pages:
        lv, dr = html(live, p), html(draft, p)
        # SEO tags carry canonical live URLs in both modes
        assert re.findall(r"<meta [^>]*>", head(lv)) == re.findall(r"<meta [^>]*>", head(dr)), p
        # bodies match once draft links lose /preview and the token script goes
        body_live = lv.split("<body>", 1)[1]
        body_draft = dr.split("<body>", 1)[1].replace(_DRAFT_TOKEN_SCRIPT, "").replace('href="/preview/', 'href="/')
        assert body_draft == body_live, p


# --- canonical link on the home page's own URL (review round 1) --------------------------------

CANONICAL = '<link rel="canonical" href="https://acme.echo9.net/">'


@pytest.mark.parametrize("mode", ["live", "draft"])
def test_home_page_at_its_own_path_links_canonical_to_root(mode):
    out = compile_site(snap(PAGES, home_page="about"), mode)
    about = head(html(out, "about/index.html"))
    assert CANONICAL in about
    if mode == "live":
        assert about.index(CANONICAL) < about.index('<link rel="stylesheet"')
    assert "canonical" not in html(out, "index.html")
    assert "canonical" not in html(out, "contact/index.html")
    # with seo too
    rows = [page("_home"), {**page("about"), "seo": {"title": "About us"}}]
    h = head(html(compile_site(snap(rows, home_page="about"), mode), "about/index.html"))
    assert CANONICAL in h and "<title>About us</title>" in h


def test_re_promoted_home_at_its_public_path_links_canonical_to_root():
    rows = [page("_home", public_path="welcome"), page("about")]
    out = compile_site(snap(rows))
    assert CANONICAL in head(html(out, "welcome/index.html"))
    assert "canonical" not in html(out, "index.html") + html(out, "about/index.html")


def test_no_canonical_without_a_home_at_its_own_path():
    for s in (snap(PAGES), snap(PAGES, "richtext"), snap(PAGES, home_page="gone")):
        assert all(b"canonical" not in body for body in compile_site(s).files.values())
