"""JIN-457: scripts/seed_demo_sites.py (demo sites from demo-sites/content/*.json) and scripts/cognito_srp.py.

The seeder runs against an in-memory fake of the 9host API: dry run reads only, --apply converges
(creates, updates, deletes, re-runs upload nothing twice), media refs resolve to server ids, every call is
scoped to tenant e9demo, and failures exit non-zero.
"""
import copy
import hashlib
import hmac
import importlib.util
import io
import json
import pathlib
import secrets
import sys
import urllib.error
from datetime import datetime, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


srp = _load("cognito_srp")
seed = _load("seed_demo_sites")
EXAMPLE = json.loads((ROOT / "demo-sites" / "content" / "_example.json").read_text())
ALL_BLOCKS = {b: True for b in ("Banner", "ButtonGroup", "CallToAction", "CardGrid", "Columns", "Divider", "Embed",
                                "EventList", "FAQ", "Features", "Gallery", "Hero", "Image", "ImageText", "LinkList",
                                "LogoRow", "PostList", "PricingTable", "RichText", "SocialLinks", "Spacer", "Stats",
                                "Team", "Testimonials")}


# --- fake API --------------------------------------------------------------------------------------

class FakeApi:
    """The subset of /api/tenant/... the seeder uses, in memory. Records every call.

    Like the API: writes stamp ``updated_at``, a publish stamps ``published_at`` and ``updated_at`` with
    the same time, the page list leaves ``doc`` out, a site PUT ``null`` removes a field, and the detail
    says ``template_update_available`` while the site is pinned below the template's published v2. Media
    ``in_gallery`` (JIN-550) is stored only when false and read back as true otherwise; with
    ``gallery_api=False`` it is the API before JIN-552, which drops the field and never returns it."""

    TEMPLATE_PUBLISHED = 2

    def __init__(self, allowed=None, template="musician-band", fail=None, gallery_api=True):
        self.calls, self.uploads = [], []
        self.gallery_api = gallery_api
        self.sites, self.content = {}, {}
        self.allowed = ALL_BLOCKS if allowed is None else allowed
        self.template = template
        self.fail = fail or {}  # (method, path suffix) -> status
        self.n = 0
        self.t = 0

    def _id(self):
        self.n += 1
        return f"id{self.n:04d}"

    def now(self):
        self.t += 1
        return f"2026-12-24T{self.t // 3600:02d}:{self.t // 60 % 60:02d}:{self.t % 60:02d}+00:00"

    def publishes(self):
        return [p for m, p in self.writes() if m == "POST" and p.endswith("/publish")]

    def call(self, method, path, body=None, ok=(200, 201, 204)):
        self.calls.append((method, path, copy.deepcopy(body)))
        assert path.startswith("/api/tenant/sites"), path
        for (m, suffix), status in self.fail.items():
            if m == method and path.endswith(suffix):
                raise seed.ApiError(method, path, status, {"error": "boom"})
        parts = path.split("/")[4:]  # after /api/tenant/sites
        if not parts:
            if method == "GET":
                return {"sites": [{"id": k, "slug": v["slug"]} for k, v in self.sites.items()]}
            sid = self._id()
            self.sites[sid] = {"id": sid, "slug": body["slug"], "name": body["name"], "template_id": body["template_id"],
                               "template_version": 1, "editor": "blocks", "updated_at": self.now(),
                               "published_version": None}
            self.content[sid] = {"pages": {}, "posts": {}, "events": {}, "media": {}}
            return {"site": self._detail(sid)}
        sid, rest = parts[0], parts[1:]
        if not rest:
            if method == "GET":
                return {"site": self._detail(sid)}
            site = self.sites[sid]
            for k, v in body.items():
                if v is None or v == {} or (k == "home_page" and v == "_home"):
                    site.pop(k, None)
                else:
                    site[k] = copy.deepcopy(v)
            site["updated_at"] = self.now()
            return {"site": self._detail(sid)}
        kind = rest[0]
        if kind == "template-update":
            self.sites[sid].update(template_version=self.TEMPLATE_PUBLISHED, updated_at=self.now())
            return {"site": self._detail(sid)}
        if kind == "publish":
            site, now = self.sites[sid], self.now()
            site.update(published_version=(site.get("published_version") or 0) + 1, published_at=now,
                        updated_at=now, rolled_back_to=None, status="published")
            return {"publish": {"version": site["published_version"]}}
        if kind == "upload-url":
            key = f"e9demo/{sid}/{secrets.token_hex(4)}-{body['filename']}"
            return {"url": "https://s3.example/9host-media", "fields": {"key": key, "policy": "p"}, "key": key}
        store = self.content[sid][kind]
        if kind == "pages":
            key_of = lambda b: b["path"]  # noqa: E731
        else:
            key_of = None
        if len(rest) == 1:
            if method == "GET":
                return {kind: [self._out(kind, {k: x for k, x in v.items() if k != "doc"}) for v in store.values()]}
            item = self._in(kind, copy.deepcopy(body))
            if kind == "media":
                assert any(u["key"] == body["s3_key"] for u in self.uploads), "media row before upload"
            item_id = key_of(item) if key_of else self._id()
            item.setdefault("id", item_id)
            item["created_at"] = item["updated_at"] = self.now()
            store[item_id] = item
            return {kind[:-1] if kind != "media" else "media": self._out(kind, item)}
        item_id = rest[1]
        if method == "GET":
            return {kind[:-1]: copy.deepcopy(store[item_id])}
        if method == "DELETE":
            del store[item_id]
            return {}
        store[item_id].update(self._in(kind, copy.deepcopy(body)), updated_at=self.now())
        if kind == "media" and body.get("in_gallery") in (True, None) and "in_gallery" in body:
            store[item_id].pop("in_gallery", None)  # true is stored as no key
        return {kind[:-1]: self._out(kind, store[item_id])}

    def _in(self, kind, body):
        """A media body as stored: in_gallery only when false; the old API drops it."""
        if kind == "media" and "in_gallery" in body:
            if not self.gallery_api or body["in_gallery"] is not False:
                body = {k: v for k, v in body.items() if k != "in_gallery"}
        return body

    def _out(self, kind, item):
        if kind == "media" and self.gallery_api:
            return {"in_gallery": True, **item}
        return item

    def _detail(self, sid):
        s = dict(self.sites[sid])
        s["allowed_blocks"] = self.allowed
        s["template_id"] = s.get("template_id") or self.template
        s["template_update_available"] = (s.get("template_version") or 1) < self.TEMPLATE_PUBLISHED
        return s

    def upload(self, presigned, file):
        self.uploads.append({"key": presigned["key"], "file": file.name, "bytes": file.read_bytes()})

    def writes(self):
        return [(m, p) for m, p, _ in self.calls if m != "GET"]


