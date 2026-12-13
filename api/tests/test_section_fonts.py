"""T-62 per-section heading/body fonts (ADR-0004 §5.1/§5.2/§5.4/§2.4 amendment).

``section.heading_font`` / ``section.body_font`` on any block: validation and normalization, the
``b-section--hf-{key}`` / ``b-section--bf-{key}`` classes, ``section_fonts_css`` (style.css slot 9) and
font loading (``@font-face`` + ``CompiledSiteBundle.font_files``) from the docs being compiled.
Per-value block goldens: tests/fixtures/blocks/section_{heading_font,body_font,fonts_both}.*; the
TypeScript mirror fixture: tests/fixtures/section_fonts_css.json.
"""

import json
import re
from pathlib import Path

import pytest

import publish_handler
from blocks import DocValidationError, RenderContext, render_doc, validate_doc
from blocks.catalog import SECTION_FIELDS, SECTION_FONT_FIELDS, validate_section
from fonts.catalog import FONTS, font_files, used_font_keys
from site_compiler import compile_site
from site_storage import InMemorySiteStorage
from templates import TEMPLATE_RENDERERS, get_renderer
from templates.base_layout import blocks_css
from templates.css_modules import CSS_MODULES
from templates.site_style import HEADING_SELECTORS, SECTION_HEADING_SELECTORS, section_fonts_css
from tests.css_cascade import parse as parse_css
from tests.test_site_compiler import html_files, make_snapshot

CTX = RenderContext.build(tenant_slug="acme", site_id="s1", media=[])
FIXTURE = Path(__file__).parent / "fixtures" / "section_fonts_css.json"
WEB_HEADING = [k for k, f in FONTS.items() if f.styles]
SYSTEM = [k for k, f in FONTS.items() if not f.styles]
DISPLAY = [k for k, f in FONTS.items() if f.roles == ("heading",)]


def _doc(*blocks):
    return {"schema": 1, "root": {"props": {}}, "content": list(blocks)}


def _hero(section=None, heading="Hi"):
    props = {"id": "h1", "heading": heading}
    if section is not None:
        props["section"] = section
    return {"type": "Hero", "props": props}


def _rich(section=None, html="<h2>T</h2><p>x</p>", id_="r1"):
    props = {"id": id_, "html": html}
    if section is not None:
        props["section"] = section
    return {"type": "RichText", "props": props}


def _columns(col_0, col_1, section=None):
    props = {"id": "c", "count": 2, "col_0": col_0, "col_1": col_1}
    if section is not None:
        props["section"] = section
    return {"type": "Columns", "props": props}


def _err(doc) -> DocValidationError:
    with pytest.raises(DocValidationError) as e:
        validate_doc(doc)
    return e.value


# --- §5.1 schema --------------------------------------------------------------------------------

def test_font_fields_are_optional_keys_not_enums():
    assert SECTION_FONT_FIELDS == {"heading_font": "heading", "body_font": "body"}
    assert not set(SECTION_FONT_FIELDS) & set(SECTION_FIELDS)  # kept when set, like bg_image


@pytest.mark.parametrize("key", sorted(FONTS))
def test_every_catalogue_key_is_a_valid_heading_font(key):
    assert validate_section({"heading_font": key}) == {"heading_font": key}


@pytest.mark.parametrize("key", sorted(k for k, f in FONTS.items() if "body" in f.roles))
def test_every_body_role_key_is_a_valid_body_font(key):
    assert validate_section({"body_font": key}) == {"body_font": key}


@pytest.mark.parametrize("display", DISPLAY)
def test_display_face_as_body_font_is_rejected(display):
    with pytest.raises(DocValidationError) as e:
        validate_section({"body_font": display})
    assert e.value.path == "section.body_font" and "heading-only" in str(e.value)


@pytest.mark.parametrize("field", ["heading_font", "body_font"])
@pytest.mark.parametrize("value, msg", [
    ("no-such-font", "unknown font"), ("Inter", "unknown font"), ("", "unknown font"),
    ('inter"}body{x', "unknown font"),
    (7, "must be a font key"), (True, "must be a font key"), (["inter"], "must be a font key"),
    ({"key": "inter"}, "must be a font key"),
])
def test_bad_font_values_fail_with_their_path(field, value, msg):
    with pytest.raises(DocValidationError) as e:
        validate_section({field: value})
    assert e.value.path == f"section.{field}" and msg in str(e.value)
    err = _err(_doc(_hero({field: value})))
    assert err.path == f"content[0].props.section.{field}"


