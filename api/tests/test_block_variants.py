"""T-53: layout variants on Hero, Gallery, CallToAction, PostList and EventList (ADR-0004 §0, §5.4, §6).

Per-value goldens live with the block goldens (tests/fixtures/blocks/variant_*.json, rendered by
test_blocks.test_block_goldens and mirrored by the React parity test). This file checks the rules
around them: defaults are byte-identical, enums are appended (never reordered), bad values are
rejected with a path, variant CSS lives in CSS_MODULES only, and no style/script is ever emitted.
"""

import json
import re
from pathlib import Path

import pytest

from blocks import BLOCKS, DocValidationError, RenderContext, render_doc, validate_doc
from site_compiler import DERIVED_COLOR_MODULES
from templates.base_layout import blocks_css
from templates.css_modules import CSS_MODULES

FIXTURES = Path(__file__).parent / "fixtures" / "blocks"
VARIANTS = sorted(FIXTURES.glob("variant_*.json"))

MEDIA = [{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "Photo <1>"},
         {"id": "m2", "s3_key": "acme/s1/b.png", "caption": ""}]
POSTS = [{"slug": "older", "title": "Older", "published_at": "2026-01-01T00:00:00Z",
          "featured_image_s3_key": "other/s9/foreign.jpg"},
         {"slug": "hello", "title": "Hello", "excerpt": "Ex & cerpt", "published_at": "2026-10-01T00:00:00Z",
          "featured_image_s3_key": "acme/s1/photo.jpg"}]
EVENTS = [{"title": "Gig", "event_date": "2026-12-01", "venue": "Hall"}]
RCTX = RenderContext.build(tenant_slug="acme", site_id="s1", media=MEDIA, posts=POSTS, events=EVENTS)


def _render(block_type, props, features=None):
    return render_doc({"schema": 1, "content": [{"type": block_type, "props": props}]}, RCTX,
                      css_features=features)


def _validate(block_type, props):
    return validate_doc({"schema": 1, "content": [{"type": block_type, "props": props}]})["content"][0]["props"]


# Every new prop with its default (first) value, and every value it accepts.
NEW_PROPS = {
    "Hero": {"layout": ("stacked", "split-left", "split-right"), "height": ("auto", "medium", "tall", "full")},
    "Gallery": {"layout": ("grid", "masonry"), "aspect": ("auto", "square", "landscape", "portrait")},
    "CallToAction": {"layout": ("centered", "split", "boxed"), "tone": ("default", "plain", "brand", "accent")},
    "PostList": {"display": ("list", "cards")},
    "EventList": {"display": ("list", "cards")},
}
# Existing enums: the old values keep their order and new ones are appended (ADR-0004 §6).
APPENDED = {("Hero", "align"): (("center", "left"), ("right",))}

BASE_PROPS = {
    "Hero": {"heading": "Hi", "subheading": "Sub", "image": {"media_id": "m1"},
             "cta": {"label": "Go", "link": {"kind": "page", "path": "about"}}},
    "Gallery": {"items": [{"media_id": "m1"}, {"media_id": "m2"}]},
    "CallToAction": {"heading": "Join", "text": "Now", "button": {"label": "Go", "link": {"kind": "home"}}},
    "PostList": {"heading": "News", "count": 2},
    "EventList": {"heading": "Shows"},
}
EXPLICIT_DEFAULTS = {
    "Hero": {"layout": "stacked", "height": "auto", "cta2": None, "align": "center"},
    "Gallery": {"layout": "grid", "captions": False, "aspect": "auto", "columns": 3},
    "CallToAction": {"layout": "centered", "tone": "default"},
    "PostList": {"display": "list", "per_row": 3, "show_image": False, "show_date": False, "show_excerpt": True},
    "EventList": {"display": "list", "per_row": 3, "show_date": True, "show_venue": True},
}


def test_variant_values_match_plan():
    for block, props in NEW_PROPS.items():
        for key, values in props.items():
            v = BLOCKS[block].fields[key]
            assert v(None, key) == values[0], (block, key)
            for value in values:
                assert v(value, key) == value
            with pytest.raises(DocValidationError):
                v("nope", key)


def test_existing_enums_only_appended():
    for (block, key), (old, new) in APPENDED.items():
        v = BLOCKS[block].fields[key]
        assert v(None, key) == old[0]
        for value in old + new:
            assert v(value, key) == value


