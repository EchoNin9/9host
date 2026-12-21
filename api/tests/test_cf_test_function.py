"""JIN-400: infra/tests/cf_test_function.py (the CI test-function gate) offline, with a stub CloudFront client.

Covers the --suite switch (site-content stays the default), the scratch path for a function that doesn't
exist yet (Runtime cloudfront-js-2.0, idempotent, always deleted), the existing-function path (DEVELOPMENT
updated then restored to LIVE), every failure rule (FunctionErrorMessage, wrong result, compute > 50) and
the www redirect comparison (query order-insensitive across keys, order-sensitive within a key).
One test runs the real infra/cf-www-redirect.js under node as the stub's runtime, when node is installed.
"""
import importlib.util
import io
import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("cf_test_function", ROOT / "infra" / "tests" / "cf_test_function.py")
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

WWW_CODE = str(ROOT / "infra" / "cf-www-redirect.js")
SITE_CODE = str(ROOT / "infra" / "cf-site-content.js")


class NoSuchFunctionExists(Exception):
    pass


class FakeCF:
    """Just enough of the boto3 CloudFront client. `run(code, event) -> TestResult dict` plays the runtime."""

    class exceptions:  # noqa: N801 - mirrors boto3's client.exceptions
        pass

    exceptions.NoSuchFunctionExists = NoSuchFunctionExists

    def __init__(self, run, functions=None):
        self.run = run
        self.functions = functions or {}  # name -> {"dev": (code, cfg), "live": (code, cfg) | None, "n": int}
        self.calls = []

    def _fn(self, name):
        if name not in self.functions:
            raise NoSuchFunctionExists(name)
        return self.functions[name]

    def _etag(self, name):
        return f"{name}-E{self.functions[name]['n']}"

    def describe_function(self, Name, Stage="LIVE"):
        self.calls.append(("describe", Name, Stage))
        fn = self._fn(Name)
        code, cfg = fn["dev"] if Stage == "DEVELOPMENT" else (fn["live"] or (None, None))
        if cfg is None:
            raise NoSuchFunctionExists(f"{Name} {Stage}")
        return {"ETag": self._etag(Name), "FunctionSummary": {"FunctionConfig": cfg}}

    def get_function(self, Name, Stage="LIVE"):
        self.calls.append(("get", Name, Stage))
        live = self._fn(Name)["live"]
        if live is None:
            raise NoSuchFunctionExists(Name)
        return {"FunctionCode": io.BytesIO(live[0])}

    def update_function(self, Name, IfMatch, FunctionCode, FunctionConfig):
        self.calls.append(("update", Name, FunctionCode))
        assert IfMatch == self._etag(Name)
        fn = self._fn(Name)
        fn["dev"] = (FunctionCode, FunctionConfig)
        fn["n"] += 1
        return {"ETag": self._etag(Name)}

    def create_function(self, Name, FunctionConfig, FunctionCode):
        self.calls.append(("create", Name, FunctionConfig))
        assert Name not in self.functions, "FunctionAlreadyExists"
        self.functions[Name] = {"dev": (FunctionCode, FunctionConfig), "live": None, "n": 1}
        return {"ETag": self._etag(Name)}

    def delete_function(self, Name, IfMatch):
        self.calls.append(("delete", Name))
        assert IfMatch == self._etag(Name)
        del self.functions[Name]

    def test_function(self, Name, IfMatch, Stage, EventObject):
        self.calls.append(("test", Name, Stage))
        assert Stage == "DEVELOPMENT" and IfMatch == self._etag(Name)
        return {"TestResult": self.run(self.functions[Name]["dev"][0], json.loads(EventObject))}

    def names(self, op):
        return [c[1] for c in self.calls if c[0] == op]


def result(output, error=None, compute="12"):
    r = {"FunctionSummary": {}, "ComputeUtilization": compute, "FunctionExecutionLogs": []}
    if error:
        r["FunctionErrorMessage"] = error
    else:
        r["FunctionOutput"] = json.dumps(output)
    return r


