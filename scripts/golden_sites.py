#!/usr/bin/env python3
"""
Golden site corpus (ADR-0004 §6, T-41 part 0): existing sites must compile byte-identically.

api/tests/golden/sites/*.json are SiteSnapshot fixtures. api/tests/golden/sites.sha256.json records the
sha256 of every file compile_site writes for each fixture, live and draft. tests/test_golden_sites.py
recompiles the fixtures and compares. During the ADR-0004 build no PR may change an existing hash: new
behaviour gets new fixtures.

Usage:
  python scripts/golden_sites.py                  # check the corpus against the manifest (exit 1 on drift)
  python scripts/golden_sites.py --write          # (re)generate the manifest. Only for new fixtures, or an
                                                  # owner-approved hash reset; never to paper over drift.
  python scripts/golden_sites.py --from-table 9host-main --out stage-before.json
      Real-data check, READ-ONLY. With the target environment's AWS credentials (e.g. AWS_PROFILE for
      stage), builds the snapshot of every published site through publish_handler._compile_inputs /
      _build_snapshot, compiles live (published content) and draft (all content) with a pinned
      generated_at, and writes {"tenant/site_id": {"live/<file>": sha256, "draft/<file>": sha256}}.
      No S3 access at all and no DynamoDB writes: the table handle only allows get_item/query/scan, and
      the store's lazy backfills are skipped. Run before and after a wave and diff the two outputs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

from site_compiler import SiteSnapshot, compile_site  # noqa: E402

FIXTURES_DIR = API / "tests" / "golden" / "sites"
MANIFEST = API / "tests" / "golden" / "sites.sha256.json"
MODES = ("live", "draft")
PINNED_GENERATED_AT = "2026-01-01T00:00:00+00:00"


# --- fixture corpus ------------------------------------------------------------------------------

def _stored_doc(page: dict) -> dict:
    """Fixture docs are JSON objects for readability; DynamoDB stores them as JSON strings."""
    doc = page.get("doc")
    return {**page, "doc": json.dumps(doc, separators=(",", ":"))} if isinstance(doc, dict) else page


def load_fixture(path: Path) -> SiteSnapshot:
    data = json.loads(path.read_text())["snapshot"]
    return SiteSnapshot(**{**data, "pages": [_stored_doc(p) for p in data["pages"]]})


def load_fixtures(directory: Path = FIXTURES_DIR) -> dict[str, SiteSnapshot]:
    return {p.stem: load_fixture(p) for p in sorted(directory.glob("*.json"))}


def bundle_hashes(snapshot: SiteSnapshot, mode: str) -> dict[str, str]:
    bundle = compile_site(snapshot, mode=mode)
    return {path: hashlib.sha256(body).hexdigest() for path, body in sorted(bundle.files.items())}


def corpus_hashes(fixtures: dict[str, SiteSnapshot] | None = None) -> dict[str, dict[str, dict[str, str]]]:
    fixtures = load_fixtures() if fixtures is None else fixtures
    return {name: {mode: bundle_hashes(snap, mode) for mode in MODES} for name, snap in sorted(fixtures.items())}


def diff_manifest(current: dict, expected: dict) -> list[str]:
    """Human-readable differences; [] when identical."""
    out = []
    for name in sorted(set(current) | set(expected)):
        if name not in expected:
            out.append(f"{name}: fixture not in manifest (new fixture: run --write)")
            continue
        if name not in current:
            out.append(f"{name}: in manifest but fixture is missing")
            continue
        for mode in MODES:
            cur, exp = current[name].get(mode, {}), expected[name].get(mode, {})
            for path in sorted(set(cur) | set(exp)):
                if cur.get(path) != exp.get(path):
                    what = "added" if path not in exp else "removed" if path not in cur else "changed"
                    out.append(f"{name}/{mode}/{path}: {what}")
    return out


def write_manifest(hashes: dict, path: Path = MANIFEST) -> None:
    path.write_text(json.dumps(hashes, indent=1, sort_keys=True) + "\n")


# --- read-only real-data mode -------------------------------------------------------------------

class ReadOnlyTable:
    """A DynamoDB Table handle that can only read. Any other attribute raises."""

    _ALLOWED = frozenset({"get_item", "query", "scan", "name", "table_name"})

    def __init__(self, table):
        self._table = table

    def __getattr__(self, name):
        if name not in self._ALLOWED:
            raise PermissionError(f"golden_sites --from-table is read-only: table.{name} is not allowed")
        return getattr(self._table, name)


def _read_only_store(table):
    from tenant_store import DynamoDBTenantStore

    class ReadOnlyStore(DynamoDBTenantStore):
        """Skips the store's lazy backfill writes (get_site / list_sites); results are built in memory."""

        def _put(self, item):
            pass

        def _put_if_absent(self, item):
            return False

        def _delete(self, pk, sk):
            return None

        def _set_attrs_if_exists(self, pk, sk, attrs):
            pass

        def _update_site_rows(self, pk, site_id, updates):
            return False

    return ReadOnlyStore(table)


