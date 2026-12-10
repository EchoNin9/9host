"""T-56 Part 1: the pure page-manager core (page order, home pointer, demoted ``_home`` slug, per-page
SEO validation and resolution). Handler and compile tests live in test_page_manager_api.py."""

import pytest

from blocks import DocValidationError, RenderContext
from page_manager import (
    MAX_PAGE_ORDER, SEO_DESCRIPTION_MAX, SEO_TITLE_MAX, absolute_url, arrange_pages, public_slug, resolve_seo,
    validate_home_page, validate_page_order, validate_seo,
)

PATHS = {"about", "contact", "_home", "team"}


def err(fn, *args):
    with pytest.raises(DocValidationError) as e:
        fn(*args)
    return e.value.path, e.value.message


# --- page_order ------------------------------------------------------------------------------

def test_page_order_valid_lists_are_kept_in_order():
    assert validate_page_order(["team", "_home", "about"], PATHS) == ["team", "_home", "about"]
    assert validate_page_order([], PATHS) == []


@pytest.mark.parametrize("value,where,message", [
    ("about", "page_order", "must be a list"),
    ({"about": 1}, "page_order", "must be a list"),
    (["about", 3], "page_order[1]", "must be a string"),
    (["about", "nope"], "page_order[1]", "unknown page"),
    (["about", "team", "about"], "page_order[2]", "listed twice"),
])
def test_page_order_rejects(value, where, message):
    assert err(validate_page_order, value, PATHS) == (where, message)


def test_page_order_cap():
    many = {f"p{i}" for i in range(MAX_PAGE_ORDER + 1)}
    assert err(validate_page_order, sorted(many), many) == ("page_order", f"more than {MAX_PAGE_ORDER} items")


# --- home_page -------------------------------------------------------------------------------

def test_home_page_valid_and_home_reserved_clears():
    assert validate_home_page("about", PATHS) == "about"
    assert validate_home_page(None, PATHS) is None
    assert validate_home_page("_home", PATHS) is None  # the reserved home page is home by default


@pytest.mark.parametrize("value,message", [(3, "must be a string"), ("", "unknown page"), ("nope", "unknown page")])
def test_home_page_rejects(value, message):
    assert err(validate_home_page, value, PATHS) == ("home_page", message)


# --- public slug for a demoted _home ---------------------------------------------------------

@pytest.mark.parametrize("title,taken,want", [
    ("Welcome Home!", set(), "welcome-home"),
    ("  Café & Bar  ", set(), "caf-bar"),
    ("", set(), "home"),
    ("!!!", set(), "home"),
    ("About", {"about"}, "about-2"),
    ("About", {"about", "about-2"}, "about-3"),
    ("Admin", set(), "admin-2"),       # reserved page paths are never used
    ("x" * 120, set(), "x" * 60),
])
def test_public_slug(title, taken, want):
    assert public_slug(title, taken) == want


# --- arrange_pages ---------------------------------------------------------------------------

def P(path, **kw):
    return {"path": path, "title": path.title(), "body": "", **kw}


SNAP = [P("_home"), P("about"), P("contact"), P("team")]


def paths(pages):
    return [p["path"] for p in pages]


def test_no_settings_is_todays_order_and_home():
    home, pages = arrange_pages(SNAP, {}, use_blocks=True)
    assert home["path"] == "_home" and paths(pages) == ["about", "contact", "team"]
    home, pages = arrange_pages(SNAP, {}, use_blocks=False)  # richtext: _home is an ordinary page
    assert home is None and paths(pages) == ["_home", "about", "contact", "team"]


def test_input_rows_are_not_mutated_and_paths_normalized():
    rows = [P(" /about/ "), P(""), P("team")]
    _, pages = arrange_pages(rows, {"page_order": ["team"]}, use_blocks=True)
    assert paths(pages) == ["team", "about"] and rows[0]["path"] == " /about/ "


def test_order_listed_first_then_the_rest_in_snapshot_order():
    _, pages = arrange_pages(SNAP, {"page_order": ["team", "ghost", "about"]}, use_blocks=True)
    assert paths(pages) == ["team", "about", "contact"]


def test_home_pointer():
    home, pages = arrange_pages(SNAP, {"home_page": "contact"}, use_blocks=True)
    assert home["path"] == "contact"
    assert paths(pages) == ["about", "contact", "team"]  # still served at its own path
    # a pointer to a page missing from the snapshot (draft page on live, deleted) falls back
    home, _ = arrange_pages(SNAP, {"home_page": "gone"}, use_blocks=True)
    assert home["path"] == "_home"
    home, pages = arrange_pages(SNAP, {"home_page": "about"}, use_blocks=False)
    assert home["path"] == "about" and paths(pages) == ["_home", "about", "contact", "team"]


