"""T-54 section patterns and page layouts (frontend/src/patterns/): every one is an ordinary block doc.

Patterns ship in the frontend bundle only (lead decision on JIN-105); this test is the gate that keeps
them valid against the Python renderer, which is the truth:

- every section pattern passes ``validate_doc`` unchanged (no prop it sets is rewritten by validation:
  sanitized rich text, §5.1 ``section`` normalization, variant coercions) and renders every block;
- every page layout, combined from its sections, validates and stays under MAX_BLOCKS / MAX_DOC_BYTES;
- pattern ids, layout ids and block ids are unique; placeholder media are bundled files;
- the rendered HTML is the golden the Vitest parity test (frontend/src/__tests__/patterns.test.tsx)
  compares the React canvas against.

Regenerate the goldens after an intentional pattern or markup change:
    UPDATE_PATTERN_GOLDENS=1 ../.venv/bin/pytest tests/test_patterns.py
"""

import json
import os
import re
from pathlib import Path

import pytest

from blocks import RenderContext, render_doc, validate_doc
from blocks.catalog import BLOCKS, MAX_BLOCKS, MAX_DOC_BYTES, SLOTS, validate_section

API = Path(__file__).resolve().parent.parent
ROOT = API.parent
PATTERNS = ROOT / "frontend" / "src" / "patterns"
GOLDENS = ROOT / "frontend" / "src" / "__tests__" / "fixtures" / "patterns"
CONTEXT = json.loads((GOLDENS / "context.json").read_text())

SECTION_FILES = sorted((PATTERNS / "sections").glob("*.json"))
LAYOUT_FILES = sorted((PATTERNS / "layouts").glob("*.json"))
SECTIONS = {p.stem: json.loads(p.read_text()) for p in SECTION_FILES}
LAYOUTS = {p.stem: json.loads(p.read_text()) for p in LAYOUT_FILES}

SECTION_CATEGORIES = ("hero", "features", "about", "testimonials", "pricing", "faq", "team", "gallery", "cta",
                      "contact", "stats", "blog")
LAYOUT_CATEGORIES = ("home", "about", "services", "pricing", "contact", "portfolio", "landing")
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
PLACEHOLDER_RE = re.compile(r"^placeholder-([a-z0-9-]+)$")


def _ctx() -> RenderContext:
    return RenderContext.build(**CONTEXT)


def _blocks(items):
    """Every block in a content list, Columns children included (depth first)."""
    for b in items:
        yield b
        for s in SLOTS:
            yield from _blocks(b["props"].get(s) or [])


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def compose(layout: dict) -> dict:
    """A page layout's doc: its sections' blocks in order (frontend/src/patterns/index.ts does the same)."""
    root = {k: layout[k] for k in ("title", "meta_description") if layout.get(k)}
    return {"schema": 1, "root": {"props": root},
            "content": [b for sid in layout["sections"] for b in SECTIONS[sid]["doc"]["content"]]}


def _subset_equal(stored, normalized, path="doc"):
    """Every value the file stores is exactly what validation returns (defaults it leaves out are fine)."""
    if isinstance(stored, dict):
        assert isinstance(normalized, dict), path
        for k, v in stored.items():
            assert k in normalized, f"{path}.{k}: dropped by validation"
            _subset_equal(v, normalized[k], f"{path}.{k}")
    elif isinstance(stored, list):
        assert isinstance(normalized, list) and len(stored) == len(normalized), path
        for i, (a, b) in enumerate(zip(stored, normalized)):
            _subset_equal(a, b, f"{path}[{i}]")
    else:
        assert stored == normalized, f"{path}: {stored!r} becomes {normalized!r}"


def test_library_size_and_categories():
    assert 28 <= len(SECTIONS) <= 40, len(SECTIONS)
    assert 8 <= len(LAYOUTS) <= 10, len(LAYOUTS)
    cats = [s["category"] for s in SECTIONS.values()]
    for c in SECTION_CATEGORIES:
        assert cats.count(c) >= 2, f"category {c}: {cats.count(c)} patterns"
    assert [l["category"] for l in LAYOUTS.values()].count("home") >= 3


@pytest.mark.parametrize("stem", sorted(SECTIONS))
def test_section_metadata(stem):
    p = SECTIONS[stem]
    assert set(p) == {"id", "name", "category", "tags", "description", "doc"}, set(p)
    assert p["id"] == stem and ID_RE.match(stem)
    assert p["category"] in SECTION_CATEGORIES
    assert p["name"].strip() and len(p["name"]) <= 60
    assert p["description"].strip() and len(p["description"]) <= 200
    assert p["tags"] and all(isinstance(t, str) and t == t.strip().lower() and t for t in p["tags"])
    assert 1 <= len(p["doc"]["content"]) <= 4, "a section is one or a few blocks"


