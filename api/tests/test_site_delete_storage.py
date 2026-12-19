"""
JIN-288 Part A: site delete releases the media bytes it removes from the tenant's storage counter,
per delete batch, through the real handler (tenant and superadmin routes), against a versioned moto
9host-media bucket. Also: clamp at 0, partial delete failure + retry, and no phantom tenant row.
"""

import boto3
import pytest

import site_storage
import upload_reservations
from site_storage import InMemorySiteStorage, S3SiteStorageAdapter
from tenant_store import SITE_DELETE_LEASE_S, DynamoDBTenantStore, InMemoryTenantStore
from tests.test_handlers_integration import api, call, create_site, owner, rsa_key, superadmin  # noqa: F401

MEDIA = "9host-media"


def _s3():
    return boto3.client("s3", region_name="us-east-1")


def _counter(api, tenant="acme"):
    item = api.table.get_item(Key={"pk": f"TENANT#{tenant}", "sk": "TENANT"}).get("Item")
    return None if item is None else int(item.get("storage_used_bytes", 0))


def _set_counter(api, n, tenant="acme"):
    api.table.update_item(Key={"pk": f"TENANT#{tenant}", "sk": "TENANT"}, UpdateExpression="SET storage_used_bytes = :v",
                          ExpressionAttributeValues={":v": n})


def _keys():
    return sorted(o["Key"] for o in _s3().list_objects_v2(Bucket=MEDIA).get("Contents", []))


def _put(key, size):
    _s3().put_object(Bucket=MEDIA, Key=key, Body=b"x" * size)


@pytest.fixture
def media(api, monkeypatch):  # noqa: F811
    """Versioned media bucket; one-key list pages so every object is its own delete batch."""
    _s3().put_bucket_versioning(Bucket=MEDIA, VersioningConfiguration={"Status": "Enabled"})
    monkeypatch.setattr(S3SiteStorageAdapter, "LIST_PAGE_SIZE", 1)
    return api


def _usage(api, token):
    code, body = call("GET", "/api/tenant", token)
    assert code == 200, body
    return body["usage"]["storage_bytes"]


@pytest.mark.parametrize("route", ["tenant", "admin"])
def test_site_delete_releases_media_bytes(media, route):
    api = media
    tok = owner(api)
    s1, s2 = create_site(api, slug="band"), create_site(api, slug="band-two")
    _put(f"acme/{s1}/aaa-cover.jpg", 300)
    _put(f"acme/{s1}/bbb-logo.png", 200)
    _put(f"acme/{s1}/ccc-cover.jpg", 100)
    _put(f"acme/{s1}/ccc-cover.jpg", 250)  # overwritten: the noncurrent 100 B version is not counted
    _put(f"acme/{s2}/ddd.jpg", 50)
    _put("acme/_fonts/v1/inter.woff2", 1000)
    api.table.put_item(Item={"pk": "TENANT#zeta", "sk": "TENANT", "tier": "FREE", "storage_used_bytes": 777})
    _put(f"zeta/{s1}/same-site-id.jpg", 40)  # another tenant, same site id
    _set_counter(api, 300 + 200 + 250 + 50 + 25)  # 25 B of pre-existing drift
    assert _usage(api, tok) == 825

    if route == "tenant":
        assert call("DELETE", f"/api/tenant/sites/{s1}", tok) == (204, None)
    else:
        assert call("DELETE", f"/api/admin/tenants/acme/sites/{s1}", superadmin(api), tenant=None) == (204, None)

    assert _counter(api) == 75  # 750 B released; the other site's 50 B and the drift remain
    assert _usage(api, tok) == 75
    assert _keys() == sorted(["acme/_fonts/v1/inter.woff2", f"acme/{s2}/ddd.jpg", f"zeta/{s1}/same-site-id.jpg"])
    assert _counter(api, "zeta") == 777


def test_site_delete_clamps_counter_at_zero(media):
    api = media
    s1 = create_site(api)
    _put(f"acme/{s1}/a.jpg", 300)
    _put(f"acme/{s1}/b.jpg", 200)
    _set_counter(api, 100)
    assert call("DELETE", f"/api/tenant/sites/{s1}", owner(api)) == (204, None)
    assert _counter(api) == 0


def test_site_delete_without_media_leaves_counter(media):
    api = media
    s1 = create_site(api)
    _set_counter(api, 42)
    assert call("DELETE", f"/api/tenant/sites/{s1}", owner(api)) == (204, None)
    assert _counter(api) == 42


class _FlakyS3:
    """Real (moto) client; while ``fail`` holds keys, delete_objects keeps them and reports Errors."""

    def __init__(self, fail=()):
        self.real = _s3()
        self.fail = set(fail)

    def __getattr__(self, name):
        return getattr(self.real, name)

    def delete_objects(self, Bucket, Delete):
        keep = [o for o in Delete["Objects"] if o["Key"] in self.fail]
        rest = [o for o in Delete["Objects"] if o["Key"] not in self.fail]
        if rest:
            self.real.delete_objects(Bucket=Bucket, Delete={"Objects": rest, "Quiet": True})
        return {"Errors": [{"Key": o["Key"], "Code": "InternalError", "Message": "boom"} for o in keep]}


