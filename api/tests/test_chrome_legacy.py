"""T-43: sites without chrome v2 compile byte-identically (ADR-0004 §0, §3.2).

fixtures/chrome_legacy_hashes.json was captured from the pre-T-43 compiler (develop 922cb9e) over
every template x {blocks site with all v1 blocks and `_home`, blocks site without `_home`, blocks
site with all tokens, branding with every field, legacy richtext site} x live/draft. Every snapshot
already carries what post-T-43 `_compile_inputs` adds to `template` (the pinned version's raw
`header`/`footer`, here with pre-T-43 non-default values, and `chrome_v2_version: False`): those
must change nothing. Regenerate ONLY for an owner-approved output change:
UPDATE_CHROME_LEGACY_HASHES=1 ../.venv/bin/pytest tests/test_chrome_legacy.py
"""

import hashlib
import json
import os
from pathlib import Path

import pytest

from site_compiler import SiteSnapshot, compile_site

FIXTURES = Path(__file__).parent / "fixtures"
HASHES = FIXTURES / "chrome_legacy_hashes.json"
TEMPLATES = ("business-generic", "musician-band", "personal-resume", "personal-tech", "professional-services")

# Pre-T-43 version header/footer (what validate_version stored before T-43), non-default.
OLD_HEADER = {"show_logo": False, "nav_style": "minimal"}
OLD_FOOTER = {"text": "Made in Vancouver", "links": [{"label": "Privacy", "link": {"kind": "page", "path": "about"}}]}
ALL_TOKENS = {"primary": "#112233", "secondary": "#445566", "bg": "#fafafa", "text": "#111111",
              "heading_font": "lato", "body_font": "Georgia, serif", "radius": "6px", "spacing": "1.2rem"}

_BLOCK_FIXTURES = ("hero", "richtext", "image", "gallery", "columns", "call_to_action", "divider",
                   "spacer", "post_list", "event_list", "link_list", "embed_youtube")


def _all_blocks_doc() -> dict:
    content = []
    for name in _BLOCK_FIXTURES:
        data = json.loads((FIXTURES / "blocks" / f"{name}.live.json").read_text())
        content.extend(data["doc"]["content"])
    return {"schema": 1, "root": {"props": {"title": "All", "meta_description": "Everything"}}, "content": content}


def _snapshot(slug: str, *, editor="blocks", home=True, tokens=None, branding=None, template_extra=None):
    doc = json.dumps(_all_blocks_doc())
    pages = [{"path": "about", "title": "About", "body": "<p>About <a href=\"/contact/\">c</a></p>", "doc": doc},
             {"path": "contact", "title": "Contact", "body": "<p>Mail us</p>"}]
    if home:
        pages.append({"path": "_home", "title": "Home", "body": "", "doc": doc})
    template = {"slug": slug, "base_renderer": slug, "header": OLD_HEADER, "footer": OLD_FOOTER,
                "chrome_v2_version": False, **(template_extra or {})}
    if tokens is not None:
        template["tokens"] = tokens
    site = {"name": "Acme <Co>", "slug": "acme", "branding": branding if branding is not None else
            {"logo_s3_key": "acme/s1/logo.png"}}
    if editor:
        site["editor"] = editor
    return SiteSnapshot(
        tenant_slug="acme", site_id="s1", site=site, template=template, pages=pages,
        posts=[{"slug": "hello", "title": "Hello <w>", "body": "<p>Hi</p>", "excerpt": "Ex",
                "featured_image_s3_key": "", "published_at": "2026-10-01T00:00:00Z"},
               {"slug": "older", "title": "Older", "body": "", "excerpt": "", "featured_image_s3_key": "",
                "published_at": "2026-01-01T00:00:00Z"}],
        events=[{"title": "Gig", "event_date": "2026-12-01", "venue": "Hall"}],
        media=[{"id": "m1", "s3_key": "acme/s1/photo.jpg", "caption": "Photo <1>"},
               {"id": "m2", "s3_key": "acme/s1/b.png", "caption": ""}],
        generated_at="2026-12-08T00:00:00+00:00", media_base="/media/", base_domain="echo9.net",
    )


def variants() -> dict[str, SiteSnapshot]:
    full_branding = {"logo_s3_key": "acme/s1/logo.png", "primary_color": "#ff0000", "secondary_color": "#00ff00",
                     "background_color": "#ffffffcc", "text_color": "#222", "font_family": "Georgia"}
    v = {}
    for slug in TEMPLATES:
        v[f"{slug}/blocks"] = _snapshot(slug)
        v[f"{slug}/blocks-nohome"] = _snapshot(slug, home=False, branding={})
        v[f"{slug}/blocks-tokens"] = _snapshot(slug, tokens=ALL_TOKENS)
        v[f"{slug}/branding-all"] = _snapshot(slug, branding=full_branding)
        v[f"{slug}/richtext"] = _snapshot(slug, editor=None)
    v["nogallery"] = SiteSnapshot(**{**_snapshot("business-generic").__dict__, "gallery": False})
    return v


def _hashes(snapshot, mode):
    bundle = compile_site(snapshot, mode=mode)
    return {p: hashlib.sha256(b).hexdigest() for p, b in sorted(bundle.files.items())}


def test_sites_without_chrome_v2_byte_identical():
    current = {f"{name}/{mode}": _hashes(snap, mode) for name, snap in variants().items()
               for mode in ("live", "draft")}
    if os.environ.get("UPDATE_CHROME_LEGACY_HASHES"):
        HASHES.write_text(json.dumps(current, indent=1, sort_keys=True) + "\n")
        pytest.skip("chrome legacy hashes regenerated")
    expected = json.loads(HASHES.read_text())
    assert set(current) == set(expected)
    for key in expected:
        assert current[key] == expected[key], key
