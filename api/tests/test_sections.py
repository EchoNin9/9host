"""T-44 common section props (ADR-0004 §5): validation, normalization, render wrapper, CSS modules.

Per-value goldens live with the block goldens (tests/fixtures/blocks/section_*.json, rendered by
test_blocks.test_block_goldens); this file covers rules the goldens can't express.
"""

import json
import re

import pytest

from blocks import BLOCKS, MAX_BLOCKS, DocValidationError, RenderContext, render_doc, validate_doc
from blocks.catalog import SECTION_FIELDS, validate_section
from site_compiler import compile_site
from templates import TEMPLATE_RENDERERS
from templates.base_layout import CONTENT_PRE_WRAP_CSS, blocks_css
from templates.css_modules import CSS_MODULES
from templates.site_style import derived_colors_css, effective_colors
from tests.test_new_blocks import MINIMAL
from tests.test_new_blocks_b import MINIMAL as MINIMAL_B
from tests.test_site_compiler import html_files, make_snapshot, parse

CTX = RenderContext.build(tenant_slug="acme", site_id="s1",
                          media=[{"id": "m1", "s3_key": "acme/s1/bg.jpg", "caption": "Cap <x>"}])
DIV = {"type": "Divider", "props": {}}


def _doc(*blocks):
    return {"schema": 1, "root": {"props": {}}, "content": list(blocks)}


def _with(section, block=None):
    b = json.loads(json.dumps(block or DIV))
    b["props"]["section"] = section
    return b


def _err(doc) -> DocValidationError:
    with pytest.raises(DocValidationError) as e:
        validate_doc(doc)
    return e.value


# --- schema / normalization ------------------------------------------------------------------

def test_section_field_values_match_adr():
    assert SECTION_FIELDS == {
        "bg": ("none", "tint", "brand", "image"),
        "overlay": ("dark", "light", "none"),
        "width": ("default", "narrow", "wide", "full"),
        "padding": ("default", "sm", "md", "lg", "xl"),
        "align": ("default", "left", "center", "right"),
    }


@pytest.mark.parametrize("raw,expected", [
    (None, None),
    ({}, None),
    ({"bg": "none", "width": "default", "padding": "default", "align": "default"}, None),
    ({"bg": "none", "overlay": "light"}, None),                       # overlay dropped without image
    ({"bg": "tint", "bg_image": {"media_id": "m1"}}, {"bg": "tint"}),  # bg_image dropped without image
    ({"bg": "image", "bg_image": {"media_id": "m1"}}, {"bg": "image", "bg_image": {"media_id": "m1"}}),
    ({"bg": "image", "bg_image": {"media_id": "m1"}, "overlay": "dark"},
     {"bg": "image", "bg_image": {"media_id": "m1"}}),                 # default overlay dropped
    ({"bg": "image", "bg_image": {"media_id": "m1"}, "overlay": "none"},
     {"bg": "image", "bg_image": {"media_id": "m1"}, "overlay": "none"}),
    ({"width": "full", "padding": "xl", "align": "right", "bg": None}, {"width": "full", "padding": "xl", "align": "right"}),
])
def test_normalization(raw, expected):
    assert validate_section(raw, "s") == expected


def test_validate_doc_stores_one_form_of_no_section():
    for section in (None, {}, {"bg": "none"}, {"overlay": "light"}):
        doc = validate_doc(_doc(_with(section)))
        assert "section" not in doc["content"][0]["props"]
    doc = validate_doc(_doc(_with({"padding": "lg", "align": "default"}, {"type": "Spacer", "props": {"id": "s"}})))
    assert doc["content"][0]["props"] == {"id": "s", "size": "md", "section": {"padding": "lg"}}
    assert validate_doc(doc) == doc  # idempotent


def test_every_block_accepts_section():
    for name, spec in BLOCKS.items():
        props = {"count": 2} if name == "Columns" else {}
        if name == "Embed":
            props = {"provider": "vimeo", "embed_id": "123"}
        props = {**MINIMAL, **MINIMAL_B}.get(name, props)  # T-50 / T-51 blocks have required props
        doc = validate_doc(_doc({"type": name, "props": {**props, "section": {"bg": "tint"}}}))
        assert doc["content"][0]["props"]["section"] == {"bg": "tint"}, name