def test_demoted_home_is_public_at_its_slug_and_orderable_by_stored_path():
    rows = [P("_home", public_path="welcome"), P("about"), P("contact")]
    home, pages = arrange_pages(rows, {"home_page": "about", "page_order": ["contact", "_home"]}, use_blocks=True)
    assert home["path"] == "about"
    assert paths(pages) == ["contact", "welcome", "about"]
    assert pages[1]["stored_path"] == "_home"
    # promoted again: home at / and still reachable at its slug
    home, pages = arrange_pages(rows, {}, use_blocks=True)
    assert home["path"] == "welcome" and paths(pages) == ["welcome", "about", "contact"]


@pytest.mark.parametrize("public_path", ["about", "Bad Slug", "admin", "", 7])
def test_unusable_public_path_is_ignored(public_path):
    rows = [P("_home", public_path=public_path), P("about")]
    _, pages = arrange_pages(rows, {"home_page": "about"}, use_blocks=True)
    assert paths(pages) == ["about"]


# --- seo -------------------------------------------------------------------------------------

MEDIA = {"m1"}


def test_seo_valid_normalized():
    out = validate_seo({"title": "  Hi  there ", "description": "D", "image": {"media_id": "m1"}, "noindex": True}, MEDIA)
    assert out == {"title": "Hi there", "description": "D", "image": {"media_id": "m1"}, "noindex": True}
    assert validate_seo({"title": "T", "noindex": False}, MEDIA) == {"title": "T"}


@pytest.mark.parametrize("value", [None, {}, {"title": "  ", "description": "", "image": None, "noindex": False}])
def test_seo_empty_is_none(value):
    assert validate_seo(value, MEDIA) is None


@pytest.mark.parametrize("value,where,message", [
    ("t", "seo", "must be an object"),
    ({"bogus": 1}, "seo.bogus", "unknown field"),
    ({"title": 5}, "seo.title", "must be a string"),
    ({"title": "x" * (SEO_TITLE_MAX + 1)}, "seo.title", f"longer than {SEO_TITLE_MAX} characters"),
    ({"description": "x" * (SEO_DESCRIPTION_MAX + 1)}, "seo.description",
     f"longer than {SEO_DESCRIPTION_MAX} characters"),
    ({"title": "a\nb"}, "seo.title", "must not contain control characters"),
    ({"image": "https://x/y.png"}, "seo.image", "must be an object"),
    ({"image": {"media_id": "m1", "url": "x"}}, "seo.image.url", "unknown prop"),
    ({"image": {"media_id": "nope"}}, "seo.image.media_id", "unknown media"),
    ({"noindex": "yes"}, "seo.noindex", "must be a boolean"),
])
def test_seo_rejects(value, where, message):
    assert err(validate_seo, value, MEDIA) == (where, message)


def test_seo_limits_are_inclusive():
    assert validate_seo({"title": "x" * SEO_TITLE_MAX, "description": "y" * SEO_DESCRIPTION_MAX}, MEDIA)


@pytest.mark.parametrize("url,want", [
    ("/media/a.png", "https://s.echo9.net/media/a.png"),
    ("https://cdn.example.com/a.png", "https://cdn.example.com/a.png"),
    ("//cdn.example.com/a.png", "https://cdn.example.com/a.png"),
    ("media/a.png", "https://s.echo9.net/media/a.png"),
    ("", ""),
])
def test_absolute_url(url, want):
    assert absolute_url(url, "https://s.echo9.net") == want


def test_resolve_seo():
    rctx = RenderContext.build(media=[{"id": "m1", "s3_key": "t/s/a.png"}], media_base="/media/")
    out = resolve_seo({"title": "T", "image": {"media_id": "m1"}, "noindex": True}, rctx,
                      "https://s.echo9.net", "/about/")
    assert out == {"title": "T", "description": "", "image": "https://s.echo9.net/media/t/s/a.png",
                   "url": "https://s.echo9.net/about/", "noindex": True}
    assert resolve_seo(None, rctx, "https://s.echo9.net", "/") is None
    assert resolve_seo({"image": {"media_id": "gone"}}, rctx, "https://s", "/")["image"] == ""
    assert resolve_seo("junk", rctx, "https://s", "/") is None