@pytest.mark.parametrize("raw, expected", [
    ({"heading_font": None}, None),
    ({"heading_font": None, "body_font": None}, None),
    ({"heading_font": None, "align": "center"}, {"align": "center"}),
    ({"heading_font": "playfair-display"}, {"heading_font": "playfair-display"}),  # font-only is present
    ({"body_font": "system-sans"}, {"body_font": "system-sans"}),
    # dependent-field reset (bg != image) and default-dropping leave fonts alone
    ({"bg": "none", "overlay": "dark", "width": "default", "body_font": "inter"}, {"body_font": "inter"}),
    ({"bg": "image", "bg_image": {"media_id": "m1"}, "heading_font": "oswald", "body_font": "lora"},
     {"bg": "image", "bg_image": {"media_id": "m1"}, "heading_font": "oswald", "body_font": "lora"}),
])
def test_normalization(raw, expected):
    assert validate_section(raw) == expected


def test_validate_doc_keeps_font_only_section_and_drops_null_fonts():
    out = validate_doc(_doc(_hero({"heading_font": "playfair-display"}), _hero({"body_font": None}, "B")))
    assert out["content"][0]["props"]["section"] == {"heading_font": "playfair-display"}
    assert "section" not in out["content"][1]["props"]


def test_fonts_allowed_at_any_depth_inside_columns():
    doc = _doc(_columns([_rich({"heading_font": "bebas-neue", "body_font": "inter"})],
                        [_columns([_rich({"body_font": "lora"}, id_="r2")], [], {"heading_font": "fraunces"})],
                        {"heading_font": "playfair-display"}))
    out = validate_doc(doc)
    outer = out["content"][0]["props"]
    assert outer["section"] == {"heading_font": "playfair-display"}
    assert outer["col_0"][0]["props"]["section"] == {"heading_font": "bebas-neue", "body_font": "inter"}
    assert outer["col_1"][0]["props"]["section"] == {"heading_font": "fraunces"}
    assert outer["col_1"][0]["props"]["col_0"][0]["props"]["section"] == {"body_font": "lora"}


# --- §5.2 render ----------------------------------------------------------------------------------

def test_class_order_fonts_after_align():
    section = {"bg": "tint", "width": "wide", "padding": "lg", "align": "center",
               "heading_font": "playfair-display", "body_font": "inter"}
    html = render_doc(_doc(_hero(section)), CTX)
    assert html.startswith('<div class="b-section b-section--bg-tint b-section--w-wide b-section--pad-lg '
                           'b-section--align-center b-section--hf-playfair-display b-section--bf-inter">')
    assert "style=" not in html


def test_font_only_sections_are_wrapped_and_use_the_sections_module():
    features, fonts = set(), set()
    html = render_doc(_doc(_hero({"body_font": "system-mono"})), CTX, css_features=features, section_fonts=fonts)
    assert html.startswith('<div class="b-section b-section--bf-system-mono"><div class="b-section__inner">')
    assert features == {"sections"} and fonts == {("body", "system-mono")}


def test_fonts_inside_columns_keep_their_classes_while_width_is_coerced():
    # Lenient render of a doc the save path rejects (width inside Columns): width dropped, fonts kept.
    doc = _doc(_columns([_rich({"width": "full", "heading_font": "oswald", "body_font": "lora"})], []))
    html = render_doc(doc, CTX)
    assert '<div class="b-section b-section--hf-oswald b-section--bf-lora">' in html
    assert "b-section--w-" not in html and "style=" not in html


def test_invalid_font_renders_block_unwrapped_and_loads_nothing():
    fonts = set()
    for bad in ({"heading_font": "comic-sans"}, {"body_font": "bebas-neue"}, {"heading_font": 3}):
        html = render_doc(_doc(_hero(bad)), CTX, section_fonts=fonts)
        assert html.startswith('<section class="b-hero') and "b-section" not in html
    assert fonts == set()