def ideal_www(code, ev, key_order=lambda keys: keys):
    """What a correct www-redirect function returns for the suite's events (fails open on a bad item).

    key_order plays the real runtime's unstable enumeration order of request.querystring keys.
    """
    req = ev["request"]
    host = (req["headers"].get("host") or {}).get("value", "")
    if host.lower() != "www.echo9.net":
        return result({"request": req})
    parts = []
    qs = req["querystring"]
    for k in key_order(list(qs)):
        e = qs[k]
        values = [i.get("value") for i in e["multiValue"]] if e.get("multiValue") else [e["value"]]
        if not all(isinstance(v, str) for v in values):
            return result({"request": req})
        parts.extend(f"{k}={v}" for v in values)
    loc = "https://echo9.net" + req["uri"] + ("?" + "&".join(parts) if parts else "")
    return result({"response": {"statusCode": 301, "statusDescription": "Moved Permanently",
                                "headers": {"location": {"value": loc}, "cache-control": {"value": "max-age=3600"}}}})


def ideal_site(code, ev):
    host = ev["request"]["headers"]["host"]["value"]
    if host == "jinks4.echo9.net":
        return result({"request": {**ev["request"], "uri": "/jinks4/s1/published/current/index.html"}})
    return result({"response": {"statusCode": 404}})


WWW_ARGS = ["--name", "9host-www-redirect", "--code", WWW_CODE, "--suite", "www-redirect"]
N_WWW = 9  # cases in the www-redirect suite


def existing(name, live=True):
    cfg = {"Comment": "c", "Runtime": "cloudfront-js-2.0"}
    return {name: {"dev": (b"LIVE-CODE", cfg), "live": (b"LIVE-CODE", cfg) if live else None, "n": 3}}


# ------------------------------------------------------------------------------ scratch path
def test_scratch_path_creates_tests_and_deletes_with_the_ci_suffix(capsys):
    cf = FakeCF(ideal_www)
    mod.main(WWW_ARGS, cf=cf)
    out = capsys.readouterr().out
    scratch = "9host-www-redirect-ci-scratch"
    assert cf.names("create") == [scratch]
    cfg = [c[2] for c in cf.calls if c[0] == "create"][0]
    assert cfg["Runtime"] == "cloudfront-js-2.0"
    assert set(cf.names("test")) == {scratch} and len(cf.names("test")) == N_WWW
    assert cf.names("delete") == [scratch] and cf.functions == {}
    assert cf.names("update") == []  # the real name is never touched
    assert "9host-www-redirect does not exist yet" in out and f"deleted {scratch}" in out
    assert out.count("raw TestResult:") == N_WWW
    assert "FAIL" not in out


def test_scratch_suffix_is_configurable_and_never_empty(capsys):
    cf = FakeCF(ideal_www)
    mod.main(WWW_ARGS + ["--scratch-suffix=-local-scratch"], cf=cf)
    assert cf.names("create") == ["9host-www-redirect-local-scratch"]
    with pytest.raises(SystemExit):
        mod.main(WWW_ARGS + ["--scratch-suffix="], cf=FakeCF(ideal_www))


def test_scratch_path_deletes_a_leftover_scratch_first(capsys):
    cf = FakeCF(ideal_www, functions={"9host-www-redirect-ci-scratch": {
        "dev": (b"old", {"Comment": "", "Runtime": "cloudfront-js-2.0"}), "live": None, "n": 5}})
    mod.main(WWW_ARGS, cf=cf)
    ops = [c[0] for c in cf.calls if c[0] in ("create", "delete")]
    assert ops == ["delete", "create", "delete"]
    assert "deleting a leftover 9host-www-redirect-ci-scratch" in capsys.readouterr().out
    assert cf.functions == {}


def test_scratch_is_deleted_when_a_test_call_raises():
    def boom(code, ev):
        raise RuntimeError("throttled")
    cf = FakeCF(boom)
    with pytest.raises(RuntimeError):
        mod.main(WWW_ARGS, cf=cf)
    assert cf.functions == {} and cf.names("delete") == ["9host-www-redirect-ci-scratch"]


