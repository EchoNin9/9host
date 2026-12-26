"""T-51: new blocks B — Team, LogoRow, SocialLinks, ButtonGroup, CardGrid, Banner (ADR-0004 §0, §3.3, §5.4, §6).

Per-block goldens live with the block goldens (tests/fixtures/blocks/{team,logo_row,social_links,button_group,
card_grid,banner}*.json, rendered by test_blocks.test_block_goldens and mirrored by the React parity test in
T-52). This file checks the rules around them: item-count limits, required and unknown props, escaping of every
text field, link schemes, the closed social-network enum and its Python-shipped icons, media resolution, alt
text, heading order, CSS modules, doc-level caps, and a doc using all six through compile_site on every template.
"""

import copy
import json
import re
from pathlib import Path

import pytest

from blocks import BLOCKS, MAX_BLOCKS, DocValidationError, RenderContext, render_doc, validate_doc
from blocks.catalog import T50_BLOCKS, T51_BLOCKS, V1_BLOCKS
from site_compiler import DERIVED_COLOR_MODULES, compile_site
from templates import TEMPLATE_RENDERERS
from templates.base_layout import blocks_css
from templates.css_modules import CSS_MODULES
from templates.social_icons import NETWORK_NAMES, SOCIAL_ICONS, SOCIAL_NETWORKS
from tests.test_site_compiler import html_files, make_snapshot, parse

FIXTURES = Path(__file__).parent / "fixtures" / "blocks"
MEDIA = [{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "Photo"},
         {"id": "m3", "s3_key": "acme/s1/ann.jpg", "caption": ""}]
RCTX = RenderContext.build(tenant_slug="acme", site_id="s1", media=MEDIA,
                           pages=[{"path": "about", "title": "About"}])
LINK = {"kind": "page", "path": "about"}
IG = {"network": "instagram", "url": "https://instagram.com/acme"}
LOGO = {"image": {"media_id": "m1"}, "alt": "Acme"}

# The smallest valid props for each new block (also used by test_sections for the section prop).
MINIMAL = {
    "Team": {"members": [{"name": "Ann"}]},
    "LogoRow": {"logos": [LOGO, {"image": {"media_id": "m3"}, "alt": "Beta"}]},
    "SocialLinks": {"links": [IG]},
    "ButtonGroup": {"buttons": [{"label": "Go", "link": LINK}]},
    "CardGrid": {"cards": [{"title": "Card"}]},
    "Banner": {"text": "Hello"},
}
# (list prop, min, max, one valid item); SocialLinks items must use distinct networks.
LISTS = {
    "Team": ("members", 1, 24, {"name": "N"}),
    "LogoRow": ("logos", 2, 16, LOGO),
    "ButtonGroup": ("buttons", 1, 4, {"label": "B", "link": LINK}),
    "CardGrid": ("cards", 1, 12, {"title": "T"}),
}
MODULES = {"Team": "team", "LogoRow": "logo-row", "SocialLinks": "social-links", "ButtonGroup": "button-group",
           "CardGrid": "card-grid", "Banner": "banner"}
PREFIX = {"Team": "b-team", "LogoRow": "b-logos", "SocialLinks": "b-social", "ButtonGroup": "b-buttons",
          "CardGrid": "b-cards", "Banner": "b-banner"}