@pytest.fixture
def tree(tmp_path):
    """A demo-sites dir with the worked example as musician-band.json and its three assets."""
    (tmp_path / "content").mkdir()
    (tmp_path / "assets" / "musician-band").mkdir(parents=True)
    for m in EXAMPLE["media"]:
        (tmp_path / "assets" / "musician-band" / m["file"]).write_bytes(b"RIFF....WEBP" + m["ref"].encode())
    write(tmp_path, EXAMPLE)
    return tmp_path


def write(tree, content):
    (tree / "content" / "musician-band.json").write_text(json.dumps(content))


def run(tree, fake, *extra, out=None):
    return seed.main(["--content-dir", str(tree), *extra], env={}, api_factory=lambda: fake)


# --- local checks ----------------------------------------------------------------------------------

def test_example_passes_offline_with_server_validators(tree, capsys):
    assert seed.main(["--content-dir", str(tree), "--offline"], env={}) == 0
    out = capsys.readouterr().out
    assert "content OK" in out and "Hero(layout=split-left,height=tall)" in out


def test_every_demo_site_passes_offline(capsys):
    """The real content files, not only _example: e.g. the one-disclaimer footer rule (JIN-497)."""
    assert seed.main(["--content-dir", str(ROOT / "demo-sites"), "--offline"], env={}) == 0, capsys.readouterr()


def test_disclaimer_in_text_only_is_accepted(tree, capsys):
    """JIN-497: the other allowed form: the disclaimer in footer.text and no echo9.net link."""
    c = copy.deepcopy(EXAMPLE)
    c["footer"]["text"] = "Demo site built on 9host by Echo9. All fictional."
    c["footer"]["links"] = [l for l in c["footer"]["links"] if "echo9.net" not in l["link"].get("url", "")]
    write(tree, c)
    assert seed.main(["--content-dir", str(tree), "--offline"], env={}) == 0, capsys.readouterr()


def test_files_starting_with_underscore_are_skipped(tmp_path):
    (tmp_path / "content").mkdir()
    (tmp_path / "content" / "_example.json").write_text("{not json")
    assert seed.content_files(tmp_path, None) == []


