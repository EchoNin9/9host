"""JIN-485: a content DELETE always bumps the site's ``updated_at`` (no JIN-264 60 s throttle), so a
delete made right after a publish shows as an unpublished change (site ``updated_at`` > ``published_at``).

A publish stamps ``updated_at = published_at = now``. Before JIN-485 a delete inside the next 60 s was
throttled away and, since a deleted row leaves no ``updated_at`` of its own, nothing showed it.

These tests publish for real (seeded musician-band template, moto S3), then delete within the window.
"""

import logging
import os
import sys
from datetime import datetime, timedelta

import boto3
import botocore.client
import pytest
from botocore.exceptions import ClientError

import content_handler
import tenant_store
from tenant_store import DynamoDBTenantStore, InMemoryTenantStore
from tests.test_handlers_integration import api, call, owner, rsa_key  # noqa: F401
from tests.test_site_activity_bump import _base, _create, _stamps

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
import seed_demo_sites  # noqa: E402
import seed_templates  # noqa: E402

ENTITIES = ("pages", "posts", "events", "media")
SITES = "/api/tenant/sites"


def _store(api):
    return DynamoDBTenantStore(api.table)


@pytest.fixture
def site_id(api):
    """A site on the seeded musician-band template, ready to publish."""
    seed_templates.seed(_store(api), now="2026-12-10T00:00:00+00:00")
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="9host-sites")
    code, body = call("POST", SITES, owner(api), body={"name": "Band", "slug": "band", "template_id": "musician-band"})
    assert code == 201, body
    return body["site"]["id"]


def _publish(api, site_id) -> str:
    code, body = call("POST", f"{SITES}/{site_id}/publish", owner(api))
    assert code == 200, body
    detail = _detail(api, site_id)
    assert detail["updated_at"] == detail["published_at"] == body["publish"]["published_at"]
    return detail["published_at"]


def _detail(api, site_id) -> dict:
    code, body = call("GET", f"{SITES}/{site_id}", owner(api))
    assert code == 200, body
    return body["site"]


def _assert_unpublished_changes(api, site_id, published_at):
    detail = _detail(api, site_id)
    assert detail["published_at"] == published_at
    assert detail["updated_at"] > published_at, detail  # the comparison the seed's _unpublished makes
    assert datetime.fromisoformat(detail["updated_at"]) > datetime.fromisoformat(published_at)
    stamps = _stamps(api, site_id)
    assert stamps[0] == stamps[1] == detail["updated_at"]  # SITE_META# and its SITE# mirror


@pytest.fixture
def store_calls(monkeypatch):
    """Record each touch_site / bump_site call on the DynamoDB store (and its result)."""
    calls = []
    for name in ("touch_site", "bump_site"):
        real = getattr(DynamoDBTenantStore, name)

        def spy(self, *args, _real=real, _name=name, **kwargs):
            result = _real(self, *args, **kwargs)
            calls.append((_name, result))
            return result

        monkeypatch.setattr(DynamoDBTenantStore, name, spy)
    return calls


# --- acceptance 1: a delete right after a publish shows as unpublished changes --------------

@pytest.mark.parametrize("entity", ENTITIES)
def test_delete_within_60s_of_publish_marks_site_unpublished(api, site_id, store_calls, entity):
    key = _create(api, site_id, entity)
    published_at = _publish(api, site_id)
    store_calls.clear()
    assert call("DELETE", f"{_base(site_id, entity)}/{key}", owner(api))[0] == 204
    assert store_calls == [("bump_site", True)]  # forced, never the throttled touch
    _assert_unpublished_changes(api, site_id, published_at)
    later = datetime.fromisoformat(_detail(api, site_id)["updated_at"])
    assert later - datetime.fromisoformat(published_at) < timedelta(seconds=60)  # inside the old window


@pytest.mark.parametrize("field", ["page_order", "home_page"])
def test_page_delete_via_forget_page_marks_site_unpublished(api, site_id, store_calls, field):
    """A page named in page_order / home_page: _forget_page rewrites the site keeping its stored
    updated_at, then the handler's bump_site stamps the delete, as for any other delete."""
    path = _create(api, site_id, "pages")
    _store(api).update_site("acme", site_id, {field: [path] if field == "page_order" else path})
    published_at = _publish(api, site_id)
    store_calls.clear()
    assert call("DELETE", f"{_base(site_id, 'pages')}/{path}", owner(api))[0] == 204
    assert store_calls == [("bump_site", True)]
    _assert_unpublished_changes(api, site_id, published_at)
    site = _store(api).get_site("acme", site_id)
    assert path not in (site.get("page_order") or []) and site.get("home_page") != path