FULL = {
    "Team": {"heading": "H", "members": [
        {"photo": {"media_id": "m3"}, "name": "N", "role": "R", "bio": "B",
         "links": [IG, {"network": "email", "url": "mailto:a@example.com"}]}]},
    "LogoRow": {"heading": "H", "greyscale": True, "logos": [{**LOGO, "link": LINK}, {**LOGO, "alt": "Second"}]},
    "SocialLinks": {"style": "icons_labels", "links": [IG, {"network": "github", "url": "https://github.com/a"}]},
    "ButtonGroup": {"align": "center", "buttons": [{"label": "A", "link": LINK},
                                                    {"label": "B", "link": LINK, "style": "secondary"},
                                                    {"label": "C", "link": LINK, "style": "outline"}]},
    "CardGrid": {"heading": "H", "columns": 4, "cards": [
        {"image": {"media_id": "m1"}, "alt": "A", "title": "T", "text": "X", "link": LINK, "link_label": "L"}]},
    "Banner": {"text": "T", "tone": "brand", "button": {"label": "B", "link": LINK}},
}
TEXT_FIELDS = {  # (path to a text value inside FULL[block])
    "Team": [("heading",), ("members", 0, "name"), ("members", 0, "role"), ("members", 0, "bio")],
    "LogoRow": [("heading",), ("logos", 0, "alt"), ("logos", 1, "alt")],
    "SocialLinks": [],  # no free text: network is an enum and the URL is checked (below)
    "ButtonGroup": [("buttons", 0, "label"), ("buttons", 1, "label")],
    "CardGrid": [("heading",), ("cards", 0, "alt"), ("cards", 0, "title"), ("cards", 0, "text"),
                 ("cards", 0, "link_label")],
    "Banner": [("text",), ("button", "label")],
}
XSS = "<script>alert(1)</script>\"'><img src=x onerror=alert(2)>"
BAD_URLS = ["javascript:alert(1)", "data:text/html,<b>", "vbscript:x", "file:///etc/passwd", "//evil.example",
            "JaVaScRiPt:alert(1)", "https://a.example/\"onmouseover=x", "https://a.example/ x"]


def _doc(*blocks):
    return {"schema": 1, "content": list(blocks)}


def _validate(block_type, props):
    return validate_doc(_doc({"type": block_type, "props": props}))["content"][0]["props"]


def _render(block_type, props, features=None, rctx=RCTX):
    return render_doc(_doc({"type": block_type, "props": props}), rctx, css_features=features)


def _err(block_type, props) -> DocValidationError:
    with pytest.raises(DocValidationError) as e:
        _validate(block_type, props)
    return e.value


def _set(obj, path, value):
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value


def _dotted(path) -> str:
    return re.sub(r"\.(\d+)", r"[\1]", ".".join(map(str, path)))


# --- catalog ---------------------------------------------------------------------------------------

def test_six_new_blocks_added_after_the_t50_blocks():
    assert tuple(BLOCKS) == V1_BLOCKS + T50_BLOCKS + T51_BLOCKS
    assert T51_BLOCKS == ("Team", "LogoRow", "SocialLinks", "ButtonGroup", "CardGrid", "Banner")
    assert set(MINIMAL) == set(FULL) == set(TEXT_FIELDS) == set(MODULES) == set(T51_BLOCKS)


@pytest.mark.parametrize("block", T51_BLOCKS)
def test_minimal_and_full_props_validate_render_and_round_trip(block):
    for props in (MINIMAL[block], FULL[block]):
        out = _validate(block, props)
        assert _validate(block, out) == out  # normalized form is stable
        assert _render(block, out)


@pytest.mark.parametrize("block", T51_BLOCKS)
def test_each_block_declares_its_own_css_module(block):
    features = set()
    _render(block, MINIMAL[block], features)
    assert features == {MODULES[block]}
    css = CSS_MODULES[MODULES[block]]
    assert css.strip() and "<" not in css and "url(" not in css and "expression" not in css
    assert PREFIX[block] in css and f".{PREFIX[block]}" not in blocks_css()  # frozen blocks_css untouched
    assert "@media" in css or block == "SocialLinks"  # responsive rules (social links only wrap)


def test_modules_reading_derived_colours_are_registered():
    for block, key in MODULES.items():
        css = CSS_MODULES[key]
        if any(v in css for v in ("--brand-tint", "--brand-primary-ink", "--brand-on-primary")):
            assert key in DERIVED_COLOR_MODULES, key


# --- item counts, required, unknown ------------------------------------------------------------------

@pytest.mark.parametrize("block", sorted(LISTS))
def test_item_count_limits(block):
    key, lo, hi, item = LISTS[block]
    for n in (lo, hi):
        assert len(_validate(block, {**MINIMAL[block], key: [item] * n})[key]) == n
    over = _err(block, {**MINIMAL[block], key: [item] * (hi + 1)})
    assert (over.path, over.message) == (f"content[0].props.{key}", f"more than {hi} items")
    under = _err(block, {**MINIMAL[block], key: [item] * (lo - 1)})
    assert under.path == f"content[0].props.{key}" and under.message.startswith(f"needs at least {lo} item")
    missing = _err(block, {k: v for k, v in MINIMAL[block].items() if k != key})
    assert missing.path == f"content[0].props.{key}"


