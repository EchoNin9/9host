"""JIN-135 (CSP rollout plan rev 3, §3.3 and §7.5): pins the CSP depends on.

1. The `site_preview` policy in infra/cloudfront.tf allows exactly the hash of the draft-token script.
2. Tenant uploads can never be served as JavaScript: the app's `script-src 'self'` would otherwise
   accept a same-origin /media/* upload as a script.
"""
import ast
import base64
import hashlib
import pathlib
import re

import site_compiler
import site_storage

ROOT = pathlib.Path(__file__).resolve().parents[2]
API = ROOT / "api"
JS_MIME = re.compile(r"(text|application)/(x-)?(java|ecma)script", re.I)


def _preview_script_hash() -> str:
    s = site_compiler._DRAFT_TOKEN_SCRIPT
    inner = s[s.index("<script>") + len("<script>"):s.index("</script>")]
    assert inner.startswith("\n") and inner.endswith("\n")  # the hash covers both newlines
    return "sha256-" + base64.b64encode(hashlib.sha256(inner.encode("utf-8")).digest()).decode()


def test_site_preview_policy_pins_the_draft_token_script_hash():
    tf = (ROOT / "infra" / "cloudfront.tf").read_text()
    h = _preview_script_hash()
    m = re.search(r'csp_preview_script_hash\s*=\s*"\'(sha256-[^\']+)\'"', tf)
    assert m, "csp_preview_script_hash missing from infra/cloudfront.tf"
    assert m.group(1) == h, (
        f"_DRAFT_TOKEN_SCRIPT changed: set csp_preview_script_hash in infra/cloudfront.tf to '{h}'. "
        "Drafts already in S3 keep the old script until re-compiled, so the change also needs every "
        "draft re-published (or both hashes allowed until then), or /preview links lose ?token=.")
    assert tf.count(h) == 1


def test_presigned_upload_post_lets_the_client_set_no_content_type():
    tree = ast.parse((API / "upload_handler.py").read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "attr", None) == "generate_presigned_post"]
    assert len(calls) == 1
    kw = {k.arg: k.value for k in calls[0].keywords}
    assert "Fields" not in kw, "a Fields entry could set Content-Type on the stored object"
    conditions = ast.literal_eval(ast.unparse(kw["Conditions"]).replace("content_length", "1"))
    assert conditions == [["content-length-range", 0, 1]], conditions
    assert "content-type" not in ast.unparse(calls[0]).lower()


def test_no_media_writer_uses_a_javascript_content_type():
    for ext in (".js", ".mjs", ".cjs"):
        assert ext not in site_compiler.CONTENT_TYPES
        assert not JS_MIME.search(site_compiler.content_type_for(f"x{ext}"))
    assert all(not JS_MIME.search(v) for v in site_compiler.CONTENT_TYPES.values())
    assert site_storage.FONT_CONTENT_TYPE == "font/woff2"
    offenders = [str(p.relative_to(ROOT)) for p in API.rglob("*.py")
                 if "tests" not in p.parts and JS_MIME.search(p.read_text())]
    assert offenders == []
