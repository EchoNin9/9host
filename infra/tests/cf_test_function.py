#!/usr/bin/env python3
"""T-21: smoke-test a CloudFront Function in the REAL cloudfront-js-2.0 runtime before publishing.

node tests cannot catch runtime-only errors (T-18's "await in arguments" SyntaxError passed them
and 503'd every site). CI runs this BEFORE `tofu apply` publishes the function.

Existing function (the usual case):
  1. upload the new code to the function's DEVELOPMENT stage (LIVE is untouched),
  2. `test-function` the suite's viewer-request events,
  3. always restore DEVELOPMENT to the LIVE code/config, so tofu still sees the code change
     and updates + publishes exactly as before.

Function that doesn't exist yet (JIN-400: the first apply creates it), the scratch path:
  1. delete a leftover `<name><scratch-suffix>` that a killed run left behind (idempotent),
  2. create `<name><scratch-suffix>` (Runtime cloudfront-js-2.0, never published) with the new code,
  3. `test-function` its DEVELOPMENT stage, 4. always delete it.
  Use a different --scratch-suffix for a local run than CI's default.

Suites: site-content (default; mapped host -> rewrite, unmapped host -> 404) and www-redirect
(www -> the exact 301; apex, preview and no Host -> the request with uri/querystring unchanged).

Exit 1 on any FunctionErrorMessage, an unexpected result, or ComputeUtilization > 50.
The raw TestResult of every case is printed.
Usage: python infra/tests/cf_test_function.py [--name 9host-site-content] [--code infra/cf-site-content.js]
       python infra/tests/cf_test_function.py --name 9host-www-redirect --code infra/cf-www-redirect.js \
           --suite www-redirect [--scratch-suffix=-local-scratch]   (use "=": the value starts with "-")
Unit-tested offline with a stub client: api/tests/test_cf_test_function.py.
"""
import argparse
import hashlib
import json
import re
import sys

import boto3

MAPPED_URI = re.compile(r"^/[a-z0-9_-]+/[A-Za-z0-9_-]+/published/current/index\.html$")
MAX_COMPUTE = 50
RUNTIME = "cloudfront-js-2.0"
APEX_ORIGIN = "https://echo9.net"


def event(host, uri="/", querystring=None):
    headers = {"host": {"value": host}} if host is not None else {}
    return {
        "version": "1.0",
        "context": {"eventType": "viewer-request"},
        "viewer": {"ip": "192.0.2.1"},
        "request": {"method": "GET", "uri": uri, "querystring": querystring or {}, "headers": headers,
                    "cookies": {}},
    }


def qs_values(qs):
    """Order-insensitive view of a querystring object: key -> values (multiValue, else value)."""
    out = {}
    for key, entry in (qs or {}).items():
        entry = entry or {}
        if entry.get("multiValue"):
            out[key] = [item.get("value") for item in entry["multiValue"]]
        else:
            out[key] = [entry.get("value")]
    return out


def redirect_check(location):
    def check(out, ev):
        resp = out.get("response") or {}
        headers = resp.get("headers") or {}
        return (not out.get("request")
                and resp.get("statusCode") == 301
                and (headers.get("location") or {}).get("value") == location
                and (headers.get("cache-control") or {}).get("value") == "max-age=3600")
    return check


def pass_through_check(out, ev):
    """Not a response, and the returned request keeps the input's uri and querystring."""
    req = out.get("request")
    return (not out.get("response") and isinstance(req, dict)
            and req.get("uri") == ev["request"]["uri"]
            and qs_values(req.get("querystring")) == qs_values(ev["request"]["querystring"]))


def suite_cases(suite, args):
    """[(label, event, check(out, event) -> bool)] for a suite."""
    if suite == "site-content":
        return [
            ("mapped", event(args.mapped_host),
             lambda o, e: bool(MAPPED_URI.match((o.get("request") or {}).get("uri", "")))),
            ("unmapped", event(args.unmapped_host),
             lambda o, e: (o.get("response") or {}).get("statusCode") == 404),
        ]
    if suite == "www-redirect":
        y1 = {"y": {"value": "1"}}
        multi = {"y": {"value": "1", "multiValue": [{"value": "1"}, {"value": "3"}]}, "z": {"value": "2"}}
        return [
            ("www /x?y=1", event("www.echo9.net", "/x", y1), redirect_check(APEX_ORIGIN + "/x?y=1")),
            ("www /", event("www.echo9.net", "/"), redirect_check(APEX_ORIGIN + "/")),
            ("www /x?y=1&z=2&y=3", event("www.echo9.net", "/x", multi),
             redirect_check(APEX_ORIGIN + "/x?y=1&y=3&z=2")),
            ("apex /x?y=1", event("echo9.net", "/x", y1), pass_through_check),
            ("apex /", event("echo9.net", "/"), pass_through_check),
            ("preview /x?y=1", event("preview.echo9.net", "/x", y1), pass_through_check),
            ("no Host /x?y=1", event(None, "/x", y1), pass_through_check),
        ]
    raise ValueError(f"unknown suite {suite}")