def test_social_links_count_limits():
    ten = [{"network": n, "url": "mailto:a@example.com" if n == "email" else f"https://{n}.example/a"}
           for n in SOCIAL_NETWORKS[:10]]
    assert len(_validate("SocialLinks", {"links": ten})["links"]) == 10
    eleven = ten + [{"network": SOCIAL_NETWORKS[10], "url": "https://x.example/a"}]
    assert _err("SocialLinks", {"links": eleven}).message == "more than 10 items"
    assert _err("SocialLinks", {"links": []}).message == "needs at least 1 item"
    assert _err("SocialLinks", {}).path == "content[0].props.links"
    member = {"name": "N", "links": ten[:4]}
    assert len(_validate("Team", {"members": [member]})["members"][0]["links"]) == 4
    e = _err("Team", {"members": [{**member, "links": ten[:5]}]})
    assert (e.path, e.message) == ("content[0].props.members[0].links", "more than 4 items")


def test_text_length_limits():
    assert _err("Banner", {"text": "a" * 301}).message == "longer than 300 characters"
    assert _err("Team", {"members": [{"name": "N", "bio": "b" * 501}]}).path == "content[0].props.members[0].bio"
    assert _err("CardGrid", {"cards": [{"title": "t" * 151}]}).path == "content[0].props.cards[0].title"
    assert _err("LogoRow", {"logos": [{**LOGO, "alt": "a" * 201}, LOGO]}).path == "content[0].props.logos[0].alt"
    assert _err("ButtonGroup", {"buttons": [{"label": "l" * 101, "link": LINK}]}).message == \
        "longer than 100 characters"
    long_url = "https://a.example/" + "x" * 2040
    assert _err("SocialLinks", {"links": [{"network": "github", "url": long_url}]}).path == \
        "content[0].props.links[0].url"


@pytest.mark.parametrize("block,props,path", [
    ("Team", {"members": [{"role": "No name"}]}, "members[0].name"),
    ("Team", {"members": [{"name": "  "}]}, "members[0].name"),
    ("LogoRow", {"logos": [LOGO, {"alt": "No image"}]}, "logos[1].image"),
    ("LogoRow", {"logos": [LOGO, {"image": {"media_id": ""}, "alt": "Empty id"}]}, "logos[1].image"),
    ("LogoRow", {"logos": [LOGO, {"image": {"media_id": "m1"}}]}, "logos[1].alt"),
    ("LogoRow", {"logos": [LOGO, {"image": {"media_id": "m1"}, "alt": " "}]}, "logos[1].alt"),
    ("SocialLinks", {"links": [{"url": "https://a.example"}]}, "links[0].network"),
    ("SocialLinks", {"links": [{"network": "github"}]}, "links[0].url"),
    ("ButtonGroup", {"buttons": [{"link": LINK}]}, "buttons[0].label"),
    ("ButtonGroup", {"buttons": [{"label": "No link"}]}, "buttons[0].link"),
    ("CardGrid", {"cards": [{"text": "No title"}]}, "cards[0].title"),
    ("Banner", {"tone": "brand"}, "text"),
    ("Banner", {"text": "   "}, "text"),
])
def test_missing_required_prop_rejected(block, props, path):
    e = _err(block, props)
    assert (e.path, e.message) == (f"content[0].props.{path}", "required")