def test_gallery_columns_widened_to_five_default_unchanged():
    v = BLOCKS["Gallery"].fields["columns"]
    assert v(None, "c") == 3 and v(5, "c") == 5
    for bad in (1, 6):
        with pytest.raises(DocValidationError):
            v(bad, "c")


@pytest.mark.parametrize("block", sorted(EXPLICIT_DEFAULTS))
def test_explicit_defaults_render_byte_identically(block):
    features = set()
    plain = _render(block, BASE_PROPS[block])
    explicit = _render(block, {**BASE_PROPS[block], **EXPLICIT_DEFAULTS[block]}, features)
    assert plain and explicit == plain
    assert features == set()  # no module, so style.css is unchanged too


@pytest.mark.parametrize("block", sorted(BASE_PROPS))
def test_defaults_declare_no_css_module(block):
    features = set()
    _render(block, BASE_PROPS[block], features)
    assert features == set()


@pytest.mark.parametrize("block,props,module", [
    ("Hero", {"layout": "split-left"}, "hero-variants"),
    ("Hero", {"height": "full"}, "hero-variants"),
    ("Hero", {"align": "right"}, "hero-variants"),
    ("Hero", {"cta2": {"label": "More", "link": {"kind": "blog"}}}, "hero-variants"),
    ("Gallery", {"columns": 5}, "gallery-variants"),
    ("Gallery", {"layout": "masonry"}, "gallery-variants"),
    ("Gallery", {"captions": True}, "gallery-variants"),
    ("Gallery", {"aspect": "square"}, "gallery-variants"),
    ("CallToAction", {"layout": "boxed"}, "cta-variants"),
    ("CallToAction", {"tone": "brand"}, "cta-variants"),
    ("PostList", {"display": "cards"}, "list-variants"),
    ("PostList", {"show_image": True}, "list-variants"),
    ("PostList", {"show_date": True}, "list-variants"),
    ("EventList", {"display": "cards"}, "list-variants"),
])
def test_non_default_declares_its_module(block, props, module):
    features = set()
    assert _render(block, {**BASE_PROPS[block], **props}, features)
    assert features == {module}
    assert module in CSS_MODULES


def test_old_gallery_columns_and_left_hero_stay_module_free():
    for block, props in (("Gallery", {"columns": 2}), ("Gallery", {"columns": 4}), ("Hero", {"align": "left"}),
                         ("PostList", {"per_row": 4}), ("EventList", {"per_row": 2})):
        features = set()
        _render(block, {**BASE_PROPS[block], **props}, features)
        assert features == set(), (block, props)


def test_variant_css_only_in_modules_never_in_frozen_blocks_css():
    frozen = blocks_css()
    for cls in ("b-hero--split", "b-hero--h-", "b-hero--right", "b-button--alt", "b-gallery--5",
                "b-gallery--masonry", "b-gallery--aspect", "b-cta--split", "b-cta--boxed", "b-cta--tone",
                "b-postlist--cards", "b-eventlist--cards", "b-postlist__image", "b-postlist__date"):
        assert cls not in frozen
        assert any(cls in css for css in CSS_MODULES.values()), cls


def test_cta_tones_get_derived_colours():
    css = CSS_MODULES["cta-variants"]
    assert "--brand-on-primary" in css and "--brand-tint" in css and "--brand-accent" in css
    assert "cta-variants" in DERIVED_COLOR_MODULES


@pytest.mark.parametrize("block,props,path,msg", [
    ("Hero", {"layout": "background"}, "props.layout", "must be one of"),
    ("Hero", {"height": "huge"}, "props.height", "must be one of"),
    ("Hero", {"align": "justify"}, "props.align", "must be one of"),
    ("Hero", {"cta2": {"label": "x", "link": {"kind": "external", "url": "javascript:alert(1)"}}},
     "props.cta2.link", ""),
    ("Hero", {"overlay": "dark"}, "props.overlay", "unknown prop"),
    ("Hero", {"bg_image": {"media_id": "m1"}}, "props.bg_image", "unknown prop"),
    ("Gallery", {"columns": 6}, "props.columns", ""),
    ("Gallery", {"layout": "carousel"}, "props.layout", "must be one of"),
    ("Gallery", {"captions": "yes"}, "props.captions", "must be a boolean"),
    ("Gallery", {"aspect": "16:9"}, "props.aspect", "must be one of"),
    ("CallToAction", {"tone": "loud"}, "props.tone", "must be one of"),
    ("CallToAction", {"layout": "wide"}, "props.layout", "must be one of"),
    ("CallToAction", {"style": "color:red"}, "props.style", "unknown prop"),
    ("PostList", {"display": "grid"}, "props.display", "must be one of"),
    ("PostList", {"per_row": 5}, "props.per_row", ""),
    ("PostList", {"show_excerpt": 0}, "props.show_excerpt", "must be a boolean"),
    ("PostList", {"limit": 3}, "props.limit", "unknown prop"),
    ("EventList", {"show_venue": "no"}, "props.show_venue", "must be a boolean"),
    ("EventList", {"show_image": True}, "props.show_image", "unknown prop"),
    ("EventList", {"class": "x"}, "props.class", "unknown prop"),
])
def test_invalid_variant_rejected_with_path(block, props, path, msg):
    with pytest.raises(DocValidationError) as e:
        _validate(block, {**BASE_PROPS[block], **props})
    assert e.value.path.startswith(f"content[0].{path}")
    assert msg in str(e.value)