@pytest.mark.parametrize("mutate, message", [
    # JIN-497: the disclaimer appears exactly once: in footer.text or as the echo9.net link label, not both.
    (lambda c: c["footer"].update(text="Demo site built on 9host by Echo9. All fictional."), "once"),
    (lambda c: c["footer"].update(text="Built on 9host by Echo9", links=[]), "exact wording"),
    (lambda c: c["footer"]["links"][0].update(label="Echo9"), "Demo site built on 9host by Echo9"),
    (lambda c: c["footer"].update(links=[]), "https://echo9.net/"),
    # Codex P2 on #195: count occurrences, not presence; the disclaimer label only ever goes on the echo9 link.
    (lambda c: c["footer"]["links"].append(copy.deepcopy(c["footer"]["links"][0])), "appears 2 times"),
    (lambda c: c["footer"].update(columns=[{"title": "More", "links": [copy.deepcopy(c["footer"]["links"][0])]}]),
     "appears 2 times"),
    (lambda c: (c["footer"].update(text="Demo site built on 9host by Echo9. Demo site built on 9host by Echo9."),
                c["footer"]["links"][0].update(label="Echo9")), "appears 2 times"),
    (lambda c: c["footer"]["links"][0].update(link={"kind": "external", "url": "https://example.com/"}),
     "must point to https://echo9.net/"),
    (lambda c: c["pages"][2]["seo"].pop("noindex"), "must be noindex"),
    (lambda c: c["pages"][0]["blocks"][0]["props"].update(image={"media_id": "@nope"}), "@nope"),
    (lambda c: c.update(bogus=1), "$.bogus: unknown key"),
    (lambda c: c["pages"].append(copy.deepcopy(c["pages"][1])), "listed twice"),
    (lambda c: c["pages"][1].update(path="gallery"), "not a valid page path"),
    (lambda c: c["pages"][1]["seo"].pop("description"), "title and description are required"),
    (lambda c: c["media"][0].update(file="Logo.PNG"), ".webp"),
    (lambda c: c["media"].append({"ref": "x", "file": "missing.webp", "caption": "c"}), "not found"),
    (lambda c: c["site"].update(slug="other"), "must match the file name"),
    (lambda c: c["style"].update(palette="nope"), "unknown palette"),
    (lambda c: c["pages"][0]["blocks"][0]["props"].update(layout="sideways"), "pages[_home]"),
    (lambda c: c["header"].update(layout="diagonal"), "header"),
    (lambda c: c.update(page_order=["_home"]), "page_order"),
    (lambda c: c["events"].append(dict(c["events"][0])), "listed twice"),
    # JIN-466 finding 3: everything the API would reject mid-apply is caught first
    (lambda c: c["pages"][1].update(path="disco_graphy"), "not a valid page path"),
    (lambda c: c["pages"][1].update(path="discography-"), "not a valid page path"),
    (lambda c: c["pages"][1].update(path="settings"), "reserved page path"),
    (lambda c: c["pages"][1]["seo"].update(title="t" * 71), "longer than 70"),
    (lambda c: c["pages"][1]["seo"].update(description="d" * 201), "longer than 200"),
    (lambda c: c["events"][0].update(event_date="e" * 41), "longer than 40"),
    (lambda c: c["media"][0].update(caption="c" * 501), "longer than 500"),
    (lambda c: c["media"][1].update(sort_order="first"), "whole number"),
    (lambda c: c.update(page_order=[1, "discography", "blocks"]), "page_order"),
    (lambda c: c["posts"][0].update(slug="low_orbit"), "posts[0].slug"),
    (lambda c: c["pages"][1].update(title="p" * 201), "longer than 200"),
    # JIN-550: the API's strict bool; null, "false" and 0 are not false
    (lambda c: c["media"][0].update(in_gallery="false"), "media[0].in_gallery: must be true or false"),
    (lambda c: c["media"][0].update(in_gallery=None), "media[0].in_gallery: must be true or false"),
    (lambda c: c["media"][1].update(in_gallery=0), "media[1].in_gallery: must be true or false"),
])
def test_invalid_content_exits_2_before_any_call(tree, mutate, message, capsys):
    c = copy.deepcopy(EXAMPLE)
    mutate(c)
    write(tree, c)
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 2
    assert message in capsys.readouterr().err
    assert fake.calls == []


def test_notes_are_stripped_and_presets_expand():
    presets = seed.load_presets()
    assert presets[0]["midnight"] == {"primary": "#8ab4ff", "secondary": "#c084fc", "accent": "#fbbf24",
                                      "bg": "#0b1020", "text": "#e5e7eb"}
    assert presets[1]["poster"] == {"heading_font": "bebas-neue", "body_font": "work-sans"}
    assert len(presets[0]) == 12 and len(presets[1]) == 10
    style = seed.expand_style({"palette": "midnight", "pairing": "poster", "accent": "#ffffff", "radius": "md"}, presets)
    assert style["accent"] == "#ffffff" and style["primary"] == "#8ab4ff" and style["heading_font"] == "bebas-neue"
    assert "palette" not in style and "pairing" not in style
    assert seed.strip_notes({"_a": 1, "b": [{"_c": 2, "d": 3}]}) == {"b": [{"d": 3}]}


def test_text_caps_match_the_content_api():
    import content_handler
    assert all(content_handler.TEXT_CAPS[k] == v for k, v in seed.TEXT_CAPS.items())
    middleware = __import__("middleware")
    for ok in ("a", "disco-graphy", "a1"):
        assert seed.PATH_RE.match(ok) and middleware.SLUG_PATTERN.match(ok)
    for bad in ("disco_graphy", "trailing-", "-lead", "Upper"):
        assert not seed.PATH_RE.match(bad) and not middleware.SLUG_PATTERN.match(bad)


def test_file_of_strips_the_upload_prefix():
    assert seed._file_of("e9demo/site-1/0a1b2c3d-hero-stage.webp") == "hero-stage.webp"
    assert seed._file_of("e9demo/site-1/hero-stage.webp") == "hero-stage.webp"


# --- dry run and apply -----------------------------------------------------------------------------

def test_dry_run_on_a_new_site_only_reads(tree, capsys):
    fake = FakeApi()
    assert run(tree, fake) == 0
    assert fake.writes() == [] and fake.uploads == []
    out = capsys.readouterr().out
    assert "+ site musician-band" in out and "+ page discography" in out and "Dry run only" in out


