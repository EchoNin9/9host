"""T-50: new blocks A — Features, Testimonials, PricingTable, FAQ, Stats, ImageText (ADR-0004 §0, §5.4, §6).

Per-block goldens live with the block goldens (tests/fixtures/blocks/{features,testimonials,pricing,faq,
stats,image_text}*.json, rendered by test_blocks.test_block_goldens and mirrored by the React parity test
in T-52). This file checks the rules around them: item-count limits, required and unknown props, escaping
of every text field, link schemes, media resolution, the FAQ's no-JS disclosure, heading order, CSS
modules, doc-level caps, and a doc using all six through compile_site on every template.
"""

import copy
import json
import re
from pathlib import Path

import pytest

from blocks import BLOCKS, MAX_BLOCKS, DocValidationError, RenderContext, render_doc, validate_doc
from blocks.catalog import T50_BLOCKS, V1_BLOCKS
from site_compiler import DERIVED_COLOR_MODULES, compile_site
from templates import TEMPLATE_RENDERERS
from templates.base_layout import blocks_css
from templates.css_modules import CSS_MODULES
from templates.feature_icons import FEATURE_ICON_KEYS
from tests.test_site_compiler import html_files, make_snapshot, parse

FIXTURES = Path(__file__).parent / "fixtures" / "blocks"
MEDIA = [{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "Photo"},
         {"id": "m3", "s3_key": "acme/s1/ann.jpg", "caption": ""}]
RCTX = RenderContext.build(tenant_slug="acme", site_id="s1", media=MEDIA,
                           pages=[{"path": "about", "title": "About"}])
LINK = {"kind": "page", "path": "about"}

# The smallest valid props for each new block (also used by test_sections for the section prop).
MINIMAL = {
    "Features": {"items": [{"title": "A"}, {"title": "B"}]},
    "Testimonials": {"items": [{"quote": "Q", "name": "N"}]},
    "PricingTable": {"plans": [{"name": "Pro", "price": "$9"}]},
    "FAQ": {"items": [{"question": "Q?"}]},
    "Stats": {"items": [{"value": "1", "label": "L"}, {"value": "2", "label": "M"}]},
    "ImageText": {"image": {"media_id": "m1"}},
}
# (list prop, min, max, one valid item)
LISTS = {
    "Features": ("items", 2, 12, {"title": "T"}),
    "Testimonials": ("items", 1, 12, {"quote": "Q", "name": "N"}),
    "PricingTable": ("plans", 1, 4, {"name": "P", "price": "1"}),
    "FAQ": ("items", 1, 30, {"question": "Q?", "answer": "<p>A</p>"}),
    "Stats": ("items", 2, 6, {"value": "1", "label": "L"}),
}
MODULES = {"Features": "features", "Testimonials": "testimonials", "PricingTable": "pricing", "FAQ": "faq",
           "Stats": "stats", "ImageText": "image-text"}
# Every text field of every block, with fully populated props (rich text fields are separate).
FULL = {
    "Features": {"heading": "H", "intro": "I", "columns": 4, "items": [
        {"icon": "star", "title": "T", "text": "X", "link": LINK, "link_label": "L"}, {"title": "U"}]},
    "Testimonials": {"heading": "H", "layout": "single", "items": [
        {"quote": "Q", "name": "N", "role": "R", "avatar": {"media_id": "m3"}}]},
    "PricingTable": {"heading": "H", "plans": [
        {"name": "N", "price": "P", "period": "/m", "features": ["F"], "highlighted": True,
         "button": {"label": "B", "link": LINK}}]},
    "FAQ": {"heading": "H", "items": [{"question": "Q", "answer": "<p>A</p>"}]},
    "Stats": {"heading": "H", "items": [{"value": "V", "label": "L"}, {"value": "W", "label": "M"}]},
    "ImageText": {"image": {"media_id": "m1"}, "alt": "A", "heading": "H", "html": "<p>T</p>",
                  "button": {"label": "B", "link": LINK}, "side": "right", "valign": "bottom"},
}
TEXT_FIELDS = {  # (path to a text value inside FULL[block])
    "Features": [("heading",), ("intro",), ("items", 0, "title"), ("items", 0, "text"), ("items", 0, "link_label")],
    "Testimonials": [("heading",), ("items", 0, "quote"), ("items", 0, "name"), ("items", 0, "role")],
    "PricingTable": [("heading",), ("plans", 0, "name"), ("plans", 0, "price"), ("plans", 0, "period"),
                     ("plans", 0, "features", 0), ("plans", 0, "button", "label")],
    "FAQ": [("heading",), ("items", 0, "question")],
    "Stats": [("heading",), ("items", 0, "value"), ("items", 0, "label")],
    "ImageText": [("alt",), ("heading",), ("button", "label")],
}
XSS = "<script>alert(1)</script>\"'><img src=x onerror=alert(2)>"


