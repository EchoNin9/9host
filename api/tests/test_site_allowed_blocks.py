"""T-52b: single-site responses carry the pinned template version's allowed_blocks.

The page editor's block picker reads ``site.allowed_blocks``; without it the editor falls back to the
12 v1 blocks. The value is resolved like publish (_compile_inputs): the head tenant fork row first,
then the platform template; the version row is the platform version the site is pinned to.
"""

import os
import sys

from blocks.catalog import T50_BLOCKS, T51_BLOCKS, V1_BLOCKS
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, owner, rsa_key, superadmin  # noqa: F401

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
import seed_templates  # noqa: E402

SITES = "/api/tenant/sites"
V1_SET = {b: True for b in V1_BLOCKS}
ALL_24 = {**V1_SET, **{b: True for b in T50_BLOCKS}, **{b: True for b in T51_BLOCKS}}


def _store(api):
    return DynamoDBTenantStore(api.table)


def _seed(api):
    seed_templates.seed(_store(api), now="2026-12-10T00:00:00+00:00")


def _create(api, slug="band", template_id="musician-band", **extra):
    code, body = call("POST", SITES, owner(api), body={"name": slug.title(), "slug": slug,
                                                      "template_id": template_id, **extra})
    assert code == 201, body
    return body["site"]


def _get(api, site_id):
    code, body = call("GET", f"{SITES}/{site_id}", owner(api))
    assert code == 200, body
    return body["site"]


def test_site_pinned_to_v0001_gets_the_v1_blocks(api):
    _seed(api)  # published_version stays 1: new sites pin V0001
    site = _create(api)
    assert site["template_version"] == 1
    assert site["allowed_blocks"] == V1_SET  # POST response
    assert _get(api, site["id"])["allowed_blocks"] == V1_SET  # GET
    code, body = call("PUT", f"{SITES}/{site['id']}", owner(api), body={"name": "Renamed"})
    assert code == 200 and body["site"]["allowed_blocks"] == V1_SET  # PUT


def test_unpinned_legacy_site_reads_v0001(api):
    _seed(api)
    site = _create(api)
    raw = _store(api).get_site("acme", site["id"])
    raw.pop("template_version", None)
    _store(api).put_site("acme", raw)
    assert "template_version" not in _store(api).get_site("acme", site["id"])
    assert _get(api, site["id"])["allowed_blocks"] == V1_SET


def test_site_pinned_to_the_seeded_release_version_gets_all_24_blocks(api):
    _seed(api)
    latest = _store(api).get_template("musician-band")["latest_version"]
    assert latest == 5  # V0003 = T-50, V0004 = T-51, V0005 = T-60f contrast tokens (same blocks)
    site = _create(api)
    code, _ = call("POST", f"/api/admin/templates/musician-band/publish", superadmin(api), tenant=None,
                   body={"version": latest})
    assert code == 200
    code, body = call("POST", f"{SITES}/{site['id']}/template-update", owner(api))
    assert code == 200 and body["site"]["template_version"] == latest
    assert body["site"]["allowed_blocks"] == ALL_24  # template-update response
    got = _get(api, site["id"])["allowed_blocks"]
    assert got == ALL_24 and len(got) == 24
    # V0003 (T-50 only) gets 18.
    _store(api).update_site("acme", site["id"], {"template_version": 3})
    assert _get(api, site["id"])["allowed_blocks"] == {**V1_SET, **{b: True for b in T50_BLOCKS}}


def test_tier_values_and_an_empty_allowlist_are_sent_as_stored(api):
    """A stored allowlist is sent as is (true | TIER). An empty or missing one is ``{}`` (no blocks),
    as the admin template API reads it, never the whole catalog."""
    _seed(api)
    store = _store(api)
    v1 = {k: v for k, v in store.get_template_version("personal-tech", 1).items() if k != "version"}
    n_tier = store.put_template_version("personal-tech", {**v1, "allowed_blocks": {"Hero": True, "Columns": "PRO"}})
    n_empty = store.put_template_version("personal-tech", {**v1, "allowed_blocks": {}})
    n_missing = store.put_template_version("personal-tech", {k: v for k, v in v1.items() if k != "allowed_blocks"})
    site = _create(api, "tech", "personal-tech")
    for n, expected in ((n_tier, {"Hero": True, "Columns": "PRO"}), (n_empty, {}), (n_missing, {})):
        store.update_site("acme", site["id"], {"template_version": n})
        assert _get(api, site["id"])["allowed_blocks"] == expected


