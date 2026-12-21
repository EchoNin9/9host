// T-33 (JIN-227): pins the landing preview distribution as a field-for-field copy of the apex
// landing distribution. Run: node --test infra/tests/*.test.mjs. No dependencies: the blocks are
// read from infra/landing.tf as text.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const tf = readFileSync(join(here, '..', 'landing.tf'), 'utf8');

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
const stripComments = (s) => s.replace(/\s+#.*$/gm, '').replace(/^\s*#.*$/gm, '');
const resource = (type, name) => stripComments(block(tf, `resource "${type}" "${name}" {`));
const dist = (name) => resource('aws_cloudfront_distribution', name);
const removeBlock = (s, header) => (s.includes(header) ? s.replace(block(s, header), '') : s);
const removeAll = (s, header) => { while (s.includes(header)) s = removeBlock(s, header); return s; };
const fnAssoc = (s) => {
  const out = [];
  for (let i = s.indexOf('function_association {'); i >= 0; i = s.indexOf('function_association {', i + 1)) {
    out.push(block(s.slice(i), 'function_association {').replace(/\s+/g, ' '));
  }
  return out;
};
// Every cache behaviour of a distribution, default first.
const behaviours = (d) => {
  const out = [block(d, 'default_cache_behavior {')];
  for (let i = d.indexOf('ordered_cache_behavior {'); i >= 0; i = d.indexOf('ordered_cache_behavior {', i + 1)) {
    out.push(block(d.slice(i), 'ordered_cache_behavior {'));
  }
  return out;
};

// Everything that may differ between the two distributions (see the T-33 plan): aliases, the
// certificate, the origin bucket and ID, comment, tags, the headers policy (preview adds noindex),
// the cutover ordering fields (depends_on / wait_for_deployment, PR-2 and rollback) and the
// function associations (JIN-400: landing has the www -> apex redirect, preview has none).
function comparable(name) {
  let s = dist(name);
  s = s.replace(/^resource "aws_cloudfront_distribution" "\w+" \{/, '');
  s = removeBlock(s, 'viewer_certificate {');
  s = removeBlock(s, 'tags = {');
  s = removeAll(s, 'function_association {');
  s = s.replace(/^\s*depends_on\s*=\s*\[[^\]]*\]/gm, '');
  for (const field of ['aliases', 'comment', 'domain_name', 'origin_id', 'target_origin_id',
    'response_headers_policy_id', 'wait_for_deployment']) {
    s = s.replace(new RegExp(`^\\s*${field}\\s*=.*$`, 'gm'), '');
  }
  return s.replace(/\s+/g, ' ').trim();
}

test('landing and landing_preview distributions are identical apart from the allowed fields', () => {
  const apex = comparable('landing');
  assert.equal(comparable('landing_preview'), apex);
  // Guard against a vacuous match: the shared part still carries the fields that must not drift.
  for (const want of [
    'provider = aws.us_east_1', 'enabled = true', 'is_ipv6_enabled = true',
    'default_root_object = "index.html"', 'price_class = "PriceClass_100"',
    'origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id',
    'compress = true', 'viewer_protocol_policy = "redirect-to-https"',
    'cache_policy_id = local.managed_caching_optimized_policy_id',
    'error_code = 403 response_code = 404 response_page_path = "/404.html"',
    'error_code = 404 response_code = 404 response_page_path = "/404.html"',
    'restriction_type = "none"',
  ]) assert.ok(apex.includes(want), `shared part lacks: ${want}`);
});

test('landing_preview has its own bucket, origin ID, comment and headers policy', () => {
  const d = dist('landing_preview');
  assert.match(d, /comment\s*=\s*"9host-landing-preview"/);
  assert.match(d, /domain_name\s*=\s*aws_s3_bucket\.landing_preview\.bucket_regional_domain_name/);
  assert.match(d, /origin_id\s*=\s*"S3-9host-landing-preview"/);
  assert.match(d, /target_origin_id\s*=\s*"S3-9host-landing-preview"/);
  assert.match(d, /response_headers_policy_id\s*=\s*aws_cloudfront_response_headers_policy\.landing_preview\.id/);
  const apex = dist('landing');
  assert.match(apex, /domain_name\s*=\s*aws_s3_bucket\.landing\.bucket_regional_domain_name/);
  assert.match(apex, /response_headers_policy_id\s*=\s*aws_cloudfront_response_headers_policy\.landing\.id/);
});

test('landing_preview certificate: default cert with no aliases, or the apex cert with preview. only', () => {
  const d = dist('landing_preview');
  const cert = block(d, 'viewer_certificate {').replace(/\s+/g, ' ');
  const aliases = d.match(/^\s*aliases\s*=\s*(.+)$/m);
  if (!aliases) {
    assert.equal(cert, 'viewer_certificate { cloudfront_default_certificate = true }');
  } else {
    assert.equal(aliases[1].trim(), '["preview.${var.domains[0]}"]');
    assert.equal(cert, block(dist('landing'), 'viewer_certificate {').replace(/\s+/g, ' '));
  }
});

test('preview bucket mirrors the landing bucket controls and only the preview distribution may read it', () => {
  const b = resource('aws_s3_bucket', 'landing_preview');
  assert.match(b, /bucket\s*=\s*"9host-landing-preview"/);
  assert.match(b, /force_destroy\s*=\s*true/);
  const norm = (type, name) => resource(type, name).replace(/\s+/g, ' ')
    .replace(/"landing(_preview)?"/, '"X"').replace(/aws_s3_bucket\.landing(_preview)?\./g, 'aws_s3_bucket.X.');
  for (const type of ['aws_s3_bucket_ownership_controls', 'aws_s3_bucket_public_access_block']) {
    assert.equal(norm(type, 'landing_preview'), norm(type, 'landing'), type);
  }
  const p = resource('aws_s3_bucket_policy', 'landing_preview');
  assert.match(p, /Action\s*=\s*"s3:GetObject"/);
  assert.match(p, /Resource\s*=\s*"\$\{aws_s3_bucket\.landing_preview\.arn\}\/\*"/);
  assert.match(p, /"AWS:SourceArn"\s*=\s*aws_cloudfront_distribution\.landing_preview\.arn/);
  assert.match(p, /depends_on\s*=\s*\[aws_s3_bucket_public_access_block\.landing_preview\]/);
  assert.equal([...p.matchAll(/Action\s*=/g)].length, 1, 'one statement only');
});

// JIN-400: the www -> apex 301 runs on every behaviour of landing (so a future behaviour can't
// miss it) and on none of landing_preview's.
test('landing: every behaviour has exactly the www_redirect viewer-request association', () => {
  const want = 'function_association { event_type = "viewer-request" function_arn = aws_cloudfront_function.www_redirect.arn }';
  const all = behaviours(dist('landing'));
  assert.ok(all.length >= 1);
  for (const b of all) assert.deepEqual(fnAssoc(b), [want], b.split('\n')[0]);
  // and nowhere else in the distribution
  assert.equal(fnAssoc(dist('landing')).length, all.length);
});

test('landing_preview has no function_association', () => {
  assert.deepEqual(fnAssoc(dist('landing_preview')), []);
  assert.ok(!/function_association|aws_cloudfront_function/.test(dist('landing_preview')));
});