def _doc(*blocks):
    return {"schema": 1, "content": list(blocks)}


def _validate(block_type, props):
    return validate_doc(_doc({"type": block_type, "props": props}))["content"][0]["props"]


def _render(block_type, props, features=None):
    return render_doc(_doc({"type": block_type, "props": props}), RCTX, css_features=features)


def _err(block_type, props) -> DocValidationError:
    with pytest.raises(DocValidationError) as e:
        _validate(block_type, props)
    return e.value


def _set(obj, path, value):
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value


# --- catalog ---------------------------------------------------------------------------------------

def test_six_new_blocks_added_after_the_v1_catalog():
    assert tuple(BLOCKS)[:12] == V1_BLOCKS
    assert T50_BLOCKS == ("Features", "Testimonials", "PricingTable", "FAQ", "Stats", "ImageText")
    assert set(T50_BLOCKS) <= set(BLOCKS) and set(MINIMAL) == set(FULL) == set(T50_BLOCKS)


@pytest.mark.parametrize("block", T50_BLOCKS)
def test_minimal_and_full_props_validate_render_and_round_trip(block):
    for props in (MINIMAL[block], FULL[block]):
        out = _validate(block, props)
        assert _validate(block, out) == out  # normalized form is stable
        assert _render(block, out)


@pytest.mark.parametrize("block", T50_BLOCKS)
def test_each_block_declares_its_own_css_module(block):
    features = set()
    _render(block, MINIMAL[block], features)
    assert features == {MODULES[block]}
    css = CSS_MODULES[MODULES[block]]
    assert css.strip() and "<" not in css and "url(" not in css and "expression" not in css
    prefix = {"PricingTable": "b-pricing", "ImageText": "b-imagetext"}.get(block, f"b-{block.lower()}")
    assert prefix in css and prefix not in blocks_css()  # frozen blocks_css untouched (ADR-0004 §0)


def test_modules_reading_derived_colours_are_registered():
    for key, css in CSS_MODULES.items():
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


def test_pricing_features_and_faq_answer_limits():
    plan = {"name": "P", "price": "1"}
    assert _validate("PricingTable", {"plans": [{**plan, "features": ["f"] * 20}]})
    assert _err("PricingTable", {"plans": [{**plan, "features": ["f"] * 21}]}).path == \
        "content[0].props.plans[0].features"
    assert _err("FAQ", {"items": [{"question": "Q", "answer": "a" * 5001}]}).message == "longer than 5000 characters"
    assert _err("ImageText", {"image": {"media_id": "m1"}, "html": "a" * 20001}).path == "content[0].props.html"


@pytest.mark.parametrize("block,props,path", [
    ("Features", {"items": [{"title": "A"}, {"text": "no title"}]}, "items[1].title"),
    ("Features", {"items": [{"title": "A"}, {"title": "   "}]}, "items[1].title"),
    ("Testimonials", {"items": [{"name": "N"}]}, "items[0].quote"),
    ("Testimonials", {"items": [{"quote": "Q"}]}, "items[0].name"),
    ("PricingTable", {"plans": [{"price": "1"}]}, "plans[0].name"),
    ("PricingTable", {"plans": [{"name": "P"}]}, "plans[0].price"),
    ("FAQ", {"items": [{"answer": "<p>A</p>"}]}, "items[0].question"),
    ("Stats", {"items": [{"value": "1", "label": "L"}, {"label": "M"}]}, "items[1].value"),
    ("Stats", {"items": [{"value": "1", "label": "L"}, {"value": "2"}]}, "items[1].label"),
    ("ImageText", {"heading": "No image"}, "image"),
    ("ImageText", {"image": {"media_id": ""}}, "image"),
])
def test_missing_required_prop_rejected(block, props, path):
    e = _err(block, props)
    assert (e.path, e.message) == (f"content[0].props.{path}", "required")


@pytest.mark.parametrize("block,path", [
    ("Features", ("style",)), ("Features", ("items", 0, "class")), ("Features", ("items", 0, "svg")),
    ("Testimonials", ("id_attr",)), ("Testimonials", ("items", 0, "avatar_url")),
    ("PricingTable", ("plans", 0, "html")), ("PricingTable", ("plans", 0, "button", "onclick")),
    ("FAQ", ("items", 0, "open")), ("FAQ", ("script",)),
    ("Stats", ("items", 0, "color")), ("ImageText", ("image", "url")), ("ImageText", ("class",)),
])
def test_unknown_prop_rejected(block, path):
    props = copy.deepcopy(FULL[block])
    _set(props, path, "x")
    e = _err(block, props)
    assert (e.path, e.message) == (f"content[0].props.{'.'.join(map(str, path)).replace('.0.', '[0].')}",
                                   "unknown prop")


