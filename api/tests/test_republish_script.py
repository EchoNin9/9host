"""SEC-29: republish_all_sites.py is a dry run by default and publishes with the API's inputs."""
import importlib.util
import pathlib

import pytest

import publish_handler
from tenant_store import DynamoDBTenantStore

_spec = importlib.util.spec_from_file_location(
    "republish_all_sites", pathlib.Path(__file__).resolve().parents[2] / "scripts" / "republish_all_sites.py")
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


class _ListOnlyS3:
    """The dry run's S3 client: a list paginator, nothing else (any other call is an AttributeError)."""

    def get_paginator(self, op):
        assert op == "list_objects_v2"
        return type("P", (), {"paginate": lambda self, **k: iter([{"Contents": []}])})()


class _Bundle:
    files = {"index.html": b"x"}
    manifest = {"files": [{"path": "index.html", "sha256": "0" * 64}]}


def test_dry_run_default_and_apply_uses_compile_inputs(dynamodb_table, monkeypatch):
    store = DynamoDBTenantStore(dynamodb_table)
    store.put_tenant("acme", {"tier": "FREE"})
    site = store.put_site("acme", {"name": "S", "slug": "s", "status": "published", "template_id": "t1"})
    published = []
    monkeypatch.setattr(publish_handler, "_compile_inputs", lambda st, t, s: ({"slug": "t1"}, {"media_gallery": False}, "/media/"))
    monkeypatch.setattr(publish_handler, "_publish_site", lambda *a, **k: published.append(k) or {"version": 1})
    monkeypatch.setattr(mod.boto3, "resource", lambda *a, **k: type("R", (), {"Table": lambda self, n: dynamodb_table})())

    compiled = []
    monkeypatch.setattr(publish_handler, "_compile_live", lambda *a: compiled.append(a) or (None, _Bundle()))
    monkeypatch.setattr(mod.boto3, "client", lambda *a, **k: _ListOnlyS3())  # JIN-507: lists current/ only
    assert [r["status"] for r in mod.republish("9host-main", "us-east-1", "acme", dry_run=True)] == ["ok"]
    assert published == [] and len(compiled) == 1  # dry run compiles via the publish path, writes nothing
    monkeypatch.setattr(mod.boto3, "client", lambda *a, **k: object())
    mod.republish("9host-main", "us-east-1", "acme", dry_run=False)
    assert published == [{"resolved_features": {"media_gallery": False}}]
    assert site["id"]


@pytest.mark.parametrize("billing, state", [(None, "off"), ("true", "on")])
def test_prints_resolved_billing_state_before_any_work(dynamodb_table, monkeypatch, capsys, billing, state):
    """JIN-168: features resolve from the operator's shell, so the script says which state it used."""
    if billing:
        monkeypatch.setenv("BILLING_ENABLED", billing)
    monkeypatch.setattr(mod.boto3, "resource", lambda *a, **k: type("R", (), {"Table": lambda self, n: dynamodb_table})())
    assert mod.republish("9host-main", "us-east-1", "acme", dry_run=True) == []
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith(f"BILLING_ENABLED: {state} ")