def _site_keys(table) -> list[tuple[str, str]]:
    """(tenant_slug, site_id) for every site row (SITE_META# and legacy SITE#{id}), via Scan."""
    kwargs = {"FilterExpression": "begins_with(pk, :t) AND begins_with(sk, :s)",
              "ExpressionAttributeValues": {":t": "TENANT#", ":s": "SITE"},
              "ProjectionExpression": "pk, sk"}
    keys = set()
    resp = table.scan(**kwargs)
    while True:
        for item in resp.get("Items", []):
            tenant, sk = item["pk"][len("TENANT#"):], item["sk"]
            if sk.startswith("SITE_META#"):
                keys.add((tenant, sk[len("SITE_META#"):]))
            elif sk.startswith("SITE#") and sk.count("#") == 1:
                keys.add((tenant, sk[len("SITE#"):]))
        if "LastEvaluatedKey" not in resp:
            return sorted(keys)
        resp = table.scan(**kwargs, ExclusiveStartKey=resp["LastEvaluatedKey"])


def table_hashes(table, generated_at: str = PINNED_GENERATED_AT, tenant: str | None = None) -> dict:
    """{"tenant/site_id": {"live/<file>": sha256, "draft/<file>": sha256}} for every published site.
    A site that fails to build is recorded as {"error": "..."} so one bad row doesn't hide the rest."""
    import publish_handler
    from request_context import HttpError

    table = ReadOnlyTable(table)
    store = _read_only_store(table)
    out = {}
    for tenant_slug, site_id in _site_keys(table):
        if tenant and tenant_slug != tenant:
            continue
        site = store.get_site(tenant_slug, site_id)
        if not site or (site.get("status") or "").lower() != "published" or not (site.get("template_id") or "").strip():
            continue
        key = f"{tenant_slug}/{site_id}"
        try:
            template, features, media_base = publish_handler._compile_inputs(store, tenant_slug, site)
            files = {}
            for mode, published_only in (("live", True), ("draft", False)):
                snap = publish_handler._build_snapshot(
                    table, tenant_slug, site_id, site, template, media_base, features,
                    published_only=published_only, generated_at=generated_at,
                )
                files.update({f"{mode}/{p}": h for p, h in bundle_hashes(snap, mode).items()})
            out[key] = files
        except (HttpError, ValueError) as e:
            out[key] = {"error": str(e)}
    return out


# --- CLI -----------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Golden site corpus (ADR-0004 §6)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="regenerate api/tests/golden/sites.sha256.json")
    group.add_argument("--from-table", metavar="TABLE",
                       help="read-only real-data hashes from this DynamoDB table (e.g. 9host-main), using the "
                            "current AWS credentials (AWS_PROFILE selects stage or prod)")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--tenant", help="--from-table: limit to one tenant slug")
    parser.add_argument("--generated-at", default=PINNED_GENERATED_AT, help="--from-table: pinned timestamp")
    parser.add_argument("--out", help="--from-table: write JSON here instead of stdout")
    args = parser.parse_args(argv)

    if args.from_table:
        import boto3
        from tier_config import billing_state_line

        # JIN-168: features resolve from this shell's BILLING_ENABLED. stderr keeps stdout pure JSON.
        print(billing_state_line(), file=sys.stderr)

        table = boto3.resource("dynamodb", region_name=args.region).Table(args.from_table)
        result = json.dumps(table_hashes(table, args.generated_at, args.tenant), indent=1, sort_keys=True) + "\n"
        if args.out:
            Path(args.out).write_text(result)
        else:
            sys.stdout.write(result)
        return 0

    current = corpus_hashes()
    if args.write:
        write_manifest(current)
        print(f"Wrote {MANIFEST.relative_to(ROOT)} ({len(current)} fixtures)")
        return 0
    problems = diff_manifest(current, json.loads(MANIFEST.read_text()))
    for line in problems:
        print(line)
    print("golden sites: OK" if not problems else f"golden sites: {len(problems)} difference(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