@pytest.mark.parametrize("entity", ENTITIES)
def test_delete_in_the_same_microsecond_as_the_publish_still_lands_after_it(api, site_id, monkeypatch, entity):
    """The delete's clock reads exactly published_at (same tick, or ``_now`` truncated): the store
    writes 1 microsecond past the stored stamp instead of losing the bump."""
    key = _create(api, site_id, entity)
    published_at = _publish(api, site_id)
    monkeypatch.setattr(content_handler, "_now", lambda: published_at)
    assert call("DELETE", f"{_base(site_id, entity)}/{key}", owner(api))[0] == 204
    _assert_unpublished_changes(api, site_id, published_at)
    assert datetime.fromisoformat(_detail(api, site_id)["updated_at"]) == \
        datetime.fromisoformat(published_at) + timedelta(microseconds=1)


def test_delete_on_a_clock_behind_the_publisher_still_lands_after_it(api, site_id, monkeypatch):
    """Two Lambda hosts: the deleting one's clock is 5 s behind the one that published."""
    key = _create(api, site_id, "posts")
    published_at = _publish(api, site_id)
    behind = (datetime.fromisoformat(published_at) - timedelta(seconds=5)).isoformat()
    monkeypatch.setattr(content_handler, "_now", lambda: behind)
    assert call("DELETE", f"{_base(site_id, 'posts')}/{key}", owner(api))[0] == 204
    _assert_unpublished_changes(api, site_id, published_at)


def _forget_page_site(api, site_id, field) -> str:
    """A page named in the site's page_order / home_page (the seed puts every demo page in page_order)."""
    path = _create(api, site_id, "pages")
    _store(api).update_site("acme", site_id, {field: [path] if field == "page_order" else path})
    return path


@pytest.mark.parametrize("field", ["page_order", "home_page"])
def test_forget_page_delete_in_the_same_microsecond_as_the_publish_still_lands_after_it(
        api, site_id, monkeypatch, field):
    """The _forget_page path (its put_site, then bump_site) gets the same strictly-newer guarantee."""
    path = _forget_page_site(api, site_id, field)
    published_at = _publish(api, site_id)
    monkeypatch.setattr(content_handler, "_now", lambda: published_at)
    assert call("DELETE", f"{_base(site_id, 'pages')}/{path}", owner(api))[0] == 204
    _assert_unpublished_changes(api, site_id, published_at)
    assert datetime.fromisoformat(_detail(api, site_id)["updated_at"]) == \
        datetime.fromisoformat(published_at) + timedelta(microseconds=1)
    site = _store(api).get_site("acme", site_id)
    assert path not in (site.get("page_order") or []) and site.get("home_page") != path


@pytest.mark.parametrize("field", ["page_order", "home_page"])
def test_forget_page_delete_on_a_clock_behind_the_publisher_still_lands_after_it(api, site_id, monkeypatch, field):
    path = _forget_page_site(api, site_id, field)
    published_at = _publish(api, site_id)
    behind = (datetime.fromisoformat(published_at) - timedelta(seconds=5)).isoformat()
    monkeypatch.setattr(content_handler, "_now", lambda: behind)
    assert call("DELETE", f"{_base(site_id, 'pages')}/{path}", owner(api))[0] == 204
    _assert_unpublished_changes(api, site_id, published_at)


def test_every_delete_bumps_again(api, site_id):
    """No throttle between deletes either: each one moves updated_at forward."""
    keys = [_create(api, site_id, "posts", n) for n in range(3)]
    published_at = _publish(api, site_id)
    seen = [published_at]
    for key in keys:
        assert call("DELETE", f"{_base(site_id, 'posts')}/{key}", owner(api))[0] == 204
        seen.append(_detail(api, site_id)["updated_at"])
    assert seen == sorted(seen) and len(set(seen)) == 4