@pytest.mark.parametrize("block,path", [
    ("Team", ("style",)), ("Team", ("members", 0, "class")), ("Team", ("members", 0, "photo_url")),
    ("Team", ("members", 0, "links", 0, "svg")), ("LogoRow", ("id_attr",)), ("LogoRow", ("logos", 0, "src")),
    ("SocialLinks", ("links", 0, "icon")), ("SocialLinks", ("links", 0, "label")), ("SocialLinks", ("heading",)),
    ("ButtonGroup", ("buttons", 0, "class")), ("ButtonGroup", ("buttons", 0, "onclick")),
    ("CardGrid", ("cards", 0, "html")), ("CardGrid", ("cards", 0, "image", "url")),
    ("Banner", ("dismissible",)), ("Banner", ("button", "style")),
])
def test_unknown_prop_rejected(block, path):
    props = copy.deepcopy(FULL[block])
    _set(props, path, "x")
    e = _err(block, props)
    assert (e.path, e.message) == (f"content[0].props.{_dotted(path)}", "unknown prop")


@pytest.mark.parametrize("block,path,bad", [
    ("SocialLinks", ("style",), "labels"), ("ButtonGroup", ("align",), "justify"),
    ("ButtonGroup", ("buttons", 0, "style"), "danger"), ("CardGrid", ("columns",), 5),
    ("CardGrid", ("columns",), "3"), ("Banner", ("tone",), "warning"), ("LogoRow", ("greyscale",), "yes"),
])
def test_enum_props_closed(block, path, bad):
    props = copy.deepcopy(FULL[block])
    _set(props, path, bad)
    assert _err(block, props).path == f"content[0].props.{_dotted(path)}"


# --- social networks -----------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["myspace", "Instagram", "", "<svg onload=alert(1)>", "instagram ", 7])
@pytest.mark.parametrize("block,path", [("SocialLinks", ("links", 0)), ("Team", ("members", 0, "links", 0))])
def test_unknown_social_network_rejected(block, path, bad):
    props = copy.deepcopy(FULL[block])
    _set(props, path + ("network",), bad)
    e = _err(block, props)
    assert e.path == f"content[0].props.{_dotted(path + ('network',))}"


def test_each_network_at_most_once():
    e = _err("SocialLinks", {"links": [IG, {"network": "github", "url": "https://github.com/a"}, IG]})
    assert (e.path, e.message) == ("content[0].props.links[2].network", "each network at most once")
    e = _err("Team", {"members": [{"name": "N", "links": [IG, IG]}]})
    assert e.path == "content[0].props.members[0].links[1].network"
    # ...per member: two members may both link to Instagram.
    assert _validate("Team", {"members": [{"name": "A", "links": [IG]}, {"name": "B", "links": [IG]}]})


# Social URLs follow the chrome v2 footer rule (site_chrome._social): https:// only, mailto: for email.
@pytest.mark.parametrize("url", BAD_URLS + ["http://github.com/a", "HTTP://github.com/a", "ftp://github.com/a"])
@pytest.mark.parametrize("block,path", [("SocialLinks", ("links", 0)), ("Team", ("members", 0, "links", 0))])
def test_bad_social_url_schemes_rejected(block, path, url):
    props = copy.deepcopy(FULL[block])
    _set(props, path + ("url",), url)
    assert _err(block, props).path == f"content[0].props.{_dotted(path + ('url',))}"


def test_social_url_must_fit_the_network():
    assert _validate("SocialLinks", {"links": [{"network": "email", "url": "mailto:a@example.com"}]})
    assert _validate("SocialLinks", {"links": [{"network": "github", "url": "HTTPS://github.com/a"}]})
    e = _err("SocialLinks", {"links": [{"network": "email", "url": "https://example.com/contact"}]})
    assert (e.path, e.message) == ("content[0].props.links[0].url", "must be a valid mailto: URL")
    e = _err("SocialLinks", {"links": [{"network": "instagram", "url": "mailto:a@example.com"}]})
    assert e.message == "must be a valid https:// URL"
    e = _err("Team", {"members": [{"name": "N", "links": [{"network": "github", "url": "http://github.com/a"}]}]})
    assert (e.path, e.message) == ("content[0].props.members[0].links[0].url", "must be a valid https:// URL")


