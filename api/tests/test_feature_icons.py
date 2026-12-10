"""T-50: the closed feature-icon enum (Lucide, ISC) and its frontend JSON export drift check."""

import ast
import os
import re
import sys
from pathlib import Path

from templates import feature_icons
from templates.feature_icons import FEATURE_ICON_KEYS, FEATURE_ICONS, ICON_LABELS

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
import export_feature_icons  # noqa: E402

_WRAPPER = re.compile(r'^<svg aria-hidden="true" focusable="false" viewBox="0 0 24 24" width="24" height="24" '
                      r'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
                      r'stroke-linejoin="round">(.*)</svg>$')
# Only drawing elements with numeric geometry or path commands: no script, style, href, url() or events.
_ELEMENT = re.compile(r'<(?:path d="[MmLlHhVvCcSsQqTtAaZz0-9.,\s-]+"'
                      r'|circle(?: (?:cx|cy|r)="[0-9.]+")+'
                      r'|rect(?: (?:x|y|width|height|rx|ry)="[0-9.]+")+'
                      r'|line(?: (?:x1|y1|x2|y2)="[0-9.]+")+'
                      r'|polyline points="[0-9.,\s]+")/>')
DOCS = Path(__file__).parent.parent.parent / "docs" / "ICONS.md"


def test_closed_list_of_forty_icons_each_safe():
    assert len(FEATURE_ICON_KEYS) == 40 == len(set(FEATURE_ICON_KEYS))
    assert "none" not in FEATURE_ICON_KEYS  # "none" is the Features enum default (no icon)
    assert set(FEATURE_ICONS) == set(ICON_LABELS) == set(FEATURE_ICON_KEYS)
    for key, svg in FEATURE_ICONS.items():
        assert re.fullmatch(r"[a-z]+(?:-[a-z]+)*", key), key
        inner = _WRAPPER.match(svg)
        assert inner and inner.group(1), key
        assert _ELEMENT.sub("", inner.group(1)) == "", key


def test_module_is_import_free():
    tree = ast.parse(Path(feature_icons.__file__).read_text())
    assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]


def test_frontend_json_matches_export():
    committed = export_feature_icons.TARGET.read_text(encoding="utf-8")
    assert committed == export_feature_icons.render(), "run: python3 scripts/export_feature_icons.py"


def test_licence_recorded_with_every_icon():
    text = DOCS.read_text()
    assert "ISC" in text and "Lucide" in text and "0.577.0" in text
    for key in FEATURE_ICON_KEYS:
        assert f"`{key}`" in text, key
