"""Font catalogue and @font-face delivery (ADR-0004 §2, T-42)."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from blocks import DocValidationError
from fonts import catalog
from fonts.catalog import (
    FONT_CATALOG_VERSION,
    FONTS,
    font_face_css,
    font_family_css,
    font_files,
    site_font_base,
    used_font_keys,
    validate_font_key,
)

API = Path(__file__).resolve().parents[1]
ROOT = API.parent
FILES = API / "fonts" / "files"
LICENSES = API / "fonts" / "LICENSES"
FONTS_DOC = ROOT / "docs" / "FONTS.md"
FIXTURES = API / "tests" / "fixtures" / "fonts"

WEB = {k: f for k, f in FONTS.items() if f.styles}
SYSTEM = {k: f for k, f in FONTS.items() if not f.styles}


# --- catalogue shape (§2.1) -------------------------------------------------------------------

def test_catalogue_size_and_mix():
    assert 20 <= len(WEB) <= 30
    assert len(WEB) == 24
    assert sum(f.category == "mono" for f in WEB.values()) >= 2
    assert sum(f.category == "display" for f in WEB.values()) >= 4
    assert set(SYSTEM) == {"system-sans", "system-serif", "system-mono"}


def test_adr_font_list():
    assert set(WEB) == {
        "inter", "open-sans", "figtree", "montserrat", "poppins", "nunito", "work-sans", "dm-sans",
        "source-sans-3", "ibm-plex-sans", "merriweather", "playfair-display", "lora", "libre-baskerville",
        "eb-garamond", "source-serif-4", "fraunces", "oswald", "bebas-neue", "abril-fatface",
        "dm-serif-display", "caveat", "jetbrains-mono", "ibm-plex-mono",
    }


def test_keys_roles_and_licences():
    for key, font in FONTS.items():
        assert re.fullmatch(r"[a-z0-9-]{2,40}", key), key
        assert font.roles in (("heading", "body"), ("heading",)), key
        assert ("body" in font.roles) == (font.category != "display"), key
        assert font.stack and '"' not in font.family and ";" not in font.stack + font.family, key
        if font.styles:
            assert font.licence in ("OFL-1.1", "Apache-2.0"), key
            assert font.subsets == ("latin", "latin-ext"), key


def test_styles_match_adr():
    std = (("normal", 400), ("italic", 400), ("normal", 700))
    assert FONTS["oswald"].styles == (("normal", 400), ("normal", 700))
    assert FONTS["caveat"].styles == (("normal", 400), ("normal", 700))
    assert FONTS["dm-serif-display"].styles == (("normal", 400), ("italic", 400))
    assert FONTS["bebas-neue"].styles == (("normal", 400),)
    assert FONTS["abril-fatface"].styles == (("normal", 400),)
    for key in ("lora", "merriweather", "source-serif-4"):  # optional 700 italic for body serifs
        assert FONTS[key].styles == std + (("italic", 700),)
    for key, font in WEB.items():
        if font.category != "display" and key not in ("lora", "merriweather", "source-serif-4"):
            assert font.styles == std, key


def test_every_catalogue_file_exists_and_is_woff2():
    expected = set()
    for key in WEB:
        for name in font_files([key]):
            expected.add(name)
            path = FILES / name
            assert path.is_file(), f"missing font file {name}"
            assert path.read_bytes()[:4] == b"wOF2", f"{name} is not woff2"
    # No stray files: everything shipped is referenced by the catalogue.
    assert {p.name for p in FILES.iterdir()} == expected
    assert expected == set(catalog.ALL_FILES)


def test_total_font_payload_under_budget():
    assert sum(p.stat().st_size for p in FILES.iterdir()) < 4.5 * 1024 * 1024


def test_every_web_font_has_licence_text_and_doc_row():
    doc = FONTS_DOC.read_text()
    rows = {m.group(1): m.group(0) for m in re.finditer(r"^\| `([a-z0-9-]+)` \|.*$", doc, re.M)}
    for key, font in FONTS.items():
        assert key in rows, f"docs/FONTS.md has no row for {key}"
        if font.styles:
            text = (LICENSES / f"{key}.txt").read_text()
            assert "SIL OPEN FONT LICENSE" in text or "Apache License" in text, key
            assert font.licence in rows[key] and font.family in rows[key], key
    assert set(rows) == set(FONTS)


# --- validation (§1.1, §7) --------------------------------------------------------------------

def test_validate_font_key_accepts_catalogue_keys_by_role():
    assert validate_font_key("inter", "body", "style.body_font") == "inter"
    assert validate_font_key("bebas-neue", "heading", "style.heading_font") == "bebas-neue"
    assert validate_font_key("system-serif", "body", "style.body_font") == "system-serif"


@pytest.mark.parametrize("value,role,message", [
    ("comic-sans", "body", "unknown font"),
    ("Inter", "body", "unknown font"),
    ("lato", "heading", "unknown font"),
    ("x" * 41, "heading", "unknown font"),
    ("bebas-neue", "body", "heading-only font"),
    ("caveat", "body", "heading-only font"),
    (123, "body", "must be a font key"),
    ('inter";}body{', "body", "unknown font"),
])
def test_validate_font_key_rejects(value, role, message):
    with pytest.raises(DocValidationError) as e:
        validate_font_key(value, role, "style.body_font")
    assert e.value.path == "style.body_font"
    assert message in e.value.message


def test_font_family_css():
    assert font_family_css("inter") == '"Inter", ' + catalog.SANS_STACK
    assert font_family_css("system-serif") == catalog.SERIF_STACK
    assert font_family_css("nope") is None


# --- used keys (§2.4 precedence) --------------------------------------------------------------

def test_used_font_keys_from_style():
    assert used_font_keys({"heading_font": "playfair-display", "body_font": "inter"}) == ("inter", "playfair-display")
    assert used_font_keys({"heading_font": "inter", "body_font": "inter"}) == ("inter",)


def test_used_font_keys_ignores_free_text_system_and_wrong_roles():
    assert used_font_keys(None) == ()
    assert used_font_keys({}) == ()
    assert used_font_keys({"body_font": "system-sans", "heading_font": "system-serif"}) == ()
    assert used_font_keys({"body_font": "Georgia, serif"}) == ()
    assert used_font_keys({"body_font": "bebas-neue"}) == ()  # display faces are heading-only
    assert used_font_keys("inter") == ()


def test_used_font_keys_tokens_only_for_schema_2():
    tokens = {"heading_font": "lora", "body_font": "inter"}
    assert used_font_keys(None, tokens) == ()                  # stored tokens are free text (§1.5)
    assert used_font_keys(None, tokens, tokens_schema=1) == ()
    assert used_font_keys(None, tokens, tokens_schema=2) == ("inter", "lora")
    # Site style beats the token key by key.
    assert used_font_keys({"body_font": "figtree"}, tokens, tokens_schema=2) == ("figtree", "lora")
    assert used_font_keys({"body_font": "system-sans"}, tokens, tokens_schema=2) == ("lora",)


# --- @font-face (§2.4) ------------------------------------------------------------------------

def test_font_face_css_empty():
    assert font_face_css([], "/media/acme/_fonts/v1/") == ""
    assert font_face_css(["system-sans", "nope"], "/media/acme/_fonts/v1/") == ""


def test_font_face_css_rule_shape():
    base = site_font_base("acme")
    assert base == f"/media/acme/_fonts/{FONT_CATALOG_VERSION}/"
    css = font_face_css(["inter"], base)
    assert css.startswith("\n") and css.endswith("\n")
    rules = css.strip().split("\n")
    assert len(rules) == 6  # 3 styles x 2 subsets
    assert rules[1] == (
        '@font-face{font-family:"Inter";font-style:normal;font-weight:400;font-display:swap;'
        'src:url("/media/acme/_fonts/v1/inter-latin-400-normal.woff2") format("woff2");'
        f'unicode-range:{catalog.UNICODE_RANGES["latin"]}}}'
    )
    assert all("font-display:swap" in r for r in rules)
    # Sorted by key, then subset, weight, style.
    assert [re.search(r"inter-[a-z-]+-\d+-[a-z]+", r).group(0) for r in rules] == [
        "inter-latin-400-italic", "inter-latin-400-normal", "inter-latin-700-normal",
        "inter-latin-ext-400-italic", "inter-latin-ext-400-normal", "inter-latin-ext-700-normal",
    ]


def test_font_face_css_order_is_key_subset_weight_style():
    css = font_face_css(["lora", "inter"], "/f/")
    names = re.findall(r'url\("/f/([^"]+)"\)', css)
    assert names == list(font_files(["inter", "lora"]))
    assert names[0] == "inter-latin-400-italic.woff2"
    assert names[-1] == "lora-latin-ext-700-normal.woff2"
    keyed = [(n.split("-latin")[0], "latin-ext" if "-latin-ext-" in n else "latin",
              int(re.search(r"-(\d+)-", n).group(1)), n.rsplit("-", 1)[1]) for n in names]
    assert keyed == sorted(keyed)


def test_single_weight_families_declare_weight_range():
    for key in ("bebas-neue", "abril-fatface", "dm-serif-display"):
        css = font_face_css([key], "/f/")
        assert css and all("font-weight:100 900;" in r for r in css.strip().split("\n")), key
    for key in ("inter", "oswald", "caveat"):
        assert "100 900" not in font_face_css([key], "/f/"), key


def test_font_files_matches_font_face_css():
    css = font_face_css(["caveat", "inter"], "/x/")
    assert re.findall(r'url\("/x/([^"]+)"\)', css) == list(font_files(["inter", "caveat"]))
    assert font_files(["system-mono", "nope"]) == ()


def test_font_face_css_never_emits_third_party_or_absolute_urls():
    css = font_face_css(list(FONTS), site_font_base("acme"))
    for needle in ("fonts.googleapis.com", "fonts.gstatic.com", "@import", 'url("http', "url(http", "//"):
        assert needle not in css.replace("/media/acme/_fonts/v1/", ""), needle


# --- shared goldens with the TypeScript mirror ------------------------------------------------

def test_shared_goldens_match():
    cases = sorted(FIXTURES.glob("*.json"))
    assert cases, "no font fixtures"
    for case in cases:
        spec = json.loads(case.read_text())
        assert font_face_css(spec["keys"], spec["font_base"]) == case.with_suffix(".css.txt").read_text(), case.name


# --- frontend export (§2.1) -------------------------------------------------------------------

def test_frontend_export_has_no_drift():
    committed = (ROOT / "frontend" / "src" / "editor" / "font-catalog.json").read_text()
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_font_catalog.py"), "--stdout"],
        check=True, capture_output=True, text=True,
    ).stdout
    assert committed == out, "font-catalog.json is stale: run scripts/export_font_catalog.py"
    data = json.loads(committed)
    assert data["version"] == FONT_CATALOG_VERSION
    assert [f["key"] for f in data["fonts"]] == list(FONTS)


def test_font_file_path_rejects_non_catalogue_names():
    assert catalog.font_file_path("inter-latin-400-normal.woff2") == str(FILES / "inter-latin-400-normal.woff2")
    for bad in ("../catalog.py", "inter-latin-900-normal.woff2", "", "x/inter-latin-400-normal.woff2"):
        with pytest.raises(ValueError):
            catalog.font_file_path(bad)


def test_lambda_package_copies_fonts():
    script = (ROOT / "scripts" / "build-lambda-package.sh").read_text()
    assert 'cp -R "$ROOT/api/fonts" "$OUT/fonts"' in script
    assert '"$OUT/fonts"' in script.split("find", 1)[1]


@pytest.mark.parametrize("workflow", ["dev.yml", "main.yml"])
def test_spa_deploy_uploads_fonts_as_woff2(workflow):
    """The editor loads /fonts/{version}/ from the SPA bucket; don't rely on the runner's MIME map."""
    text = (ROOT / ".github" / "workflows" / workflow).read_text()
    full = re.findall(r"aws s3 sync frontend/dist/ (s3://[\w-]+/) --delete(.*)", text)
    assert full
    for bucket, flags in full:
        assert '--exclude "fonts/*"' in flags, bucket
        assert (f"aws s3 sync frontend/dist/fonts/ {bucket}fonts/ --delete --content-type font/woff2 "
                '--cache-control "public, max-age=31536000, immutable"') in text, bucket


def test_catalog_module_is_pure():
    src = (API / "fonts" / "catalog.py").read_text()
    for banned in ("import boto3", "os.environ", "os.getenv", "import datetime", "from datetime",
                   "import requests", "urllib", "open("):
        assert banned not in src, banned
