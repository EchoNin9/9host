#!/usr/bin/env python3
"""
Strip presigned S3 URLs from stored content and published bundles (JIN-561).

Rich text stored presigned S3 GET URLs (``AWSAccessKeyId`` / ``X-Amz-Credential``, a signature and an
STS session token), and the renderer kept the signed query, so they shipped in public HTML. The code
fix stops new ones (save path, render path, publish guard). This script cleans what is already
stored, with the same helper (api/media_urls.py):

1. DynamoDB: every POST and PAGE row's ``body`` and every PAGE ``doc``. The doc is parsed, walked
   and re-serialized, never regex-edited. Each write is conditional on the row's ``updated_at``
   (``attribute_not_exists`` when it has none), so an edit saved meanwhile is never clobbered; a lost
   race is counted as ``conflict`` and a re-run picks the row up. ``updated_at`` is not bumped: the
   rewrite is not a content change and must not show as an unpublished edit.
2. S3 (the sites bucket): already-published files are rewritten **in place**. No republish: that would
   push saved-but-unpublished edits live and undo deliberate rollbacks. Covered prefixes:
   ``{t}/{s}/published/current/``, every ``{t}/{s}/published/v{N}/`` (rollback copies those verbatim),
   ``{t}/{s}/draft/`` (token-gated preview, shareable) and the legacy ``{t}/default/`` copy. Only text
   files (.html .xml .txt .css). ContentType, CacheControl and metadata are kept, and the write is
   conditional on the object's ETag (``IfMatch``) so a concurrent publish wins. v{N}/manifest.json
   keeps the as-published sha256 values (nothing verifies them).
3. CloudFront: the live paths of rewritten ``current/`` and ``default/`` files are invalidated on the
   sites distribution (``--distribution-id``; a publish creates no invalidation, CI invalidates
   ``/*``). More than MAX_INVALIDATION_PATHS paths become one ``/*``.

Dry run by default: reads only, prints what --apply would change. Output is counts per tenant/site
and totals; it never prints a URL, signature or token.

  --verify   scan the published prefixes (and the DynamoDB rows) and exit 1 if any presigned URL remains.

Usage:
  python scripts/migrate_presigned_media_urls.py --table 9host-main --bucket 9host-sites            # dry run
  python scripts/migrate_presigned_media_urls.py --table 9host-main --bucket 9host-sites --tenant jinks
  python scripts/migrate_presigned_media_urls.py --table 9host-main --bucket 9host-sites --apply \\
      --distribution-id E1P9K5ZO6DTDWR
  python scripts/migrate_presigned_media_urls.py --table 9host-main --bucket 9host-sites --verify

IAM: dry run / verify: dynamodb:Scan or Query, s3:ListBucket, s3:GetObject. --apply adds
dynamodb:UpdateItem, s3:PutObject and cloudfront:CreateInvalidation.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

import boto3  # noqa: E402
from botocore.exceptions import ClientError  # noqa: E402

from media_urls import count_presigned_urls, strip_presigned_in_item, strip_presigned_urls  # noqa: E402

TEXT_SUFFIXES = (".html", ".xml", ".txt", ".css")
MAX_INVALIDATION_PATHS = 100
DEFAULT_MEDIA_BASE = "/media/"  # stored and published media URLs (CLOUDFRONT_MEDIA_URL is unset in infra)

# {tenant}/{site}/published/current|v{N}/<path>, {tenant}/{site}/draft/<path>, {tenant}/default/<path>
_SITE_KEY_RE = re.compile(r"^(?P<t>[^/]+)/(?P<s>[^/]+)/(?:published/(?P<area>current|v[0-9]+)|(?P<draft>draft))/(?P<path>.+)$")
_DEFAULT_KEY_RE = re.compile(r"^(?P<t>[^/]+)/default/(?P<path>.+)$")
# Content rows: SITE#{site}#POST#{id} / SITE#{site}#PAGE#{path}
_CONTENT_SK_RE = re.compile(r"^SITE#(?P<s>[^#]+)#(?P<ct>POST|PAGE)#(?P<id>.+)$")


@dataclass
class SiteCounts:
    items_scanned: int = 0
    items_found: int = 0       # rows holding at least one presigned URL
    items_rewritten: int = 0
    items_conflict: int = 0    # updated_at changed under us: left for a re-run
    objects_scanned: int = 0
    objects_found: int = 0
    objects_rewritten: int = 0
    objects_conflict: int = 0  # ETag changed under us (a publish): left for a re-run
    urls_found: int = 0        # presigned URL tokens, rows + objects


@dataclass
class Report:
    sites: dict = field(default_factory=lambda: defaultdict(SiteCounts))
    invalidation_paths: set = field(default_factory=set)
    areas: dict = field(default_factory=lambda: defaultdict(Counter))  # (t, s) -> {current|versions|draft|default: n}
    errors: int = 0

    def site(self, tenant: str, site: str) -> SiteCounts:
        return self.sites[(tenant, site)]


# --- DynamoDB ------------------------------------------------------------------------------------

def iter_content_rows(table, tenant: str | None):
    """Every POST / PAGE row (all tenants by Scan, or one tenant by Query)."""
    if tenant:
        kwargs = {
            "KeyConditionExpression": "pk = :pk AND begins_with(sk, :site)",
            "ExpressionAttributeValues": {":pk": f"TENANT#{tenant}", ":site": "SITE#"},
        }
        op = table.query
    else:
        kwargs = {
            "FilterExpression": "begins_with(pk, :pk) AND (contains(sk, :post) OR contains(sk, :page))",
            "ExpressionAttributeValues": {":pk": "TENANT#", ":post": "#POST#", ":page": "#PAGE#"},
        }
        op = table.scan
    while True:
        resp = op(**kwargs)
        for item in resp.get("Items", []):
            if _CONTENT_SK_RE.match(item.get("sk", "")):
                yield item
        if "LastEvaluatedKey" not in resp:
            return
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def migrate_rows(table, report: Report, tenant: str | None, apply: bool, media_base: str) -> None:
    for item in iter_content_rows(table, tenant):
        t = item["pk"][len("TENANT#"):]
        s = _CONTENT_SK_RE.match(item["sk"]).group("s")
        counts = report.site(t, s)
        counts.items_scanned += 1
        found = sum(count_presigned_urls(item.get(f)) for f in ("body", "doc") if isinstance(item.get(f), str))
        if not found:
            continue
        counts.items_found += 1
        counts.urls_found += found
        new = {k: item[k] for k in ("body", "doc") if k in item}
        if not strip_presigned_in_item(new, t, s, media_base):
            continue  # only unparseable doc text matched: nothing safe to rewrite
        if not apply:
            continue
        sets, values = [], {}
        for f in ("body", "doc"):
            if f in new and new[f] != item.get(f):
                sets.append(f"#{f} = :{f}")
                values[f":{f}"] = new[f]
        names = {f"#{f}": f for f in ("body", "doc") if f":{f}" in values}
        if "updated_at" in item:
            cond = "#u = :u"
            names["#u"] = "updated_at"
            values[":u"] = item["updated_at"]
        else:
            cond = "attribute_exists(pk) AND attribute_not_exists(#u)"
            names["#u"] = "updated_at"
        try:
            table.update_item(
                Key={"pk": item["pk"], "sk": item["sk"]},
                UpdateExpression="SET " + ", ".join(sets),
                ConditionExpression=cond,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
            counts.items_rewritten += 1
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                counts.items_conflict += 1
            else:
                report.errors += 1
                print(f"ERROR update {t}/{s} {'#'.join(item['sk'].split('#')[2:])}: {e.response.get('Error', {}).get('Code')}",
                      file=sys.stderr)


# --- S3 ------------------------------------------------------------------------------------------

def classify_key(key: str):
    """(tenant, site, area, path) for a covered text object, else None. ``site`` is "default" for the
    legacy {t}/default/ copy; ``area`` is current / v{N} / draft / default."""
    if not key.endswith(TEXT_SUFFIXES):
        return None
    m = _SITE_KEY_RE.match(key)
    if m:
        return m.group("t"), m.group("s"), m.group("area") or "draft", m.group("path")
    m = _DEFAULT_KEY_RE.match(key)
    if m:
        return m.group("t"), "default", "default", m.group("path")
    return None


def live_paths(path: str) -> list[str]:
    """CloudFront paths serving a current/ file: ``blog/index.html`` -> /blog/ and /blog/index.html."""
    if path == "index.html":
        return ["/", "/index.html"]
    if path.endswith("/index.html"):
        return [f"/{path[:-len('index.html')]}", f"/{path}"]
    return [f"/{path}"]


def iter_keys(s3, bucket: str, tenant: str | None):
    paginator = s3.get_paginator("list_objects_v2")
    kwargs = {"Bucket": bucket}
    if tenant:
        kwargs["Prefix"] = f"{tenant}/"
    for page in paginator.paginate(**kwargs):
        for obj in page.get("Contents", []):
            yield obj["Key"]


def _default_site_ids(s3, bucket: str, tenant: str) -> str:
    """The site the legacy {t}/default/ copy came from (default.json), for own-site media rewrites."""
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=f"{tenant}/default.json")["Body"].read()).get("site_id") or ""
    except Exception:
        return ""


def migrate_objects(s3, bucket: str, report: Report, tenant: str | None, apply: bool, media_base: str) -> None:
    default_sites: dict[str, str] = {}
    for key in iter_keys(s3, bucket, tenant):
        info = classify_key(key)
        if not info:
            continue
        t, s, area, path = info
        counts = report.site(t, s)
        counts.objects_scanned += 1
        try:
            obj = s3.get_object(Bucket=bucket, Key=key)
            raw = obj["Body"].read()
        except ClientError as e:
            report.errors += 1
            print(f"ERROR get {key}: {e.response.get('Error', {}).get('Code')}", file=sys.stderr)
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        found = count_presigned_urls(text)
        if not found:
            continue
        counts.objects_found += 1
        counts.urls_found += found
        report.areas[(t, s)]["versions" if area.startswith("v") else area] += 1
        if not apply:
            continue
        own_site = s
        if s == "default":
            own_site = default_sites.setdefault(t, _default_site_ids(s3, bucket, t))
        new_text = strip_presigned_urls(text, t, own_site, media_base)
        if new_text == text:
            continue
        put = {"Bucket": bucket, "Key": key, "Body": new_text.encode("utf-8"),
               "ContentType": obj.get("ContentType") or "text/html; charset=utf-8", "IfMatch": obj["ETag"]}
        if obj.get("CacheControl"):
            put["CacheControl"] = obj["CacheControl"]
        if obj.get("Metadata"):
            put["Metadata"] = obj["Metadata"]
        try:
            s3.put_object(**put)
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code")
            if code in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
                counts.objects_conflict += 1
            else:
                report.errors += 1
                print(f"ERROR put {key}: {code}", file=sys.stderr)
            continue
        counts.objects_rewritten += 1
        if area in ("current", "default"):
            report.invalidation_paths.update(live_paths(path))


def invalidate(cf, distribution_id: str, paths: set[str]) -> str:
    items = ["/*"] if len(paths) > MAX_INVALIDATION_PATHS else sorted(paths)
    resp = cf.create_invalidation(
        DistributionId=distribution_id,
        InvalidationBatch={"Paths": {"Quantity": len(items), "Items": items},
                           "CallerReference": f"jin561-presigned-{int(time.time())}"},
    )
    return resp["Invalidation"]["Id"]


# --- Report --------------------------------------------------------------------------------------

def print_report(report: Report, mode: str) -> SiteCounts:
    total = SiteCounts()
    print(f"mode: {mode}")
    print(f"{'tenant/site':<56} {'rows':>5} {'found':>5} {'fixed':>5} {'confl':>5} | "
          f"{'objs':>5} {'found':>5} {'fixed':>5} {'confl':>5} | {'urls':>5}")
    for (t, s), c in sorted(report.sites.items()):
        for f in total.__dataclass_fields__:
            setattr(total, f, getattr(total, f) + getattr(c, f))
        if not (c.items_found or c.objects_found):
            continue
        print(f"{t + '/' + s:<56} {c.items_scanned:>5} {c.items_found:>5} {c.items_rewritten:>5} "
              f"{c.items_conflict:>5} | {c.objects_scanned:>5} {c.objects_found:>5} {c.objects_rewritten:>5} "
              f"{c.objects_conflict:>5} | {c.urls_found:>5}")
        if report.areas.get((t, s)):
            print("    objects found by area: " + " ".join(f"{k}={v}" for k, v in sorted(report.areas[(t, s)].items())))
    print(f"{'TOTAL (' + str(len(report.sites)) + ' sites scanned)':<56} {total.items_scanned:>5} "
          f"{total.items_found:>5} {total.items_rewritten:>5} {total.items_conflict:>5} | "
          f"{total.objects_scanned:>5} {total.objects_found:>5} {total.objects_rewritten:>5} "
          f"{total.objects_conflict:>5} | {total.urls_found:>5}")
    print("columns: rows = POST/PAGE rows scanned; objs = published/draft text objects scanned; "
          "found = holding a presigned URL; fixed = rewritten; confl = changed meanwhile (re-run); "
          "urls = presigned URL tokens found")
    return total


def run(table, s3, cf, bucket: str, tenant: str | None = None, apply: bool = False, verify: bool = False,
        distribution_id: str | None = None, media_base: str = DEFAULT_MEDIA_BASE) -> int:
    """Run the migration (or the verify scan) and return the exit code."""
    report = Report()
    migrate_rows(table, report, tenant, apply and not verify, media_base)
    migrate_objects(s3, bucket, report, tenant, apply and not verify, media_base)
    mode = "verify" if verify else ("apply" if apply else "dry-run")
    total = print_report(report, mode)
    if verify:
        remaining = total.items_found + total.objects_found
        print(f"verify: {'FAIL' if remaining else 'OK'} ({total.items_found} rows, {total.objects_found} objects "
              "still hold a presigned URL)")
        return 1 if remaining or report.errors else 0
    if apply and report.invalidation_paths:
        if distribution_id:
            inv = invalidate(cf, distribution_id, report.invalidation_paths)
            print(f"invalidation {inv} on {distribution_id}: {len(report.invalidation_paths)} paths")
        else:
            print(f"WARNING: no --distribution-id; {len(report.invalidation_paths)} live paths may serve the old "
                  "HTML for up to 5 minutes (s-maxage=300). Invalidate the sites distribution /* if needed.")
    if not apply and (total.items_found or total.objects_found):
        print("dry run: nothing written. Re-run with --apply to rewrite.")
    return 1 if report.errors else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--table", required=True, help="DynamoDB table (9host-main)")
    ap.add_argument("--bucket", default="9host-sites", help="sites bucket (default 9host-sites)")
    ap.add_argument("--tenant", help="limit to one tenant slug")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="write the rewrites (default: dry run)")
    mode.add_argument("--verify", action="store_true", help="exit 1 if any presigned URL remains")
    ap.add_argument("--distribution-id", default=os.environ.get("CLOUDFRONT_SITES_DISTRIBUTION_ID"),
                    help="sites CloudFront distribution to invalidate after --apply")
    ap.add_argument("--media-base", default=DEFAULT_MEDIA_BASE, help="media URL base (default /media/)")
    ap.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    ap.add_argument("--profile", help="AWS profile (else the default credential chain)")
    args = ap.parse_args(argv)

    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    table = session.resource("dynamodb").Table(args.table)
    s3 = session.client("s3")
    cf = session.client("cloudfront") if args.apply else None
    return run(table, s3, cf, args.bucket, tenant=args.tenant, apply=args.apply, verify=args.verify,
               distribution_id=args.distribution_id, media_base=args.media_base)


if __name__ == "__main__":
    sys.exit(main())