def test_apply_builds_the_site_and_resolves_media_refs(tree, capsys):
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    sid = next(iter(fake.sites))
    site, content = fake.sites[sid], fake.content[sid]
    assert site["template_id"] == "musician-band" and site["template_version"] == 2  # template-update ran
    assert {u["file"] for u in fake.uploads} == {"logo.webp", "hero-stage.webp", "record-sleeve.webp"}
    media_by_file = {seed._file_of(m["s3_key"]): m for m in content["media"].values()}
    assert all(m["status"] == "PUBLISHED" for m in media_by_file.values())
    home = content["pages"]["_home"]
    assert home["doc"]["content"][0]["props"]["image"] == {"media_id": media_by_file["hero-stage.webp"]["id"]}
    assert home["seo"]["image"] == {"media_id": media_by_file["hero-stage.webp"]["id"]}
    nested = home["doc"]["content"][2]["props"]["col_1"][0]["props"]["image"]["media_id"]
    assert nested == media_by_file["record-sleeve.webp"]["id"]
    assert content["pages"]["blocks"]["seo"]["noindex"] is True
    assert all(p["status"] == "PUBLISHED" for p in content["pages"].values())
    assert site["branding"] == {"logo_s3_key": media_by_file["logo.webp"]["s3_key"]}
    assert site["style"]["primary"] == "#8ab4ff" and site["style"]["body_font"] == "work-sans"
    assert site["page_order"] == ["_home", "discography", "blocks"] and site.get("home_page") is None
    assert [p["slug"] for p in content["posts"].values()] == ["low-orbit-is-out"]
    assert [e["title"] for e in content["events"].values()] == ["Friday late show"]
    assert fake.writes()[-1] == ("POST", f"/api/tenant/sites/{sid}/publish")
    # media rows are created only after their upload; settings that name media come after the media
    order = [p for _, p in fake.writes()]
    assert max(i for i, p in enumerate(order) if p.endswith("/media")) < order.index(f"/api/tenant/sites/{sid}")
    out = capsys.readouterr().out
    assert "used 8/24 allowed blocks" in out and "NOT USED:" in out and "Done." in out


def test_rerun_is_convergent_and_uploads_nothing_twice(tree):
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    sid = next(iter(fake.sites))
    first_uploads = len(fake.uploads)
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0
    assert len(fake.uploads) == first_uploads
    writes = fake.writes()
    assert not any(m == "POST" and p.endswith(("/media", "/posts", "/events", "/pages", "/upload-url")) for m, p in writes)
    assert not any(m == "DELETE" for m, _ in writes)
    assert len(fake.sites) == 1 and fake.sites[sid]["slug"] == "musician-band"


# --- JIN-482: a re-run with unchanged content changes nothing ------------------------------------------

def _seeded(tree):
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    fake.calls.clear()
    return fake, next(iter(fake.sites))


@pytest.mark.parametrize("mode", [(), ("--apply",)])
def test_unchanged_content_makes_no_change_and_does_not_publish(tree, capsys, mode):
    fake, sid = _seeded(tree)
    capsys.readouterr()
    assert run(tree, fake, *mode) == 0
    assert fake.writes() == [] and fake.publishes() == []
    out = capsys.readouterr().out
    assert "  0 change(s)" in out and "up to date" in out
    assert "template-update" not in out and "site settings" not in out and "page order" not in out


def test_one_changed_page_is_one_put_and_a_publish(tree, capsys):
    fake, sid = _seeded(tree)
    c = copy.deepcopy(EXAMPLE)
    c["pages"][1]["blocks"][0]["props"]["heading"] = "A new heading"
    write(tree, c)
    capsys.readouterr()
    assert run(tree, fake) == 0  # the dry run plans exactly what the apply then does
    plan = capsys.readouterr().out
    assert "~ page discography (doc)" in plan and "* publish" in plan and "  2 change(s) planned" in plan
    assert run(tree, fake, "--apply") == 0
    assert fake.writes() == [("PUT", f"/api/tenant/sites/{sid}/pages/discography"),
                             ("POST", f"/api/tenant/sites/{sid}/publish")]
    assert "  2 change(s) applied" in capsys.readouterr().out
    doc = fake.content[sid]["pages"]["discography"]["doc"]
    assert doc["content"][0]["props"]["heading"] == "A new heading"


@pytest.mark.parametrize("mutate, field", [
    (lambda c: c["pages"][1].update(title="Records"), "title"),
    (lambda c: c["pages"][1]["seo"].update(title="Records by the band"), "seo"),
])
def test_page_title_and_seo_changes_are_detected(tree, mutate, field, capsys):
    fake, sid = _seeded(tree)
    c = copy.deepcopy(EXAMPLE)
    mutate(c)
    write(tree, c)
    capsys.readouterr()
    assert run(tree, fake, "--apply") == 0
    assert f"~ page discography ({field})" in capsys.readouterr().out
    assert fake.writes() == [("PUT", f"/api/tenant/sites/{sid}/pages/discography"),
                             ("POST", f"/api/tenant/sites/{sid}/publish")]


def test_changed_settings_are_one_put_and_a_publish(tree, capsys):
    fake, sid = _seeded(tree)
    c = copy.deepcopy(EXAMPLE)
    c["site"]["name"] = "Low Orbit (renamed)"
    c["style"]["accent"] = "#ffffff"
    write(tree, c)
    capsys.readouterr()
    assert run(tree, fake, "--apply") == 0
    assert fake.writes() == [("PUT", f"/api/tenant/sites/{sid}"), ("POST", f"/api/tenant/sites/{sid}/publish")]
    assert "~ site settings (name, style)" in capsys.readouterr().out
    assert fake.sites[sid]["name"] == "Low Orbit (renamed)" and fake.sites[sid]["style"]["accent"] == "#ffffff"


def test_changed_page_order_is_one_put_and_a_publish(tree, capsys):
    fake, sid = _seeded(tree)
    c = copy.deepcopy(EXAMPLE)
    c["page_order"] = ["discography", "_home", "blocks"]
    c["home_page"] = "discography"
    write(tree, c)
    assert run(tree, fake, "--apply") == 0
    assert fake.writes() == [("PUT", f"/api/tenant/sites/{sid}"), ("POST", f"/api/tenant/sites/{sid}/publish")]
    assert fake.sites[sid]["page_order"] == ["discography", "_home", "blocks"]
    assert fake.sites[sid]["home_page"] == "discography"