def _compute(r):
    try:
        return float(r.get("ComputeUtilization"))
    except (TypeError, ValueError):
        return None


def run_cases(cf, name, etag, cases):
    """test-function each case against DEVELOPMENT; return the labels that failed."""
    failures = []
    for label, ev, check in cases:
        r = cf.test_function(Name=name, IfMatch=etag, Stage="DEVELOPMENT",
                             EventObject=json.dumps(ev).encode())["TestResult"]
        print(f"[{label}] raw TestResult: {json.dumps(r, default=str, sort_keys=True)}")
        err = r.get("FunctionErrorMessage")
        try:
            out = json.loads(r.get("FunctionOutput") or "{}")
        except ValueError:
            out = {}
        compute = _compute(r)
        reasons = []
        if err:
            reasons.append(f"error={err}")
        if compute is not None and compute > MAX_COMPUTE:
            reasons.append(f"compute {compute:g} > {MAX_COMPUTE}")
        if not err and not check(out, ev):
            reasons.append("unexpected result")
        print(f"{label}: {'OK' if not reasons else 'FAIL'} (compute {r.get('ComputeUtilization')})"
              + (f" {'; '.join(reasons)}" if reasons else ""))
        if reasons:
            failures.append(label)
    return failures


def describe_dev(cf, name):
    """DescribeFunction (DEVELOPMENT) or None when the function doesn't exist."""
    try:
        return cf.describe_function(Name=name, Stage="DEVELOPMENT")
    except cf.exceptions.NoSuchFunctionExists:
        return None


def delete_function(cf, name):
    etag = cf.describe_function(Name=name, Stage="DEVELOPMENT")["ETag"]
    cf.delete_function(Name=name, IfMatch=etag)


def run_existing(cf, name, dev, code, cases):
    try:
        live_cfg = cf.describe_function(Name=name, Stage="LIVE")["FunctionSummary"]["FunctionConfig"]
        live_code = cf.get_function(Name=name, Stage="LIVE")["FunctionCode"].read()
    except cf.exceptions.NoSuchFunctionExists:
        live_cfg = live_code = None  # never published: nothing to restore
    try:
        etag = cf.update_function(Name=name, IfMatch=dev["ETag"], FunctionCode=code,
                                  FunctionConfig=dev["FunctionSummary"]["FunctionConfig"])["ETag"]
        return run_cases(cf, name, etag, cases)
    finally:
        if live_code is not None:
            etag = cf.describe_function(Name=name, Stage="DEVELOPMENT")["ETag"]
            cf.update_function(Name=name, IfMatch=etag, FunctionCode=live_code, FunctionConfig=live_cfg)
            print("DEVELOPMENT stage restored to LIVE code")


def run_scratch(cf, name, scratch, code, cases):
    print(f"{name} does not exist yet: testing a scratch copy {scratch} (deleted afterwards)")
    if describe_dev(cf, scratch) is not None:
        print(f"deleting a leftover {scratch}")
        delete_function(cf, scratch)
    etag = cf.create_function(Name=scratch, FunctionCode=code,
                              FunctionConfig={"Comment": f"CI scratch copy of {name} (cf_test_function.py)",
                                              "Runtime": RUNTIME})["ETag"]
    try:
        return run_cases(cf, scratch, etag, cases)
    finally:
        try:
            delete_function(cf, scratch)
            print(f"deleted {scratch}")
        except Exception as e:  # the next run deletes a leaked scratch first; never mask the result
            print(f"::warning::could not delete {scratch}: {e}")


def main(argv=None, cf=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="9host-site-content")
    ap.add_argument("--code", default="infra/cf-site-content.js")
    ap.add_argument("--suite", choices=["site-content", "www-redirect"], default="site-content")
    ap.add_argument("--scratch-suffix", default="-ci-scratch", help="pass as --scratch-suffix=-x (leading dash)")
    ap.add_argument("--mapped-host", default="jinks4.echo9.net")
    ap.add_argument("--unmapped-host", default="nope-zzz-ci.echo9.net")
    args = ap.parse_args(argv)
    if not args.scratch_suffix:
        ap.error("--scratch-suffix must not be empty")

    with open(args.code, "rb") as f:
        code = f.read()
    print(f"{args.code} sha256 {hashlib.sha256(code).hexdigest()}, suite {args.suite}")
    cases = suite_cases(args.suite, args)

    cf = cf or boto3.client("cloudfront", region_name="us-east-1")
    name = args.name
    dev = describe_dev(cf, name)
    if dev is not None:
        failures = run_existing(cf, name, dev, code, cases)
    else:
        failures = run_scratch(cf, name, name + args.scratch_suffix, code, cases)

    if failures:
        print(f"::error::CloudFront test-function failed for {name}: {', '.join(failures)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
