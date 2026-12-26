"""JIN-457 / JIN-466: scripts/seed_demo_sites.py against the REAL API handler (moto DynamoDB + S3).

The unit tests (test_seed_demo_sites.py) use an in-memory fake that accepts anything; these run the seeder
through ``handler.lambda_handler`` so the request shapes, ordering and convergence are checked against the
code that serves prod. Adapted from Aurelius's review harness on JIN-466.
"""
import contextlib
import copy
import io
import json
import pathlib
import sys

import boto3
import pytest

import handler
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, cognito, rsa_key  # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import seed_demo_sites as seed  # noqa: E402
import seed_templates  # noqa: E402

EXAMPLE = json.loads((ROOT / "demo-sites" / "content" / "_example.json").read_text())
CONTENT_FILES = sorted((ROOT / "demo-sites" / "content").glob("*.json"))


class HandlerApi:
    """``seed.Api`` look-alike that calls the real Lambda handler; uploads go straight to moto S3."""

    def __init__(self, token, fail=None):
        self.token, self.calls, self.fail = token, [], fail or (lambda m, p: None)

    def call(self, method, path, body=None, ok=(200, 201, 204)):
        self.calls.append((method, path))
        forced = self.fail(method, path)
        if forced:
            raise seed.ApiError(method, path, forced, {"error": "injected"})
        event = {"rawPath": path, "requestContext": {"http": {"method": method}, "requestId": "r"},
                 "headers": {"x-tenant-slug": seed.TENANT, "authorization": f"Bearer {self.token}"}}
        if body is not None:
            event["body"] = json.dumps(body)
        resp = handler.lambda_handler(event, None)
        parsed = json.loads(resp["body"]) if resp.get("body") else {}
        if resp["statusCode"] not in ok:
            raise seed.ApiError(method, path, resp["statusCode"], parsed)
        return parsed

    def upload(self, presigned, file):
        self.calls.append(("S3POST", presigned["key"]))
        boto3.client("s3", region_name="us-east-1").put_object(
            Bucket="9host-media", Key=presigned["key"], Body=file.read_bytes())

    def writes(self):
        return [(m, p) for m, p in self.calls if m != "GET"]


@pytest.fixture
def env(api, tmp_path):  # noqa: F811
    store = DynamoDBTenantStore(api.table)
    with contextlib.redirect_stdout(io.StringIO()):
        seed_templates.seed(store)
    head = store.get_template("musician-band")
    api.table.update_item(Key={"pk": "TENANT#_platform", "sk": "TEMPLATE#musician-band"},
                          UpdateExpression="SET published_version = :v",
                          ExpressionAttributeValues={":v": head["latest_version"]})
    api.table.put_item(Item={"pk": "TENANT#e9demo", "sk": "TENANT", "tier": "VIP", "name": "E9 demo"})
    store.put_member("e9demo", {"sub": "seed-1", "role": "admin", "name": "Seed"})
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="9host-sites")
    (tmp_path / "content").mkdir()
    (tmp_path / "assets" / "musician-band").mkdir(parents=True)
    for m in EXAMPLE["media"]:
        (tmp_path / "assets" / "musician-band" / m["file"]).write_bytes(b"RIFF....WEBP" + m["ref"].encode())
    write(tmp_path, EXAMPLE)
    return type("Env", (), {"tree": tmp_path, "token": cognito(api.key, "seed-1"), "store": store,
                            "latest": head["latest_version"]})


def write(tree, content):
    (tree / "content" / "musician-band.json").write_text(json.dumps(content))


def run(env, *extra, fail=None):
    h = HandlerApi(env.token, fail)
    return seed.main(["--content-dir", str(env.tree), *extra], env={}, api_factory=lambda: h), h


def media_keys():
    """The site's uploaded media (the tenant's copied fonts under ``_fonts/`` excluded)."""
    s3 = boto3.client("s3", region_name="us-east-1")
    return sorted(o["Key"] for o in s3.list_objects_v2(Bucket="9host-media").get("Contents", [])
                  if "/_fonts/" not in o["Key"])


def live_html():
    s3 = boto3.client("s3", region_name="us-east-1")
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket="9host-sites").get("Contents", [])]
    return {k: s3.get_object(Bucket="9host-sites", Key=k)["Body"].read().decode()
            for k in keys if "/current/" in k and k.endswith(".html")}


