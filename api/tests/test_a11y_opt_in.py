"""T-60d (T-60 fix list K3, K4, K9): accessibility fixes for opted-in sites only.

- K3: links in prose (RichText, FAQ answers, ImageText text, legacy page and post bodies: ``.content``)
  are underlined, so they are not told apart by colour alone (WCAG 1.4.1).
- K9: ``scroll-behavior: smooth`` (every template's frozen render_css) is switched off under
  ``prefers-reduced-motion: reduce``.
- K4: exactly one ``<h1>`` per page with no skipped heading levels. Legacy chrome already has one
  (``<h1 class="site-title">``); chrome v2 made the title a ``<span>`` (ADR-0004 §3.2), so the v2
  path promotes the page title (or, on a block home page, the first Hero heading) to ``<h1>``.

Capper's decision on JIN-121: existing sites stay byte-identical (ADR-0004 §0). K3 and K9 live in the
``a11y`` CSS module, added only behind the ADR-0004 triggers: site ``style`` present, chrome v2, or the
``sections`` module in use. K4 changes markup only on the chrome v2 path.
"""

import json
import re
from html.parser import HTMLParser

import pytest

from site_chrome import uses_chrome_v2
from site_compiler import SiteSnapshot, compile_site
from templates import TEMPLATE_RENDERERS
from templates.css_modules import A11Y_CSS, A11Y_PROSE_LINKS_CSS, CSS_MODULES

from tests.test_golden_sites import FIXTURES

TEMPLATES = sorted(TEMPLATE_RENDERERS)
MARK = "/* Accessibility (T-60d)"
UNDERLINE = ".content a { text-decoration: underline; }"
REDUCED_MOTION = "@media (prefers-reduced-motion: reduce) {\n  html { scroll-behavior: auto; }\n}"


def _doc(*blocks):
    return {"schema": 1, "root": {"props": {}}, "content": list(blocks)}


HERO = {"type": "Hero", "props": {"id": "h", "heading": "Big <news>", "subheading": "", "align": "center"}}
RICH = {"type": "RichText", "props": {"id": "r", "html": '<p>See the <a href="/about/">about page</a>.</p>'}}
FEATURES = {"type": "Features", "props": {"id": "f", "heading": "Why us", "intro": "",
                                          "items": [{"title": "Fast", "text": "a"}, {"title": "Kind", "text": "b"}]}}
FAQ = {"type": "FAQ", "props": {"id": "q", "heading": "", "items": [
    {"question": "How?", "answer": '<p>Read <a href="/about/">this</a>.</p>'}]}}


def snap(site_extra=None, template_extra=None, slug="business-generic", editor="blocks", home=None,
         about=None, **kw) -> SiteSnapshot:
    site = {"name": "Acme <Co>", "slug": "acme", **(site_extra or {})}
    if editor:
        site["editor"] = editor
    pages = [{"path": "about", "title": "About", "body": '<p>Hi, <a href="/contact/">contact</a></p>',
              **({"doc": json.dumps(about)} if about else {})},
             {"path": "contact", "title": "Contact", "body": "<p>c</p>"}]
    if home is not None:
        pages.insert(0, {"path": "_home", "title": "Home", "body": "", "doc": json.dumps(home)})
    data = dict(
        tenant_slug="acme", site_id="s1", site=site,
        template={"slug": slug, "base_renderer": slug, **(template_extra or {})},
        pages=pages,
        posts=[{"slug": "hello", "title": "Hello", "body": '<p>A <a href="/x/">link</a></p>', "excerpt": "",
                "featured_image_s3_key": ""}],
        events=[{"title": "Gig", "event_date": "2026-12-01", "venue": "Hall"}],
        media=[{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "c"}],
        generated_at="2026-12-08T00:00:00+00:00", media_base="/media/", base_domain="echo9.net",
    )
    data.update(kw)
    return SiteSnapshot(**data)


