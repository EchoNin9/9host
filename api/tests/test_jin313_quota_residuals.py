"""
JIN-313: the storage-quota residuals from the JIN-312 re-review of PR #134 (plan revision 2).

``test_<probe>_*`` are Aurelius's JIN-312 probes (``jin312-deliverables/test_jin312_probe.py``: f1, c1,
a1, a2, d1, b1) ported to assert the fixed behaviour; each fails at develop 4226faa / 70916eb. e1 is kept
as a regression test. The other tests cover the orderings and edges the plan lists per item. Everything
runs against moto DynamoDB and the moto 9host-media bucket (conditions, transactions and filters).
"""

import content_handler
import tenant_store
import upload_reservations as ur
from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key  # noqa: F401
from tests.test_upload_reservations_flow import (  # noqa: F401
    BASE, MEDIA, P1, P2, T0, _conflict, counter, create_media, delete_media, env, exists, fail_ops, land, res,
    sweep, upload,
)


def add_counter(env, n):
    env.api.table.update_item(Key={"pk": "TENANT#acme", "sk": "TENANT"}, UpdateExpression="ADD storage_used_bytes :v",
                              ExpressionAttributeValues={":v": n})


def legacy_media(env, name="legacy.jpg", size=300):
    """A stored, counted media object with no reservation row (an upload older than about a day)."""
    key = f"acme/{env.site}/{name}"
    land(key, size)
    add_counter(env, size)
    return key, create_media(env, key)


def media_rows(env):
    return env.store.list_content("acme", env.site, "MEDIA")


def head_hook(monkeypatch, key, hook):
    """Run ``hook`` once, right after the media delete's HEAD of ``key`` returned."""
    real, fired = content_handler.head_size, []

    def head(s3, k, *a, **kw):
        size = real(s3, k, *a, **kw)
        if k == key and not fired:
            fired.append(1)
            hook()
        return size

    monkeypatch.setattr(content_handler, "head_size", head)
    return fired


# ---------------------------------------------------------------------------
# Item 1 (N1): transactional adoption with a site-lease check, before anything irreversible
# ---------------------------------------------------------------------------


def test_f1_no_row_media_delete_racing_a_site_delete_releases_once(env, monkeypatch):
    """Probe f1. The media delete has HEADed the object (200) when the whole site delete runs: lease,
    listing (no row for this key), object deleted, listed size released, cascade. The adoption's site
    check now fails: 409 and nothing more is released. At develop: 204 and a second release."""
    key, mid = legacy_media(env)
    fired = head_hook(monkeypatch, key, lambda: call("DELETE", f"/api/tenant/sites/{env.site}", env.tok))
    body = delete_media(env, mid, expect=409)
    assert fired and body["error"] == "Site delete in progress."
    assert counter(env) == BASE                  # 300 stored and charged once, released once
    assert res(env, key) is None and not exists(key)


def test_failed_site_delete_after_its_media_release_keeps_the_lease(env, monkeypatch):
    """Gap review finding 1. The site delete deletes the object and releases its listed size, then fails
    (here: the cascade). It keeps its lease, so the racing media delete cannot adopt the stale HEAD size
    and release it again. Once the lease expires, a retry finds the object gone (HEAD 404): no release."""
    key, mid = legacy_media(env)
    real_cascade = DynamoDBTenantStore.delete_site_cascade

    def failing_site_delete():
        def boom(self, *a, **k):
            raise RuntimeError("cascade failed")
        monkeypatch.setattr(DynamoDBTenantStore, "delete_site_cascade", boom)
        assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok)[0] == 500
        monkeypatch.setattr(DynamoDBTenantStore, "delete_site_cascade", real_cascade)

    head_hook(monkeypatch, key, failing_site_delete)
    delete_media(env, mid, expect=409)
    assert counter(env) == BASE and not exists(key) and res(env, key) is None
    assert len(media_rows(env)) == 1             # the MEDIA row is untouched
    assert env.store.peek_site("acme", env.site)["deleting_until"] == T0 + tenant_store.SITE_DELETE_LEASE_S
    env.clock["now"] = T0 + tenant_store.SITE_DELETE_LEASE_S
    delete_media(env, mid)                       # HEAD 404: nothing adopted, nothing released
    assert counter(env) == BASE and media_rows(env) == []
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE


def test_lease_taken_before_the_media_deletes_s3_delete_is_409_with_nothing_changed(env, monkeypatch):
    """Gap review finding 2(a). The site delete takes its lease after the media delete's HEAD. The media
    delete answers 409 with the object, the MEDIA row and the counter intact, and the site delete (which
    goes on to list, delete and release) releases the key once."""
    key, mid = legacy_media(env)
    lease = {}

    def take_lease():
        lease["status"], lease["token"] = env.store.acquire_site_delete_lease("acme", env.site, T0)

    head_hook(monkeypatch, key, take_lease)
    delete_media(env, mid, expect=409)
    assert lease["status"] == tenant_store.LEASED
    assert exists(key) and len(media_rows(env)) == 1 and res(env, key) is None
    assert counter(env) == BASE + 300            # nothing released, nothing adopted
    env.store.release_site_delete_lease("acme", env.site, lease["token"])   # the paused delete goes on
    assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
    assert counter(env) == BASE and not exists(key)