def _seed_five(site):
    for name, size in (("k1", 10), ("k2", 20), ("k3", 30), ("k4", 40), ("k5", 50)):
        _put(f"acme/{site}/{name}", size)


def test_partial_failure_releases_deleted_bytes_then_retry_releases_the_rest(media, monkeypatch):
    api = media
    s1 = create_site(api)
    _seed_five(s1)
    _set_counter(api, 1000)
    monkeypatch.setattr(S3SiteStorageAdapter, "LIST_PAGE_SIZE", 2)  # pages: k1 k2 | k3 k4 | k5
    flaky = _FlakyS3(fail={f"acme/{s1}/k3"})
    monkeypatch.setattr(site_storage, "media_storage", lambda: S3SiteStorageAdapter(flaky, MEDIA))

    clock = {"now": 1_800_000_000}
    monkeypatch.setattr(upload_reservations, "now_epoch", lambda: clock["now"])
    code, _ = call("DELETE", f"/api/tenant/sites/{s1}", owner(api))
    assert code == 500  # the error propagates; the site row stays so the delete is retryable
    assert _counter(api) == 1000 - 30 - 40  # page 1 (k1 k2) + the key page 2 did delete (k4)
    assert _keys() == [f"acme/{s1}/k3", f"acme/{s1}/k5"]
    assert call("GET", f"/api/tenant/sites/{s1}", owner(api))[0] == 200

    flaky.fail.clear()
    assert call("DELETE", f"/api/tenant/sites/{s1}", owner(api))[0] == 409  # JIN-313: the lease outlives the failure
    clock["now"] += SITE_DELETE_LEASE_S
    assert call("DELETE", f"/api/tenant/sites/{s1}", owner(api)) == (204, None)
    assert _counter(api) == 1000 - 150  # exactly the remainder (k3 + k5): every byte released once
    assert _keys() == []


def test_delete_files_reports_each_batch_and_raises_on_errors(media, monkeypatch):
    _seed_five("s1")
    monkeypatch.setattr(S3SiteStorageAdapter, "LIST_PAGE_SIZE", 2)
    released = []
    storage = S3SiteStorageAdapter(_FlakyS3(fail={"acme/s1/k3"}), MEDIA)
    with pytest.raises(RuntimeError, match="delete_objects failed"):
        storage.delete_files("acme", "s1", release=released.append)
    assert released == [30, 40]
    released.clear()
    assert S3SiteStorageAdapter(_s3(), MEDIA).delete_files("acme", "s1", release=released.append) == 2
    assert released == [80]
    assert S3SiteStorageAdapter(_s3(), MEDIA).delete_files("acme") == 0  # release stays optional


def test_in_memory_delete_files_releases_bytes():
    storage = InMemorySiteStorage()
    storage._put("acme/s1/a", b"x" * 7, "image/png")
    storage._put("acme/s1/b", b"x" * 5, "image/png")
    storage._put("acme/s2/c", b"x" * 9, "image/png")
    released = []
    assert storage.delete_files("acme", "s1", release=released.append) == 2
    assert released == [12]
    assert storage.delete_files("acme", "s1", release=released.append) == 0
    assert released == [12]  # nothing deleted, nothing released


# --- TenantStore: no phantom row; set_storage_bytes_if --------------------------------


@pytest.fixture(params=["memory", "dynamodb"])
def store(request):
    if request.param == "memory":
        return InMemoryTenantStore()
    return DynamoDBTenantStore(request.getfixturevalue("dynamodb_table"))


def test_release_for_missing_tenant_creates_no_row(store):
    assert store.adjust_storage_bytes("ghost", -10) == 0
    assert store.get_tenant("ghost") is None
    assert store._get("TENANT#ghost", "TENANT") is None


def test_positive_adjust_never_upserts(store):
    """JIN-297 (deliberately replaces JIN-288's "positive adjust still upserts"): a charge-back for a
    deleted tenant is ADD conditional on attribute_exists(pk), so it never creates a phantom row."""
    assert store.adjust_storage_bytes("newco", 5) == 0
    assert store.get_tenant("newco") is None
    assert store._get("TENANT#newco", "TENANT") is None
    store.put_tenant("newco", {"name": "New"})
    assert store.adjust_storage_bytes("newco", 5) == 5  # ADD on an existing row, attribute absent
    assert store.adjust_storage_bytes("newco", 7) == 12


def test_set_storage_bytes_if(store):
    store.put_tenant("acme", {"name": "Acme"})
    assert store.set_storage_bytes_if("acme", 5, 1) is False  # attribute absent, expected 5
    assert store.set_storage_bytes_if("acme", None, 100) is True
    assert store.set_storage_bytes_if("acme", None, 1) is False  # now present
    assert store.set_storage_bytes_if("acme", 99, 1) is False
    assert store.set_storage_bytes_if("acme", 100, 60) is True
    assert int(store.get_tenant("acme", consistent=True)["storage_used_bytes"]) == 60
    assert store.set_storage_bytes_if("ghost", None, 1) is False
    assert store.set_storage_bytes_if("ghost", 0, 1) is False
    assert store.get_tenant("ghost") is None