def css_of(snapshot) -> str:
    return compile_site(snapshot).files["style.css"].decode()


def html_pages(snapshot, mode="live") -> dict[str, str]:
    return {p: b.decode() for p, b in compile_site(snapshot, mode=mode).files.items() if p.endswith(".html")}


class _Headings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.levels: list[int] = []
        self.texts: list[str] = []
        self._open = None

    def handle_starttag(self, tag, attrs):
        if re.fullmatch(r"h[1-6]", tag):
            self.levels.append(int(tag[1]))
            self.texts.append("")
            self._open = tag

    def handle_endtag(self, tag):
        if tag == self._open:
            self._open = None

    def handle_data(self, data):
        if self._open:
            self.texts[-1] += data


def headings(html: str) -> list[tuple[int, str]]:
    p = _Headings()
    p.feed(html)
    return list(zip(p.levels, p.texts))


def assert_one_h1_and_valid_order(html: str, where: str):
    levels = [lvl for lvl, _ in headings(html)]
    assert levels.count(1) == 1, (where, levels)
    assert levels[0] == 1, (where, levels)  # the h1 comes first, so no level is skipped before it
    for prev, cur in zip(levels, levels[1:]):
        assert cur <= prev + 1, (where, levels)


CHROME_V2 = {"header": {}}
SECTION_DOC = _doc({**RICH, "props": {**RICH["props"], "section": {"bg": "tint"}}})


# --- the a11y module: contents ---------------------------------------------------------------------

def test_module_registered_with_the_three_rules():
    css = CSS_MODULES["a11y"]
    assert css == A11Y_CSS and css.startswith("\n" + MARK)
    assert UNDERLINE in css and UNDERLINE in A11Y_PROSE_LINKS_CSS
    assert REDUCED_MOTION in css
    assert ".visually-hidden {" in css


def test_every_template_sets_smooth_scroll_that_the_module_overrides():
    """K9: the frozen render_css() keeps ``scroll-behavior: smooth``; the module comes after it."""
    for slug in TEMPLATES:
        css = css_of(snap({"style": {}}, slug=slug))
        assert "scroll-behavior: smooth" in css, slug
        assert css.index("scroll-behavior: smooth") < css.index(REDUCED_MOTION), slug


def test_prose_underline_beats_every_template_link_rule():
    """K3: ``.content a`` (0,1,1) after render_css() beats the templates' ``a { text-decoration: none }``
    (0,0,1). No template sets text-decoration on a plain ``.content a`` (only on :hover and on
    professional-services' button-styled contact links, which stay buttons)."""
    for slug in TEMPLATES:
        renderer = TEMPLATE_RENDERERS[slug]()
        own = renderer.render_css() + renderer.tokens_v2_css() + renderer.palette_css()
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", own):
            sels = [s.strip() for s in sel.split(",")]
            if ".content a" in sels:
                assert "text-decoration" not in body, (slug, sel)


def test_personal_tech_keeps_its_dashed_link_border_instead_of_an_underline():
    """personal-tech already marks prose links with a dashed border (a non-colour cue). Underlining
    them too would draw two lines, so its module drops only the underline rule."""
    renderer = TEMPLATE_RENDERERS["personal-tech"]()
    assert ".content a { color: var(--brand-primary, var(--template-primary)); border-bottom: 1px dashed" \
        in renderer.render_css()
    css = renderer.module_css("a11y")
    assert UNDERLINE not in css and REDUCED_MOTION in css and ".visually-hidden {" in css
    for slug in TEMPLATES:
        if slug != "personal-tech":
            assert TEMPLATE_RENDERERS[slug]().module_css("a11y") == A11Y_CSS, slug


def test_module_is_static_css_with_no_tenant_input():
    assert "<" not in A11Y_CSS and "var(" not in A11Y_CSS


# --- triggers: the module appears only when a trigger is present -------------------------------------

