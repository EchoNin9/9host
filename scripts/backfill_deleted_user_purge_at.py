#!/usr/bin/env python3
"""
JIN-315: set ``purge_at`` (the 9host-main TTL attribute) on DELETED_USER# rows written before it existed.

New markers get ``purge_at = write time + 21 days`` from ``TenantStore.put_deleted_user``. Rows written
earlier have none, so DynamoDB TTL never removes them. This sets ``purge_at = deleted_at + 21 days``
(``deleted_at`` is the ISO time the handler stored). A row older than 21 days gets a time in the past
and DynamoDB deletes it after TTL is enabled, typically within a few days (AWS gives no hard bound).

Reads one partition (Query on TENANT#_platform, sk begins_with DELETED_USER#); no scan.
Default is a dry run that writes nothing. ``--apply`` writes, one conditional UpdateItem per row
(only if the row still exists and still has no purge_at). Idempotent.

Usage:
  .venv/bin/python scripts/backfill_deleted_user_purge_at.py              # dry run
  .venv/bin/python scripts/backfill_deleted_user_purge_at.py --apply
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

import boto3  # noqa: E402
from boto3.dynamodb.conditions import Key  # noqa: E402
from botocore.exceptions import ClientError  # noqa: E402

from dynamodb_helpers import PLATFORM_TENANT, pk_tenant  # noqa: E402
from tenant_store import DELETED_USER_PURGE_AFTER_S, TTL_ATTR  # noqa: E402

SK_PREFIX = "DELETED_USER#"


def _deleted_epoch(item: dict, now: int) -> int:
    """Epoch seconds of ``deleted_at``; ``now`` if it is missing or unreadable (purges 21 days from now)."""
    try:
        return int(datetime.fromisoformat(str(item["deleted_at"])).timestamp())
    except (KeyError, ValueError, TypeError):
        return now


def plan(table, now: int) -> list[tuple[str, str, int]]:
    """(pk, sk, purge_at) for each DELETED_USER# row that has no purge_at yet."""
    pk = pk_tenant(PLATFORM_TENANT)
    kwargs = {"KeyConditionExpression": Key("pk").eq(pk) & Key("sk").begins_with(SK_PREFIX)}
    rows = []
    while True:
        resp = table.query(**kwargs)
        rows.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return [(r["pk"], r["sk"], _deleted_epoch(r, now) + DELETED_USER_PURGE_AFTER_S)
            for r in rows if TTL_ATTR not in r]


def backfill(table_name: str, apply: bool, table=None, now: int | None = None) -> int:
    """Print the plan; with ``apply`` write it. Returns the number of rows that need (or got) purge_at."""
    table = table or boto3.resource("dynamodb").Table(table_name)
    now = int(time.time()) if now is None else now
    todo = plan(table, now)
    if not todo:
        print(f"No {SK_PREFIX} rows need {TTL_ATTR}.")
        return 0
    verb = "Set" if apply else "Would set"
    written = 0
    for pk, sk, purge_at in todo:
        when = datetime.fromtimestamp(purge_at).astimezone().isoformat(timespec="seconds")
        past = " (already past: TTL deletes it, typically within a few days)" if purge_at <= now else ""
        if apply:
            try:
                table.update_item(
                    Key={"pk": pk, "sk": sk},
                    UpdateExpression="SET #t = :t",
                    ConditionExpression="attribute_exists(pk) AND attribute_not_exists(#t)",
                    ExpressionAttributeNames={"#t": TTL_ATTR},
                    ExpressionAttributeValues={":t": purge_at},
                )
            except ClientError as e:
                if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                    raise
                print(f"  Skipped {sk}: gone or already has {TTL_ATTR}")
                continue
            written += 1
        print(f"  {verb} {sk} {TTL_ATTR}={purge_at} ({when}){past}")
    print(f"{'Backfilled' if apply else 'Dry run: would backfill'} {written if apply else len(todo)} row(s).")
    return written if apply else len(todo)


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill purge_at (TTL) on DELETED_USER# rows (JIN-315)")
    parser.add_argument("--table", default=os.environ.get("DYNAMODB_TABLE", "9host-main"))
    parser.add_argument("--apply", action="store_true", help="write (default is a read-only dry run)")
    args = parser.parse_args()
    backfill(args.table, args.apply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