@pytest.mark.parametrize("block,key,bad", [
    ("Features", "columns", 5), ("Features", "columns", "3"), ("Testimonials", "layout", "carousel"),
    ("ImageText", "side", "top"), ("ImageText", "valign", "middle"),
])
def test_enum_props_closed(block, key, bad):
    assert _err(block, {**MINIMAL[block], key: bad}).path == f"content[0].props.{key}"


def test_icon_is_a_closed_enum():
    for icon in FEATURE_ICON_KEYS + ("none",):
        _validate("Features", {"items": [{"title": "A", "icon": icon}, {"title": "B"}]})
    for bad in ("<svg onload=alert(1)>", "Star", "unicorn", ""):
        e = _err("Features", {"items": [{"title": "A", "icon": bad}, {"title": "B"}]})
        assert e.path == "content[0].props.items[0].icon"
    html = _render("Features", {"items": [{"title": "A"}, {"title": "B", "icon": "none"}]})
    assert "<svg" not in html and "b-features__icon" not in html


# --- escaping, links, media ---------------------------------------------------------------------------

@pytest.mark.parametrize("block", T50_BLOCKS)
def test_xss_in_every_text_field_is_escaped(block):
    for path in TEXT_FIELDS[block]:
        props = copy.deepcopy(FULL[block])
        _set(props, path, XSS[: 20] if path[-1] in ("value", "price", "period") else XSS)
        html = _render(block, _validate(block, props))
        p = parse(html)
        assert p.scripts == 0 and not p.handlers, (block, path)
        assert "<script" not in html and "<img src=x" not in html, (block, path)
        assert "&lt;script&gt;" in html, (block, path)  # rendered as text, not dropped


@pytest.mark.parametrize("block,html_path", [("FAQ", ("items", 0, "answer")), ("ImageText", ("html",))])
def test_rich_text_goes_through_the_sanitizer(block, html_path):
    props = copy.deepcopy(FULL[block])
    _set(props, html_path, '<p onclick="x()">Hi<script>alert(1)</script><a href="javascript:alert(1)">j</a>'
                           '<iframe src="https://evil.example"></iframe><b style="color:red" class="c" id="i">b</b></p>')
    stored = _validate(block, props)
    node = stored
    for key in html_path:
        node = node[key]
    for html in (node, _render(block, stored)):
        assert "script" not in html and "javascript:" not in html and "iframe" not in html
        assert "onclick" not in html and "style=" not in html and ' id="i"' not in html


@pytest.mark.parametrize("scheme", ["javascript:alert(1)", "data:text/html,<b>", "vbscript:x", "file:///etc/passwd",
                                    "//evil.example", "JaVaScRiPt:alert(1)"])
@pytest.mark.parametrize("block,link_path", [
    ("Features", ("items", 0, "link")), ("PricingTable", ("plans", 0, "button", "link")),
    ("ImageText", ("button", "link")),
])
def test_bad_link_schemes_rejected(block, link_path, scheme):
    props = copy.deepcopy(FULL[block])
    _set(props, link_path, {"kind": "external", "url": scheme})
    e = _err(block, props)
    assert e.path.startswith(f"content[0].props.{'.'.join(map(str, link_path)).replace('.0.', '[0].')}")


def test_links_resolve_only_against_the_snapshot():
    props = {"items": [{"title": "A", "link": {"kind": "page", "path": "gone"}, "link_label": "Go"}, {"title": "B"}]}
    assert "<a " not in _render("Features", props)
    props = {"plans": [{"name": "P", "price": "1", "button": {"label": "Buy", "link": {"kind": "blog"}}}]}
    assert "<a " not in _render("PricingTable", props)  # no posts: the blog link does not resolve
    draft = render_doc(_doc({"type": "ImageText", "props": {"image": {"media_id": "m1"},
                                                            "button": {"label": "B", "link": LINK}}}),
                       RenderContext.build(base_path="/preview", media=MEDIA, pages=[{"path": "about"}]))
    assert 'href="/preview/about/"' in draft


