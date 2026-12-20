// ADR-0005 (JIN-127): pins the /api/* edge (CloudFront + WAF + unpublished 9host-api-edge).
// Run: node --test infra/tests/*.test.mjs. Parses the .tf / workflow text; no dependencies.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const infra = join(here, '..');
const root = join(infra, '..');
const read = (...p) => readFileSync(join(...p), 'utf8');
const edge = read(infra, 'api_edge.tf');
const cf = read(infra, 'cloudfront.tf');
const dev = read(root, '.github', 'workflows', 'dev.yml');
const main = read(root, '.github', 'workflows', 'main.yml');

function block(src, header) {
  const start = src.indexOf(header);
  assert.ok(start >= 0, `missing block: ${header}`);
  let depth = 0;
  for (let i = src.indexOf('{', start); i < src.length; i++) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}' && --depth === 0) return src.slice(start, i + 1);
  }
  throw new Error(`unterminated block: ${header}`);
}
function rule(name) {
  const at = edge.indexOf(`name     = "${name}"`);
  assert.ok(at >= 0, `missing rule ${name}`);
  return block(edge.slice(edge.lastIndexOf('rule {', at)), 'rule {');
}

test('the edge API id is never published: no output, CSP or other reference outside api_edge.tf locals', () => {
  for (const f of readdirSync(infra).filter((n) => n.endsWith('.tf'))) {
    const src = read(infra, f);
    assert.doesNotMatch(src, /output\s+"[^"]*"\s*\{[^}]*aws_apigatewayv2_api\.edge/s, `${f}: output exposes the edge API`);
    if (f !== 'api_edge.tf') assert.doesNotMatch(src, /aws_apigatewayv2_api\.edge\b/, `${f}: use local.api_edge_origin_domain`);
  }
  assert.match(edge, /api_edge_origin_domain\s*=\s*sensitive\(/);
  assert.match(edge, /api_origin_verify_value\s*=\s*sensitive\(sha256\("\$\{random_password\.jwt_signing\.result\}:9host-origin-v1"\)\)/);
});

test('the edge API has its own throttle bucket and the Lambda permission', () => {
  const stage = block(edge, 'resource "aws_apigatewayv2_stage" "edge_default"');
  assert.match(stage, /throttling_rate_limit\s*=\s*100/);
  assert.match(stage, /throttling_burst_limit\s*=\s*200/);
  assert.match(edge, /resource "aws_lambda_permission" "api_gateway_edge"[\s\S]*?aws_apigatewayv2_api\.edge\.execution_arn/);
  assert.match(block(edge, 'resource "aws_apigatewayv2_api" "edge"'), /replace_triggered_by\s*=\s*\[terraform_data\.api_edge_generation\]/);
});

test('rate rules: limits, 5-minute window, IP key, every scope includes /api/', () => {
  const want = { 'anon-site-login': 20, 'anon-no-auth': 300, 'anon-routes': 300, 'api-per-ip': 3000 };
  for (const [name, limit] of Object.entries(want)) {
    const r = rule(name);
    assert.match(r, new RegExp(`limit\\s*=\\s*${limit}\\b`), name);
    assert.match(r, /evaluation_window_sec\s*=\s*300/, name);
    assert.match(r, /aggregate_key_type\s*=\s*"IP"/, name);
    assert.match(r, /scope_down_statement/, name);
    assert.match(r, /custom_response_body_key = "too_many_requests"/, name);
    assert.match(r, /response_code\s*=\s*429/, name);
  }
  assert.match(rule('aws-ip-reputation'), /AWSManagedRulesAmazonIpReputationList[\s\S]*search_string\s*=\s*"\/api\/"/);
});

test('M1: site-login is a decoded, lowercased prefix match (trailing slash and encoding cannot escape)', () => {
  const r = rule('anon-site-login');
  assert.match(r, /search_string\s*=\s*"\/api\/auth\/site-login"/);
  assert.match(r, /positional_constraint\s*=\s*"STARTS_WITH"/);
  assert.match(r, /type\s*=\s*"URL_DECODE"/);
  assert.match(r, /type\s*=\s*"LOWERCASE"/);
});

test('M1: missing-Authorization /api/* requests and anonymous prefixes each have a 300 limit (a junk header cannot escape)', () => {
  const noAuth = rule('anon-no-auth');
  assert.match(noAuth, /and_statement[\s\S]*search_string\s*=\s*"\/api\/"[\s\S]*not_statement[\s\S]*single_header[\s\S]*name = "authorization"/);
  const anon = rule('anon-routes');
  assert.match(anon, /or_statement/);
  assert.match(anon, /for_each = local\.api_anon_prefixes/);
  assert.doesNotMatch(anon, /authorization/); // matches the prefix whatever headers are sent
  const prefixes = edge.match(/api_anon_prefixes\s*=\s*\[([^\]]*)\]/)[1];
  for (const p of ['/api/auth/', '/api/templates/', '/api/health', '/api/webhooks/']) {
    assert.ok(prefixes.includes(`"${p}"`), `anonymous prefix ${p}`);
  }
});