@pytest.mark.parametrize("section,path,msg", [
    ({"bg": "red"}, "content[0].props.section.bg", "must be one of"),
    ({"overlay": "medium"}, "content[0].props.section.overlay", "must be one of"),
    ({"width": "huge"}, "content[0].props.section.width", "must be one of"),
    ({"padding": "xxl"}, "content[0].props.section.padding", "must be one of"),
    ({"align": "justify"}, "content[0].props.section.align", "must be one of"),
    ({"style": "color:red"}, "content[0].props.section.style", "unknown prop"),
    ({"class": "x"}, "content[0].props.section.class", "unknown prop"),
    ({"bg": "image"}, "content[0].props.section.bg_image", "required for image background"),
    ({"bg": "image", "bg_image": {"media_id": ""}}, "content[0].props.section.bg_image", "required for image background"),
    ({"bg": "image", "bg_image": "https://evil.example/x.jpg"}, "content[0].props.section.bg_image", "must be an object"),
    ({"bg": "image", "bg_image": {"media_id": "m1", "url": "https://e/x"}}, "content[0].props.section.bg_image.url",
     "unknown prop"),
    ({"bg": "image", "bg_image": {"media_id": "x" * 65}}, "content[0].props.section.bg_image.media_id", "longer than 64"),
    ({"bg": "image", "bg_image": {"media_id": 5}}, "content[0].props.section.bg_image.media_id", "must be a string"),
    ("tint", "content[0].props.section", "must be an object"),
    ([], "content[0].props.section", "must be an object"),
])
def test_invalid_section_rejected_with_path(section, path, msg):
    err = _err(_doc(_with(section)))
    assert err.path == path and msg in err.message, (err.path, err.message)


def test_unknown_block_prop_still_rejected():
    assert _err(_doc({"type": "Divider", "props": {"sections": {}}})).path == "content[0].props.sections"


def test_width_must_be_default_inside_columns():
    inner = _with({"width": "full"})
    cols = {"type": "Columns", "props": {"count": 2, "col_1": [inner]}}
    err = _err(_doc(cols))
    assert err.path == "content[0].props.col_1[0].props.section.width"
    assert err.message == "must be default inside Columns"
    # other props are fine nested; width is fine on Columns itself
    ok = {"type": "Columns", "props": {"count": 2, "section": {"width": "wide"},
                                       "col_0": [_with({"bg": "brand", "padding": "sm", "width": "default"})]}}
    doc = validate_doc(_doc(ok))
    assert doc["content"][0]["props"]["col_0"][0]["props"]["section"] == {"bg": "brand", "padding": "sm"}


def test_limits_still_enforced_with_sections():
    full = {"bg": "image", "bg_image": {"media_id": "m1"}, "overlay": "light", "width": "full", "padding": "xl",
            "align": "center"}
    validate_doc(_doc(*[_with(full)] * MAX_BLOCKS))
    assert _err(_doc(*[_with(full)] * (MAX_BLOCKS + 1))).path == f"content[{MAX_BLOCKS}]"
    nest = _with({"bg": "tint"})
    for _ in range(3):
        nest = {"type": "Columns", "props": {"count": 2, "col_0": [nest]}}
    assert "nesting deeper" in _err(_doc(nest)).message
    big = _doc(*[_with(full, {"type": "Hero", "props": {"heading": "x" * 200, "subheading": "y" * 500}})] * 200)
    big["content"].append({"type": "RichText", "props": {"html": "z" * (100 * 1024)}})
    assert "256 KB" in _err(big).message  # a section counts toward the size


# --- rendering ---------------------------------------------------------------------------------

def test_no_section_renders_byte_identically():
    assert render_doc(_doc(DIV), CTX) == '<hr class="b-divider">'
    assert render_doc(_doc(_with(None)), CTX) == '<hr class="b-divider">'
    assert render_doc(_doc(_with({"bg": "none", "align": "default"})), CTX) == '<hr class="b-divider">'


def test_wrapper_markup_and_class_order():
    section = {"align": "center", "padding": "lg", "width": "full", "overlay": "dark",
               "bg_image": {"media_id": "m1"}, "bg": "image"}
    assert render_doc(_doc(_with(section)), CTX) == (
        '<div class="b-section b-section--bg-image b-section--overlay-dark b-section--w-full b-section--pad-lg '
        'b-section--align-center"><img class="b-section__bg" src="/media/acme/s1/bg.jpg" alt="" loading="lazy">'
        '<div class="b-section__inner"><hr class="b-divider"></div></div>')
    assert render_doc(_doc(_with({"bg": "tint"})), CTX) == (
        '<div class="b-section b-section--bg-tint"><div class="b-section__inner"><hr class="b-divider"></div></div>')


