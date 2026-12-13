"""T-43: social network icons (ADR-0004 §3.3) and the frontend JSON export drift check."""

import ast
import os
import re
import sys
from pathlib import Path

from templates import social_icons
from templates.social_icons import MENU_ICON, NETWORK_NAMES, SOCIAL_ICONS, SOCIAL_NETWORKS

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
import export_social_icons  # noqa: E402

_PATH_D = re.compile(r'^<svg aria-hidden="true" focusable="false" fill="currentColor" viewBox="0 0 24 24" '
                     r'width="24" height="24"><path(?: fill-rule="evenodd")? d="[MmLlHhVvCcSsQqTtAaZz0-9.,\s-]+"/></svg>$')


def test_closed_list_of_fourteen_networks_each_with_a_safe_icon():
    assert SOCIAL_NETWORKS == ("facebook", "instagram", "x", "threads", "bluesky", "mastodon", "linkedin",
                               "youtube", "tiktok", "github", "spotify", "soundcloud", "bandcamp", "email")
    assert set(SOCIAL_ICONS) == set(NETWORK_NAMES) == set(SOCIAL_NETWORKS)
    for svg in (*SOCIAL_ICONS.values(), MENU_ICON):
        assert _PATH_D.match(svg), svg[:80]  # one path of drawing commands: no script, style or url()


def test_module_is_import_free():
    tree = ast.parse(Path(social_icons.__file__).read_text())
    assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]


def test_frontend_json_matches_export():
    committed = export_social_icons.TARGET.read_text(encoding="utf-8")
    assert committed == export_social_icons.render(), "run: python3 scripts/export_social_icons.py"
