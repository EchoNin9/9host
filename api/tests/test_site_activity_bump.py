"""JIN-264: a successful content write bumps the site's ``updated_at`` (both the SITE_META# row and its
SITE# mirror), at most once per 60s per site, best-effort. JIN-485: a DELETE bumps it with no throttle
(``bump_site``; more in test_delete_marks_unpublished.py).

``create_site`` stamps the site with the real current time, so every test backdates both site rows to
well over 60s ago first; otherwise a "no bump" assertion would pass because of the throttle alone.
"""

import logging
from datetime import datetime, timedelta, timezone

import boto3
import pytest

import content_handler
from tenant_store import DynamoDBTenantStore, InMemoryTenantStore, StaleWriteError
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401

OLD = "2020-01-01T00:00:00+00:00"
ENTITIES = ("pages", "posts", "events", "media")


# --- helpers -----------------------------------------------------------------------

def _keys(site_id):
    return [{"pk": "TENANT#acme", "sk": f"SITE_META#{site_id}"}, {"pk": "TENANT#acme", "sk": f"SITE#{site_id}"}]


def _site_rows(api, site_id):
    return [api.table.get_item(Key=k).get("Item") for k in _keys(site_id)]


def _stamps(api, site_id):
    return [r.get("updated_at") for r in _site_rows(api, site_id)]


def _set_stamp(api, site_id, value=OLD):
    """Set (or with value=None remove) updated_at on both site rows."""
    for k in _keys(site_id):
        if value is None:
            api.table.update_item(Key=k, UpdateExpression="REMOVE updated_at")
        else:
            api.table.update_item(Key=k, UpdateExpression="SET updated_at = :v", ExpressionAttributeValues={":v": value})


def _base(site_id, entity):
    return f"/api/tenant/sites/{site_id}/{entity}"


def _create_body(api, site_id, entity, n=0):
    if entity == "pages":
        return {"path": f"p{n}", "title": "A"}
    if entity == "media":
        key = f"acme/{site_id}/m{n}.png"
        boto3.client("s3", region_name="us-east-1").put_object(Bucket="9host-media", Key=key, Body=b"x" * 10)
        return {"s3_key": key, "caption": "A"}
    return {"title": "A"}


def _create(api, site_id, entity, n=0):
    """Create one item; returns its key (page path or id)."""
    code, body = call("POST", _base(site_id, entity), owner(api), body=_create_body(api, site_id, entity, n))
    assert code == 201, body
    item = body[{"pages": "page", "posts": "post", "events": "event", "media": "media"}[entity]]
    return item.get("path") or item["id"]


def _update_body(entity):
    return {"caption": "B"} if entity == "media" else {"title": "B"}


@pytest.fixture
def touches(monkeypatch):
    """Spy on DynamoDBTenantStore.touch_site; the list holds the result of each call."""
    calls = []
    real = DynamoDBTenantStore.touch_site

    def spy(self, *args, **kwargs):
        calls.append(real(self, *args, **kwargs))
        return calls[-1]

    monkeypatch.setattr(DynamoDBTenantStore, "touch_site", spy)
    return calls


def _assert_bumped(api, site_id):
    stamps = _stamps(api, site_id)
    assert stamps[0] == stamps[1], stamps
    assert stamps[0] > OLD
    assert datetime.fromisoformat(stamps[0]) > datetime.now(timezone.utc) - timedelta(seconds=30)


# --- bump on every successful write -------------------------------------------------

@pytest.mark.parametrize("entity", ENTITIES)
def test_post_bumps_both_site_rows(api, entity):
    site_id = create_site(api)
    _set_stamp(api, site_id)
    code, body = call("POST", _base(site_id, entity), owner(api), body=_create_body(api, site_id, entity))
    assert code == 201, body
    _assert_bumped(api, site_id)
    item = next(iter(body.values()))
    assert _stamps(api, site_id)[0] == item["updated_at"]  # same stamp as the content row


@pytest.mark.parametrize("entity", ENTITIES)
def test_put_bumps_both_site_rows(api, entity):
    site_id = create_site(api)
    key = _create(api, site_id, entity)
    _set_stamp(api, site_id)
    code, body = call("PUT", f"{_base(site_id, entity)}/{key}", owner(api), body=_update_body(entity))
    assert code == 200, body
    _assert_bumped(api, site_id)
    assert _stamps(api, site_id)[0] == next(iter(body.values()))["updated_at"]