def test_unresolved_image_renders_as_bg_none():
    foreign = {"bg": "image", "bg_image": {"media_id": "other-tenant"}, "overlay": "light", "padding": "sm"}
    assert render_doc(_doc(_with(foreign)), CTX) == (
        '<div class="b-section b-section--pad-sm"><div class="b-section__inner"><hr class="b-divider"></div></div>')
    # nothing else set: no wrapper at all
    assert render_doc(_doc(_with({"bg": "image", "bg_image": {"media_id": "nope"}})), CTX) == '<hr class="b-divider">'


def test_invalid_section_renders_block_unwrapped_never_dropped():
    for bad in ({"bg": "gradient"}, {"width": "full", "evil": 1}, "x", {"bg": "image"}, {"align": 3}):
        assert render_doc(_doc(_with(bad)), CTX) == '<hr class="b-divider">', bad


def test_empty_block_is_not_wrapped():
    gallery = _with({"bg": "brand"}, {"type": "Gallery", "props": {"source": "selected", "items": []}})
    feats = set()
    assert render_doc(_doc(gallery), CTX, css_features=feats) == "" and feats == set()


def test_nested_width_coerced_to_default_at_render():
    inner = _with({"width": "full", "bg": "tint"})
    only_width = _with({"width": "wide"})
    cols = {"type": "Columns", "props": {"count": 2, "col_0": [inner], "col_1": [only_width]}}
    html = render_doc(_doc(cols), CTX)
    assert ('<div class="b-columns__col"><div class="b-section b-section--bg-tint"><div class="b-section__inner">'
            '<hr class="b-divider"></div></div></div>') in html
    assert '<div class="b-columns__col"><hr class="b-divider"></div>' in html
    assert "w-full" not in html and "w-wide" not in html


def test_section_on_columns_wraps_the_grid():
    cols = {"type": "Columns", "props": {"count": 2, "section": {"width": "wide"}, "col_0": [DIV]}}
    html = render_doc(_doc(cols), CTX)
    assert html.startswith('<div class="b-section b-section--w-wide"><div class="b-section__inner"><div class="b-columns')


def test_no_inline_style_and_xss_safe_media():
    evil_row = {"id": "m1", "s3_key": 'acme/s1/"><script>alert(1)</script>.jpg'}
    ctx = RenderContext.build(tenant_slug="acme", site_id="s1", media=[evil_row])
    html = render_doc(_doc(_with({"bg": "image", "bg_image": {"media_id": "m1"}})), ctx)
    p = parse(html)
    assert p.scripts == 0 and p.handlers == [] and "style=" not in html and "<script" not in html


def test_css_features_collected():
    feats = set()
    render_doc(_doc(DIV), CTX, css_features=feats)
    assert feats == set()
    nested = {"type": "Columns", "props": {"count": 2, "col_0": [_with({"align": "left"})]}}
    render_doc(_doc(nested), CTX, css_features=feats)
    assert feats == {"sections"}
    render_doc(_doc(_with({"bg": "tint"})), CTX)  # out-parameter is optional


def test_blockspec_css_declares_modules():
    spec = BLOCKS["Divider"]
    assert spec.css({}) == ()


# --- CSS modules + compile_site ----------------------------------------------------------------

def test_sections_module_contents():
    css = CSS_MODULES["sections"]
    for cls in ("bg-tint", "bg-brand", "bg-image", "overlay-dark", "overlay-light", "w-narrow", "w-wide", "w-full",
                "pad-sm", "pad-md", "pad-lg", "pad-xl", "align-left", "align-center", "align-right"):
        assert f".b-section--{cls}" in css, cls
    compact = css.replace(" ", "").replace(";}", "}")
    assert ".site-wrapper{overflow-x:clip}" in compact
    assert "overflow-x: hidden" not in css
    for var in ("var(--brand-tint)", "var(--brand-on-primary)", "var(--brand-primary-ink)"):
        assert var in css
    assert ".b-section--w-full+.b-section--w-full{margin-top:0}" in compact
    assert "@media (max-width: 768px)" in css
    assert "url(" not in css and "@import" not in css