def test_two_adopters_racing_a_site_delete_release_once_when_both_adopt_after_the_lease(env, monkeypatch):
    key, a = legacy_media(env)
    b = env.store.put_content("acme", env.site, "MEDIA", {"s3_key": key, "size_bytes": 300})["id"]  # duplicate
    items = {m["id"]: m for m in media_rows(env)}
    out = {}
    real = content_handler.head_size
    seen = []

    def head(s3, k, *x, **kw):                   # A HEADs, then B HEADs, then the site delete runs
        size = real(s3, k, *x, **kw)
        seen.append(k)
        if len(seen) == 1:
            out["b"] = content_handler._delete_media(env.store, env.s3, "acme", env.site, b, items[b])
        elif len(seen) == 2:
            assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
        return size

    monkeypatch.setattr(content_handler, "head_size", head)
    out["a"] = content_handler._delete_media(env.store, env.s3, "acme", env.site, a, items[a])
    assert out["a"]["statusCode"] == out["b"]["statusCode"] == 409
    assert counter(env) == BASE and res(env, key) is None


def test_two_adopters_racing_a_site_delete_release_once_when_one_adopts_before_the_lease(env, monkeypatch):
    """A adopts before the lease; the site delete's consistent listing sees A's row, skips the listed-size
    release and settles the row once; B (row present) and A (MEDIA row gone) release nothing."""
    key, a = legacy_media(env)
    b = env.store.put_content("acme", env.site, "MEDIA", {"s3_key": key, "size_bytes": 300})["id"]
    items = {m["id"]: m for m in media_rows(env)}
    real_adopt = DynamoDBTenantStore.adopt_upload_reservation

    def adopt_then_site_delete(self, *x, **kw):
        won = real_adopt(self, *x, **kw)
        assert call("DELETE", f"/api/tenant/sites/{env.site}", env.tok) == (204, None)
        assert content_handler._delete_media(env.store, env.s3, "acme", env.site, b, items[b]) is None
        return won

    monkeypatch.setattr(DynamoDBTenantStore, "adopt_upload_reservation", adopt_then_site_delete)
    assert content_handler._delete_media(env.store, env.s3, "acme", env.site, a, items[a]) is None
    assert counter(env) == BASE                  # one release of 300, through the adopted row
    assert res(env, key)["charged_bytes"] == 0 and not exists(key)


def test_lost_media_claim_after_an_adoption_releases_once(env, monkeypatch):
    """Two DELETEs of one MEDIA row: A adopts, then B wins the MEDIA claim and releases through A's row;
    A loses the claim and releases nothing."""
    key, mid = legacy_media(env)
    item = env.store.get_content("acme", env.site, "MEDIA", mid)
    real_claim = DynamoDBTenantStore.claim_content_delete
    order = []

    def b_claims_first(self, *x, **kw):
        if not order:
            order.append("B")
            assert res(env, key)["adopted"] is True   # A's adoption is already in
            content_handler._delete_media(env.store, env.s3, "acme", env.site, mid, item)
        won = real_claim(self, *x, **kw)
        order.append(won is not None)
        return won

    monkeypatch.setattr(DynamoDBTenantStore, "claim_content_delete", b_claims_first)
    assert content_handler._delete_media(env.store, env.s3, "acme", env.site, mid, item) is None
    assert order == ["B", True, False]
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0 and media_rows(env) == []


def test_media_delete_adoption_kept_busy_raises_with_nothing_changed(env, fail_ops):
    """A persistent conflict on the adopt transaction raises StorageBusyError before the MEDIA claim and
    the S3 delete, so nothing has changed (item 7 maps it to 503)."""
    key, mid = legacy_media(env)
    item = env.store.get_content("acme", env.site, "MEDIA", mid)
    fail_ops.plan["TransactWriteItems"] = [_conflict()] * tenant_store.CONFLICT_ATTEMPTS
    try:
        content_handler._delete_media(env.store, env.s3, "acme", env.site, mid, item)
        raise AssertionError("expected StorageBusyError")
    except tenant_store.StorageBusyError:
        pass
    assert fail_ops.calls.count("TransactWriteItems") == tenant_store.CONFLICT_ATTEMPTS
    assert "DeleteObject" not in fail_ops.calls
    assert exists(key) and len(media_rows(env)) == 1 and res(env, key) is None and counter(env) == BASE + 300
    delete_media(env, mid)                       # the retry goes through
    assert counter(env) == BASE and not exists(key)


def test_media_delete_adopts_with_a_conflict_retried(env, fail_ops):
    key, mid = legacy_media(env)
    fail_ops.plan["TransactWriteItems"] = [_conflict()]
    delete_media(env, mid)
    assert fail_ops.calls.count("TransactWriteItems") == 2
    assert counter(env) == BASE and res(env, key)["charged_bytes"] == 0