def test_home_page_none_and_home_are_the_same(tree):
    fake, sid = _seeded(tree)
    c = copy.deepcopy(EXAMPLE)
    c["home_page"] = "_home"
    write(tree, c)
    assert run(tree, fake, "--apply") == 0
    assert fake.writes() == []


def test_template_update_runs_only_when_a_newer_version_is_published(tree, capsys):
    fake, sid = _seeded(tree)
    assert fake.sites[sid]["template_version"] == 2
    fake.TEMPLATE_PUBLISHED = 3
    capsys.readouterr()
    assert run(tree, fake, "--apply") == 0
    assert fake.writes() == [("POST", f"/api/tenant/sites/{sid}/template-update"),
                             ("POST", f"/api/tenant/sites/{sid}/publish")]
    assert "~ template-update (pinned v2" in capsys.readouterr().out
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0
    assert fake.writes() == []


@pytest.mark.parametrize("state, reason", [
    (lambda site, pages: site.update(published_version=None, published_at=None), "never published"),
    (lambda site, pages: site.update(rolled_back_to=1), "live site rolled back to v1"),
    (lambda site, pages: pages["discography"].update(updated_at="2027-01-01T00:00:00+00:00"), "unpublished edits"),
    (lambda site, pages: site.update(updated_at="2027-01-01T00:00:00+00:00"), "unpublished edits"),
])
def test_matching_content_is_still_published_when_the_live_site_is_behind(tree, capsys, state, reason):
    """E.g. a previous run wrote everything, then its publish failed: nothing differs, but live is stale."""
    fake, sid = _seeded(tree)
    state(fake.sites[sid], fake.content[sid]["pages"])
    capsys.readouterr()
    assert run(tree, fake, "--apply") == 0
    assert fake.writes() == [("POST", f"/api/tenant/sites/{sid}/publish")]
    out = capsys.readouterr().out
    assert f"* publish ({reason}" in out and "  1 change(s) applied" in out


def test_a_failed_publish_is_retried_by_the_next_run(tree):
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    sid = next(iter(fake.sites))
    c = copy.deepcopy(EXAMPLE)
    c["pages"][1]["title"] = "Records"
    write(tree, c)
    fake.fail = {("POST", "/publish"): 500}
    assert run(tree, fake, "--apply") == 1
    fake.fail = {}
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0  # the page now matches, but it was never published
    assert fake.writes() == [("POST", f"/api/tenant/sites/{sid}/publish")]


def test_editor_edits_are_overwritten(tree):
    fake, sid = _seeded(tree)
    page = fake.content[sid]["pages"]["discography"]
    page["doc"]["content"][0]["props"]["heading"] = "edited in the editor"
    fake.sites[sid]["footer"] = {"text": "edited"}
    assert run(tree, fake, "--apply") == 0
    assert ("PUT", f"/api/tenant/sites/{sid}/pages/discography") in fake.writes()
    assert ("PUT", f"/api/tenant/sites/{sid}") in fake.writes()
    assert page["doc"]["content"][0]["props"]["heading"] == EXAMPLE["pages"][1]["blocks"][0]["props"]["heading"]


def test_same_compares_after_normalising_both_sides():
    assert seed.same({"b": 1, "a": [1, 2]}, {"a": [1, 2], "b": 1})
    assert not seed.same({"a": [1, 2]}, {"a": [2, 1]})
    assert seed.same(" Name ", "Name", lambda x: x.strip())

    def reject(x):
        raise ValueError("bad")
    assert seed.same({"a": 1}, {"a": 1}, reject) and not seed.same({"a": 1}, {"a": 2}, reject)
    assert seed._branding({}) == {} and seed._branding(None) == {}
    assert seed._branding({"logo_s3_key": "k", "font_family": None}) == {"logo_s3_key": "k"}


def test_removed_content_is_deleted_and_changed_content_updated(tree):
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    sid = next(iter(fake.sites))
    c = copy.deepcopy(EXAMPLE)
    c["pages"] = [p for p in c["pages"] if p["path"] != "discography"]
    c["posts"] = []
    c["events"][0]["venue"] = "The Lamp House"
    c["media"] = [m for m in c["media"] if m["ref"] != "record-sleeve"]
    c["pages"][0]["blocks"] = [b for b in c["pages"][0]["blocks"] if b["type"] != "Columns"]
    c["nav"]["items"][2]["children"] = c["nav"]["items"][2]["children"][1:]
    write(tree, c)
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0
    content = fake.content[sid]
    assert set(content["pages"]) == {"_home", "blocks"}
    assert content["posts"] == {}
    assert [e["venue"] for e in content["events"].values()] == ["The Lamp House"]
    assert {seed._file_of(m["s3_key"]) for m in content["media"].values()} == {"logo.webp", "hero-stage.webp"}
    assert fake.sites[sid]["page_order"] == ["_home", "blocks"]


def test_existing_media_is_matched_by_file_name_and_duplicates_removed(tree):
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    sid = next(iter(fake.sites))
    media = fake.content[sid]["media"]
    hero = next(m for m in media.values() if m["s3_key"].endswith("-hero-stage.webp"))
    dup = dict(hero, id="dup1", s3_key=f"e9demo/{sid}/ffffffff-hero-stage.webp", created_at="2027-01-01")
    media["dup1"] = dup
    hero["caption"] = "edited in the editor"
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0
    assert "dup1" not in media and hero["caption"] == EXAMPLE["media"][1]["caption"]
    assert ("DELETE", f"/api/tenant/sites/{sid}/media/dup1") in fake.writes()