TRIGGERED = {
    "style-empty": dict(site_extra={"style": {}}),
    "style-colour": dict(site_extra={"style": {"primary": "#1d4ed8"}}),
    "style-legacy-editor": dict(site_extra={"style": {}}, editor=None),
    "chrome-v2-site-header": dict(site_extra=CHROME_V2),
    "chrome-v2-site-nav": dict(site_extra={"nav": {"auto_add": True, "items": []}}),
    "chrome-v2-version": dict(template_extra={"chrome_v2_version": True}),
    "sections-on-home": dict(home=SECTION_DOC),
    "sections-on-page": dict(about=SECTION_DOC),
}
UNTRIGGERED = {
    "blocks-plain": dict(home=_doc(HERO, RICH, FAQ)),
    "blocks-branding": dict(site_extra={"branding": {"primary_color": "#ff0000"}}, home=_doc(HERO, RICH)),
    "legacy-editor": dict(editor=None),
    "legacy-editor-branding": dict(editor=None, site_extra={"branding": {"primary_color": "#ff0000"}}),
    # chrome_v2_version only counts for blocks sites (ADR-0004 §3.2)
    "legacy-editor-v2-version": dict(editor=None, template_extra={"chrome_v2_version": True}),
    "blocks-variants-no-section": dict(home=_doc({**HERO, "props": {**HERO["props"], "align": "right"}}, FEATURES)),
}


@pytest.mark.parametrize("name", sorted(TRIGGERED))
@pytest.mark.parametrize("slug", TEMPLATES)
def test_module_emitted_with_a_trigger(name, slug):
    s = snap(slug=slug, **TRIGGERED[name])
    css = css_of(s)
    assert css.count(MARK) == 1, name
    assert REDUCED_MOTION in css
    assert (UNDERLINE in css) == (slug != "personal-tech")
    draft = html_pages(s, mode="draft")["about/index.html"]
    assert MARK in draft  # draft inlines the same style.css


@pytest.mark.parametrize("name", sorted(UNTRIGGERED))
@pytest.mark.parametrize("slug", TEMPLATES)
def test_module_absent_without_a_trigger(name, slug):
    s = snap(slug=slug, **UNTRIGGERED[name])
    css = css_of(s)
    assert MARK not in css and "prefers-reduced-motion" not in css and UNDERLINE not in css
    assert all(MARK not in h for h in html_pages(s, mode="draft").values())


def test_legacy_golden_corpus_has_no_fix_and_opted_in_fixtures_have_all():
    """Every golden fixture without a trigger compiles without the module (its hashes, checked by
    test_golden_sites, are unchanged by T-60d); every fixture with a trigger carries it."""
    opted_in = set()
    for name, s in FIXTURES.items():
        site = s.site or {}
        css = compile_site(s).files["style.css"].decode()
        triggered = (isinstance(site.get("style"), dict)
                     or uses_chrome_v2(site, s.template or {}, site.get("editor") == "blocks")
                     or CSS_MODULES["sections"] in css)
        assert (MARK in css) == triggered, name
        if triggered:
            opted_in.add(name)
            assert REDUCED_MOTION in css, name
    # The corpus has both kinds; the legacy ones are the T-41 template x variant matrix and edges.
    for slug in TEMPLATES:
        for variant in ("blocks", "legacy-richtext", "branding-all", "no-branding", "tokens"):
            assert f"{slug}--{variant}" not in opted_in
    assert {"nav--musician-band-menu", "style--legacy-editor-empty-style",
            "sections--business-generic-legacy-branding"} <= opted_in


# --- K4: one h1 per page ---------------------------------------------------------------------------

@pytest.mark.parametrize("slug", TEMPLATES)
@pytest.mark.parametrize("home", [None, _doc(HERO, RICH, FEATURES, FAQ)], ids=["index", "blocks-home"])
@pytest.mark.parametrize("site_extra", [CHROME_V2, {"style": {}}, {"style": {}, **CHROME_V2}],
                         ids=["chrome-v2", "style-legacy-chrome", "style-chrome-v2"])