def test_social_icons_are_the_python_shipped_svgs():
    links = [{"network": n, "url": "mailto:a@example.com" if n == "email" else f"https://{n}.example/a"}
             for n in SOCIAL_NETWORKS[:10]]
    html = _render("SocialLinks", {"links": links})
    for it in links:
        assert (f'<a class="b-social__link" href="{it["url"]}" aria-label="{NETWORK_NAMES[it["network"]]}">'
                f'{SOCIAL_ICONS[it["network"]]}</a>') in html
    assert html.count("<svg") == 10 and 'aria-hidden="true"' in html
    labelled = _render("SocialLinks", {"style": "icons_labels", "links": [IG]})
    assert "aria-label" not in labelled  # the visible label names the link
    assert f'{SOCIAL_ICONS["instagram"]}<span class="b-social__label">Instagram</span></a>' in labelled
    team = _render("Team", {"members": [{"name": "Ann <B>", "links": [IG]}]})
    assert f'aria-label="Instagram: Ann &lt;B&gt;">{SOCIAL_ICONS["instagram"]}</a>' in team


# --- escaping, links, media ---------------------------------------------------------------------------

@pytest.mark.parametrize("block", [b for b in T51_BLOCKS if TEXT_FIELDS[b]])
def test_xss_in_every_text_field_is_escaped(block):
    for path in TEXT_FIELDS[block]:
        props = copy.deepcopy(FULL[block])
        _set(props, path, XSS)
        html = _render(block, _validate(block, props))
        p = parse(html)
        assert p.scripts == 0 and not p.handlers, (block, path)
        assert "<script" not in html and "<img src=x" not in html, (block, path)
        assert "&lt;script&gt;" in html, (block, path)  # rendered as text (or attribute), not dropped


@pytest.mark.parametrize("url", BAD_URLS)
@pytest.mark.parametrize("block,link_path", [
    ("LogoRow", ("logos", 0, "link")), ("ButtonGroup", ("buttons", 0, "link")),
    ("CardGrid", ("cards", 0, "link")), ("Banner", ("button", "link")),
])
def test_bad_link_schemes_rejected(block, link_path, url):
    props = copy.deepcopy(FULL[block])
    _set(props, link_path, {"kind": "external", "url": url})
    assert _err(block, props).path.startswith(f"content[0].props.{_dotted(link_path)}")


def test_links_resolve_only_against_the_snapshot():
    gone = {"kind": "page", "path": "gone"}
    logos = _render("LogoRow", {"logos": [{**LOGO, "link": gone}, {**LOGO, "link": LINK}]})
    assert logos.count("<a ") == 1 and logos.count("<img") == 2  # the unresolved logo stays, unlinked
    buttons = _render("ButtonGroup", {"buttons": [{"label": "A", "link": gone}, {"label": "B", "link": LINK}]})
    assert buttons.count("<a ") == 1 and ">A<" not in buttons
    assert _render("ButtonGroup", {"buttons": [{"label": "A", "link": {"kind": "blog"}}]}) == ""  # no posts
    cards = _render("CardGrid", {"cards": [{"title": "T", "link": gone, "link_label": "More"},
                                           {"title": "U", "link": gone}]})
    assert "<a " not in cards and ">More<" not in cards
    assert "<a " not in _render("Banner", {"text": "T", "button": {"label": "B", "link": gone}})
    draft = RenderContext.build(base_path="/preview", media=MEDIA, pages=[{"path": "about"}])
    for block in ("LogoRow", "ButtonGroup", "CardGrid", "Banner"):
        assert 'href="/preview/about/"' in _render(block, FULL[block], rctx=draft), block


def test_external_links_and_new_tab():
    ext = {"kind": "external", "url": "https://partner.example/?a=1&b=2", "new_tab": True}
    html = _render("LogoRow", {"logos": [{**LOGO, "link": ext}, LOGO]})
    assert ('<a class="b-logos__link" href="https://partner.example/?a=1&amp;b=2" target="_blank" '
            'rel="noopener noreferrer"><img') in html
    card = _render("CardGrid", {"cards": [{"title": "T", "link": ext}]})
    assert '<a class="b-cards__title-link" href="https://partner.example/?a=1&amp;b=2" target="_blank"' in card