test('rule actions follow var.api_edge_waf_mode (count soak or block)', () => {
  for (const name of ['anon-site-login', 'anon-no-auth', 'anon-routes', 'api-per-ip']) {
    const r = rule(name);
    assert.match(r, /each\.value == "count"/, name);
    assert.match(r, /each\.value == "block"/, name);
  }
  assert.match(edge, /resource "aws_wafv2_web_acl" "api_edge" \{\s*for_each = var\.api_edge_waf_mode/);
});

test('M6: WAF logs keep only COUNT/BLOCK and redact authorization and cookie', () => {
  const log = block(edge, 'resource "aws_wafv2_web_acl_logging_configuration" "api_edge"');
  assert.match(log, /default_behavior = "DROP"/);
  assert.match(log, /action = "COUNT"/);
  assert.match(log, /action = "BLOCK"/);
  assert.match(log, /name = "authorization"/);
  assert.match(log, /name = "cookie"/);
  assert.match(block(edge, 'resource "aws_cloudwatch_log_group" "api_waf"'), /name\s*=\s*"aws-waf-logs-9host-api-edge-\$\{each\.key\}"[\s\S]*retention_in_days = 90/);
});

test('step A: staging serves /api/* through the ACL; production is untouched until step B', () => {
  const staging = block(cf, 'resource "aws_cloudfront_distribution" "staging"');
  const api = block(staging.slice(staging.indexOf('path_pattern               = "/api/*"') - 40), 'ordered_cache_behavior {');
  assert.match(api, /target_origin_id\s*=\s*local\.api_edge_origin_id/);
  assert.match(api, /cache_policy_id\s*=\s*local\.cf_cache_policy_caching_disabled/);
  assert.match(api, /origin_request_policy_id\s*=\s*local\.cf_origin_request_policy_all_viewer_except_host/);
  assert.match(api, /response_headers_policy_id = aws_cloudfront_response_headers_policy\.api_edge\.id/);
  assert.match(api, /"POST"/);
  assert.match(staging, /web_acl_id = aws_wafv2_web_acl\.api_edge\["staging"\]\.arn/);
  assert.match(staging, /name\s*=\s*"X-9host-Origin-Verify"[\s\S]*value = local\.api_origin_verify_value/);
  assert.match(staging, /origin_protocol_policy\s*=\s*"https-only"/);
  // /media/* keeps its place (index 0), so the plan doesn't reorder it.
  assert.ok(staging.indexOf('"/media/*"') < staging.indexOf('"/api/*"'));

  const prod = block(cf, 'resource "aws_cloudfront_distribution" "production"');
  assert.doesNotMatch(prod, /\/api\/\*|web_acl_id|api_edge/);
  assert.match(edge, /4135ea2d-6df8-44a3-9df3-4b5a84be39ad/); // Managed-CachingDisabled
  assert.match(edge, /b689b0a8-53d0-40ab-baf2-68738e2966ac/); // Managed-AllViewerExceptHostHeader
});

test('M5: /api/* responses get nosniff, HSTS, DENY and a deny-all CSP', () => {
  const p = block(edge, 'resource "aws_cloudfront_response_headers_policy" "api_edge"');
  assert.match(p, /content_type_options/);
  assert.match(p, /strict_transport_security/);
  assert.match(p, /frame_option = "DENY"/);
  assert.match(p, /content_security_policy = "default-src 'none'; frame-ancestors 'none'"/);
});

test('workflows: stage builds same-origin; both mask and redact the edge API id', () => {
  assert.match(dev, /VITE_API_URL: self/);
  assert.doesNotMatch(dev, /steps\.api-url/);
  assert.match(main, /VITE_API_URL: \$\{\{ steps\.api-url\.outputs\.url \}\}/); // until step B
  for (const [n, wf] of [['dev.yml', dev], ['main.yml', main]]) {
    assert.match(wf, /::add-mask::\$EDGE_ID/, n);
    assert.match(wf, /set -o pipefail[\s\S]*tofu apply -auto-approve -no-color -var=[^\n]*2>&1 \\\n\s*\| sed -E '\/aws_apigatewayv2_api\\\.edge\//, n);
  }
});