def test_delete_bump_failure_never_changes_the_response(api, site_id, monkeypatch, caplog):
    key = _create(api, site_id, "posts")
    published_at = _publish(api, site_id)

    def boom(self, *a, **k):
        raise RuntimeError("dynamo down")

    monkeypatch.setattr(DynamoDBTenantStore, "bump_site", boom)
    assert call("DELETE", f"{_base(site_id, 'posts')}/{key}", owner(api)) == (204, None)
    assert _detail(api, site_id)["updated_at"] == published_at
    assert [r for r in caplog.records if r.name == "content_handler" and "bump failed" in r.getMessage()]


# --- acceptance 2: POST / PUT keep the JIN-264 throttle -------------------------------------

@pytest.mark.parametrize("entity", ENTITIES)
def test_post_and_put_within_60s_of_publish_stay_throttled(api, site_id, store_calls, entity):
    published_at = _publish(api, site_id)
    store_calls.clear()
    key = _create(api, site_id, entity)
    body = {"caption": "B"} if entity == "media" else {"title": "B"}
    code, out = call("PUT", f"{_base(site_id, entity)}/{key}", owner(api), body=body)
    assert code == 200, out
    assert store_calls == []  # the handler's snapshot (updated_at = published_at) is inside the window
    assert _detail(api, site_id)["updated_at"] == published_at  # unchanged: the edited row carries the edit
    assert next(iter(out.values()))["updated_at"] > published_at


# --- acceptance 3: the seed's dry run would plan a publish after such a delete ---------------

def _seeder(tmp_path):
    content = {"site": {"slug": "band"}, "pages": []}
    return seed_demo_sites.Seeder(None, content, tmp_path, apply=False, out=lambda *a: None, validators={})


@pytest.mark.parametrize("entity", ENTITIES)
def test_seed_unpublished_sees_a_delete_right_after_publish(api, site_id, tmp_path, entity):
    """seed_demo_sites.Seeder._unpublished on the real site detail: "" right after the publish, then
    "unpublished edits" after a delete inside the 60 s window (so the dry run plans a publish). The
    deleted row is gone, so last_edit (newest remote row) can't be what triggers it."""
    key = _create(api, site_id, entity)
    _publish(api, site_id)
    assert _seeder(tmp_path)._unpublished(_detail(api, site_id)) == ""
    assert call("DELETE", f"{_base(site_id, entity)}/{key}", owner(api))[0] == 204
    seeder = _seeder(tmp_path)
    assert seeder.last_edit == ""
    assert seeder._unpublished(_detail(api, site_id)) == "unpublished edits"


# --- store: bump_site -------------------------------------------------------------------------

@pytest.fixture(params=["memory", "dynamodb"])
def store(request):
    if request.param == "memory":
        return InMemoryTenantStore()
    return DynamoDBTenantStore(request.getfixturevalue("dynamodb_table"))


def _store_stamps(store, site_id="s1"):
    return [(store._get("TENANT#acme", sk) or {}).get("updated_at") for sk in (f"SITE_META#{site_id}", f"SITE#{site_id}")]


def _put(store, stamp):
    site = {"id": "s1", "name": "S", "slug": "s"}
    if stamp is not None:
        site["updated_at"] = stamp
    store.put_site("acme", site)


NOW = "2026-06-01T12:00:00.500000+00:00"


@pytest.mark.parametrize("stored", ["2026-06-01T11:59:59.999999+00:00", "2020-01-01T00:00:00+00:00", None, ""])
def test_store_bump_older_or_missing_stamp_writes_now(store, stored):
    """Inside the 60 s window too: no throttle."""
    _put(store, stored)
    assert store.bump_site("acme", "s1", NOW) is True
    assert _store_stamps(store) == [NOW, NOW]
    assert store.get_site("acme", "s1")["name"] == "S"  # other fields untouched


@pytest.mark.parametrize("stored, now, expected", [
    (NOW, NOW, "2026-06-01T12:00:00.500001+00:00"),  # same microsecond as the publish
    # a whole second: isoformat() drops ".000000", and "+" sorts before ".", so still strictly newer
    ("2026-06-01T12:00:00+00:00", "2026-06-01T12:00:00+00:00", "2026-06-01T12:00:00.000001+00:00"),
    ("2026-06-01T12:00:07.250000+00:00", NOW, "2026-06-01T12:00:07.250001+00:00"),  # publisher's clock ahead
])
def test_store_bump_at_or_behind_stored_stamp_goes_one_microsecond_past_it(store, stored, now, expected):
    _put(store, stored)
    assert store.bump_site("acme", "s1", now) is True
    assert _store_stamps(store) == [expected, expected]
    assert expected > stored  # string order, as every reader compares