def test_media_resolves_only_against_snapshot_media():
    foreign = {"media_id": "other-tenant"}
    assert "<img" not in _render("Team", {"members": [{"name": "N", "photo": foreign}]})
    assert "<img" not in _render("CardGrid", {"cards": [{"title": "T", "image": foreign}]})
    one = _render("LogoRow", {"logos": [{"image": foreign, "alt": "X"}, LOGO]})
    assert one.count("<li") == 1 and 'alt="X"' not in one
    assert _render("LogoRow", {"heading": "H", "logos": [{"image": foreign, "alt": "X"}] * 2}) == ""
    for bad in ("https://evil.example/x.jpg", {"media_id": "m1", "url": "https://e/x"}, {"media_id": 7}):
        with pytest.raises(DocValidationError):
            _validate("LogoRow", {"logos": [{"image": bad, "alt": "A"}, LOGO]})
        with pytest.raises(DocValidationError):
            _validate("Team", {"members": [{"name": "N", "photo": bad}]})


def test_every_image_has_alt_text():
    logos = _render("LogoRow", {"logos": [LOGO, {"image": {"media_id": "m3"}, "alt": "Beta"}]})
    assert re.findall(r'alt="([^"]*)"', logos) == ["Acme", "Beta"]
    # Team photos are decorative (the name follows); card images use alt, then the media caption.
    assert '<img class="b-team__photo" src="/media/acme/s1/ann.jpg" alt="" loading="lazy">' in \
        _render("Team", FULL["Team"])
    cards = _render("CardGrid", {"cards": [{"title": "A", "image": {"media_id": "m1"}, "alt": "Own"},
                                           {"title": "B", "image": {"media_id": "m1"}},
                                           {"title": "C", "image": {"media_id": "m3"}}]})
    assert re.findall(r'alt="([^"]*)"', cards) == ["Own", "Photo", ""]
    for block in T51_BLOCKS:
        for img in re.findall(r"<img[^>]*>", _render(block, FULL[block])):
            assert " alt=" in img, (block, img)


# --- semantics -----------------------------------------------------------------------------------

@pytest.mark.parametrize("block,item_cls", [("Team", "b-team__name"), ("CardGrid", "b-cards__title")])
def test_item_headings_never_skip_a_level(block, item_cls):
    with_heading = _render(block, {**MINIMAL[block], "heading": "Section"})
    assert '<h2 class="' in with_heading and f'<h3 class="{item_cls}">' in with_heading
    without = _render(block, MINIMAL[block])
    assert f'<h2 class="{item_cls}">' in without and "<h3" not in without


@pytest.mark.parametrize("block", ["Team", "LogoRow", "CardGrid"])
def test_whitespace_heading_counts_as_absent(block):
    assert _render(block, {**MINIMAL[block], "heading": "   "}) == _render(block, MINIMAL[block])


def test_card_title_is_the_link_when_there_is_no_label():
    for label in ("", "   "):
        html = _render("CardGrid", {"cards": [{"title": "T", "link": LINK, "link_label": label}]})
        assert '<h2 class="b-cards__title"><a class="b-cards__title-link" href="/about/">T</a></h2>' in html
        assert "b-cards__link" not in html
    html = _render("CardGrid", {"cards": [{"title": "T", "link": LINK, "link_label": "More"}]})
    assert '<h2 class="b-cards__title">T</h2>' in html and '<a class="b-cards__link" href="/about/">More</a>' in html


def test_button_styles_and_alignment():
    html = _render("ButtonGroup", FULL["ButtonGroup"])
    assert html.startswith('<div class="b-buttons b-buttons--center">')
    assert '<a class="b-button b-buttons__button" href="/about/">A</a>' in html
    assert '<a class="b-button b-buttons__button b-buttons__button--secondary" href="/about/">B</a>' in html
    assert '<a class="b-button b-buttons__button b-buttons__button--outline" href="/about/">C</a>' in html
    assert _render("ButtonGroup", MINIMAL["ButtonGroup"]).startswith('<div class="b-buttons">')  # default


def test_banner_is_static():
    for tone in ("info", "brand", "accent"):
        html = _render("Banner", {**FULL["Banner"], "tone": tone})
        assert html.startswith(f'<div class="b-banner b-banner--{tone}"><p class="b-banner__text">T</p>')
        assert "<button" not in html and "<script" not in html and "dismiss" not in html
    assert _render("Banner", MINIMAL["Banner"]) == '<div class="b-banner b-banner--info"><p class="b-banner__text">Hello</p></div>'
    assert "<script" not in CSS_MODULES["banner"]


