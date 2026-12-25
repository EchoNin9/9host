"""ADR-0004 §6 (T-41 part 0): the golden site corpus compiles byte-identically.

golden/sites/*.json are SiteSnapshot fixtures; golden/sites.sha256.json holds the sha256 of every file
compile_site writes for each, live and draft, generated once by `scripts/golden_sites.py --write` on
develop. During the ADR-0004 build no PR may change an existing hash: a needed change is a design
change and goes back to the ADR. New behaviour gets new fixtures (then --write adds only their hashes).
"""

import importlib.util
import json
import pathlib

import pytest

from blocks.catalog import SLOTS, V1_BLOCKS
from templates import TEMPLATE_RENDERERS
from tenant_store import DynamoDBTenantStore

_spec = importlib.util.spec_from_file_location(
    "golden_sites", pathlib.Path(__file__).resolve().parents[2] / "scripts" / "golden_sites.py")
golden = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(golden)

FIXTURES = golden.load_fixtures()
MANIFEST = json.loads(golden.MANIFEST.read_text())
VARIANTS = ("blocks", "legacy-richtext", "branding-all", "no-branding", "tokens")
EDGES = ("edge--legacy-header-footer", "edge--non-pro-gallery-link", "edge--branding-8-digit-hex")


def test_manifest_covers_exactly_the_fixtures():
    assert set(MANIFEST) == set(FIXTURES)


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_fixture_compiles_byte_identically(name):
    current = golden.corpus_hashes({name: FIXTURES[name]})
    assert golden.diff_manifest(current, {name: MANIFEST[name]}) == []


def test_corpus_shape():
    for slug in TEMPLATE_RENDERERS:
        for variant in VARIANTS:
            assert f"{slug}--{variant}" in FIXTURES
    for edge in EDGES:
        assert edge in FIXTURES
    tokens = FIXTURES["musician-band--tokens"].template["tokens"]
    assert set(tokens) == {"primary", "secondary", "bg", "text", "heading_font", "body_font", "radius", "spacing"}
    assert tokens["heading_font"] == "lato" and "tokens_schema" not in FIXTURES["musician-band--tokens"].template
    hf = FIXTURES["edge--legacy-header-footer"].template
    assert hf["header"]["show_logo"] is False and hf["footer"]["text"] and hf["footer"]["links"]
    non_pro = FIXTURES["edge--non-pro-gallery-link"]
    assert non_pro.gallery is False and non_pro.media
    assert len(FIXTURES["edge--branding-8-digit-hex"].site["branding"]["primary_color"]) == 9
    # JIN-499: the version's footer has social links, the site has none, so the footer shows none
    social = FIXTURES["chrome--creative-portfolio-version-social"]
    assert social.template["footer"]["social"] and "footer" not in social.site


# Fixtures whose style.css carries any of ADR-0004 §5.4 slots 6-8 (catalogue fonts, derived
# colours, site style) and so link a versioned style.css; every other fixture keeps the plain link.
FONT_FIXTURES = {"edge--fonts-schema-2-two-fonts", "style--business-generic-all-keys",
                 "style--musician-band-tokens-light-primary",
                 "sections--business-generic-section-fonts"}  # T-62: fonts set on sections only
VERSIONED_FIXTURES = FONT_FIXTURES | {
    "sections--business-generic-legacy-branding", "sections--musician-band-tokens-no-branding",
    "sections--personal-tech-style-colour", "style--musician-band-light-palette",
    "style--personal-resume-dark-palette", "style--professional-services-dark-palette",
    "nav--musician-band-menu",  # T-48: chrome v2, whose module reads the derived colours
    "page-manager--order-home-pointer",  # T-56: chrome v2 (nav + footer), as above
    "chrome--creative-portfolio-version-social",  # JIN-506: chrome v2 from the pinned version
}


def test_font_fixture_loads_two_catalogue_fonts_and_others_load_none():
    """T-42: only fixtures using catalogue fonts emit @font-face. T-41: fonts, derived colours or
    site style version the style.css link; fixtures using none of them keep the plain link."""
    for name, snap in FIXTURES.items():
        live = golden.compile_site(snap, mode="live")
        pages = [b for p, b in live.files.items() if p.endswith(".html")]
        if name == "edge--fonts-schema-2-two-fonts":
            assert snap.template["tokens_schema"] == 2 and snap.site["editor"] == "blocks"
            for family in (b'@font-face{font-family:"Playfair Display"', b'@font-face{font-family:"Inter"'):
                assert family in live.files["style.css"]
        if name in FONT_FIXTURES:
            assert live.font_files and live.files["style.css"].count(b"@font-face") == len(live.font_files), name
        else:
            assert live.font_files == () and b"@font-face" not in live.files.get("style.css", b""), name
        if name in VERSIONED_FIXTURES:
            assert all(b"/style.css?v=" in b and b'href="/style.css"' not in b for b in pages), name
        else:
            assert all(b"style.css?v=" not in b for b in pages), name


def _block_types(items):
    for block in items or []:
        yield block["type"]
        for slot in SLOTS:
            yield from _block_types(block["props"].get(slot))


