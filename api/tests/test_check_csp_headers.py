"""JIN-135 (CSP plan rev 3, §7.4): scripts/check_csp_headers.sh passes each phase's headers and catches drift.

Drives the script offline through its CHECK_CSP_FETCH hook with a fake fetcher, so no network is used.
"""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_csp_headers.sh"
API = "https://abcdefghij.execute-api.us-east-1.amazonaws.com"
EMBEDS = "https://www.youtube-nocookie.com https://player.vimeo.com https://www.google.com"


def app_csp(origin, style_extra=(), font_extra=()):
    return "; ".join([
        "default-src 'self'", "script-src 'self'",
        " ".join(["style-src 'self'", origin, "'unsafe-inline'", API, *style_extra]),
        " ".join(["font-src 'self'", origin, *font_extra]),
        "img-src 'self' data: https:",
        f"connect-src 'self' {API} https://cognito-idp.us-east-1.amazonaws.com "
        "https://9host-media.s3.amazonaws.com https://9host-media.s3.us-east-1.amazonaws.com",
        f"frame-src 'self' {EMBEDS}", "object-src 'none'", "base-uri 'self'", "form-action 'self'",
        "frame-ancestors 'none'"])


def site_csp(script_src="'none'"):
    return (f"default-src 'self'; script-src {script_src}; style-src 'self' 'unsafe-inline'; "
            f"img-src 'self' data: https:; font-src 'self'; media-src 'self'; frame-src {EMBEDS}; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")


LANDING = ("default-src 'self'; script-src 'none'; style-src 'self'; font-src 'self'; img-src 'self' data:; "
           "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
PREVIEW = site_csp("'sha256-Tes8tuCbHAdoo8BVSo8mXrCoxfHDKA6qAGeSAP/lqxE='")
STAGE_RSMS = app_csp("https://stage.echo9.net", ["https://rsms.me"], ["https://rsms.me"])
STAGE = app_csp("https://stage.echo9.net")
PROD_TRANSITIONAL = app_csp("https://app.echo9.net", ["https://fonts.googleapis.com", "https://rsms.me"],
                            ["https://fonts.gstatic.com", "https://rsms.me"])
PROD = app_csp("https://app.echo9.net")
RO, ENF = "Content-Security-Policy-Report-Only", "Content-Security-Policy"

URLS = {"stage": "https://stage.echo9.net/", "app": "https://app.echo9.net/", "site": "https://jinks4.echo9.net/",
        "preview": "https://jinks4.echo9.net/preview/", "custom": "https://jinks.ca/",
        "landing": "https://echo9.net/", "landing_www": "https://www.echo9.net/",
        "landing_preview": "https://preview.echo9.net/"}


def phase_headers(phase):
    sites = {"site": site_csp(), "preview": PREVIEW, "custom": site_csp(), "landing": LANDING,
             "landing_www": LANDING, "landing_preview": LANDING}
    h = {k: {} for k in URLS}
    # T-33: preview.echo9.net has its own headers policy, which adds X-Robots-Tag to the landing CSP.
    robots = {"X-Robots-Tag": "noindex, nofollow"}
    h["landing_preview"] = dict(robots)
    if phase == "none":
        return h
    site_header = RO if phase == "pr-a" else ENF
    for k, v in sites.items():
        h[k] = {site_header: v}
    h["landing_preview"].update(robots)
    if phase in ("pr-a", "pr-b"):
        h["stage"] = {RO: STAGE}
    elif phase == "pr-c":
        h["stage"], h["app"] = {ENF: STAGE}, {RO: PROD_TRANSITIONAL}
    else:
        h["stage"], h["app"] = {ENF: STAGE}, {ENF: PROD}
    return h


def run(tmp_path, phase, headers, **env):
    data = tmp_path / "headers.json"
    data.write_text(json.dumps({URLS[k]: v for k, v in headers.items()}))
    fake = tmp_path / "fake_fetch.py"
    fake.write_text(
        "import json, sys\n"
        f"h = json.load(open({str(data)!r})).get(sys.argv[1], {{}})\n"
        "print('HTTP/2 403' if sys.argv[1].endswith('/preview/') else 'HTTP/2 200')\n"
        "for k, v in h.items():\n    print(f'{k.lower()}: {v}')\n")
    return subprocess.run(
        ["bash", str(SCRIPT), phase], capture_output=True, text=True, timeout=60,
        env={"PATH": "/usr/bin:/bin", "CHECK_CSP_FETCH": f"{sys.executable} {fake}", "MAX_WAIT": "0",
             "RETRY_EVERY": "0", **env})


pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


@pytest.mark.parametrize("phase", ["none", "pr-a", "pr-b", "pr-c", "pr-d"])
def test_each_phase_passes_with_its_planned_headers(tmp_path, phase):
    r = run(tmp_path, phase, phase_headers(phase))
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"PASS ({phase})" in r.stdout


def test_pr_a_with_rsms_when_pr0b_is_not_on_stage(tmp_path):
    h = phase_headers("pr-a")
    h["stage"] = {RO: STAGE_RSMS}
    assert run(tmp_path, "pr-a", h).returncode == 1
    assert run(tmp_path, "pr-a", h, STAGE_RSMS="1").returncode == 0


@pytest.mark.parametrize("phase,surface,headers,why", [
    ("pr-a", "app", {RO: PROD_TRANSITIONAL}, "unexpected Content-Security-Policy-Report-Only"),
    ("pr-a", "stage", {ENF: STAGE_RSMS}, "enforcing header present"),
    ("pr-a", "site", {}, "Content-Security-Policy-Report-Only missing"),
    ("pr-b", "landing", {RO: LANDING}, "Content-Security-Policy missing"),
    ("pr-b", "preview", {ENF: site_csp()}, "not a single sha256 hash"),
    ("pr-b", "custom", {ENF: site_csp("'self'")}, "script-src is not 'none'"),
    ("pr-b", "site", {ENF: site_csp() + "; report-uri https://r.example"}, "report-uri/report-to present"),
    ("pr-c", "stage", {ENF: STAGE_RSMS}, "rsms.me present"),
    ("pr-c", "app", {RO: PROD}, "Google Fonts host missing"),
    ("pr-d", "app", {ENF: PROD_TRANSITIONAL}, "Google Fonts host present"),
    ("pr-d", "app", {ENF: PROD.replace(API, "https://api.example.com")}, "API host missing from style-src"),
    ("pr-d", "landing", {ENF: LANDING.replace("frame-ancestors 'none'", "frame-ancestors 'self'")},
     "frame-ancestors is not 'none'"),
    ("pr-c", "landing_www", {}, "Content-Security-Policy missing"),
    ("pr-c", "landing_preview", {"X-Robots-Tag": "noindex, nofollow"}, "Content-Security-Policy missing"),
])
def test_drift_fails(tmp_path, phase, surface, headers, why):
    h = phase_headers(phase)
    h[surface] = headers
    r = run(tmp_path, phase, h)
    assert r.returncode == 1, r.stdout
    assert why in r.stdout, r.stdout


def test_unknown_phase_prints_usage(tmp_path):
    r = subprocess.run(["bash", str(SCRIPT), "pr-z"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 2 and "Usage" in r.stdout