def _site(doc, slug="business-generic"):
    return make_snapshot(slug, site={"name": "Acme", "slug": "acme", "editor": "blocks", "branding": {}},
                         pages=[{"path": "about", "title": "About", "doc": json.dumps(doc)}],
                         media=[{"id": "m1", "s3_key": "acme/s1/bg.jpg", "caption": ""}])


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_sections_module_appended_only_when_used(slug):
    plain = compile_site(_site(_doc(DIV), slug)).files["style.css"].decode()
    assert plain.endswith(blocks_css()) and "b-section" not in plain
    styled = compile_site(_site(_doc(_with({"bg": "tint"})), slug))
    css = styled.files["style.css"].decode()
    # Item 7 (T-41): the sections module reads the derived colours, so they follow it once.
    derived = derived_colors_css(effective_colors(None, None, None, TEMPLATE_RENDERERS[slug].DEFAULT_COLORS))
    assert css.startswith(plain) and css.endswith(CSS_MODULES["sections"] + derived)
    assert css.count("--brand-on-primary:") == 1
    assert 'class="b-section b-section--bg-tint"' in html_files(styled)["about/index.html"]
    draft = html_files(compile_site(_site(_doc(_with({"bg": "tint"})), slug), mode="draft"))["about/index.html"]
    assert CSS_MODULES["sections"] in draft  # inlined in draft pages


def test_render_site_css_order_and_canvas_has_all_modules():
    r = TEMPLATE_RENDERERS["business-generic"]()
    base = r.render_css() + CONTENT_PRE_WRAP_CSS + blocks_css()  # JIN-515: the pre wrap rule follows item 1
    assert r.render_site_css(blocks=True) == base
    assert r.render_site_css(blocks=True, css_features={"sections"}, derived_colors_css=":root{}") == (
        base + CSS_MODULES["sections"] + ":root{}")
    assert r.render_site_css() == r.render_css() + CONTENT_PRE_WRAP_CSS
    canvas = r.canvas_css()
    assert canvas.startswith(base) and all(m in canvas for m in CSS_MODULES.values())


def test_module_css_override_hook():
    r = TEMPLATE_RENDERERS["business-generic"]()
    assert r.module_css("sections") == CSS_MODULES["sections"]


# --- wide sections keep the page gutter (T-60c, K8) --------------------------------------------
# The geometry is evaluated from the real CSS: the .b-section--w-wide margin expression and each
# template's .main-content max-width and inline padding (the page gutter), at desktop and <=768px.
# With tokens schema 2 (tokens_v2_css) the gutter scales with the spacing unit; schema 1 keeps the
# frozen literals. --brand-space comes from Site style spacing (compact, normal, relaxed).

def _wide_rule() -> str:
    return re.search(r"\.b-section--w-wide\s*{([^}]*)}", CSS_MODULES["sections"]).group(1)


def _wide_margin_expr() -> str:
    return re.search(r"margin-inline:\s*(.+);", _wide_rule()).group(1)


def _len_px(v: str) -> float:
    n, unit = re.fullmatch(r"([\d.]+)(px|rem)", v.strip()).groups()
    return float(n) * (16 if unit == "rem" else 1)


def _main_geometry(slug):
    """(max-width, desktop gutter, <=768px gutter) in px from the template's frozen CSS."""
    css = TEMPLATE_RENDERERS[slug]().render_css()
    main = re.search(r"\n\.main-content\s*{([^}]*)}", css).group(1)
    max_w = _len_px(re.search(r"max-width:\s*([^;]+);", main).group(1))
    desktop = _len_px(re.search(r"padding:\s*\S+\s+([^;]+);", main).group(1))
    (mobile,) = re.findall(r"\.main-content\s*{\s*padding:\s*\S+\s+([\d.]+rem);\s*}", css)
    return max_w, desktop, _len_px(mobile)


def _eval_css_len(expr: str, *, vw: float, cb: float, env: dict) -> float:
    """px value of a CSS length expression (calc/min/max/var, px rem vw %) for a containing block cb."""
    var = re.compile(r"var\((--[\w-]+)(?:,\s*([^()]*))?\)")
    while var.search(expr):
        expr = var.sub(lambda m: env.get(m.group(1), m.group(2)), expr)
    expr = expr.replace("calc(", "(")
    units = {"px": "1", "rem": "16", "vw": f"{vw / 100}", "%": f"{cb / 100}"}
    expr = re.sub(r"(\d+(?:\.\d+)?)(px|rem|vw|%)", lambda m: f"({m.group(1)}*{units[m.group(2)]})", expr)
    assert re.fullmatch(r"[\d.\s()+\-*/,minax]*", expr), expr
    return eval(expr, {"__builtins__": {}}, {"min": min, "max": max})  # noqa: S307 - digits and min/max only