@pytest.mark.parametrize("entity", ENTITIES)
def test_delete_bumps_both_site_rows(api, entity):
    site_id = create_site(api)
    key = _create(api, site_id, entity)
    _set_stamp(api, site_id)
    code, _ = call("DELETE", f"{_base(site_id, entity)}/{key}", owner(api))
    assert code == 204
    _assert_bumped(api, site_id)


# --- throttle ------------------------------------------------------------------------

def test_second_write_inside_window_skips_store_call_then_bumps_after(api, touches, monkeypatch):
    site_id = create_site(api)
    _set_stamp(api, site_id)
    url = f"{_base(site_id, 'posts')}/{_create(api, site_id, 'posts')}"
    assert touches == [True]
    first = _stamps(api, site_id)

    assert call("PUT", url, owner(api), body={"title": "B"})[0] == 200
    assert touches == [True]  # no second store call inside the window
    assert _stamps(api, site_id) == first

    later = (datetime.now(timezone.utc) + timedelta(seconds=61)).isoformat()
    monkeypatch.setattr(content_handler, "_now", lambda: later)
    code, body = call("PUT", url, owner(api), body={"title": "C"})
    assert code == 200
    assert touches == [True, True]
    assert _stamps(api, site_id) == [later, later] == [body["post"]["updated_at"]] * 2


# --- no bump on rejected writes -----------------------------------------------------

def _assert_untouched(api, site_id, touches):
    assert touches == []
    assert _stamps(api, site_id) == [OLD, OLD]


def test_no_bump_on_400(api, touches):
    site_id = create_site(api)
    key = _create(api, site_id, "posts")
    _set_stamp(api, site_id)
    touches.clear()
    assert call("PUT", f"{_base(site_id, 'posts')}/{key}", owner(api), body={"title": 123})[0] == 400
    assert call("POST", _base(site_id, "posts"), owner(api), body={"title": 123})[0] == 400
    _assert_untouched(api, site_id, touches)


def test_no_bump_on_404_item(api, touches):
    site_id = create_site(api)
    _set_stamp(api, site_id)
    for method, body in (("PUT", {"title": "B"}), ("DELETE", None)):
        assert call(method, f"{_base(site_id, 'posts')}/nope", owner(api), body=body)[0] == 404
    _assert_untouched(api, site_id, touches)


def test_no_bump_on_fast_path_409(api, touches):
    site_id = create_site(api)
    key = _create(api, site_id, "pages")
    _set_stamp(api, site_id)
    touches.clear()
    code, body = call("PUT", f"{_base(site_id, 'pages')}/{key}", owner(api), body={"title": "B", "if_updated_at": "stale"})
    assert code == 409 and body["code"] == "conflict"
    _assert_untouched(api, site_id, touches)


def test_no_bump_on_stale_write_409(api, touches, monkeypatch):
    site_id = create_site(api)
    code, body = call("POST", _base(site_id, "pages"), owner(api), body={"path": "about", "title": "A"})
    assert code == 201
    sent = body["page"]["updated_at"]
    _set_stamp(api, site_id)
    touches.clear()
    real_put = DynamoDBTenantStore.put_content

    def racing_put(self, tenant_slug, sid, ctype, item, expected_updated_at=None):
        # Another tab saves first (as in test_page_precondition), then our conditional write runs.
        winner = {**self.get_content(tenant_slug, sid, ctype, item["path"]), "title": "Winner",
                  "updated_at": "2099-01-01T00:00:00+00:00"}
        real_put(self, tenant_slug, sid, ctype, winner)
        return real_put(self, tenant_slug, sid, ctype, item, expected_updated_at=expected_updated_at)

    monkeypatch.setattr(DynamoDBTenantStore, "put_content", racing_put)
    code, body = call("PUT", f"{_base(site_id, 'pages')}/about", owner(api), body={"title": "Loser", "if_updated_at": sent})
    assert code == 409 and body["page"]["title"] == "Winner"
    _assert_untouched(api, site_id, touches)


def test_no_bump_on_stale_write_404(api, touches, monkeypatch):
    site_id = create_site(api)
    code, body = call("POST", _base(site_id, "pages"), owner(api), body={"path": "about", "title": "A"})
    _set_stamp(api, site_id)
    touches.clear()

    def deleting_put(self, tenant_slug, sid, ctype, item, expected_updated_at=None):
        self.delete_content(tenant_slug, sid, ctype, item["path"])
        raise StaleWriteError()

    monkeypatch.setattr(DynamoDBTenantStore, "put_content", deleting_put)
    code, _ = call("PUT", f"{_base(site_id, 'pages')}/about", owner(api),
                   body={"title": "X", "if_updated_at": body["page"]["updated_at"]})
    assert code == 404
    _assert_untouched(api, site_id, touches)


