// ADR-0005 (JIN-127, T-59 F-8): the anonymous API routes have their own route keys and throttles,
// so a flood on them doesn't drain the $default bucket. Run: node --test infra/tests/*.test.mjs.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const tf = readFileSync(join(here, '..', 'api_gateway.tf'), 'utf8');
const handler = readFileSync(join(here, '..', '..', 'api', 'handler.py'), 'utf8');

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

const throttles = Object.fromEntries(
  [...block(tf, 'api_anon_route_throttles = {').matchAll(/"([A-Z]+ [^"]+)"\s*=\s*\{\s*rate\s*=\s*(\d+),\s*burst\s*=\s*(\d+)\s*\}/g)]
    .map((m) => [m[1], { rate: +m[2], burst: +m[3] }]),
);

test('every anonymous route has its own, lower throttle', () => {
  assert.deepEqual(Object.keys(throttles).sort(), [
    'GET /api/health',
    'GET /api/templates/{proxy+}',
    'POST /api/auth/site-login',
    'POST /api/webhooks/stripe',
  ]);
  for (const [key, t] of Object.entries(throttles)) {
    assert.ok(t.rate > 0 && t.rate < 100, `${key}: rate below $default's 100`);
    assert.ok(t.burst >= t.rate && t.burst < 200, `${key}: burst below $default's 200`);
  }
  // The template gallery loads about 19 template stylesheets at once.
  assert.ok(throttles['GET /api/templates/{proxy+}'].burst >= 40);
});

test('the routes exist, point at the Lambda integration, and the stage applies their settings', () => {
  const routes = block(tf, 'resource "aws_apigatewayv2_route" "anon"');
  assert.match(routes, /for_each = local\.api_anon_route_throttles/);
  assert.match(routes, /target\s*=\s*"integrations\/\$\{aws_apigatewayv2_integration\.lambda\.id\}"/);
  const stage = block(tf, 'resource "aws_apigatewayv2_stage" "default"');
  assert.match(stage, /dynamic "route_settings"[\s\S]*for_each = local\.api_anon_route_throttles/);
  assert.match(stage, /depends_on = \[aws_apigatewayv2_route\.anon\]/);
  // $default (authenticated traffic) keeps SEC-06.
  assert.match(stage, /default_route_settings \{\s*throttling_burst_limit = 200\s*throttling_rate_limit\s*= 100/);
});

test('the route keys match the anonymous routes in api/handler.py', () => {
  assert.match(handler, /\("POST", "\/api\/auth\/site-login", site_login_handler\)/);
  assert.match(handler, /\("GET", "\/api\/health",/);
  assert.match(handler, /\("POST", "\/api\/webhooks\/stripe", stripe_webhook_handler\)/);
  assert.match(handler, /\("\/api\/templates\/", _route_template_css\)/);
  // GET /api/templates (no trailing segment) is the authenticated list: {proxy+} must not catch it.
  assert.match(handler, /\("GET", "\/api\/templates", _ctx\(get_templates_handler\)\)/);
});