def test_media_resolves_only_against_snapshot_media():
    foreign = {"items": [{"quote": "Q", "name": "N", "avatar": {"media_id": "other-tenant"}}]}
    assert "<img" not in _render("Testimonials", foreign)
    html = _render("ImageText", {"image": {"media_id": "other-tenant"}, "heading": "H"})
    assert "<img" not in html and "b-imagetext__media" not in html and "b-imagetext__heading" in html
    for bad in ("https://evil.example/x.jpg", {"media_id": "m1", "url": "https://e/x"}, {"media_id": 7}):
        with pytest.raises(DocValidationError):
            _validate("ImageText", {"image": bad})
    avatar = _render("Testimonials", FULL["Testimonials"])
    assert '<img class="b-testimonials__avatar" src="/media/acme/s1/ann.jpg" alt="" loading="lazy">' in avatar


# --- semantics -----------------------------------------------------------------------------------

def test_faq_is_native_details_with_no_script():
    html = _render("FAQ", {"heading": "FAQ", "items": [{"question": "Q1", "answer": "<p>A1</p>"},
                                                     {"question": "Q2"}]})
    p = parse(html)
    assert p.scripts == 0 and not p.handlers
    assert html.count('<details class="b-faq__item"><summary class="b-faq__question">') == 2
    # Keyboard: <summary> is natively focusable and toggles with Enter/Space; nothing overrides it.
    assert "tabindex" not in html and "role=" not in html and " open" not in html
    assert '<summary class="b-faq__question">Q2</summary></details>' in html  # empty answer: no empty div


@pytest.mark.parametrize("block,item_tag", [("Features", "b-features__title"), ("PricingTable", "b-pricing__name")])
def test_item_headings_never_skip_a_level(block, item_tag):
    with_heading = _render(block, {**MINIMAL[block], "heading": "Section"})
    assert '<h2 class="' in with_heading and f'<h3 class="{item_tag}">' in with_heading
    without = _render(block, MINIMAL[block])
    assert f'<h2 class="{item_tag}">' in without and "<h3" not in without


@pytest.mark.parametrize("block", T50_BLOCKS)
def test_whitespace_heading_counts_as_absent(block):
    blank = _render(block, {**MINIMAL[block], "heading": "   "})
    assert blank == _render(block, MINIMAL[block])  # no empty <h2>, item titles stay <h2>


def test_blank_rich_text_renders_no_empty_container():
    for answer in ("<p> </p>", "<p>&nbsp;</p>", "<p><br></p>", "  "):
        html = _render("FAQ", {"items": [{"question": "Q?", "answer": answer}]})
        assert "b-faq__answer" not in html, answer
        text = _render("ImageText", {"image": {"media_id": "m1"}, "html": answer})
        assert "b-imagetext__text" not in text, answer
    assert "b-faq__answer" in _render("FAQ", {"items": [{"question": "Q", "answer": '<p><img src="/media/acme/s1/photo.jpg"></p>'}]})
    assert "b-faq__answer" in _render("FAQ", {"items": [{"question": "Q", "answer": "<p>A</p>"}]})


def test_semantic_markup():
    assert '<ul class="b-features__list"><li class="b-features__item">' in _render("Features", MINIMAL["Features"])
    t = _render("Testimonials", FULL["Testimonials"])
    assert "<figure" in t and '<blockquote class="b-testimonials__quote">' in t and "<figcaption" in t
    s = _render("Stats", MINIMAL["Stats"])
    assert '<dl class="b-stats__list"><div class="b-stats__item"><dt class="b-stats__label">L</dt>' in s
    assert '<ul class="b-pricing__plans"><li class="b-pricing__plan">' in _render("PricingTable", MINIMAL["PricingTable"])


def test_lenient_render_skips_invalid_new_blocks():
    # Stored data the save path would reject (e.g. after a rollback) is skipped at compile, never half-rendered.
    for block, props in (("Stats", {"items": [{"value": "1", "label": "L"}]}), ("FAQ", {"items": []}),
                         ("ImageText", {}), ("Features", {"items": [{"title": "A"}, {"text": "x"}]})):
        assert _render(block, props) == ""


def test_new_blocks_get_section_props_and_obey_the_columns_rule():
    html = _render("Stats", {**MINIMAL["Stats"], "section": {"bg": "tint", "padding": "lg"}})
    assert html.startswith('<div class="b-section b-section--bg-tint b-section--pad-lg"><div class="b-section__inner">'
                           '<section class="b-stats')
    nested = {"type": "Columns", "props": {"count": 2, "col_0": [
        {"type": "Features", "props": {**MINIMAL["Features"], "section": {"width": "full"}}}]}}
    with pytest.raises(DocValidationError) as e:
        validate_doc(_doc(nested))
    assert e.value.path == "content[0].props.col_0[0].props.section.width"