def test_no_bump_on_page_path_exists_409(api, touches):
    site_id = create_site(api)
    _create(api, site_id, "pages")
    _set_stamp(api, site_id)
    touches.clear()
    code, body = call("POST", _base(site_id, "pages"), owner(api), body={"path": "p0", "title": "Again"})
    assert code == 409 and body["error"] == "Page path already exists."
    _assert_untouched(api, site_id, touches)


# --- best-effort --------------------------------------------------------------------

def test_touch_failure_never_changes_the_response(api, monkeypatch, caplog):
    site_id = create_site(api)
    key = _create(api, site_id, "posts")
    _set_stamp(api, site_id)

    def boom(self, *a, **k):
        raise RuntimeError("dynamo down: secret-ish detail")

    monkeypatch.setattr(DynamoDBTenantStore, "touch_site", boom)
    monkeypatch.setattr(DynamoDBTenantStore, "bump_site", boom)  # DELETE (JIN-485)
    caplog.set_level(logging.WARNING, logger="content_handler")
    url = f"{_base(site_id, 'posts')}/{key}"

    code, body = call("POST", _base(site_id, "posts"), owner(api), body={"title": "N"})
    assert code == 201 and body["post"]["title"] == "N"
    code, body = call("PUT", url, owner(api), body={"title": "B"})
    assert code == 200 and body["post"]["title"] == "B" and body["post"]["id"] == key
    code, body = call("DELETE", url, owner(api))
    assert code == 204 and body is None

    assert _stamps(api, site_id) == [OLD, OLD]
    warnings = [r for r in caplog.records if r.name == "content_handler" and r.levelno == logging.WARNING]
    assert len(warnings) == 3
    msg = warnings[0].getMessage()
    assert "acme" in msg and site_id in msg and "secret-ish" not in msg
    assert warnings[0].exc_info is None


def test_throttled_store_false_is_not_logged(api, monkeypatch, caplog):
    """The handler's site snapshot looks stale but the stored rows were bumped meanwhile: the store
    returns False, which is expected and silent."""
    site_id = create_site(api)
    _set_stamp(api, site_id)
    fresh = datetime.now(timezone.utc).isoformat()
    real_get = DynamoDBTenantStore.get_site

    def stale_get(self, tenant_slug, sid):
        site = real_get(self, tenant_slug, sid)
        _set_stamp(api, sid, fresh)  # another request bumps right after our read
        return site

    monkeypatch.setattr(DynamoDBTenantStore, "get_site", stale_get)
    caplog.set_level(logging.WARNING, logger="content_handler")
    assert call("POST", _base(site_id, "posts"), owner(api), body={"title": "N"})[0] == 201
    assert _stamps(api, site_id) == [fresh, fresh]
    assert not [r for r in caplog.records if r.name == "content_handler"]


# --- missing timestamp ---------------------------------------------------------------

@pytest.mark.parametrize("stamp", [None, ""])
def test_site_without_updated_at_bumps(api, stamp):
    site_id = create_site(api)
    _set_stamp(api, site_id, stamp)
    code, body = call("POST", _base(site_id, "events"), owner(api), body={"title": "E"})
    assert code == 201, body
    _assert_bumped(api, site_id)


# --- page DELETE via _forget_page ----------------------------------------------------

@pytest.mark.parametrize("field", ["page_order", "home_page"])
def test_page_delete_that_rewrites_site_skips_touch(api, touches, field):
    site_id = create_site(api)
    path = _create(api, site_id, "pages")
    store = DynamoDBTenantStore(api.table)
    store.update_site("acme", site_id, {field: [path] if field == "page_order" else path})
    _set_stamp(api, site_id)
    touches.clear()
    assert call("DELETE", f"{_base(site_id, 'pages')}/{path}", owner(api))[0] == 204
    assert touches == []
    _assert_bumped(api, site_id)  # _forget_page's own put_site stamped it


def test_page_delete_not_in_order_bumps_unthrottled(api, touches, monkeypatch):
    """JIN-485: the handler's forced bump (bump_site), never the throttled touch_site."""
    site_id = create_site(api)
    path = _create(api, site_id, "pages")
    _set_stamp(api, site_id)
    touches.clear()
    bumps = []
    real = DynamoDBTenantStore.bump_site
    monkeypatch.setattr(DynamoDBTenantStore, "bump_site", lambda self, *a: bumps.append(real(self, *a)) or bumps[-1])
    assert call("DELETE", f"{_base(site_id, 'pages')}/{path}", owner(api))[0] == 204
    assert touches == [] and bumps == [True]
    _assert_bumped(api, site_id)