def test_opted_in_pages_have_exactly_one_h1_and_no_skipped_levels(slug, home, site_extra):
    pages = html_pages(snap(site_extra, slug=slug, home=home, about=_doc(HERO, RICH)))
    assert {"index.html", "about/index.html", "contact/index.html", "blog/index.html",
            "posts/hello/index.html", "events/index.html", "gallery/index.html", "404.html"} <= set(pages)
    for path, html in pages.items():
        assert_one_h1_and_valid_order(html, f"{slug}:{path}")


def test_chrome_v2_page_title_is_the_h1():
    pages = html_pages(snap(CHROME_V2, about=_doc(HERO, RICH)))
    assert '<h1 class="page-title">About</h1>' in pages["about/index.html"]
    assert '<h2 class="b-hero__heading">Big &lt;news&gt;</h2>' in pages["about/index.html"]
    assert '<h1 class="page-title">Contact</h1>' in pages["contact/index.html"]
    assert '<h1 class="page-title">Blog</h1>' in pages["blog/index.html"]
    assert '<h1 class="page-title">Hello</h1>' in pages["posts/hello/index.html"]
    assert '<h1 class="page-title">Events</h1>' in pages["events/index.html"]
    assert '<h1 class="page-title">Gallery</h1>' in pages["gallery/index.html"]
    assert '<h1 class="page-title">Page not found</h1>' in pages["404.html"]
    assert '<h1 class="hero-title">Acme &lt;Co&gt;</h1>' in pages["index.html"]  # index without a home doc
    for html in pages.values():
        assert '<span class="site-title">' in html  # the header markup is unchanged (ADR-0004 §3.2)


def test_chrome_v2_home_first_hero_heading_is_the_h1():
    home = html_pages(snap(CHROME_V2, home=_doc(RICH, HERO, FEATURES)))["index.html"]
    assert '<h1 class="b-hero__heading">Big &lt;news&gt;</h1>' in home
    assert headings(home)[0] == (1, "Big <news>")
    assert "visually-hidden" not in home


def test_chrome_v2_home_without_a_leading_hero_gets_a_visually_hidden_site_name_h1():
    for doc in (_doc(RICH), _doc(FEATURES, HERO), _doc({**HERO, "props": {**HERO["props"], "heading": ""}})):
        home = html_pages(snap(CHROME_V2, home=doc))["index.html"]
        assert '<main class="main-content" id="main">\n    <h1 class="visually-hidden">Acme &lt;Co&gt;</h1>' in home
        assert headings(home)[0] == (1, "Acme <Co>")
        assert '<h2 class="b-hero__heading">' in home or '"b-hero__heading"' not in home


def test_chrome_v2_home_keeps_an_authored_leading_h1():
    doc = _doc({"type": "RichText", "props": {"id": "r", "html": "<h1>Ours</h1><p>x</p>"}}, HERO)
    home = html_pages(snap(CHROME_V2, home=doc))["index.html"]
    assert [lvl for lvl, _ in headings(home)].count(1) == 1 and "visually-hidden" not in home


def test_hero_heading_is_promoted_only_on_the_home_page():
    pages = html_pages(snap(CHROME_V2, home=_doc(HERO), about=_doc(HERO)))
    assert '<h1 class="b-hero__heading">' in pages["index.html"]
    assert '<h1 class="b-hero__heading">' not in pages["about/index.html"]


def test_legacy_chrome_markup_unchanged_even_with_a_trigger():
    """Legacy chrome already has its <h1 class="site-title">: K4 leaves its markup alone."""
    plain = html_pages(snap(home=_doc(HERO, RICH)))
    styled = html_pages(snap({"style": {}}, home=_doc(HERO, RICH)))
    assert plain == styled  # only style.css differs (the module)
    for html in plain.values():
        assert '<h1 class="site-title">' in html and '<h1 class="page-title">' not in html
