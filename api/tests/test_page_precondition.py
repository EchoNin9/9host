"""T-55b: conditional page PUT on ``if_updated_at`` -> 409 ``code: "conflict"``.

Handler tests go through the real Lambda handler (moto-backed store); store tests run against
both InMemoryTenantStore and DynamoDBTenantStore so the two backends keep the same semantics.
"""

import pytest

from tenant_store import DynamoDBTenantStore, InMemoryTenantStore, StaleWriteError
from tests.test_handlers_integration import api, call, cognito, create_site, owner, rsa_key  # noqa: F401


def _page_url(site_id, path="about"):
    return f"/api/tenant/sites/{site_id}/pages/{path}"


def _raw(api, site_id, path="about"):
    """The stored row with no key stripping, so stray attributes would show."""
    return api.table.get_item(Key={"pk": "TENANT#acme", "sk": f"SITE#{site_id}#PAGE#{path}"}).get("Item")


def _new_page(api):
    site_id = create_site(api)
    code, body = call("POST", f"/api/tenant/sites/{site_id}/pages", owner(api), body={"path": "about", "title": "A"})
    assert code == 201, body
    return site_id, body["page"]


# --- handler -----------------------------------------------------------------------

def test_matching_if_updated_at_saves_with_new_stamp(api):
    site_id, page = _new_page(api)
    sent = page["updated_at"]
    code, body = call("PUT", _page_url(site_id), owner(api), body={"title": "B", "if_updated_at": sent})
    assert code == 200, body
    assert body["page"]["title"] == "B"
    assert body["page"]["updated_at"] != sent
    assert _raw(api, site_id)["updated_at"] == body["page"]["updated_at"]
    assert "if_updated_at" not in body["page"]


def test_stale_if_updated_at_returns_409_with_current_page(api):
    site_id, page = _new_page(api)
    code, first = call("PUT", _page_url(site_id), owner(api), body={"title": "Tab 1", "if_updated_at": page["updated_at"]})
    assert code == 200
    before = _raw(api, site_id)

    # Tab 2 still holds the original stamp.
    code, body = call("PUT", _page_url(site_id), owner(api), body={"title": "Tab 2", "if_updated_at": page["updated_at"]})
    assert code == 409, body
    assert body["code"] == "conflict" and body["error"] == "Page was changed elsewhere."
    _, current = call("GET", _page_url(site_id), owner(api))
    assert body["page"] == current["page"] == first["page"]
    assert _raw(api, site_id) == before  # nothing written


def test_absent_or_empty_if_updated_at_is_unconditional(api):
    site_id, page = _new_page(api)
    assert call("PUT", _page_url(site_id), owner(api), body={"title": "B"})[0] == 200
    # page["updated_at"] is now stale, but without the field the write is last-write-wins as before.
    for extra in ({}, {"if_updated_at": None}, {"if_updated_at": ""}):
        code, body = call("PUT", _page_url(site_id), owner(api), body={"title": "C", **extra})
        assert code == 200, (extra, body)


def test_if_updated_at_is_never_stored(api):
    site_id, page = _new_page(api)
    assert call("PUT", _page_url(site_id), owner(api), body={"title": "B", "if_updated_at": page["updated_at"]})[0] == 200
    assert "if_updated_at" not in _raw(api, site_id)
    call("PUT", _page_url(site_id), owner(api), body={"title": "C", "if_updated_at": "stale"})
    assert "if_updated_at" not in _raw(api, site_id)


def test_non_string_if_updated_at_is_400(api):
    site_id, _ = _new_page(api)
    code, body = call("PUT", _page_url(site_id), owner(api), body={"title": "B", "if_updated_at": 123})
    assert code == 400 and "if_updated_at" in body["error"]
    assert _raw(api, site_id)["title"] == "A"


def test_race_conditional_write_failure_maps_to_409(api, monkeypatch):
    """Another writer lands between the handler's read and its write: the store's conditional
    put fails and the handler answers 409 with the winner's page, never 200."""
    site_id, page = _new_page(api)
    real_put = DynamoDBTenantStore.put_content

    def racing_put(self, tenant_slug, sid, ctype, item, expected_updated_at=None):
        # The other tab saves first (unconditionally), then our conditional write runs.
        winner = {**self.get_content(tenant_slug, sid, ctype, item["path"]), "title": "Winner",
                  "updated_at": "2099-01-01T00:00:00+00:00"}
        real_put(self, tenant_slug, sid, ctype, winner)
        return real_put(self, tenant_slug, sid, ctype, item, expected_updated_at=expected_updated_at)

    monkeypatch.setattr(DynamoDBTenantStore, "put_content", racing_put)
    code, body = call("PUT", _page_url(site_id), owner(api), body={"title": "Loser", "if_updated_at": page["updated_at"]})
    assert code == 409, body
    assert body["code"] == "conflict"
    assert body["page"]["title"] == "Winner" and body["page"]["updated_at"] == "2099-01-01T00:00:00+00:00"
    assert _raw(api, site_id)["title"] == "Winner"


