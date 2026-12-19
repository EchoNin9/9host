#!/usr/bin/env python3
"""
Reconcile tenant storage_used_bytes counters with the bytes in 9host-media (JIN-288).

The default run is a **dry run that writes nothing** (DynamoDB Query/GetItem, S3 ListObjectsV2, plus
STS GetCallerIdentity for the account id). It prints one row per tenant and, with --json-out, saves
the report that --apply needs. Column meanings: api/storage_reconcile.py.

--apply writes only what an approved report says, per tenant, and only if the tenant has no open
upload reservation (JIN-297: apply never sweeps) and its counter, actual bytes and object count all
still equal the report (otherwise it skips with a reason: open_reservations / counter_changed /
objects_changed / tenant_gone / increase_not_allowed). The report must be for the same account,
table and bucket and be 15 min (the 600 s upload-URL lifetime + 5 min) to 24 h old. Lowering is the
default; raising a counter also needs --allow-increase. Every apply writes reconcile-apply-<ts>.json
(rewritten after each tenant) with the old and new value of each tenant.

--sweep (JIN-297) settles every due upload reservation row of each tenant (api/upload_reservations.py:
pass 1 from 5 min after the URL expired, pass 2 and row removal from 24 h after), with no limit. On its
own it is a dry run (Query / GetItem / HeadObject only); --sweep --apply writes. Both write
reconcile-sweep-<ts>.json (counter before/after and each row's result per tenant). HEAD and delete use
--bucket; --sweep is refused unless --table and --bucket are both production (9host-main / 9host-media)
or both not, so a table copy can never delete from 9host-media (JIN-311). Its clients use 5 s / 10 s
timeouts and at most 2 attempts per call.

Operator order: --sweep --apply, then a dry run (--json-out), wait >= 15 min, approve, then --apply.
Deploy note: URLs issued before JIN-297 live 3600 s and have no reservation row: do not run --apply
within 65 min of deploying JIN-297.

Usage:
  python scripts/reconcile_storage_bytes.py --profile echo9 --sweep            # preview
  python scripts/reconcile_storage_bytes.py --profile echo9 --sweep --apply    # settle reservations
  python scripts/reconcile_storage_bytes.py --profile echo9 --json-out reconcile-dry-run.json
  python scripts/reconcile_storage_bytes.py --profile echo9 --tenant acme
  # >= 15 min later, after approval:
  python scripts/reconcile_storage_bytes.py --profile echo9 --apply --from-report reconcile-dry-run.json
  python scripts/reconcile_storage_bytes.py --profile echo9 --apply --from-report r.json --allow-increase

Manual restore of one tenant from the apply artifact (status "applied"; "old" is the value to put back):
  aws dynamodb update-item --profile echo9 --region us-east-1 --table-name 9host-main \\
    --key '{"pk":{"S":"TENANT#<slug>"},"sk":{"S":"TENANT"}}' --condition-expression 'attribute_exists(pk)' \\
    --update-expression 'SET storage_used_bytes = :old' --expression-attribute-values '{":old":{"N":"<old>"}}'
  (if "old" is null, use --update-expression 'REMOVE storage_used_bytes' and no attribute values)

IAM:
  dry run: dynamodb:Query on the table and its index/byEntity, dynamodb:GetItem on the table,
           s3:ListBucket on 9host-media (sts:GetCallerIdentity needs no permission)
  apply:   the above plus dynamodb:UpdateItem on the table
  --sweep: dynamodb:Query (table + index/byEntity) and dynamodb:GetItem on the table, s3:GetObject on
           9host-media/* (HeadObject) and s3:ListBucket on 9host-media (without it, HeadObject of a
           missing key answers 403 instead of 404 and those rows are deferred forever); --sweep --apply
           also dynamodb:UpdateItem and dynamodb:DeleteItem on the table and s3:DeleteObject on
           9host-media/* (objects of deleted sites)
"""

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

# Allow importing api modules
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

import boto3

from storage_reconcile import ROW_FIELDS, ReportError, apply_report, build_report, sweep_tenants
from tenant_store import DynamoDBTenantStore
from upload_reservations import CLI_BOTO_CONFIG

PROD_TABLE, PROD_BUCKET = "9host-main", "9host-media"

COLUMNS = (
    ("tenant", "tenant"), ("tier", "tier"), ("quota", "quota"), ("counter", "counter"), ("actual", "actual"),
    ("drift", "drift"), ("object_count", "objs"), ("fonts_bytes", "fonts"), ("orphan_bytes", "orphan"),
    ("other_bytes", "other"), ("unreferenced_bytes", "unref"), ("pct_after", "pct"),
    ("over_quota_after", "over"), ("direction", "dir"), ("open_reservations", "open_res"),
    ("reserved_pending_bytes", "pending"), ("newest_object_at", "newest_object_at"),
)