def test_media_deletes_wait_for_a_successful_publish(tree):
    """JIN-466 finding 1: replacing an image must not break the live site if a later step fails."""
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    sid = next(iter(fake.sites))
    old = next(m for m in fake.content[sid]["media"].values() if m["s3_key"].endswith("-hero-stage.webp"))
    c = copy.deepcopy(EXAMPLE)
    c["media"][1]["file"] = "hero-stage-v2.webp"
    (tree / "assets" / "musician-band" / "hero-stage-v2.webp").write_bytes(b"RIFF....WEBPv2")
    write(tree, c)
    fake.fail = {("POST", "/publish"): 500}
    assert run(tree, fake, "--apply") == 1
    assert old["id"] in fake.content[sid]["media"]  # still there for the live pages
    fake.fail = {}
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0
    assert old["id"] not in fake.content[sid]["media"]
    writes = fake.writes()
    assert writes.index(("POST", f"/api/tenant/sites/{sid}/publish")) < writes.index(
        ("DELETE", f"/api/tenant/sites/{sid}/media/{old['id']}"))


# --- JIN-550: media in_gallery ------------------------------------------------------------------------

def _media_row(fake, sid, file):
    return next(m for m in fake.content[sid]["media"].values() if seed._file_of(m["s3_key"]) == file)


def _media_bodies(fake, method):
    return [b for m, p, b in fake.calls if m == method and "/media" in p]


def test_in_gallery_is_always_sent_as_an_explicit_bool(tree):
    assert EXAMPLE["media"][0]["ref"] == "logo" and EXAMPLE["media"][0]["in_gallery"] is False
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    sid = next(iter(fake.sites))
    created = {seed._file_of(b["s3_key"]): b["in_gallery"] for b in _media_bodies(fake, "POST")}
    assert created == {"logo.webp": False, "hero-stage.webp": True, "record-sleeve.webp": True}
    assert _media_row(fake, sid, "logo.webp")["in_gallery"] is False
    assert "in_gallery" not in _media_row(fake, sid, "hero-stage.webp")  # true is stored as no key
    # an update for another field still sends the flag, so the file wins over the editor toggle
    c = copy.deepcopy(EXAMPLE)
    c["media"][0]["caption"] = "A new logo caption"
    c["media"][1]["caption"] = "A new hero caption"
    write(tree, c)
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0
    assert sorted(b["in_gallery"] for b in _media_bodies(fake, "PUT")) == [False, True]


def test_in_gallery_differences_are_reconciled(tree, capsys):
    fake, sid = _seeded(tree)
    _media_row(fake, sid, "logo.webp").pop("in_gallery")  # an editor showed the logo in the gallery
    _media_row(fake, sid, "hero-stage.webp")["in_gallery"] = False  # ... and hid a photo
    capsys.readouterr()
    assert run(tree, fake) == 0  # the dry run plans exactly what the apply then does
    plan = capsys.readouterr().out
    assert "~ media logo.webp (in_gallery)" in plan and "~ media hero-stage.webp (in_gallery)" in plan
    assert "  3 change(s) planned" in plan and fake.writes() == []
    assert run(tree, fake, "--apply") == 0
    logo, hero = _media_row(fake, sid, "logo.webp"), _media_row(fake, sid, "hero-stage.webp")
    assert sorted(fake.writes()) == sorted([("PUT", f"/api/tenant/sites/{sid}/media/{logo['id']}"),
                                            ("PUT", f"/api/tenant/sites/{sid}/media/{hero['id']}"),
                                            ("POST", f"/api/tenant/sites/{sid}/publish")])
    assert logo["in_gallery"] is False and "in_gallery" not in hero
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0
    assert fake.writes() == []  # JIN-482: equal flags write nothing


def test_probe_stops_before_any_write_when_the_api_has_no_in_gallery(tree, capsys):
    """An API before JIN-552 ignores in_gallery: the logo would stay in the gallery, and every re-run would
    see the difference and republish. The media list shows it, so nothing is written."""
    fake = FakeApi(gallery_api=False)
    plain = copy.deepcopy(EXAMPLE)
    plain["media"][0].pop("in_gallery")
    write(tree, plain)
    assert run(tree, fake, "--apply") == 0  # a file that hides nothing works on the old API ...
    sid = next(iter(fake.sites))
    fake.calls.clear()
    assert run(tree, fake, "--apply") == 0 and fake.writes() == []  # ... and re-runs change nothing
    write(tree, EXAMPLE)
    fake.TEMPLATE_PUBLISHED = 3  # a template-update would be the first write
    for mode in ((), ("--apply",)):
        capsys.readouterr()
        assert run(tree, fake, *mode) == 1
        err = capsys.readouterr().err
        assert "doesn't return in_gallery" in err and "logo.webp" in err and "Nothing was written" in err
        assert "stopped: the API lacks a field" in err
        assert fake.writes() == [] and fake.uploads[3:] == []
    assert fake.sites[sid]["template_version"] == 2