def test_apply_dry_run_and_rerun_against_the_real_api(env, capsys):
    code, h = run(env, "--apply")
    assert code == 0, capsys.readouterr().err
    site = env.store.list_sites("e9demo")[0]
    assert site["slug"] == "musician-band" and site["template_id"] == "musician-band"
    assert int(site["template_version"]) == int(env.latest) and site.get("published_version")
    pages = {p["path"]: p for p in env.store.list_content("e9demo", site["id"], "PAGE")}
    assert set(pages) == {"_home", "discography", "blocks"}
    assert all(p["status"] == "PUBLISHED" for p in pages.values())
    assert pages["blocks"]["seo"]["noindex"] is True
    media = env.store.list_content("e9demo", site["id"], "MEDIA")
    assert len(media) == 3 and len(media_keys()) == 3
    hero = next(m for m in media if m["s3_key"].endswith("-hero-stage.webp"))
    assert hero["id"] in pages["_home"]["doc"]  # @hero-stage resolved to the server id
    html = live_html()
    assert any(k.endswith("/current/index.html") for k in html)
    assert any(hero["s3_key"] in v for v in html.values())
    # JIN-550: the logo is stored out of the gallery; the photos stay in (true is stored as no key)
    logo = next(m for m in media if m["s3_key"].endswith("-logo.webp"))
    assert logo["in_gallery"] is False and all("in_gallery" not in m for m in media if m is not logo)
    gallery = [v for k, v in html.items() if k.endswith("/current/gallery/index.html")]
    grid = gallery[0].split("<main", 1)[1].split("</main>", 1)[0]  # the header logo is outside <main>
    assert hero["s3_key"] in grid and logo["s3_key"] not in grid

    capsys.readouterr()
    code, dry = run(env)
    assert code == 0 and dry.writes() == []
    assert "  0 change(s) planned" in capsys.readouterr().out
    published = env.store.list_sites("e9demo")[0]["published_version"]
    code, again = run(env, "--apply")
    assert code == 0
    # JIN-482: everything the API stores compares equal to the file, so nothing is written or published
    assert again.writes() == []
    assert "  0 change(s) applied" in capsys.readouterr().out
    assert env.store.list_sites("e9demo")[0]["published_version"] == published
    assert len(media_keys()) == 3 and len(env.store.list_sites("e9demo")) == 1

    c = copy.deepcopy(EXAMPLE)
    c["pages"][1]["blocks"][0]["props"]["heading"] = "Low Orbit (deluxe)"
    c["style"]["accent"] = "#ffffff"
    write(env.tree, c)
    code, changed = run(env, "--apply")
    assert code == 0
    sid = site["id"]
    assert changed.writes() == [("PUT", f"/api/tenant/sites/{sid}"), ("PUT", f"/api/tenant/sites/{sid}/pages/discography"),
                                ("POST", f"/api/tenant/sites/{sid}/publish")]
    assert int(env.store.list_sites("e9demo")[0]["published_version"]) == int(published) + 1
    code, again = run(env, "--apply")
    assert code == 0 and again.writes() == []


def test_a_failed_run_keeps_the_old_image_for_the_live_pages(env, capsys):
    """JIN-466 finding 1, against the real handlers: replace an image, then fail before publish."""
    assert run(env, "--apply")[0] == 0
    old_key = next(k for k in media_keys() if k.endswith("-hero-stage.webp"))
    c = copy.deepcopy(EXAMPLE)
    c["media"][1]["file"] = "hero-stage-v2.webp"
    (env.tree / "assets" / "musician-band" / "hero-stage-v2.webp").write_bytes(b"RIFF....WEBPv2")
    write(env.tree, c)
    code, _ = run(env, "--apply", fail=lambda m, p: 500 if (m == "PUT" and p.endswith("/pages/_home")) else None)
    assert code == 1
    assert old_key in media_keys()  # the live site still points at it, so it must still exist
    assert any(old_key in v for v in live_html().values())

    code, _ = run(env, "--apply")
    assert code == 0
    assert old_key not in media_keys()  # removed once the new pages were published
    stale = [k for k, v in live_html().items() if old_key in v]
    assert not stale, stale


@pytest.mark.parametrize("path", CONTENT_FILES, ids=lambda p: p.stem)
def test_logos_stay_out_of_the_gallery(path):
    """JIN-550: the header logo and every LogoRow logo are kept off /gallery/ and Gallery source=all, where
    they would be cropped into photo tiles. Photos stay in."""
    content = seed.strip_notes(json.loads(path.read_text()))
    logos = {r for p in content["pages"] for b in seed.iter_blocks(p["blocks"]) if b.get("type") == "LogoRow"
             for r in seed.media_refs(b)}
    if content["site"].get("logo"):
        logos.add(content["site"]["logo"])
    assert logos, "every demo site shows logos"
    media = {m["ref"]: m for m in content.get("media") or []}
    assert [r for r in sorted(logos) if media[r].get("in_gallery") is not False] == []
    photos = [r for r in media if media[r].get("in_gallery", True)]
    assert photos and not set(photos) & logos