def _wide_box(slug, vw, *, space=None, v2=False, expr=None):
    """(gutter, section edge distance from the viewport edge, section width, column width) in px."""
    max_w, desktop, mobile = _main_geometry(slug)
    unit = 16 if space is None else _len_px(space)
    gutter = (mobile if vw <= 768 else desktop) * (unit / 16 if v2 else 1)
    main = min(vw, max_w)
    cb = main - 2 * gutter
    env = {"--template-spacing": "1rem"} | ({"--brand-space": space} if space else {})
    m = _eval_css_len(expr or _wide_margin_expr(), vw=vw, cb=cb, env=env)
    return gutter, (vw - main) / 2 + gutter + m, cb - 2 * m, cb


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
@pytest.mark.parametrize("space,v2", [(None, False), (None, True), ("0.75rem", False), ("0.75rem", True),
                                      ("1.375rem", False), ("1.375rem", True)])
def test_wide_section_keeps_the_page_gutter(slug, space, v2):
    for vw in [320, 360, 390, 768, 769, 900, 1024, 1100, 1200, 1280, 1440, 1920]:
        gutter, edge, width, cb = _wide_box(slug, vw, space=space, v2=v2)
        assert edge >= gutter - 1e-6, (slug, vw, edge, gutter)  # never closer to the screen edge
        assert width >= cb - 1e-6, (slug, vw)  # never narrower than the page column


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_wide_section_matches_column_on_phones_and_still_widens_on_desktop(slug):
    for vw in (360, 768):
        _, _, width, cb = _wide_box(slug, vw)
        assert width == pytest.approx(cb), (slug, vw)
    # 1440: as before T-60c, min(100vw, 72rem) = 1152px, wider than every template's column.
    old = "min(0px, calc(50% - min(50vw, 36rem)))"
    _, _, width, cb = _wide_box(slug, 1440)
    assert width == pytest.approx(_wide_box(slug, 1440, expr=old)[2]) == pytest.approx(1152)
    assert width > cb


def test_wide_section_leaves_background_padding_alone():
    """bg-tint/brand/image sections keep their own padding-inline when wide: the width rule only
    sets the outer margin (w-full is the one that trades padding for a full bleed)."""
    assert "padding" not in _wide_rule()


# --- contrast (WCAG AA with default tokens) ----------------------------------------------------
# Worst case for an image background is a pure white (dark overlay) or pure black (light overlay)
# photo; the overlay is composited in sRGB as browsers do. Text colours are the module's fixed ones.

def _lum(rgb):
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _hex(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _overlay(css, name):
    m = re.search(rf"\.b-section--overlay-{name}::before\s*{{\s*background:\s*rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", css)
    return tuple(int(m.group(i)) for i in (1, 2, 3)), float(m.group(4))


def _text(css, name):
    m = re.search(rf"\.b-section--overlay-{name}\s*{{[^}}]*?\bcolor:\s*(#[0-9a-f]{{6}})", css)
    return _hex(m.group(1))


@pytest.mark.parametrize("name,worst_photo", [("dark", (255, 255, 255)), ("light", (0, 0, 0))])
def test_overlay_text_meets_aa_on_worst_case_photo(name, worst_photo):
    css = CSS_MODULES["sections"]
    color, alpha = _overlay(css, name)
    bg = tuple(round(alpha * c + (1 - alpha) * p) for c, p in zip(color, worst_photo))
    assert _ratio(_text(css, name), bg) >= 4.5


def _on(primary):
    """ADR-0004 §1.2 on(p): #ffffff if it reaches 4.5:1, else the better of #ffffff / #111827."""
    white, dark = (255, 255, 255), _hex("#111827")
    return white if _ratio(white, primary) >= 4.5 else max((white, dark), key=lambda c: _ratio(c, primary))


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_brand_section_text_meets_aa_with_default_tokens(slug):
    """bg-brand text, links and the inverted .b-button all use --brand-on-primary on --brand-primary
    (T-41 derives it with on()); check that pair for each template's default primary."""
    primary = _hex(re.search(r"--template-primary:\s*(#[0-9a-fA-F]{6})", TEMPLATE_RENDERERS[slug]().render_css()).group(1))
    assert _ratio(_on(primary), primary) >= 4.5
    css = CSS_MODULES["sections"]
    brand = re.search(r"\.b-section--bg-brand\s*{([^}]*)}", css).group(1)
    assert "color: var(--brand-on-primary)" in brand
