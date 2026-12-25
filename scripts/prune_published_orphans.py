#!/usr/bin/env python3
"""
Report stale files in published/current/ (JIN-468 / JIN-507). Report only: there is no --apply.

Before JIN-507 a publish or rollback never deleted anything from {tenant}/{site}/published/current/,
so pages and posts that were deleted or renamed kept serving their last HTML. This script finds those
orphans for every site straight from S3 (no DynamoDB):

  1. list every {tenant}/{site}/published/current.json;
  2. read it, then the version's v{N}/manifest.json;
  3. list current/ and print each key that is not in the manifest, with size and last-modified,
     plus totals.

A site with no current.json version, no manifest, an empty file list, or no index.html in its
manifest is skipped and reported, never treated as all-orphans. Keys that are not plain paths under
current/ are reported as odd and never counted as orphans. Only read calls are made
(list_objects_v2, get_object): the client is wrapped so any other call raises.

The fix: the next publish of the site prunes its orphans (docs/BATCH_JOBS.md).

Usage:
  python scripts/prune_published_orphans.py                       # all tenants, text
  python scripts/prune_published_orphans.py --tenant jinks --json
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

import boto3
from botocore.exceptions import ClientError

from site_storage import S3_SITES_BUCKET, classify_current_keys, current_prefix, valid_site_ids

READ_CALLS = frozenset({"list_objects_v2", "get_object", "get_paginator"})


class ReadOnlyS3:
    """Exposes only the read calls this script needs; anything else raises before reaching AWS."""

    def __init__(self, client):
        self._client = client

    def __getattr__(self, name):
        if name not in READ_CALLS:
            raise PermissionError(f"prune_published_orphans is read-only; refused s3.{name}")
        return getattr(self._client, name)


def _prefixes(s3, bucket: str, prefix: str) -> list[str]:
    out = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix, Delimiter="/"):
        out.extend(cp["Prefix"] for cp in page.get("CommonPrefixes", []))
    return out


def _objects(s3, bucket: str, prefix: str) -> list[dict]:
    out = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        out.extend(page.get("Contents", []))
    return out


def _get_json(s3, bucket: str, key: str):
    try:
        raw = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return None
        raise
    return json.loads(raw.decode("utf-8"))


def find_sites(s3, bucket: str, tenant: str | None = None) -> list[tuple[str, str]]:
    """(tenant, site) for every {tenant}/{site}/published/current.json in the bucket."""
    tenants = [f"{tenant}/"] if tenant else _prefixes(s3, bucket, "")
    sites = []
    for t_prefix in tenants:
        for s_prefix in _prefixes(s3, bucket, t_prefix):
            for obj in _objects(s3, bucket, f"{s_prefix}published/current.json"):
                if obj["Key"] == f"{s_prefix}published/current.json":
                    sites.append((t_prefix.rstrip("/"), s_prefix[len(t_prefix):].rstrip("/")))
    return sites


def scan_site(s3, bucket: str, tenant: str, site: str) -> dict:
    """One site's report: {"tenant", "site", "version", "orphans": [{key, size, last_modified}],
    "odd": [...], "skipped": reason or None}."""
    out = {"tenant": tenant, "site": site, "version": None, "orphans": [], "odd": [], "skipped": None}
    if not valid_site_ids(tenant, site):
        out["skipped"] = "tenant or site id fails the edge regexes"
        return out
    published = f"{tenant}/{site}/published/"
    pointer = _get_json(s3, bucket, f"{published}current.json") or {}
    try:
        version = int(pointer.get("version"))
    except (TypeError, ValueError):
        out["skipped"] = "current.json has no version"
        return out
    out["version"] = version
    manifest = _get_json(s3, bucket, f"{published}v{version}/manifest.json")
    if not manifest:
        out["skipped"] = f"no v{version}/manifest.json"
        return out
    keep = {f.get("path") for f in manifest.get("files") or [] if isinstance(f, dict) and f.get("path")}
    if not keep:
        out["skipped"] = f"v{version}/manifest.json lists no files"
        return out
    if "index.html" not in keep:
        out["skipped"] = f"v{version}/manifest.json has no index.html (a publish would refuse to prune)"
        return out
    cur = current_prefix(tenant, site)
    objects = {o["Key"]: o for o in _objects(s3, bucket, cur)}
    orphans, odd = classify_current_keys(cur, objects, keep)
    out["odd"] = odd
    out["orphans"] = [{"key": k, "size": int(objects[k].get("Size") or 0),
                       "last_modified": objects[k]["LastModified"].isoformat()
                       if hasattr(objects[k].get("LastModified"), "isoformat") else str(objects[k].get("LastModified"))}
                      for k in orphans]
    return out


def report(s3, bucket: str, tenant: str | None = None) -> dict:
    sites = [scan_site(s3, bucket, t, s) for t, s in find_sites(s3, bucket, tenant)]
    orphans = [o for r in sites for o in r["orphans"]]
    return {
        "bucket": bucket,
        "sites": sites,
        "totals": {
            "sites": len(sites),
            "sites_with_orphans": sum(1 for r in sites if r["orphans"]),
            "sites_skipped": sum(1 for r in sites if r["skipped"]),
            "orphans": len(orphans),
            "orphan_bytes": sum(o["size"] for o in orphans),
            "odd_keys": sum(len(r["odd"]) for r in sites),
        },
    }


def print_text(rep: dict) -> None:
    for r in rep["sites"]:
        label = f"{r['tenant']}/{r['site']}"
        if r["skipped"]:
            print(f"SKIP {label} — {r['skipped']}")
            continue
        print(f"{'ORPH' if r['orphans'] else 'OK  '} {label} v{r['version']} — {len(r['orphans'])} orphan(s)")
        for o in r["orphans"]:
            print(f"     {o['size']:>10}  {o['last_modified']}  {o['key']}")
        for k in r["odd"]:
            print(f"     odd key (never pruned): {k}")
    t = rep["totals"]
    print(f"\n{t['sites']} site(s); {t['sites_with_orphans']} with orphans; {t['sites_skipped']} skipped; "
          f"{t['orphans']} orphan file(s), {t['orphan_bytes']} bytes; {t['odd_keys']} odd key(s). "
          "Report only: nothing was changed.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Report stale files in published/current/ (read-only)")
    parser.add_argument("--bucket", default=S3_SITES_BUCKET)
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--profile", default=None, help="AWS profile (optional)")
    parser.add_argument("--tenant", default=None, help="Limit to one tenant slug")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON")
    args = parser.parse_args(argv)

    session = boto3.Session(profile_name=args.profile) if args.profile else boto3
    s3 = ReadOnlyS3(session.client("s3", region_name=args.region))
    rep = report(s3, args.bucket, args.tenant)
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print_text(rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