def test_scratch_delete_failure_warns_without_masking_the_result(capsys, monkeypatch):
    cf = FakeCF(ideal_www)
    monkeypatch.setattr(cf, "delete_function", lambda **k: (_ for _ in ()).throw(RuntimeError("nope")))
    mod.main(WWW_ARGS, cf=cf)  # all cases passed: exit 0
    assert "::warning::could not delete 9host-www-redirect-ci-scratch" in capsys.readouterr().out


# ----------------------------------------------------------------------------- existing path
def test_existing_function_tests_development_and_restores_live(capsys):
    cf = FakeCF(ideal_www, functions=existing("9host-www-redirect"))
    mod.main(WWW_ARGS, cf=cf)
    assert cf.names("create") == [] and cf.names("delete") == []
    assert set(cf.names("test")) == {"9host-www-redirect"}
    updates = [c[2] for c in cf.calls if c[0] == "update"]
    assert updates == [pathlib.Path(WWW_CODE).read_bytes(), b"LIVE-CODE"]
    assert cf.functions["9host-www-redirect"]["dev"][0] == b"LIVE-CODE"
    assert "DEVELOPMENT stage restored to LIVE code" in capsys.readouterr().out


def test_default_suite_is_site_content_unchanged(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)  # the default --code is relative to the repo root, as in CI
    cf = FakeCF(ideal_site, functions=existing("9host-site-content"))
    mod.main([], cf=cf)
    out = capsys.readouterr().out
    assert cf.names("test") == ["9host-site-content", "9host-site-content"]
    assert "mapped: OK" in out and "unmapped: OK" in out
    assert "suite site-content" in out


# ----------------------------------------------------------------------------- failure rules
def _fails(run, capsys, args=WWW_ARGS):
    cf = FakeCF(run)
    with pytest.raises(SystemExit) as exc:
        mod.main(args, cf=cf)
    assert exc.value.code == 1
    assert cf.functions == {}  # scratch still deleted
    return capsys.readouterr().out


def test_function_error_message_fails(capsys):
    out = _fails(lambda c, e: result(None, error="SyntaxError: await in arguments not supported"), capsys)
    assert "error=SyntaxError" in out and "::error::" in out


@pytest.mark.parametrize("compute,fails", [("50", False), ("51", True), ("50.5", True), ("7", False)])
def test_compute_utilization_over_50_fails(capsys, compute, fails):
    run = lambda c, e: {**ideal_www(c, e), "ComputeUtilization": compute}
    if fails:
        assert "> 50" in _fails(run, capsys)
    else:
        mod.main(WWW_ARGS, cf=FakeCF(run))


def _www_with(change):
    def run(code, ev):
        r = ideal_www(code, ev)
        out = json.loads(r["FunctionOutput"])
        change(ev["request"], out)
        r["FunctionOutput"] = json.dumps(out)
        return r
    return run


def _set_header(name, value, only_if=None):
    def change(req, out):
        loc = ((out.get("response") or {}).get("headers") or {}).get(name)
        if loc and (only_if is None or only_if in loc["value"]):
            loc["value"] = value
    return change


def _on_request(fn):
    def change(req, out):
        if out.get("request"):
            fn(out)
    return change


def _respond(out):
    out.pop("request")
    out["response"] = {"statusCode": 200}


def _redirect_malformed(req, out):
    """A function that skips the bad multiValue item instead of failing open."""
    if "bogus" in json.dumps(req["querystring"]) and out.get("request"):
        out.pop("request")
        out["response"] = {"statusCode": 301, "headers": {"location": {"value": "https://echo9.net/x?y=1"},
                                                          "cache-control": {"value": "max-age=3600"}}}