def test_section_fonts_collected_at_any_depth_only_for_rendered_wrappers():
    doc = _doc(
        _hero({"heading_font": "playfair-display"}),
        _columns([_rich({"body_font": "lora"})], [_rich({"heading_font": "bebas-neue"}, id_="r2")],
                 {"heading_font": "fraunces", "body_font": "system-serif"}),
        # renders nothing (no items), so it is not wrapped and its font is not loaded
        {"type": "LinkList", "props": {"id": "l", "section": {"heading_font": "oswald"}}},
    )
    fonts = set()
    render_doc(doc, CTX, section_fonts=fonts)
    assert fonts == {("heading", "playfair-display"), ("body", "lora"), ("heading", "bebas-neue"),
                     ("heading", "fraunces"), ("body", "system-serif")}
    assert render_doc(doc, CTX) == render_doc(doc, CTX, section_fonts=set())  # out-param is optional


# --- §5.4 slot 9: section_fonts_css ------------------------------------------------------------------

@pytest.mark.parametrize("heading, body", [([], []), (None, None), ((), ()), (["nope"], ["bebas-neue", 7])])
def test_no_section_fonts_is_empty(heading, body):
    assert section_fonts_css(heading, body) == ""


def test_matches_the_typescript_mirror_fixture():
    cases = json.loads(FIXTURE.read_text())
    names = {c["name"] for c in cases}
    assert {"empty", "one heading", "one body", "several, unsorted and repeated", "system stacks"} <= names
    for case in cases:
        assert section_fonts_css(case["heading_keys"], case["body_keys"]) == case["css"], case["name"]
    assert next(c for c in cases if c["name"] == "empty")["css"] == ""


def _rules(css):
    return [(sel, prop, value) for _, sel, prop, value in parse_css(css)]


def test_heading_rule_reads_a_custom_property_set_per_key():
    css = section_fonts_css(["playfair-display", "bebas-neue"], ["inter"])
    rules = _rules(css)
    per_key = {sel: value for sel, prop, value in rules if prop == "--section-heading-font"}
    assert per_key == {".b-section--hf-bebas-neue": '"Bebas Neue", "Arial Narrow", Impact, "Helvetica Neue", '
                                                   'Arial, sans-serif',
                       ".b-section--hf-playfair-display": '"Playfair Display", Georgia, Cambria, '
                                                          '"Times New Roman", Times, serif'}
    # The per-key heading rules set only the property; one shared rule (written once) applies it.
    assert not any(sel.startswith(".b-section--hf-") and prop == "font-family" for sel, prop, _ in rules)
    assert css.count("{font-family:var(--section-heading-font)}") == 1
    shared = {sel for sel, prop, value in rules if value == "var(--section-heading-font)"}
    assert shared == {'.b-section[class*="b-section--hf-"] ' + s for s in HEADING_SELECTORS.split(",")}
    assert ":is(" not in css and ":where(" not in css
    assert (".b-section--bf-inter", "font-family", '"Inter", system-ui, -apple-system, "Segoe UI", Roboto, '
                                                   '"Helvetica Neue", Arial, sans-serif') in rules


def _resolve_heading_font(css: str, ancestors: list[list[str]]) -> str | None:
    """The font a heading gets inside nested sections (outermost first): CSS custom properties
    inherit, so the value comes from the nearest ancestor that sets --section-heading-font."""
    props = {sel[1:]: value for sel, prop, value in _rules(css) if prop == "--section-heading-font"}
    scoped = any("hf-" in cls for classes in ancestors for cls in classes)
    if not scoped:
        return None
    for classes in reversed(ancestors):
        for cls in classes:
            if cls in props:
                return props[cls]
    return None


@pytest.mark.parametrize("outer, inner", [("playfair-display", "bebas-neue"), ("bebas-neue", "playfair-display")])
def test_nested_inner_section_wins_whatever_the_rule_order(outer, inner):
    css = section_fonts_css([outer, inner], [])
    chain = [["b-section", f"b-section--hf-{outer}"], ["b-section", f"b-section--hf-{inner}"]]
    assert _resolve_heading_font(css, chain).startswith(f'"{FONTS[inner].family}"')
    # An inner section that sets only a body font keeps the outer heading face.
    chain = [["b-section", f"b-section--hf-{outer}"], ["b-section", "b-section--bf-inter"]]
    assert _resolve_heading_font(css, chain).startswith(f'"{FONTS[outer].family}"')