def test_probe_on_the_create_response_of_a_site_with_no_media(tree, capsys):
    fake = FakeApi(gallery_api=False)
    assert run(tree, fake, "--apply") == 1
    err = capsys.readouterr().err
    assert "Stopped after uploading logo.webp" in err
    sid = next(iter(fake.sites))
    assert [p for _, p in fake.writes()] == ["/api/tenant/sites", f"/api/tenant/sites/{sid}/template-update",
                                             f"/api/tenant/sites/{sid}/upload-url", f"/api/tenant/sites/{sid}/media"]


def test_probe_stops_the_remaining_sites(tree, capsys):
    fake = FakeApi(gallery_api=False)
    other = copy.deepcopy(EXAMPLE)
    other["site"]["slug"] = "zz-other"
    (tree / "content" / "zz-other.json").write_text(json.dumps(other))
    (tree / "assets" / "zz-other").mkdir()
    for m in EXAMPLE["media"]:
        (tree / "assets" / "zz-other" / m["file"]).write_bytes(b"RIFF....WEBP")
    assert run(tree, fake, "--apply") == 1
    err = capsys.readouterr().err
    assert "not run: zz-other" in err
    assert {s["slug"] for s in fake.sites.values()} == {"musician-band"}


def test_template_preset_pages_are_deleted(tree):
    fake = FakeApi()
    assert run(tree, fake, "--apply") == 0
    sid = next(iter(fake.sites))
    fake.content[sid]["pages"]["about"] = {"path": "about", "title": "About (preset)"}
    assert run(tree, fake, "--apply") == 0
    assert "about" not in fake.content[sid]["pages"]


def test_blocks_outside_allowed_blocks_fail_before_content_writes(tree, capsys):
    fake = FakeApi(allowed={k: True for k in ALL_BLOCKS if k != "Banner"})
    assert run(tree, fake, "--apply") == 1
    assert "Banner" in capsys.readouterr().err
    assert not any(p.endswith(("/media", "/pages", "/upload-url", "/publish")) for _, p in fake.writes())


def test_a_site_on_another_template_is_never_switched(tree, capsys):
    fake = FakeApi()
    fake.sites["s1"] = {"id": "s1", "slug": "musician-band", "name": "x", "template_id": "personal-tech"}
    fake.content["s1"] = {"pages": {}, "posts": {}, "events": {}, "media": {}}
    assert run(tree, fake, "--apply") == 1
    assert "personal-tech" in capsys.readouterr().err
    assert fake.writes() == []


def test_api_failure_exits_1(tree, capsys):
    fake = FakeApi(fail={("POST", "/publish"): 500})
    assert run(tree, fake, "--apply") == 1
    err = capsys.readouterr().err
    assert "FAILED" in err and "failed: musician-band" in err


def test_unknown_site_filter_exits_2(tree):
    assert run(tree, FakeApi(), "--site", "nope") == 2


def test_no_credentials_exits_2(tree, capsys):
    assert seed.main(["--content-dir", str(tree)], env={}) == 2
    assert "E9DEMO_SEED_PASSWORD" in capsys.readouterr().err


def test_tenant_is_fixed_to_e9demo():
    assert seed.TENANT == "e9demo"
    seen = {}

    class Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        seen.update(req.headers)
        return Resp(b'{"sites": []}')

    seed.Api("https://api.example", "tok", opener=opener).call("GET", "/api/tenant/sites")
    assert seen["X-tenant-slug"] == "e9demo" and seen["Authorization"] == "Bearer tok"


def test_api_retries_busy_then_fails_with_status():
    calls, sleeps = [], []

    def opener(req, timeout):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 503 if len(calls) < 3 else 400, "x", {},
                                     io.BytesIO(b'{"error": "bad"}'))

    api = seed.Api("https://api.example", "tok", opener=opener, sleep=sleeps.append)
    with pytest.raises(seed.ApiError) as e:
        api.call("PUT", "/api/tenant/sites/s1", {})
    assert e.value.status == 400 and len(calls) == 3 and sleeps == [1, 2]


class _Resp(io.BytesIO):
    def __init__(self, body=b"", status=200):
        super().__init__(body)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_upload_sends_the_presigned_fields_then_the_file(tmp_path):
    f = tmp_path / "hero-stage.webp"
    f.write_bytes(b"RIFF\x00WEBPdata")
    sent, sleeps = [], []

    def opener(req, timeout):
        sent.append(req)
        if len(sent) == 1:
            raise urllib.error.HTTPError(req.full_url, 503, "slow down", {}, io.BytesIO(b"<Error/>"))
        return _Resp(status=204)

    api = seed.Api("https://api.example", "tok", opener=opener, sleep=sleeps.append)
    api.upload({"url": "https://9host-media.s3.amazonaws.com/", "fields": {"key": "e9demo/s/abcd1234-hero-stage.webp",
                                                                          "policy": "P", "x-amz-signature": "S"}}, f)
    assert len(sent) == 2 and sleeps == [1]
    req = sent[-1]
    boundary = req.headers["Content-type"].split("boundary=")[1]
    body = req.data
    assert "Authorization" not in req.headers  # the API token never goes to S3
    parts = body.split(f"--{boundary}".encode())
    names = [p.split(b'name="')[1].split(b'"')[0] for p in parts if b'name="' in p]
    assert names == [b"key", b"policy", b"x-amz-signature", b"file"]  # S3 needs the file last
    assert b"Content-Type: image/webp" in body and b"RIFF\x00WEBPdata\r\n" in body
    assert body.endswith(f"--{boundary}--\r\n".encode())