@pytest.mark.parametrize("label,change", [
    ("location", _set_header("location", "https://www.echo9.net/")),
    ("cache-control", _set_header("cache-control", "max-age=31536000")),
    ("status", lambda req, out: out.get("response") and out["response"].update(statusCode=302)),
    ("swapped within-key order", _set_header("location", "https://echo9.net/x?y=3&y=1&z=2", only_if="y=3")),
    ("percent-encoding decoded", _set_header("location", "https://echo9.net/x?q=a b&c&r=a b", only_if="%26")),
    ("malformed item redirected", _redirect_malformed),
    ("non-www uri altered", _on_request(lambda out: out["request"].update(uri="/x/index.html"))),
    ("non-www query altered", _on_request(lambda out: out["request"].update(querystring={}))),
    ("non-www responded", _on_request(_respond)),
])
def test_wrong_results_fail(capsys, label, change):
    assert "unexpected result" in _fails(_www_with(change), capsys), label


def test_www_suite_cases_pin_the_plan():
    args = type("A", (), {"mapped_host": "m", "unmapped_host": "u"})()
    suite = mod.suite_cases("www-redirect", args)
    assert len(suite) == N_WWW
    cases = {label: ev["request"] for label, ev, _ in suite}
    checks = {label: check for label, _, check in suite}
    assert list(cases) == ["www /x?y=1", "www /", "www /x?y=1&z=2&y=3", "www /x percent-encoded",
                           "www /x malformed multiValue (fail open)", "apex /x?y=1", "apex /",
                           "preview /x?y=1", "no Host /x?y=1"]
    assert cases["no Host /x?y=1"]["headers"] == {}
    assert cases["www /x?y=1&z=2&y=3"]["querystring"] == {
        "y": {"value": "1", "multiValue": [{"value": "1"}, {"value": "3"}]}, "z": {"value": "2"}}
    assert cases["www /x percent-encoded"]["uri"] == "/x"
    assert cases["www /x percent-encoded"]["querystring"] == {"q": {"value": "a%20b%26c"}, "r": {"value": "a+b"}}
    assert cases["www /x malformed multiValue (fail open)"]["uri"] == "/x"
    assert cases["www /x malformed multiValue (fail open)"]["querystring"] == {
        "y": {"value": "1", "multiValue": [{"bogus": 1}]}}
    assert checks["www /x malformed multiValue (fail open)"] is mod.pass_through_check


def test_www_suite_passes_whatever_order_the_runtime_enumerates_keys(capsys):
    # dev.yml run 50762019182: the real runtime returned ?z=2&y=1&y=3, node returns ?y=1&y=3&z=2
    for order in (lambda keys: keys, lambda keys: keys[::-1]):
        mod.main(WWW_ARGS, cf=FakeCF(lambda c, e, order=order: ideal_www(c, e, key_order=order)))
        out = capsys.readouterr().out
        assert out.count(": OK") == N_WWW and "FAIL" not in out


# ------------------------------------------------------------------- the redirect comparison
def _redirect(location, status=301, cache="max-age=3600"):
    return {"response": {"statusCode": status, "statusDescription": "Moved Permanently",
                         "headers": {"location": {"value": location}, "cache-control": {"value": cache}}}}


MULTI = mod.redirect_check("https://echo9.net/x?y=1&y=3&z=2")


@pytest.mark.parametrize("location", [
    "https://echo9.net/x?y=1&y=3&z=2",  # y first (node)
    "https://echo9.net/x?z=2&y=1&y=3",  # z first (the real runtime, run 50762019182)
    "https://echo9.net/x?y=1&z=2&y=3",  # keys interleaved: grouping is not asserted, only per-key order
])
def test_redirect_check_is_order_insensitive_across_keys(location):
    assert MULTI(_redirect(location), None)