def test_hero_background_image_is_the_section_media_validator():
    """The brief's hero background image / overlay is the common section prop (ADR-0004 §5)."""
    for bad, path in (({"bg": "image"}, "content[0].props.section.bg_image"),
                      ({"bg": "image", "bg_image": {"media_id": 7}}, "content[0].props.section.bg_image.media_id"),
                      ({"bg": "image", "bg_image": "javascript:x"}, "content[0].props.section.bg_image")):
        with pytest.raises(DocValidationError) as e:
            _validate("Hero", {**BASE_PROPS["Hero"], "section": bad})
        assert e.value.path == path
    props = _validate("Hero", {**BASE_PROPS["Hero"], "layout": "split-right",
                               "section": {"bg": "image", "bg_image": {"media_id": "m2"}, "overlay": "light"}})
    html = _render("Hero", props)
    assert html.startswith('<div class="b-section b-section--bg-image b-section--overlay-light">'
                           '<img class="b-section__bg" src="/media/acme/s1/b.png" alt="" loading="lazy">')
    # A media id outside the snapshot renders no background image (bg = none).
    foreign = _render("Hero", {**props, "section": {"bg": "image", "bg_image": {"media_id": "zz"}}})
    assert "b-section__bg" not in foreign


def test_gallery_masonry_drops_aspect():
    assert _validate("Gallery", {**BASE_PROPS["Gallery"], "layout": "masonry", "aspect": "square"})["aspect"] == "auto"


def test_list_per_row_reset_when_not_cards():
    assert _validate("PostList", {**BASE_PROPS["PostList"], "per_row": 2})["per_row"] == 3
    assert _validate("PostList", {**BASE_PROPS["PostList"], "display": "cards", "per_row": 2})["per_row"] == 2


def test_hero_split_without_image_falls_back_to_stacked_markup():
    plain = _render("Hero", {"heading": "Hi"})
    assert _render("Hero", {"heading": "Hi", "layout": "split-left"}) == plain
    assert _render("Hero", {"heading": "Hi", "layout": "split-left", "image": {"media_id": "zz"}}) == plain


def test_post_image_resolves_only_against_snapshot_media():
    html = _render("PostList", {**BASE_PROPS["PostList"], "show_image": True})
    assert html.count("<img ") == 1
    assert 'src="/media/acme/s1/photo.jpg"' in html and "foreign" not in html


def test_post_date_is_rendered_from_an_iso_date_only():
    rctx = RenderContext.build(posts=[{"slug": "a", "title": "A", "date": "2026-05-04T10:00:00Z"},
                                      {"slug": "b", "title": "B", "published_at": "<script>"},
                                      {"slug": "c", "title": "C"}])
    html = render_doc({"schema": 1, "content": [{"type": "PostList", "props": {"show_date": True}}]}, rctx)
    assert html.count("<time ") == 1
    assert '<time class="b-postlist__date" datetime="2026-05-04">2026-05-04</time>' in html
    assert "script" not in html


@pytest.mark.parametrize("path", VARIANTS, ids=[p.stem for p in VARIANTS])
def test_variant_goldens_have_no_style_or_script(path):
    html = path.with_suffix(".html").read_text()
    assert html.strip()
    assert not re.search(r"\sstyle\s*=", html, re.I)
    assert "<script" not in html.lower() and "javascript:" not in html.lower()
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)