def test_semantic_markup():
    team = _render("Team", FULL["Team"])
    assert '<ul class="b-team__list"><li class="b-team__member">' in team
    assert '<ul class="b-team__social"><li><a class="b-team__social-link"' in team
    assert '<ul class="b-logos__list"><li class="b-logos__item">' in _render("LogoRow", MINIMAL["LogoRow"])
    assert '<ul class="b-social__list"><li><a class="b-social__link"' in _render("SocialLinks", MINIMAL["SocialLinks"])
    assert '<ul class="b-cards__list"><li class="b-cards__card">' in _render("CardGrid", MINIMAL["CardGrid"])
    assert "b-team__social" not in _render("Team", MINIMAL["Team"])  # no links, no empty list


def test_lenient_render_skips_invalid_new_blocks():
    # Stored data the save path would reject (e.g. after a rollback) is skipped at compile, never half-rendered.
    for block, props in (("Team", {"members": []}), ("LogoRow", {"logos": [LOGO]}),
                         ("SocialLinks", {"links": [{"network": "myspace", "url": "https://m.example"}]}),
                         ("ButtonGroup", {"buttons": [{"label": "x"}]}), ("CardGrid", {"cards": [{}]}),
                         ("Banner", {})):
        assert _render(block, props) == "", block


def test_new_blocks_get_section_props_and_obey_the_columns_rule():
    html = _render("Banner", {**MINIMAL["Banner"], "section": {"bg": "tint", "padding": "lg"}})
    assert html.startswith('<div class="b-section b-section--bg-tint b-section--pad-lg"><div class="b-section__inner">'
                           '<div class="b-banner')
    nested = {"type": "Columns", "props": {"count": 2, "col_0": [
        {"type": "CardGrid", "props": {**MINIMAL["CardGrid"], "section": {"width": "full"}}}]}}
    with pytest.raises(DocValidationError) as e:
        validate_doc(_doc(nested))
    assert e.value.path == "content[0].props.col_0[0].props.section.width"


# --- doc caps still enforced -----------------------------------------------------------------------

def test_max_blocks_depth_and_size_still_enforced():
    banner = {"type": "Banner", "props": MINIMAL["Banner"]}
    validate_doc(_doc(*[banner] * MAX_BLOCKS))
    with pytest.raises(DocValidationError) as e:
        validate_doc(_doc(*[banner] * (MAX_BLOCKS + 1)))
    assert e.value.path == f"content[{MAX_BLOCKS}]"
    member = {"name": "N" * 100, "role": "R" * 150, "bio": "B" * 500}
    team = {"type": "Team", "props": {"members": [member] * 24}}  # ~19 KB each
    with pytest.raises(DocValidationError) as e:
        validate_doc(_doc(*[team] * 14))
    assert e.value.message == "doc larger than 256 KB"
    deep = {"type": "Columns", "props": {"col_0": [{"type": "Columns", "props": {"col_0": [
        {"type": "Columns", "props": {"col_0": [{"type": "Banner", "props": MINIMAL["Banner"]}]}}]}}]}}
    with pytest.raises(DocValidationError) as e:
        validate_doc(_doc(deep))
    assert "nesting deeper than 3" in e.value.message


# --- goldens -------------------------------------------------------------------------------------------

GOLDEN_STEMS = {"team", "team_no_heading", "logo_row", "logo_row_greyscale_no_heading", "social_links",
                "social_links_labels", "button_group", "button_group_center", "button_group_right", "card_grid",
                "card_grid_cols_2_no_heading", "card_grid_cols_4", "card_grid_section_brand", "banner",
                "banner_brand_button", "banner_accent"}


def test_one_golden_per_block_and_variant():
    stems = {p.name.rsplit(".", 2)[0] for p in FIXTURES.glob("*.json")}
    assert GOLDEN_STEMS <= stems, sorted(GOLDEN_STEMS - stems)
    covered = {b["type"] for s in GOLDEN_STEMS
               for b in json.loads((FIXTURES / f"{s}.live.json").read_text())["doc"]["content"]}
    assert covered == set(T51_BLOCKS)