@pytest.mark.parametrize("label,out", [
    ("missing pair", _redirect("https://echo9.net/x?y=1&z=2")),
    ("missing key", _redirect("https://echo9.net/x?y=1&y=3")),
    ("extra pair", _redirect("https://echo9.net/x?y=1&y=3&z=2&w=4")),
    ("duplicate pair", _redirect("https://echo9.net/x?y=1&y=3&z=2&z=2")),
    ("swapped within-key order", _redirect("https://echo9.net/x?y=3&y=1&z=2")),
    ("different host", _redirect("https://www.echo9.net/x?y=1&y=3&z=2")),
    ("host suffix", _redirect("https://echo9.net.evil.test/x?y=1&y=3&z=2")),
    ("http", _redirect("http://echo9.net/x?y=1&y=3&z=2")),
    ("different path", _redirect("https://echo9.net/y?y=1&y=3&z=2")),
    ("path prefix", _redirect("https://echo9.net/x/?y=1&y=3&z=2")),
    ("no query", _redirect("https://echo9.net/x")),
    ("empty pair", _redirect("https://echo9.net/x?y=1&&y=3&z=2")),
    ("bare key instead of z=2", _redirect("https://echo9.net/x?y=1&y=3&z")),
    ("decoded value", _redirect("https://echo9.net/x?y=1&y=3&z=%32")),
    ("wrong cache-control", _redirect("https://echo9.net/x?y=1&y=3&z=2", cache="max-age=31536000")),
    ("302", _redirect("https://echo9.net/x?y=1&y=3&z=2", status=302)),
    ("request returned too", {**_redirect("https://echo9.net/x?y=1&y=3&z=2"), "request": {"uri": "/x"}}),
    ("no location", {"response": {"statusCode": 301, "headers": {"cache-control": {"value": "max-age=3600"}}}}),
])
def test_redirect_check_rejects(label, out):
    assert not MULTI(out, None), label


@pytest.mark.parametrize("expected,good,bad", [
    ("https://echo9.net/x?y=1", "https://echo9.net/x?y=1", ["https://echo9.net/x?y=2", "https://echo9.net/x?y=1&y=1",
                                                          "https://echo9.net/x?y=1&", "https://echo9.net/x"]),
    ("https://echo9.net/", "https://echo9.net/", ["https://echo9.net/?", "https://echo9.net/?y=1",
                                                  "https://echo9.net", "https://echo9.net/x"]),
    ("https://echo9.net/x?q=a%20b%26c&r=a+b", "https://echo9.net/x?r=a+b&q=a%20b%26c",
     ["https://echo9.net/x?q=a b&c&r=a+b", "https://echo9.net/x?q=a%20b%26c&r=a%2Bb",
      "https://echo9.net/x?q=a%20b%26c&r=a b"]),
])
def test_redirect_check_single_key_and_no_query_stay_exact(expected, good, bad):
    check = mod.redirect_check(expected)
    assert check(_redirect(good), None)
    for location in bad:
        assert not check(_redirect(location), None), location


def test_query_pairs_splits_on_amp_then_first_equals_without_decoding():
    assert mod.query_pairs("y=1&z=2&y=3") == {"y": ["1", "3"], "z": ["2"]}
    assert mod.query_pairs("a=b=c&d&e=") == {"a": ["b=c"], "d": [None], "e": [""]}
    assert mod.query_pairs("q=a%20b%26c&r=a+b") == {"q": ["a%20b%26c"], "r": ["a+b"]}
    assert mod.query_pairs("") is None and mod.query_pairs("a&&b") is None and mod.query_pairs("&") is None


def test_redirect_check_refuses_a_bad_expected_location():
    for bad in ("https://www.echo9.net/x", "/x?y=1", "https://echo9.net/x?", "https://echo9.net/x?a&&b"):
        with pytest.raises(ValueError):
            mod.redirect_check(bad)


# ------------------------------------------------------------- the real function under node
NODE_RUNNER = r"""
const fs = require('fs');
const [code, ev] = [fs.readFileSync(process.argv[1], 'utf8'), JSON.parse(fs.readFileSync(0, 'utf8'))];
const out = new Function(code + '\nreturn handler;')()(ev);
process.stdout.write(JSON.stringify(out && out.statusCode ? { response: out } : { request: out }));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_real_www_redirect_function_passes_the_suite_under_node(capsys, tmp_path):
    def run(code, ev):
        src = tmp_path / "fn.js"
        src.write_bytes(code)
        p = subprocess.run(["node", "-e", NODE_RUNNER, str(src)], input=json.dumps(ev), capture_output=True,
                           text=True, check=True)
        return result(json.loads(p.stdout))
    mod.main(WWW_ARGS, cf=FakeCF(run))
    out = capsys.readouterr().out
    assert out.count(": OK") == N_WWW and "FAIL" not in out