def test_store_bump_uses_the_newer_of_the_two_rows(store):
    _put(store, "2020-01-01T00:00:00+00:00")
    row = store._get("TENANT#acme", "SITE#s1")
    store._put({**row, "updated_at": "2026-06-01T12:00:01+00:00"})
    assert store.bump_site("acme", "s1", NOW) is True
    assert _store_stamps(store) == ["2026-06-01T12:00:01.000001+00:00"] * 2


def test_store_bump_deleted_site_is_false_and_creates_nothing(store):
    _put(store, "2020-01-01T00:00:00+00:00")
    store.delete_site_cascade("acme", "s1")
    assert store.bump_site("acme", "s1", NOW) is False
    assert store._get("TENANT#acme", "SITE_META#s1") is None and store._get("TENANT#acme", "SITE#s1") is None


def test_store_bump_legacy_only_site_is_false_without_ghost_row(store):
    _put(store, NOW)  # stamp at now: the first conditional write fails, then the re-read finds no SITE_META#
    store._delete("TENANT#acme", "SITE_META#s1")
    assert store.bump_site("acme", "s1", NOW) is False
    assert store._get("TENANT#acme", "SITE_META#s1") is None
    assert _store_stamps(store) == [None, NOW]


def test_store_bump_goes_past_a_published_at_newer_than_updated_at(store):
    """The re-read takes published_at too, so the stamp is directly newer than it."""
    _put(store, NOW)
    for sk in ("SITE_META#s1", "SITE#s1"):
        store._put({**store._get("TENANT#acme", sk), "published_at": "2026-06-01T12:00:03+00:00"})
    assert store.bump_site("acme", "s1", NOW) is True
    assert _store_stamps(store) == ["2026-06-01T12:00:03.000001+00:00"] * 2


def test_store_bump_gives_up_after_three_lost_races(store, monkeypatch, caplog):
    _put(store, NOW)
    attempts, reads = [], []
    monkeypatch.setattr(store, "_touch_site_rows", lambda pk, sid, now, threshold: attempts.append(now) or False)
    real_get = store._get
    monkeypatch.setattr(store, "_get", lambda *a, **k: reads.append(a) or real_get(*a, **k))
    caplog.set_level(logging.WARNING, logger="tenant_store")
    assert store.bump_site("acme", "s1", NOW) is False
    assert len(attempts) == 3
    assert len(reads) == 4  # both rows after attempts 1 and 2; no re-read after the last one
    assert _store_stamps(store) == [NOW, NOW]
    warnings = [r for r in caplog.records if r.name == "tenant_store" and r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "acme" in warnings[0].getMessage() and "s1" in warnings[0].getMessage()


def test_store_bump_site_gone_is_not_logged(store, caplog):
    caplog.set_level(logging.WARNING, logger="tenant_store")
    assert store.bump_site("acme", "nope", NOW) is False
    assert not [r for r in caplog.records if r.name == "tenant_store"]


def _cancelled(codes):
    return ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "x"},
                        "CancellationReasons": [{"Code": c} for c in codes]}, "TransactWriteItems")


def test_dynamo_bump_retries_a_transaction_conflict(dynamodb_table, monkeypatch):
    """upload-url's reserve transaction holds SITE_META#: a conflict is retried, not a lost bump."""
    store = DynamoDBTenantStore(dynamodb_table)
    _put(store, NOW)
    plan = [_cancelled(["TransactionConflict", "None"]), _cancelled(["None", "TransactionConflict"])]
    calls = []
    real = botocore.client.BaseClient._make_api_call

    def spy(self, op, params):
        calls.append(op)
        if op == "TransactWriteItems" and plan:
            raise plan.pop(0)
        return real(self, op, params)

    monkeypatch.setattr(botocore.client.BaseClient, "_make_api_call", spy)
    monkeypatch.setattr(tenant_store, "_sleep", lambda s: None)
    assert store.bump_site("acme", "s1", NOW) is True
    assert calls.count("TransactWriteItems") == 4  # 2 conflicts, then a condition failure, then the write
    assert _store_stamps(store) == ["2026-06-01T12:00:00.500001+00:00"] * 2