def _specificity(selector: str) -> tuple[int, int, int]:
    sel = re.sub(r'\[[^\]]*\]', ".", selector)  # an attribute selector counts as a class
    sel = re.sub(r":where\([^)]*\)", "", sel)
    ids = sel.count("#")
    classes = len(re.findall(r"\.[\w-]+|\.(?![\w-])|:(?!:)[\w-]+", sel))
    types = len([p for p in re.split(r"[\s>+~]+", sel)
                 if p and re.match(r"^[a-z][a-z0-9]*", p) and not p.startswith(":")])
    return ids, classes, types


def _font_rules(css: str):
    """(selector, value) of every font-family declaration, @media bodies included."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for value in re.findall(r"(?:^|;)\s*font-family\s*:([^;]*)", body):
            for sel in selectors.split(","):
                yield sel.strip(), value.strip()


def _heading_target(selector: str) -> bool:
    last = re.split(r"[\s>+~]+", selector.strip())[-1]
    return bool(re.match(r"^h[1-6]\b", last)) or any(
        cls in last for cls in (".site-title", ".page-title", ".hero-title", "__heading", "__title", "__name"))


def test_scoped_heading_selectors_beat_every_other_heading_font_rule():
    """(0,2,1) or more beats site style's heading list, template .content h2 rules, the frozen h1-h4
    token rule and any heading font-family rule in template, block, module or token CSS."""
    ours = [_specificity(s) for s in SECTION_HEADING_SELECTORS.split(",")]
    assert min(ours) == (0, 2, 1)
    from templates.site_style import site_style_css
    from templates.tokens_v2 import schema2_token_css

    sources = [blocks_css(), *CSS_MODULES.values(), HEADING_SELECTORS + "{font-family:x}",
               "h1,h2,h3,h4{font-family:x}"]
    for slug in TEMPLATE_RENDERERS:
        renderer = get_renderer(slug)
        sources += [renderer.render_css(), renderer.palette_css(), renderer.tokens_v2_css(),
                    schema2_token_css(renderer, {"heading_font": "inter", "body_font": "lora"}, 2),
                    site_style_css({"heading_font": "inter", "body_font": "lora"},
                                   {"primary": "#2563eb", "bg": "#ffffff", "text": "#111827"}, {})]
    theirs = {sel for css in sources for sel, _ in _font_rules(css) if _heading_target(sel)}
    assert theirs, "no heading font rules found: the scan is broken"
    for sel in theirs:
        assert _specificity(sel) < min(ours), sel


# --- §2.4 font loading and slot 9 in compile_site ------------------------------------------------------

def _site(*docs, style=None, editor="blocks", slug="business-generic", draft_docs=()):
    site = {"name": "Acme", "slug": "acme", "editor": editor, "branding": {}}
    if style is not None:
        site["style"] = style
    pages = [{"path": f"p{i}", "title": f"P{i}", "doc": json.dumps(d)} for i, d in enumerate(docs)]
    pages += [{"path": f"d{i}", "title": f"D{i}", "doc": json.dumps(d)} for i, d in enumerate(draft_docs)]
    return make_snapshot(slug, site=site, pages=pages, media=[])


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_hero_heading_font_loads_and_slot_9_is_last(slug):
    bundle = compile_site(_site(_doc(_hero({"heading_font": "playfair-display"})), slug=slug))
    css = bundle.files["style.css"].decode()
    assert '@font-face{font-family:"Playfair Display"' in css
    assert bundle.font_files == font_files(["playfair-display"])
    assert css.count("@font-face") == len(bundle.font_files)
    assert css.endswith(section_fonts_css(["playfair-display"], []))
    assert css.index("@font-face") < css.index("/* Derived colours") < css.index("/* Section fonts")
    pages = html_files(bundle)
    assert 'class="b-section b-section--hf-playfair-display"' in pages["p0/index.html"]
    assert all("/style.css?v=" in html for html in pages.values())  # content-versioned link
    draft = compile_site(_site(_doc(_hero({"heading_font": "playfair-display"})), slug=slug), mode="draft")
    assert draft.font_files == bundle.font_files
    assert section_fonts_css(["playfair-display"], []) in html_files(draft)["p0/index.html"]


def test_section_and_site_style_fonts_load_together():
    bundle = compile_site(_site(_doc(_hero({"heading_font": "bebas-neue", "body_font": "inter"})),
                                style={"heading_font": "playfair-display", "body_font": "inter"}))
    assert bundle.font_files == font_files(["bebas-neue", "inter", "playfair-display"])
    css = bundle.files["style.css"].decode()
    assert css.index("/* Site style") < css.index("/* Section fonts")
    assert css.endswith(section_fonts_css(["bebas-neue"], ["inter"]))


def test_system_stack_section_fonts_emit_css_but_no_files():
    bundle = compile_site(_site(_doc(_hero({"heading_font": "system-serif", "body_font": "system-mono"}))))
    css = bundle.files["style.css"].decode()
    assert bundle.font_files == () and "@font-face" not in css
    assert css.endswith(section_fonts_css(["system-serif"], ["system-mono"]))


def test_sites_without_section_fonts_are_unchanged():
    plain = compile_site(_site(_doc(_hero({"align": "center"}))))
    css = plain.files["style.css"].decode()
    assert "Section fonts" not in css and "--section-heading-font" not in css and plain.font_files == ()


def test_legacy_editor_ignores_docs_and_their_section_fonts():
    bundle = compile_site(_site(_doc(_hero({"heading_font": "playfair-display"})), editor="richtext"))
    assert bundle.font_files == () and b"Section fonts" not in bundle.files["style.css"]


def test_key_used_only_in_a_draft_doc_is_in_the_draft_bundle_not_live():
    # Live compiles the published pages; draft compiles every page (publish_handler._collect_content).
    published = _doc(_hero({"heading_font": "playfair-display"}))
    draft_only = _doc(_rich({"body_font": "lora"}))
    live = compile_site(_site(published))
    draft = compile_site(_site(published, draft_docs=[draft_only]), mode="draft")
    assert live.font_files == font_files(["playfair-display"])
    assert draft.font_files == font_files(["lora", "playfair-display"])
    assert b"b-section--bf-lora" not in live.files["style.css"]
    assert section_fonts_css(["playfair-display"], ["lora"]) in html_files(draft)["d0/index.html"]


def test_used_font_keys_merges_section_fonts_and_checks_roles():
    style = {"heading_font": "playfair-display"}
    assert used_font_keys(style, section_fonts={("heading", "bebas-neue"), ("body", "inter")}) == \
        ("bebas-neue", "inter", "playfair-display")
    # system stacks, wrong roles, unknown keys and junk add nothing
    junk = {("heading", "system-sans"), ("body", "bebas-neue"), ("body", "nope"), ("x", "inter"), "inter"}
    assert used_font_keys(None, section_fonts=junk) == ()


def _seed(table, draft_doc):
    from tenant_store import DynamoDBTenantStore

    site_item = {"pk": "TENANT#acme", "sk": "SITE#s1", "name": "Acme", "slug": "acme",
                 "template_id": "musician-band", "editor": "blocks"}
    table.put_item(Item=site_item)
    store = DynamoDBTenantStore(table)
    store.put_content("acme", "s1", "PAGE", {"path": "about", "title": "About", "status": "PUBLISHED",
                                             "doc": json.dumps(_doc(_hero({"heading_font": "playfair-display"})))})
    store.put_content("acme", "s1", "PAGE", {"path": "wip", "title": "WIP", "status": "DRAFT",
                                             "doc": json.dumps(draft_doc)})
    return site_item


FEATURES = {"updates_blog": True, "events_shows": True, "branding": True}


@pytest.mark.parametrize("fn, expected", [("_publish_site", ["playfair-display"]),
                                          ("_draft_publish_site", ["lora", "playfair-display"])])
def test_publish_copies_section_fonts_from_the_docs_it_compiles(dynamodb_table, fn, expected):
    site_item = _seed(dynamodb_table, _doc(_rich({"body_font": "lora"})))
    storage, fonts = InMemorySiteStorage(), InMemorySiteStorage()
    getattr(publish_handler, fn)(dynamodb_table, None, "acme", "s1", site_item, {"slug": "musician-band"}, "/media/",
                                 FEATURES, storage=storage, fonts=fonts)
    from fonts.catalog import FONT_CATALOG_VERSION

    assert set(fonts.objects) == {f"acme/_fonts/{FONT_CATALOG_VERSION}/{f}" for f in font_files(expected)}