@pytest.mark.parametrize("slug", sorted(TEMPLATE_RENDERERS))
def test_blocks_fixture_uses_every_v1_block_and_home(slug):
    snap = FIXTURES[f"{slug}--blocks"]
    assert snap.site["editor"] == "blocks"
    assert any(p["path"] == "_home" for p in snap.pages)
    used = {t for p in snap.pages if p.get("doc") for t in _block_types(json.loads(p["doc"])["content"])}
    assert used == set(V1_BLOCKS)  # the frozen v1 corpus; T-50+ blocks have their own goldens


def test_check_cli_passes():
    assert golden.main([]) == 0


# --- --from-table: read-only real-data mode ------------------------------------------------------

def _seed(table):
    store = DynamoDBTenantStore(table)
    store.put_tenant("acme", {"tier": "FREE"})
    store.put_template_head("musician-band", {"name": "Musician", "base_renderer": "musician-band", "latest_version": 1})
    store.put_template_version("musician-band", {"tokens": {"primary": "#b91c1c"}}, n=1)
    live = store.put_site("acme", {"id": "s1", "name": "Acme", "slug": "acme", "status": "published",
                                   "template_id": "musician-band", "editor": "blocks",
                                   "branding": {"primary_color": "#ff8800"}})
    store.put_content("acme", "s1", "PAGE", {"path": "about", "title": "About", "body": "<p>a</p>", "status": "PUBLISHED"})
    store.put_content("acme", "s1", "PAGE", {"path": "secret", "title": "Secret", "body": "x", "status": "DRAFT"})
    store.put_site("acme", {"id": "s2", "name": "Draft", "slug": "draft", "status": "draft", "template_id": "musician-band"})
    # A pre-T-14 site with only the legacy SITE# row: get_site would lazily backfill SITE_META#.
    table.put_item(Item={"pk": "TENANT#beta", "sk": "SITE#s9", "name": "Old", "slug": "old",
                         "status": "published", "template_id": "musician-band"})
    return live


def _all_items(table):
    return sorted(table.scan()["Items"], key=lambda i: (i["pk"], i["sk"]))


def test_from_table_hashes_published_sites_without_writing(dynamodb_table):
    _seed(dynamodb_table)
    before = _all_items(dynamodb_table)
    out = golden.table_hashes(dynamodb_table, generated_at="2026-01-01T00:00:00+00:00")
    assert _all_items(dynamodb_table) == before  # no lazy backfill, no status/publish writes
    assert set(out) == {"acme/s1", "beta/s9"}  # s2 is a draft site
    files = out["acme/s1"]
    assert "live/style.css" in files and "draft/index.html" in files
    assert "draft/secret/index.html" in files and "live/secret/index.html" not in files
    assert all(len(h) == 64 for h in files.values())
    assert golden.table_hashes(dynamodb_table, generated_at="2026-01-01T00:00:00+00:00") == out  # deterministic
    assert set(golden.table_hashes(dynamodb_table, tenant="beta")) == {"beta/s9"}


def test_from_table_matches_the_publish_path(dynamodb_table):
    """The hashes are those of what the API would publish for the same inputs."""
    import publish_handler

    site = _seed(dynamodb_table)
    out = golden.table_hashes(dynamodb_table, generated_at="2026-01-01T00:00:00+00:00")
    store = DynamoDBTenantStore(dynamodb_table)
    template, features, media_base = publish_handler._compile_inputs(store, "acme", site)
    snap = publish_handler._build_snapshot(dynamodb_table, "acme", "s1", site, template, media_base, features,
                                           published_only=True, generated_at="2026-01-01T00:00:00+00:00")
    assert {f"live/{p}": h for p, h in golden.bundle_hashes(snap, "live").items()}.items() <= out["acme/s1"].items()
    assert "--template-primary: #b91c1c;" in golden.compile_site(snap).files["style.css"].decode()


def test_read_only_table_rejects_writes(dynamodb_table):
    ro = golden.ReadOnlyTable(dynamodb_table)
    for name in ("put_item", "update_item", "delete_item", "batch_writer", "meta"):
        with pytest.raises(PermissionError):
            getattr(ro, name)
    assert ro.get_item(Key={"pk": "TENANT#x", "sk": "TENANT"}).get("Item") is None


def test_from_table_records_a_broken_site_and_continues(dynamodb_table):
    _seed(dynamodb_table)
    dynamodb_table.put_item(Item={"pk": "TENANT#acme", "sk": "SITE_META#s3", "name": "Bad", "slug": "bad",
                                  "status": "published", "template_id": "no-such-template"})
    out = golden.table_hashes(dynamodb_table)
    assert "error" in out["acme/s3"] and "live/index.html" in out["acme/s1"]


@pytest.mark.parametrize("billing, state", [(None, "off"), ("true", "on")])
def test_from_table_prints_billing_state_to_stderr(dynamodb_table, monkeypatch, capsys, billing, state):
    """JIN-168: --from-table resolves tier features from the shell; it names the billing state on
    stderr (stdout stays pure JSON)."""
    import boto3

    if billing:
        monkeypatch.setenv("BILLING_ENABLED", billing)
    _seed(dynamodb_table)
    monkeypatch.setattr(boto3, "resource", lambda *a, **k: type("R", (), {"Table": lambda self, n: dynamodb_table})())
    assert golden.main(["--from-table", "9host-main", "--tenant", "beta"]) == 0
    out = capsys.readouterr()
    assert out.err.startswith(f"BILLING_ENABLED: {state} ")
    assert set(json.loads(out.out)) == {"beta/s9"}