def test_race_with_page_deleted_meanwhile_is_404(api, monkeypatch):
    site_id, page = _new_page(api)

    def deleting_put(self, tenant_slug, sid, ctype, item, expected_updated_at=None):
        self.delete_content(tenant_slug, sid, ctype, item["path"])
        raise StaleWriteError()

    monkeypatch.setattr(DynamoDBTenantStore, "put_content", deleting_put)
    code, body = call("PUT", _page_url(site_id), owner(api), body={"title": "X", "if_updated_at": page["updated_at"]})
    assert code == 404, body


def test_posts_ignore_if_updated_at(api):
    site_id = create_site(api)
    code, body = call("POST", f"/api/tenant/sites/{site_id}/posts", owner(api), body={"title": "P"})
    assert code == 201
    code, body = call("PUT", f"/api/tenant/sites/{site_id}/posts/{body['post']['id']}", owner(api),
                      body={"title": "Q", "if_updated_at": "stale"})
    assert code == 200 and body["post"]["title"] == "Q"


def test_cannot_target_another_tenants_page(api):
    """A tenant's own stamp can't reach another tenant's page: the PUT resolves under the
    caller's TENANT# partition only, so the foreign site is simply not found."""
    site_id, page = _new_page(api)
    DynamoDBTenantStore(api.table).put_member("globex", {"sub": "g-1", "role": "admin"})
    api.table.put_item(Item={"pk": "TENANT#globex", "sk": "TENANT", "tier": "PRO", "name": "Globex"})
    code, _ = call("PUT", _page_url(site_id), cognito(api.key, "g-1"), tenant="globex",
                   body={"title": "pwn", "if_updated_at": page["updated_at"]})
    assert code == 404
    assert _raw(api, site_id)["title"] == "A"


# --- store -------------------------------------------------------------------------

@pytest.fixture(params=["memory", "dynamodb"])
def store(request):
    if request.param == "memory":
        return InMemoryTenantStore()
    return DynamoDBTenantStore(request.getfixturevalue("dynamodb_table"))


def test_store_conditional_put_semantics(store):
    store.put_content("acme", "s1", "PAGE", {"path": "about", "title": "A", "updated_at": "t1"})
    # match -> written
    store.put_content("acme", "s1", "PAGE", {"path": "about", "title": "B", "updated_at": "t2"}, expected_updated_at="t1")
    assert store.get_content("acme", "s1", "PAGE", "about")["title"] == "B"
    # stale -> raises, nothing written
    with pytest.raises(StaleWriteError):
        store.put_content("acme", "s1", "PAGE", {"path": "about", "title": "C", "updated_at": "t3"}, expected_updated_at="t1")
    assert store.get_content("acme", "s1", "PAGE", "about") == {"path": "about", "title": "B", "updated_at": "t2"}
    # missing row -> raises, nothing created
    with pytest.raises(StaleWriteError):
        store.put_content("acme", "s1", "PAGE", {"path": "gone", "updated_at": "t9"}, expected_updated_at="t1")
    assert store.get_content("acme", "s1", "PAGE", "gone") is None
    # no expectation -> unconditional, as before
    store.put_content("acme", "s1", "PAGE", {"path": "about", "title": "D", "updated_at": "t4"})
    assert store.get_content("acme", "s1", "PAGE", "about")["title"] == "D"


def test_store_condition_is_scoped_to_tenant_partition(store):
    """The same sk in another tenant's partition never satisfies the condition."""
    store.put_content("other", "s1", "PAGE", {"path": "about", "title": "Theirs", "updated_at": "t1"})
    with pytest.raises(StaleWriteError):
        store.put_content("acme", "s1", "PAGE", {"path": "about", "title": "Mine", "updated_at": "t2"}, expected_updated_at="t1")
    assert store.get_content("acme", "s1", "PAGE", "about") is None
    assert store.get_content("other", "s1", "PAGE", "about")["title"] == "Theirs"


def test_dynamodb_store_uses_conditional_put(dynamodb_table, monkeypatch):
    """Atomicity comes from DynamoDB, not a read-then-write in the store."""
    seen = {}
    real = dynamodb_table.put_item

    def spy(**kwargs):
        seen.update(kwargs)
        return real(**kwargs)

    store = DynamoDBTenantStore(dynamodb_table)
    store.put_content("acme", "s1", "PAGE", {"path": "about", "updated_at": "t1"})
    monkeypatch.setattr(store.table, "put_item", spy)
    monkeypatch.setattr(store, "_get", lambda *a: pytest.fail("conditional put must not read first"))
    store.put_content("acme", "s1", "PAGE", {"path": "about", "updated_at": "t2"}, expected_updated_at="t1")
    assert seen["ConditionExpression"] == "updated_at = :expected"
    assert seen["ExpressionAttributeValues"] == {":expected": "t1"}