def _cell(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def print_report(report: dict) -> None:
    rows = [[_cell(r.get(k)) for k, _ in COLUMNS] for r in report["rows"]]
    totals = report["totals"]
    rows.append(["TOTAL"] + ["" for _ in COLUMNS[1:]])
    for i, (k, _) in enumerate(COLUMNS):
        if k in totals:
            rows[-1][i] = _cell(totals[k])
    header = [h for _, h in COLUMNS]
    widths = [max(len(header[i]), *(len(r[i]) for r in rows)) for i in range(len(COLUMNS))]
    print(f"Storage reconcile (dry run) account={report['account_id']} table={report['table']} "
          f"bucket={report['bucket']} generated_at={report['generated_at']}")
    print("  ".join(h.ljust(w) for h, w in zip(header, widths)))
    for r in rows:
        print("  ".join(c.ljust(w) for c, w in zip(r, widths)))
    lower = [r["tenant"] for r in report["rows"] if r["direction"] == "lower"]
    raise_ = [r["tenant"] for r in report["rows"] if r["direction"] == "raise"]
    print(f"{len(report['rows'])} tenant(s): {len(lower)} to lower, {len(raise_)} to raise "
          f"(needs --allow-increase). Bytes are current S3 object sizes.")
    if report["tenantless_prefixes"]:
        print("Bucket prefixes with no tenant row: " + ", ".join(report["tenantless_prefixes"]))
    for w in report["warnings"]:
        print(f"WARNING: {w}")
    print("Dry run: nothing was written.")


def print_apply(artifact: dict, path: str) -> None:
    for r in artifact["results"]:
        detail = f" ({r['reason']})" if r["reason"] else ""
        print(f"{r['tenant']}: {r['status']}{detail}  {_cell(r['old'])} -> {r['new']}")
    applied = sum(1 for r in artifact["results"] if r["status"] == "applied")
    print(f"Applied {applied} of {len(artifact['results'])} tenant(s). Rollback record: {path}")


def print_sweep(artifact: dict, path: str) -> None:
    mode = "dry run, nothing written" if artifact["dry_run"] else "applied"
    for r in artifact["results"]:
        print(f"{r['tenant']}: due {r['due']}, settled {r['settled']}  counter "
              f"{_cell(r['counter_before'])} -> {_cell(r['counter_after'])}")
        for row in r["rows"]:
            detail = f" ({row['reason']})" if row.get("reason") else ""
            print(f"  {row['key']}: {row['status']}{detail}  {_cell(row.get('old'))} -> {_cell(row.get('new'))}")
    print(f"Sweep ({mode}). Record: {path}")


def _write_json(path: str, data: dict) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Reconcile tenant storage_used_bytes with 9host-media (dry run by default)")
    parser.add_argument("--table", default=os.environ.get("DYNAMODB_TABLE", "9host-main"))
    parser.add_argument("--bucket", default="9host-media")
    parser.add_argument("--profile", default=None, help="AWS profile, e.g. echo9 (default: boto3 chain)")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--tenant", action="append", default=None, help="limit to this tenant (repeatable)")
    parser.add_argument("--json-out", default=None, help="dry run: write the report JSON here")
    parser.add_argument("--apply", action="store_true", help="write counters from --from-report")
    parser.add_argument("--from-report", default=None, help="approved dry-run report JSON (required by --apply)")
    parser.add_argument("--allow-increase", action="store_true", help="--apply may also raise counters")
    parser.add_argument("--sweep", action="store_true",
                        help="settle due upload reservations (preview; with --apply: write)")
    parser.add_argument("--out-dir", default=".", help="--apply / --sweep: where the <kind>-<ts>.json record goes")
    args = parser.parse_args(argv)
    if args.sweep and (args.from_report or args.json_out or args.allow_increase):
        parser.error("--sweep takes only --apply, --tenant and --out-dir")
    if args.sweep and (args.table == PROD_TABLE) != (args.bucket == PROD_BUCKET):
        parser.error(f"--sweep needs --table and --bucket both production ({PROD_TABLE} / {PROD_BUCKET}) or both "
                     "not: a mismatched pair would delete or release against the wrong bucket")
    if not args.sweep and args.apply != bool(args.from_report):
        parser.error("--apply and --from-report go together")
    if args.apply and args.json_out:
        parser.error("--json-out is for the dry run")
    if args.allow_increase and not args.apply:
        parser.error("--allow-increase needs --apply")

    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    config = CLI_BOTO_CONFIG if args.sweep else None
    store = DynamoDBTenantStore(session.resource("dynamodb", config=config).Table(args.table))
    s3 = session.client("s3", config=config)
    account_id = session.client("sts").get_caller_identity()["Account"]

    if args.sweep:
        now = datetime.now(timezone.utc)
        path = os.path.join(args.out_dir, f"reconcile-sweep-{now.strftime('%Y%m%dT%H%M%SZ')}.json")
        artifact = sweep_tenants(store, s3, account_id=account_id, table_name=args.table, bucket=args.bucket,
                                 dry_run=not args.apply, tenants=args.tenant, now=now,
                                 checkpoint=lambda a: _write_json(path, a))
        _write_json(path, artifact)
        print_sweep(artifact, path)
        return 0

    if not args.apply:
        report = build_report(store, s3, bucket=args.bucket, table_name=args.table, account_id=account_id,
                              tenants=args.tenant)
        print_report(report)
        if args.json_out:
            _write_json(args.json_out, report)
            print(f"Report: {args.json_out}")
        return 0

    with open(args.from_report, "rb") as f:
        raw = f.read()
    report = json.loads(raw)
    now = datetime.now(timezone.utc)
    path = os.path.join(args.out_dir, f"reconcile-apply-{now.strftime('%Y%m%dT%H%M%SZ')}.json")
    try:
        artifact = apply_report(
            report, store, s3, account_id=account_id, table_name=args.table, bucket=args.bucket,
            report_sha256=hashlib.sha256(raw).hexdigest(), allow_increase=args.allow_increase,
            tenants=args.tenant, now=now, checkpoint=lambda a: _write_json(path, a),
        )
    except ReportError as e:
        print(f"Refusing to apply: {e}", file=sys.stderr)
        return 2
    _write_json(path, artifact)
    print_apply(artifact, path)
    return 0


assert {k for k, _ in COLUMNS} == set(ROW_FIELDS)

if __name__ == "__main__":
    sys.exit(main())