def test_upload_4xx_is_not_retried(tmp_path):
    f = tmp_path / "a.webp"
    f.write_bytes(b"x")
    calls = []

    def opener(req, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(req.full_url, 403, "denied", {}, io.BytesIO(b"<Error>Policy</Error>"))

    with pytest.raises(seed.ApiError) as e:
        seed.Api("https://api.example", "tok", opener=opener, sleep=lambda s: None).upload(
            {"url": "https://s3.example/", "fields": {"key": "k"}}, f)
    assert e.value.status == 403 and calls == [1]


@pytest.mark.parametrize("status, attempts", [(504, 1), (502, 1), (503, 3), (429, 3)])
def test_creates_are_retried_only_when_the_api_wrote_nothing(status, attempts):
    """JIN-466 finding 5: a POST behind a 502/504 may have been applied, so it is never resent."""
    calls = []

    def opener(req, timeout):
        calls.append(req.get_method())
        if len(calls) < 3:
            raise urllib.error.HTTPError(req.full_url, status, "x", {}, io.BytesIO(b"{}"))
        return _Resp(b'{"post": {"id": "p1"}}', 201)

    api = seed.Api("https://api.example", "tok", opener=opener, sleep=lambda s: None)
    if attempts == 1:
        with pytest.raises(seed.ApiError):
            api.call("POST", "/api/tenant/sites/s1/posts", {"slug": "x"})
    else:
        assert api.call("POST", "/api/tenant/sites/s1/posts", {"slug": "x"}) == {"post": {"id": "p1"}}
    assert len(calls) == attempts


def test_a_dropped_connection_on_a_create_is_not_resent():
    calls = []

    def opener(req, timeout):
        calls.append(1)
        raise urllib.error.URLError("connection reset")

    with pytest.raises(seed.ApiError):
        seed.Api("https://api.example", "tok", opener=opener, sleep=lambda s: None).call("POST", "/api/tenant/sites", {})
    assert calls == [1]


def test_an_unexpected_error_fails_one_site_not_the_run(tree, capsys):
    fake = FakeApi()

    def boom(*a, **k):
        raise KeyError("surprise")
    fake.upload = boom
    assert run(tree, fake, "--apply") == 1
    err = capsys.readouterr().err
    assert "unexpected KeyError" in err and "failed: musician-band" in err


def test_secrets_never_reach_the_output(tree, capsys, monkeypatch):
    password, token = "Pw-Very-Secret-123", "tok.very.secret"

    def bad_login(pool, client, user, pw):
        assert pw == password
        raise seed.CognitoAuthError("RespondToAuthChallenge: NotAuthorizedException: Incorrect username or password.")
    monkeypatch.setattr(seed, "srp_login", bad_login)
    assert seed.main(["--content-dir", str(tree)], env={"E9DEMO_SEED_PASSWORD": password}) == 1

    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(b'{"error": "Unauthorized"}'))
    assert seed.main(["--content-dir", str(tree), "--apply"], env={},
                     api_factory=lambda: seed.Api("https://api.example", token, opener=opener,
                                                  sleep=lambda s: None)) == 1
    out = capsys.readouterr()
    assert password not in out.out + out.err and token not in out.out + out.err
    assert "login failed" in out.err and "401" in out.err


# --- SRP -------------------------------------------------------------------------------------------

def test_srp_group_and_padding():
    assert srp.N.bit_length() == 3072 and pow(2, srp.N - 1, srp.N) == 1
    assert srp.pad_hex("abc") == "0abc" and srp.pad_hex("8f") == "008f" and srp.pad_hex("7f") == "7f"
    assert srp.cognito_timestamp(datetime(2026, 12, 4, 5, 6, 7, tzinfo=timezone.utc)) == "Fri Dec 4 05:06:07 UTC 2026"


def test_srp_claim_matches_a_server_side_verifier():
    """Play Cognito's side: the claim the client signs must match the key the server derives."""
    pool, user, password = "us-east-1_TestPool", "user-123", "Correct-Horse-9"
    salt = secrets.token_hex(16)
    up = hashlib.sha256(f"TestPool{user}:{password}".encode()).hexdigest()
    x = int(srp.hex_hash(srp.pad_hex(salt) + up), 16)
    v = pow(srp.G, x, srp.N)
    b = secrets.randbelow(srp.N - 2) + 1
    big_b = (srp.K * v + pow(srp.G, b, srp.N)) % srp.N
    a = secrets.randbelow(srp.N - 2) + 1
    big_a = pow(srp.G, a, srp.N)
    u = int(srp.hex_hash(srp.pad_hex(big_a) + srp.pad_hex(big_b)), 16)
    s_server = pow(big_a * pow(v, u, srp.N), b, srp.N)
    key = srp.hkdf16(bytes.fromhex(srp.pad_hex(s_server)), bytes.fromhex(srp.pad_hex(u)))
    block = secrets.token_bytes(32)
    import base64
    ts = "Thu Dec 24 05:00:00 UTC 2026"
    expected = base64.b64encode(hmac.new(key, b"TestPool" + user.encode() + block + ts.encode(),
                                         hashlib.sha256).digest()).decode()
    claim = srp.password_claim(pool, user, password, a, format(big_b, "x"), salt, base64.b64encode(block).decode(), ts)
    assert claim == expected
    wrong = srp.password_claim(pool, user, "wrong", a, format(big_b, "x"), salt, base64.b64encode(block).decode(), ts)
    assert wrong != expected