def test_one_golden_per_variant_value():
    stems = {p.name.rsplit(".", 2)[0] for p in VARIANTS}
    expected = {f"variant_{b.lower()}_{k}_{v.replace('-', '_')}"
                for b, props in NEW_PROPS.items() for k, values in props.items() for v in values[1:]}
    expected |= {"variant_hero_align_right", "variant_hero_cta2", "variant_gallery_columns_5",
                 "variant_gallery_captions", "variant_postlist_per_row_2", "variant_postlist_per_row_4",
                 "variant_postlist_show_image", "variant_postlist_show_date", "variant_postlist_show_excerpt_off",
                 "variant_eventlist_per_row_2", "variant_eventlist_per_row_4", "variant_eventlist_show_date_off",
                 "variant_eventlist_show_venue_off", "variant_defaults_explicit"}
    assert expected <= stems, sorted(expected - stems)


def test_explicit_defaults_golden_matches_plain_render():
    fx = json.loads((FIXTURES / "variant_defaults_explicit.live.json").read_text())
    plain = {**fx, "doc": {**fx["doc"], "content": [
        {"type": b["type"], "props": {k: v for k, v in b["props"].items()
                                      if k in ("id",) or k in BASE_PROPS[b["type"]] or k in ("source", "items")}}
        for b in fx["doc"]["content"]]}}
    ctx = RenderContext.build(**fx["context"])
    assert render_doc(fx["doc"], ctx) == render_doc(plain["doc"], ctx)


# --- compile_site: every template, with site style and section props ----------------------------

from site_compiler import compile_site  # noqa: E402
from templates import TEMPLATE_RENDERERS  # noqa: E402
from tests.test_site_compiler import html_files, make_snapshot, parse  # noqa: E402

VARIANT_HOME = {"schema": 1, "root": {"props": {}}, "content": [
    {"type": "Hero", "props": {"heading": "Hi", "image": {"media_id": "m1"}, "layout": "split-left", "height": "tall",
                               "cta": {"label": "About", "link": {"kind": "page", "path": "about"}},
                               "cta2": {"label": "Blog", "link": {"kind": "blog"}},
                               "section": {"bg": "image", "bg_image": {"media_id": "m1"}, "width": "full"}}},
    {"type": "Gallery", "props": {"source": "all", "columns": 5, "layout": "masonry", "captions": True}},
    {"type": "CallToAction", "props": {"heading": "Join", "layout": "split", "tone": "brand",
                                       "section": {"padding": "lg"}}},
    {"type": "PostList", "props": {"display": "cards", "show_image": True, "show_date": True}},
    {"type": "EventList", "props": {"display": "cards", "per_row": 2}},
]}


def _variant_site(slug, home, style=None):
    site = {"name": "Acme", "slug": "acme-band", "editor": "blocks", "branding": {}}
    if style:
        site["style"] = style
    return make_snapshot(
        slug, site=site,
        pages=[{"path": "about", "title": "About", "body": ""},
               {"path": "_home", "title": "Home", "body": "", "doc": json.dumps(home)}],
        posts=[{"slug": "hello", "title": "Hello", "body": "", "excerpt": "E",
                "featured_image_s3_key": "acme/s1/photo.jpg"}],
        media=[{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "Cap"}],
    )


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_variants_compile_on_every_template_with_style_and_sections(slug):
    plain = compile_site(_variant_site(slug, {"schema": 1, "content": [{"type": "Divider", "props": {}}]}))
    bundle = compile_site(_variant_site(slug, VARIANT_HOME, style={"primary": "#7c3aed", "accent": "#f59e0b"}))
    css = bundle.files["style.css"].decode()
    for module in ("cta-variants", "gallery-variants", "hero-variants", "list-variants", "sections"):
        assert CSS_MODULES[module] in css, module
    assert "--brand-on-primary:" in css and "--brand-accent:#f59e0b" in css
    assert all(CSS_MODULES[m] not in plain.files["style.css"].decode()
               for m in ("cta-variants", "gallery-variants", "hero-variants", "list-variants"))
    index = html_files(bundle)["index.html"]
    assert '<section class="b-hero b-hero--center b-hero--split-left b-hero--h-tall">' in index
    assert '<div class="b-gallery b-gallery--5 b-gallery--masonry">' in index
    assert '<section class="b-cta b-cta--primary b-cta--split b-cta--tone-brand">' in index
    assert 'class="b-postlist b-postlist--cards b-postlist--cols-3"' in index
    assert 'class="b-eventlist b-eventlist--cards b-eventlist--cols-2"' in index
    p = parse(index)
    assert p.scripts == 0 and not p.handlers
    main = index[index.index("<main"):index.index("</main>")]
    assert not re.search(r"\sstyle\s*=", main)