# --- doc caps still enforced -----------------------------------------------------------------------

def test_max_blocks_depth_and_size_still_enforced():
    stat = {"type": "Stats", "props": MINIMAL["Stats"]}
    validate_doc(_doc(*[stat] * MAX_BLOCKS))
    with pytest.raises(DocValidationError) as e:
        validate_doc(_doc(*[stat] * (MAX_BLOCKS + 1)))
    assert e.value.path == f"content[{MAX_BLOCKS}]"
    faq = {"type": "FAQ", "props": {"items": [{"question": "Q", "answer": "a" * 5000}] * 30}}  # ~150 KB each
    with pytest.raises(DocValidationError) as e:
        validate_doc(_doc(faq, faq))
    assert e.value.message == "doc larger than 256 KB"
    deep = {"type": "Columns", "props": {"col_0": [{"type": "Columns", "props": {"col_0": [
        {"type": "Columns", "props": {"col_0": [{"type": "FAQ", "props": MINIMAL["FAQ"]}]}}]}}]}}
    with pytest.raises(DocValidationError) as e:
        validate_doc(_doc(deep))
    assert "nesting deeper than 3" in e.value.message


# --- goldens -------------------------------------------------------------------------------------------

GOLDEN_STEMS = {"features", "features_cols_2_no_heading", "features_cols_4", "features_section_brand",
                "testimonials", "testimonials_single", "pricing", "pricing_one_plan_no_heading",
                "pricing_four_plans", "faq", "faq_no_heading", "stats", "stats_two_no_heading", "image_text",
                "image_text_right_top", "image_text_valign_bottom", "image_text_minimal",
                "image_text_unresolved_media"}


def test_one_golden_per_block_and_variant():
    stems = {p.name.rsplit(".", 2)[0] for p in FIXTURES.glob("*.json")}
    assert GOLDEN_STEMS <= stems, sorted(GOLDEN_STEMS - stems)
    covered = {b["type"] for s in GOLDEN_STEMS
               for b in json.loads((FIXTURES / f"{s}.live.json").read_text())["doc"]["content"]}
    assert covered == set(T50_BLOCKS)


@pytest.mark.parametrize("stem", sorted(GOLDEN_STEMS))
def test_goldens_have_no_style_or_script(stem):
    for mode in ("live", "draft"):
        html = (FIXTURES / f"{stem}.{mode}.html").read_text()
        assert html.strip()
        assert not re.search(r"\sstyle\s*=", html, re.I) and not re.search(r"\son[a-z]+\s*=", html, re.I)
        assert "<script" not in html.lower() and "javascript:" not in html.lower()


# --- compile_site: all six on every template --------------------------------------------------------

ALL_SIX = _doc(*({"type": b, "props": FULL[b]} for b in T50_BLOCKS),
               {"type": "Features", "props": {**MINIMAL["Features"], "section": {"bg": "brand"}}})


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
    assert [b["type"] for b in doc["content"]][:6] == list(T50_BLOCKS)
    bundle = compile_site(_site(slug, doc, style={"accent": "#f59e0b"}))
    css = bundle.files["style.css"].decode()
    for module in MODULES.values():
        assert CSS_MODULES[module] in css, module
    assert "--brand-tint:" in css and "--brand-primary-ink:" in css  # derived colours for the modules
    index = html_files(bundle)["index.html"]
    for cls in ("b-features", "b-testimonials", "b-pricing", "b-faq", "b-stats", "b-imagetext"):
        assert f'<section class="{cls} ' in index or f'<section class="{cls}">' in index, cls
    p = parse(index)
    assert p.scripts == 0 and not p.handlers
    main = index[index.index("<main"):index.index("</main>")]
    assert not re.search(r"\sstyle\s*=", main)
    # Draft: internal links carry the preview prefix.
    draft = compile_site(_site(slug, doc), mode="draft")
    assert 'href="/preview/about/"' in html_files(draft)["index.html"]


def test_sites_without_new_blocks_get_none_of_their_css():
    bundle = compile_site(_site("business-generic", _doc({"type": "Divider", "props": {}})))
    css = bundle.files["style.css"].decode()
    assert not any(CSS_MODULES[m] in css for m in MODULES.values())
    assert "--brand-tint:" not in css


def test_new_blocks_alone_emit_derived_colours():
    for block in ("Features", "PricingTable", "Stats"):
        css = compile_site(_site("musician-band", _doc({"type": block, "props": MINIMAL[block]}))).files["style.css"]
        assert b"--brand-primary-ink:" in css, block
