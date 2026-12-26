"""JIN-515: wide <pre> code blocks wrap inside the content column on every template.

The sanitizer strips ``tabindex``, so a horizontally scrolling <pre> can't take keyboard focus
(axe ``scrollable-region-focusable``, WCAG 2.1.1). Every site's style.css and the editor canvas CSS
therefore wrap ``.content pre`` instead of scrolling it.
"""

import importlib.util
import pathlib
import re
from dataclasses import replace

import pytest

from site_compiler import compile_site
from templates import TEMPLATE_RENDERERS, get_renderer
from templates.base_layout import CONTENT_PRE_WRAP_CSS

SIXTY = "xs = parse_frame(buf, offset=0, strict=True, zero_copy=True)"
assert len(SIXTY) == 60

_spec = importlib.util.spec_from_file_location(
    "golden_sites", pathlib.Path(__file__).resolve().parents[2] / "scripts" / "golden_sites.py")
_golden = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_golden)
FIXTURES = _golden.load_fixtures()


def _pre_rules(css: str) -> list[str]:
    """Declaration bodies of every rule whose selector list includes `.content pre` exactly."""
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if any(s.strip() == ".content pre" for s in sel.split(",")):
            out.append(body)
    return out


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
@pytest.mark.parametrize("blocks", [False, True])
def test_every_template_wraps_content_pre(slug, blocks):
    css = get_renderer(slug).render_site_css(blocks=blocks)
    bodies = " ".join(_pre_rules(css))
    assert re.search(r"white-space:\s*pre-wrap", bodies), slug
    assert re.search(r"overflow-wrap:\s*anywhere", bodies), slug
    # Nothing later in the cascade turns wrapping back off.
    assert not re.search(r"white-space:\s*(pre|nowrap)\s*[;}]", bodies.split("pre-wrap")[-1]), slug


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_canvas_css_carries_the_same_rule(slug):
    """The React canvas loads GET /api/templates/{slug}/css, so it mirrors the published site."""
    assert CONTENT_PRE_WRAP_CSS in get_renderer(slug).canvas_css()


@pytest.mark.parametrize("fixture", ["personal-tech--legacy-richtext", "saas-product--blocks", "writer-journal--no-branding"])
def test_published_post_with_60_char_code_line_ships_the_wrap_rule(fixture):
    snap = FIXTURES[fixture]
    post = {**snap.posts[0], "body": f"<p>Benchmark:</p><pre><code>{SIXTY}</code></pre>"}
    files = compile_site(replace(snap, posts=[post, *snap.posts[1:]])).files
    html = files[f"posts/{post['slug']}/index.html"].decode()
    assert f"<pre><code>{SIXTY}</code></pre>" in html
    assert 'class="content post-body"' in html
    assert CONTENT_PRE_WRAP_CSS in files["style.css"].decode()