@pytest.mark.parametrize("stem", sorted(GOLDEN_STEMS))
def test_goldens_have_no_style_or_script(stem):
    for mode in ("live", "draft"):
        html = (FIXTURES / f"{stem}.{mode}.html").read_text()
        assert html.strip()
        assert not re.search(r"\sstyle\s*=", html, re.I) and not re.search(r"\son[a-z]+\s*=", html, re.I)
        assert "<script" not in html.lower() and "javascript:" not in html.lower()


# --- compile_site: all six on every template --------------------------------------------------------

ALL_SIX = _doc(*({"type": b, "props": FULL[b]} for b in T51_BLOCKS),
               {"type": "ButtonGroup", "props": {**MINIMAL["ButtonGroup"], "section": {"bg": "brand"}}})


def _site(slug, home, style=None):
    site = {"name": "Acme", "slug": "acme-band", "editor": "blocks", "branding": {}}
    if style:
        site["style"] = style
    return make_snapshot(
        slug, site=site,
        pages=[{"path": "about", "title": "About", "body": ""},
               {"path": "_home", "title": "Home", "body": "", "doc": json.dumps(home)}],
        media=[{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "Cap"},
               {"id": "m3", "s3_key": "acme/s1/ann.jpg", "caption": ""}],
    )


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_doc_with_all_six_blocks_validates_and_compiles_on_every_template(slug):
    doc = validate_doc(ALL_SIX)
    assert [b["type"] for b in doc["content"]][:6] == list(T51_BLOCKS)
    bundle = compile_site(_site(slug, doc, style={"accent": "#f59e0b", "primary": "#0f766e"}))
    css = bundle.files["style.css"].decode()
    for module in MODULES.values():
        assert CSS_MODULES[module] in css, module
    assert "--brand-tint:" in css and "--brand-primary-ink:" in css and "--brand-on-primary:" in css
    index = html_files(bundle)["index.html"]
    for prefix in PREFIX.values():
        assert f'class="{prefix} ' in index or f'class="{prefix}"' in index, prefix
    p = parse(index)
    assert p.scripts == 0 and not p.handlers
    main = index[index.index("<main"):index.index("</main>")]
    assert not re.search(r"\sstyle\s*=", main)
    draft = compile_site(_site(slug, doc), mode="draft")
    assert 'href="/preview/about/"' in html_files(draft)["index.html"]


def test_sites_without_new_blocks_get_none_of_their_css():
    bundle = compile_site(_site("business-generic", _doc({"type": "Divider", "props": {}})))
    css = bundle.files["style.css"].decode()
    assert not any(CSS_MODULES[m] in css for m in MODULES.values())
    assert "--brand-tint:" not in css


def test_social_links_alone_add_no_derived_colours():
    css = compile_site(_site("musician-band", _doc({"type": "SocialLinks", "props": MINIMAL["SocialLinks"]})))
    assert b"--brand-tint:" not in css.files["style.css"]
    for block in ("Team", "ButtonGroup", "CardGrid", "Banner"):
        out = compile_site(_site("musician-band", _doc({"type": block, "props": MINIMAL[block]}))).files["style.css"]
        assert b"--brand-primary-ink:" in out, block


def test_banner_mobile_column_does_not_turn_flex_basis_into_height():
    """JIN-510: at <= 480px the banner stacks (flex-direction: column), so the text's 16rem flex-basis
    would become a 256px height and leave a big empty gap. The mobile rule must reset it to auto."""
    css = CSS_MODULES["banner"]
    mobile = css[css.index("@media (max-width: 480px)"):]
    assert ".b-banner { flex-direction: column;" in mobile
    assert re.search(r"\.b-banner__text \{ flex: 0 1 auto; \}", mobile)
    # Row layout (wider screens) keeps its wrap basis unchanged.
    desktop = css[:css.index("@media (max-width: 480px)")]
    assert ".b-banner__text { flex: 1 1 16rem;" in desktop