@pytest.mark.parametrize("stem", sorted(LAYOUTS))
def test_layout_metadata(stem):
    l = LAYOUTS[stem]
    assert set(l) == {"id", "name", "category", "tags", "description", "title", "meta_description", "sections"}
    assert l["id"] == stem and ID_RE.match(stem)
    assert l["category"] in LAYOUT_CATEGORIES
    assert l["name"].strip() and l["description"].strip() and l["title"].strip() and l["tags"]
    assert len(l["meta_description"]) <= 300
    assert len(l["sections"]) >= 3 and len(set(l["sections"])) == len(l["sections"])
    missing = [s for s in l["sections"] if s not in SECTIONS]
    assert not missing, f"unknown sections {missing}"


def test_ids_unique():
    assert len({*SECTIONS, *LAYOUTS}) == len(SECTIONS) + len(LAYOUTS), "a layout and a section share an id"
    seen = {}
    for sid, p in SECTIONS.items():
        for b in _blocks(p["doc"]["content"]):
            bid = b["props"].get("id")
            assert bid and bid.startswith(f"{sid}-"), f"{sid}: block id {bid!r} must start with the pattern id"
            assert bid not in seen, f"block id {bid} in {sid} and {seen.get(bid)}"
            seen[bid] = sid


@pytest.mark.parametrize("stem", sorted(SECTIONS))
def test_section_validates_unchanged(stem):
    doc = SECTIONS[stem]["doc"]
    normalized = validate_doc(doc)
    _subset_equal(doc, normalized)


@pytest.mark.parametrize("stem", sorted(SECTIONS))
def test_section_props_are_normalized(stem):
    """ADR-0004 §5.1: no default-valued section keys, no ``section: null``, no empty section."""
    for b in _blocks(SECTIONS[stem]["doc"]["content"]):
        if "section" in b["props"]:
            sec = b["props"]["section"]
            assert sec is not None and sec != {}, f"{stem}: empty section on {b['props']['id']}"
            assert validate_section(sec) == sec, f"{stem}: {b['props']['id']} section is not in §5.1 form"


@pytest.mark.parametrize("stem", sorted(SECTIONS))
def test_section_renders_every_block(stem):
    """Each top-level block renders: nothing is silently dropped (a logo with no media, a dead link…)."""
    ctx = _ctx()
    content = SECTIONS[stem]["doc"]["content"]
    for b in content:
        html = render_doc({"schema": 1, "root": {"props": {}}, "content": [b]}, ctx)
        assert html.strip(), f"{stem}: {b['type']} {b['props']['id']} renders nothing"
    html = render_doc(SECTIONS[stem]["doc"], ctx)
    for b in _blocks(content):  # every link and image the pattern sets resolves
        for node in _walk(b["props"]):
            if set(node) == {"media_id"}:
                assert node["media_id"] in ctx.media, f"{stem}: unknown media {node['media_id']}"
    assert "lorem" not in json.dumps(SECTIONS[stem]).lower()
    assert html.count("<a ") >= sum(1 for n in _walk(content) if isinstance(n.get("kind"), str))


@pytest.mark.parametrize("stem", sorted(SECTIONS))
def test_section_only_catalog_blocks(stem):
    for b in _blocks(SECTIONS[stem]["doc"]["content"]):
        assert b["type"] in BLOCKS


@pytest.mark.parametrize("stem", sorted(LAYOUTS))
def test_layout_within_limits(stem):
    doc = compose(LAYOUTS[stem])
    normalized = validate_doc(doc)
    assert sum(1 for _ in _blocks(normalized["content"])) <= MAX_BLOCKS
    assert len(json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()) <= MAX_DOC_BYTES
    # Stored form after the editor saves it (every default filled in) is under the cap too.
    assert len(json.dumps(normalized, separators=(",", ":"), ensure_ascii=False).encode()) <= MAX_DOC_BYTES
    assert render_doc(doc, _ctx()).strip()


def test_placeholder_media_are_bundled():
    known = {m["id"] for m in CONTEXT["media"]}
    used = set()
    for p in SECTIONS.values():
        for node in _walk(p["doc"]):
            if set(node) == {"media_id"}:
                used.add(node["media_id"])
    assert used, "patterns use placeholder images"
    for mid in used | known:
        m = PLACEHOLDER_RE.match(mid)
        assert m, mid
        assert list((PATTERNS / "media").glob(f"{m.group(1)}.*")), f"no bundled file for {mid}"
    assert used <= known


def test_no_class_style_or_id_attributes():
    for stem, p in SECTIONS.items():
        raw = json.dumps(p["doc"])
        assert not re.search(r"\b(class|style|id)\\?=", raw), stem


@pytest.mark.parametrize("stem", sorted(SECTIONS))
def test_golden(stem):
    html = render_doc(SECTIONS[stem]["doc"], _ctx()) + "\n"
    golden = GOLDENS / f"{stem}.html"
    if os.environ.get("UPDATE_PATTERN_GOLDENS"):
        golden.write_text(html)
    assert golden.exists(), f"missing golden {golden.name}: run with UPDATE_PATTERN_GOLDENS=1"
    assert golden.read_text() == html


def test_no_stale_goldens():
    stems = {p.stem for p in GOLDENS.glob("*.html")}
    assert stems == set(SECTIONS), stems ^ set(SECTIONS)