def test_cta_layout_alone_still_emits_derived_colours():
    bundle = compile_site(_variant_site("business-generic", {"schema": 1, "content": [
        {"type": "CallToAction", "props": {"heading": "Join", "layout": "boxed"}}]}))
    css = bundle.files["style.css"].decode()
    assert CSS_MODULES["cta-variants"] in css and "--brand-tint:" in css


def test_published_snapshot_posts_carry_a_date_for_show_date(dynamodb_table):
    from publish_handler import _collect_content
    from tenant_store import DynamoDBTenantStore

    DynamoDBTenantStore(dynamodb_table).put_content("acme", "s1", "POST", {
        "id": "p1", "slug": "hello", "title": "Hello", "body": "", "status": "PUBLISHED",
        "created_at": "2026-03-01T09:00:00+00:00", "published_at": "2026-03-02T09:00:00+00:00"})
    posts = _collect_content(dynamodb_table, "acme", "s1")["posts"]
    assert posts[0]["date"] == "2026-03-02T09:00:00+00:00" and "published_at" not in posts[0]
    rctx = RenderContext.build(posts=posts)
    html = render_doc({"schema": 1, "content": [{"type": "PostList", "props": {"show_date": True}}]}, rctx)
    assert '<time class="b-postlist__date" datetime="2026-03-02">2026-03-02</time>' in html


# --- T-46b: the hero's alt CTA keeps its own colour once a site sets style.primary ---------------

_ALT_CTA = {"b-button", "b-button--alt", "b-hero__cta"}


def _compound(sel):
    """(matches the hero alt CTA, specificity) for a compound class selector, or None when it uses
    anything this tiny matcher does not model (tags, state pseudo-classes, attributes)."""
    rest, classes, count = sel, set(), 0
    while rest:
        if m := re.match(r"\.([\w-]+)", rest):
            classes.add(m.group(1)); count += 1
        elif m := re.match(r":not\(:where\(\.([\w-]+)\)\)", rest):
            if m.group(1) in _ALT_CTA:
                return False, 0
        elif m := re.match(r":not\(\.([\w-]+)\)", rest):
            if m.group(1) in _ALT_CTA:
                return False, 0
            count += 1
        else:
            return None
        rest = rest[m.end():]
    return classes <= _ALT_CTA, count


def _alt_cta_colour(css):
    """Cascade winner for `color` on <a class="b-button b-button--alt b-hero__cta"> in a hero that
    is not inside a coloured section: highest specificity, then the later rule."""
    css = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^}]*\})*\s*\}", "", re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    best = None
    for order, (sels, decls) in enumerate(re.findall(r"([^{}]+)\{([^}]*)\}", css)):
        colour = re.search(r"(?:^|;)\s*color\s*:\s*([^;]+?)\s*(?:;|$)", decls)
        if not colour:
            continue
        for sel in (s.strip() for s in sels.split(",")):
            if "b-button" not in sel:
                continue
            if " " in sel:  # descendant rules: only section / CTA-tone / prose contexts, absent here
                assert sel.split()[0].startswith((".b-section--", ".b-cta--", ".content")), sel
                continue
            m = _compound(sel)
            if m and m[0] and (best is None or (m[1], order) >= best[:2]):
                best = (m[1], order, colour.group(1), sel)
    return best


@pytest.mark.parametrize("button", [None, "outline", "pill", "soft"])
def test_alt_cta_keeps_its_colour_with_site_primary(button):
    home = {"schema": 1, "content": [{"type": "Hero", "props": {
        "heading": "Hi", "cta": {"label": "About", "link": {"kind": "page", "path": "about"}},
        "cta2": {"label": "Blog", "link": {"kind": "blog"}}}}]}
    style = {"primary": "#7c3aed"} | ({"button": button} if button else {})
    css = compile_site(_variant_site("business-generic", home, style=style)).files["style.css"].decode()
    _, _, colour, sel = _alt_cta_colour(css)
    assert "--brand-on-primary" not in colour, sel
    # T-60a (K2): with a site colour the transparent alt CTA reads the readable primary ink, not raw
    # primary (a light primary such as #facc15 would be 1.5:1); outline/soft buttons already did.
    assert colour == "var(--brand-primary-ink)", sel
    if button not in ("outline", "soft"):
        assert sel == ".b-button--alt"
    # The primary CTA still gets the on-primary colour.
    assert ".b-button:not(:where(.b-button--alt)){color:var(--brand-on-primary)}" in css