def test_tenant_fork_row_resolves_the_head_and_the_platform_version(api):
    _seed(api)
    site = _create(api)
    # Legacy (pre-T-32a) tenant fork of a platform slug: publish reads this head first, and the
    # pinned version from the platform partition.
    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "TEMPLATE#musician-band", "slug": "musician-band",
                             "name": "My fork", "forked_from": "personal-tech"})
    got = _get(api, site["id"])
    assert got["allowed_blocks"] == V1_SET and got["base_renderer"] == "personal-tech"
    # A fork with its own slug has no version rows: publish compiles the head alone, so there is
    # no pinned allowlist (the editor falls back to the v1 blocks).
    api.table.put_item(Item={"pk": "TENANT#acme", "sk": "TEMPLATE#my-fork", "slug": "my-fork",
                             "name": "Mine", "forked_from": "musician-band"})
    _store(api).update_site("acme", site["id"], {"template_id": "my-fork"})
    got = _get(api, site["id"])
    assert got["allowed_blocks"] is None and got["base_renderer"] == "musician-band"


def test_null_without_template(api):
    code, body = call("POST", SITES, owner(api), body={"name": "Plain", "slug": "plain"})
    assert code == 201 and body["site"]["allowed_blocks"] is None
    assert _get(api, body["site"]["id"])["allowed_blocks"] is None


def test_null_when_the_pinned_version_or_the_head_cannot_be_resolved(api):
    _seed(api)
    site = _create(api)
    _store(api).update_site("acme", site["id"], {"template_version": 99})  # no such version
    assert _get(api, site["id"])["allowed_blocks"] is None
    # A built-in renderer slug with no head row: base_renderer still resolves (T-46b), but publish
    # 404s without a head, so there is no version to read.
    site2 = call("POST", SITES, owner(api), body={"name": "Raw", "slug": "raw"})[1]["site"]
    _store(api).update_site("acme", site2["id"], {"template_id": "unseeded-slug", "template_version": 1})
    assert _get(api, site2["id"])["allowed_blocks"] is None


def test_put_ignores_a_client_sent_value_and_it_is_never_stored(api):
    _seed(api)
    site = _create(api, allowed_blocks={"Banner": True})
    assert site["allowed_blocks"] == V1_SET
    code, body = call("PUT", f"{SITES}/{site['id']}", owner(api),
                      body={"name": "B2", "allowed_blocks": {"Banner": True, "Team": "FREE"}})
    assert code == 200 and body["site"]["allowed_blocks"] == V1_SET
    assert "allowed_blocks" not in _store(api).get_site("acme", site["id"])
    code, body = call("PUT", f"{SITES}/{site['id']}", owner(api), body={"allowed_blocks": None})
    assert code == 200 and body["site"]["allowed_blocks"] == V1_SET


def test_list_responses_leave_it_out(api):
    _seed(api)
    _create(api)
    sites = call("GET", SITES, owner(api))[1]["sites"]
    assert sites and all("allowed_blocks" not in s for s in sites)


def test_applying_a_template_returns_its_pinned_allowlist(api):
    _seed(api)
    code, body = call("POST", SITES, owner(api), body={"name": "Plain", "slug": "plain"})
    site_id = body["site"]["id"]
    code, body = call("PUT", f"{SITES}/{site_id}", owner(api), body={"template_id": "personal-tech"})
    assert code == 200 and body["site"]["allowed_blocks"] == V1_SET
    code, body = call("PUT", f"{SITES}/{site_id}", owner(api), body={"template_id": ""})
    assert code == 200 and body["site"]["allowed_blocks"] is None