def test_delete_inside_window_still_bumps(api, touches):
    """JIN-485: unlike POST/PUT (test above), a delete right after another write still moves updated_at."""
    site_id = create_site(api)
    _set_stamp(api, site_id)
    url = f"{_base(site_id, 'posts')}/{_create(api, site_id, 'posts')}"
    first = _stamps(api, site_id)
    assert call("DELETE", url, owner(api))[0] == 204
    assert touches == [True]  # only the POST's throttled touch
    after = _stamps(api, site_id)
    assert after[0] == after[1] and after[0] > first[0]


# --- store ---------------------------------------------------------------------------

@pytest.fixture(params=["memory", "dynamodb"])
def store(request):
    if request.param == "memory":
        return InMemoryTenantStore()
    return DynamoDBTenantStore(request.getfixturevalue("dynamodb_table"))


def _store_stamps(store, site_id):
    return [(store._get("TENANT#acme", sk) or {}).get("updated_at") for sk in (f"SITE_META#{site_id}", f"SITE#{site_id}")]


NOW = "2026-06-01T12:00:00+00:00"


def test_store_touch_inside_window_is_noop(store):
    recent = "2026-06-01T11:59:30+00:00"
    store.put_site("acme", {"id": "s1", "name": "S", "slug": "s", "updated_at": recent})
    assert store.touch_site("acme", "s1", NOW) is False
    assert _store_stamps(store, "s1") == [recent, recent]


def test_store_touch_after_window_writes_both_rows(store):
    store.put_site("acme", {"id": "s1", "name": "S", "slug": "s", "updated_at": "2026-06-01T11:58:59+00:00"})
    assert store.touch_site("acme", "s1", NOW) is True
    assert _store_stamps(store, "s1") == [NOW, NOW]
    assert store.get_site("acme", "s1")["name"] == "S"  # other fields untouched


@pytest.mark.parametrize("stamp", [None, ""])
def test_store_touch_missing_stamp_writes(store, stamp):
    site = {"id": "s1", "name": "S", "slug": "s"}
    if stamp is not None:
        site["updated_at"] = stamp
    store.put_site("acme", site)
    assert store.touch_site("acme", "s1", NOW) is True
    assert _store_stamps(store, "s1") == [NOW, NOW]


def test_store_touch_deleted_site_is_false_and_creates_nothing(store):
    store.put_site("acme", {"id": "s1", "name": "S", "slug": "s", "updated_at": "2020-01-01T00:00:00+00:00"})
    store.delete_site_cascade("acme", "s1")
    assert store.touch_site("acme", "s1", NOW) is False
    assert _store_stamps(store, "s1") == [None, None]
    assert store._get("TENANT#acme", "SITE_META#s1") is None and store._get("TENANT#acme", "SITE#s1") is None


def test_store_touch_needs_both_rows(store):
    """A legacy-only site (no SITE_META#) returns False and gets no ghost SITE_META# row."""
    store.put_site("acme", {"id": "s1", "name": "S", "slug": "s", "updated_at": "2020-01-01T00:00:00+00:00"})
    store._delete("TENANT#acme", "SITE_META#s1")
    assert store.touch_site("acme", "s1", NOW) is False
    assert store._get("TENANT#acme", "SITE_META#s1") is None
    assert _store_stamps(store, "s1") == [None, "2020-01-01T00:00:00+00:00"]


def test_store_touch_one_row_fresh_writes_neither(store):
    store.put_site("acme", {"id": "s1", "name": "S", "slug": "s", "updated_at": "2020-01-01T00:00:00+00:00"})
    row = store._get("TENANT#acme", "SITE#s1")
    store._put({**row, "updated_at": "2026-06-01T11:59:59+00:00"})
    assert store.touch_site("acme", "s1", NOW) is False
    assert _store_stamps(store, "s1") == ["2020-01-01T00:00:00+00:00", "2026-06-01T11:59:59+00:00"]


def test_store_touch_custom_interval(store):
    store.put_site("acme", {"id": "s1", "name": "S", "slug": "s", "updated_at": "2026-06-01T11:59:30+00:00"})
    assert store.touch_site("acme", "s1", NOW, min_interval_s=10) is True
    assert _store_stamps(store, "s1") == [NOW, NOW]
