"""JIN-193 (plan M2): a rollback records when the live site changed and which version it serves.

The page editor's live badge compares ``site.published_at`` with page timestamps. A rollback
changes what is served, so it sets ``published_at = now`` and ``rolled_back_to = N``; the next
publish clears ``rolled_back_to``. The site response passes the field through.
"""

import publish_handler
from site_storage import InMemorySiteStorage
from sites_handler import _site_to_response


def _seed_site(table):
    item = {"pk": "TENANT#acme", "sk": "SITE#s1", "id": "s1", "name": "Acme", "slug": "acme-band",
            "template_id": "musician-band"}
    table.put_item(Item=item)
    return item


def _row(table):
    return table.get_item(Key={"pk": "TENANT#acme", "sk": "SITE#s1"})["Item"]


def _publish(table, storage, site_item):
    return publish_handler._publish_site(
        table, None, "acme", "s1", site_item, {"slug": "musician-band"}, "/media/", {}, storage=storage,
    )


def test_rollback_sets_published_at_and_rolled_back_to(dynamodb_table, monkeypatch):
    storage = InMemorySiteStorage()
    site_item = _seed_site(dynamodb_table)
    monkeypatch.setattr(publish_handler, "_now", lambda: "2026-12-15T10:00:00+00:00")
    _publish(dynamodb_table, storage, site_item)
    monkeypatch.setattr(publish_handler, "_now", lambda: "2026-12-15T11:00:00+00:00")
    _publish(dynamodb_table, storage, site_item)
    assert _row(dynamodb_table).get("rolled_back_to") is None

    monkeypatch.setattr(publish_handler, "_now", lambda: "2026-12-15T12:00:00+00:00")
    assert publish_handler._rollback_site(dynamodb_table, None, "acme", "s1", 1, storage=storage) is not None
    row = _row(dynamodb_table)
    assert int(row["published_version"]) == 1
    assert int(row["rolled_back_to"]) == 1
    assert row["published_at"] == "2026-12-15T12:00:00+00:00"


def test_rollback_to_missing_version_changes_nothing(dynamodb_table, monkeypatch):
    storage = InMemorySiteStorage()
    site_item = _seed_site(dynamodb_table)
    monkeypatch.setattr(publish_handler, "_now", lambda: "2026-12-15T10:00:00+00:00")
    _publish(dynamodb_table, storage, site_item)
    assert publish_handler._rollback_site(dynamodb_table, None, "acme", "s1", 7, storage=storage) is None
    row = _row(dynamodb_table)
    assert row.get("rolled_back_to") is None
    assert row["published_at"] == "2026-12-15T10:00:00+00:00"


def test_publish_after_rollback_clears_rolled_back_to(dynamodb_table, monkeypatch):
    storage = InMemorySiteStorage()
    site_item = _seed_site(dynamodb_table)
    _publish(dynamodb_table, storage, site_item)
    _publish(dynamodb_table, storage, site_item)
    publish_handler._rollback_site(dynamodb_table, None, "acme", "s1", 1, storage=storage)
    assert int(_row(dynamodb_table)["rolled_back_to"]) == 1

    monkeypatch.setattr(publish_handler, "_now", lambda: "2026-12-15T13:00:00+00:00")
    result = _publish(dynamodb_table, storage, site_item)
    row = _row(dynamodb_table)
    assert row.get("rolled_back_to") is None
    assert int(row["published_version"]) == result["version"] == 3
    assert row["published_at"] == "2026-12-15T13:00:00+00:00"


def test_site_response_exposes_rolled_back_to():
    base = {"id": "s1", "name": "Acme", "slug": "acme", "status": "published"}
    assert _site_to_response({**base, "rolled_back_to": 2})["rolled_back_to"] == 2
    # Decimal from DynamoDB comes out as a plain int; absent or cleared is null.
    from decimal import Decimal

    assert _site_to_response({**base, "rolled_back_to": Decimal("3")})["rolled_back_to"] == 3
    assert _site_to_response(base)["rolled_back_to"] is None
    assert _site_to_response({**base, "rolled_back_to": None})["rolled_back_to"] is None
