// JIN-483: tenant-site 404 page. Unit tests for the 9host-site-404 Lambda@Edge origin-response
// handler (infra/lambda-edge/site-404.mjs, with an injected S3 reader) and pins on its OpenTofu
// wiring (infra/lambda-edge.tf, infra/cloudfront.tf, infra/iam.tf). Run: node --test infra/tests/*.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  makeHandler, notFoundKey, isMissingObject, failureReason, handler as deployedHandler,
  MAX_BODY_BYTES, CACHE_CONTROL, CACHE_CONTROL_FAILED, READ_TIMEOUT_MS,
} from '../lambda-edge/site-404.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..', '..');

const PAGE = '<!doctype html><title>Page not found</title><a href="/">Return to home</a>';
const BASE = '/acme/s1/published/current';

// pages: key -> body. A missing key rejects like S3 GetObject (AccessDenied / NoSuchKey).
function reader(pages = { 'acme/s1/published/current/404.html': PAGE }) {
  const calls = [];
  const read = async (key) => {
    calls.push(key);
    if (!(key in pages)) throw Object.assign(new Error('AccessDenied'), { name: 'AccessDenied' });
    return pages[key];
  };
  return { read, calls };
}

// An S3 error as CloudFront hands it to origin-response (403 AccessDenied XML, as on the live sites).
function event(uri, status = '403', extraHeaders = {}) {
  return {
    Records: [{
      cf: {
        config: { eventType: 'origin-response' },
        request: { uri, method: 'GET', headers: {} },
        response: {
          status,
          statusDescription: status === '403' ? 'Forbidden' : 'Not Found',
          headers: {
            'content-type': [{ key: 'Content-Type', value: 'application/xml' }],
            'content-length': [{ key: 'Content-Length', value: '243' }],
            'x-amz-request-id': [{ key: 'x-amz-request-id', value: 'REQ' }],
            'x-amz-id-2': [{ key: 'x-amz-id-2', value: 'ID2' }],
            server: [{ key: 'Server', value: 'AmazonS3' }],
            via: [{ key: 'Via', value: '1.1 abc.cloudfront.net (CloudFront)' }],
            ...extraHeaders,
          },
        },
      },
    }],
  };
}

const hv = (res, name) => (res.headers[name] || [{}])[0].value;

function assertPage(res) {
  assert.equal(res.status, '404');
  assert.equal(res.statusDescription, 'Not Found');
  assert.equal(res.body, PAGE);
  assert.equal(hv(res, 'content-type'), 'text/html; charset=utf-8');
  assert.equal(hv(res, 'cache-control'), CACHE_CONTROL);
  assert.ok(!('x-site-404' in res.headers), 'no reason header on the served page');
}

// cacheControl: CACHE_CONTROL for deterministic outcomes, CACHE_CONTROL_FAILED after a read failure;
// reason: the X-Site-404 header (JIN-480).
function assertPlain(res, cacheControl = CACHE_CONTROL, reason = undefined) {
  assert.equal(res.status, '404');
  assert.equal(res.body, 'Not Found');
  assert.equal(hv(res, 'content-type'), 'text/plain; charset=utf-8');
  assert.equal(hv(res, 'cache-control'), cacheControl);
  if (reason !== undefined) assert.equal(hv(res, 'x-site-404'), reason);
}

// ---------------------------------------------------------------- handler

test('site-404: S3 403 for a missing page -> 404 with the site 404.html', async () => {
  const r = reader();
  const res = await makeHandler(r.read)(event(`${BASE}/definitely-missing/index.html`));
  assertPage(res);
  assert.deepEqual(r.calls, ['acme/s1/published/current/404.html']);
});

test('site-404: S3 404 is handled the same way', async () => {
  assertPage(await makeHandler(reader().read)(event(`${BASE}/nope/index.html`, '404')));
});

test('site-404: a missing asset (/x.css) also gets the 404 page with status 404', async () => {
  assertPage(await makeHandler(reader().read)(event(`${BASE}/missing.css`)));
});

test('site-404: the page key is always the same site as the request', async () => {
  const pages = {
    'acme/s1/published/current/404.html': 'acme page',
    'other/s9/published/current/404.html': 'other page',
  };
  const h = makeHandler(reader(pages).read);
  assert.equal((await h(event('/other/s9/published/current/a/index.html'))).body, 'other page');
  assert.equal((await h(event(`${BASE}/a/index.html`))).body, 'acme page');
});

test('site-404: S3 error headers are dropped, read-only and other headers kept', async () => {
  const res = await makeHandler(reader().read)(event(`${BASE}/x/index.html`));
  for (const h of ['content-length', 'x-amz-request-id', 'x-amz-id-2']) assert.ok(!(h in res.headers), h);
  assert.equal(hv(res, 'via'), '1.1 abc.cloudfront.net (CloudFront)');
  assert.equal(hv(res, 'server'), 'AmazonS3');
  assert.equal(res.headers['content-type'][0].key, 'Content-Type');
});

test('site-404: non-error responses pass through untouched and S3 is not read', async () => {
  for (const status of ['200', '206', '301', '304', '400', '412', '500', '503']) {
    const r = reader();
    const ev = event(`${BASE}/index.html`, status);
    const before = JSON.stringify(ev.Records[0].cf.response);
    const res = await makeHandler(r.read)(ev);
    assert.equal(JSON.stringify(res), before, status);
    assert.deepEqual(r.calls, [], status);
  }
});

// JIN-480: without s3:ListBucket a missing 404.html is AccessDenied, which is indistinguishable
// from a broken permission, so it is a read failure (no-store). Only NoSuchKey / 404 is cacheable.
test('site-404: missing 404.html reported as AccessDenied -> plain 404, no-store (read failure)', async () => {
  const r = reader({});
  assertPlain(await makeHandler(r.read)(event(`${BASE}/x/index.html`)), CACHE_CONTROL_FAILED, 'read');
  assert.equal(r.calls.length, 1);
});

test('site-404: NoSuchKey / S3 404 -> plain 404, max-age=60 (page truly missing)', async () => {
  const errs = [
    Object.assign(new Error('The specified key does not exist.'), { name: 'NoSuchKey', $metadata: { httpStatusCode: 404 } }),
    Object.assign(new Error('UnknownError'), { name: 'S3ServiceException', $metadata: { httpStatusCode: 404 } }),
  ];
  for (const err of errs) {
    assert.equal(isMissingObject(err), true, err.name);
    assertPlain(await makeHandler(async () => { throw err; })(event(`${BASE}/x/index.html`)), CACHE_CONTROL, 'missing');
  }
});

test('site-404: read failures -> plain 404 with no-store and a reason (JIN-480)', async () => {
  assert.equal(CACHE_CONTROL_FAILED, 'no-store');
  const err = (name, code, extra = {}) => Object.assign(new Error(name), { name, $metadata: code ? { httpStatusCode: code } : undefined }, extra);
  const cases = [
    [async () => { throw err('AccessDenied', 403); }, 'read'],
    [async () => { throw err('S3ServiceException', 403); }, 'read'],
    [async () => { throw new Error('boom'); }, 'read'],
    [async () => { throw err('Error', 0, { code: 'ECONNRESET' }); }, 'read'],
    [async () => { throw err('SlowDown', 503); }, 'read'],
    [async () => { throw err('InternalError', 500); }, 'read'],
    [async () => { throw err('ReaderUnavailable'); }, 'init'],
    [async () => '', 'empty'],
    [async () => undefined, 'empty'],
  ];
  for (const [read, reason] of cases) {
    assertPlain(await makeHandler(read)(event(`${BASE}/x/index.html`)), CACHE_CONTROL_FAILED, reason);
  }
  assert.equal(isMissingObject(undefined), false);
  assert.equal(isMissingObject(err('AccessDenied', 403)), false);
  assert.equal(failureReason(err('TimeoutError')), 'timeout');
  assert.equal(failureReason(err('AbortError')), 'timeout');
});

// Capper review (JIN-486): a slow S3 read must become the plain 404, not run into the 5 s Lambda
// timeout (CloudFront would answer 503 LambdaExecutionError).
test('site-404: reader rejecting with AbortError (S3 request aborted) -> plain 404', async () => {
  const abort = async () => { throw Object.assign(new Error('This operation was aborted'), { name: 'AbortError' }); };
  assertPlain(await makeHandler(abort)(event(`${BASE}/x/index.html`)), CACHE_CONTROL_FAILED, 'timeout');
});

test('site-404: a read that never finishes -> plain 404 at the deadline, and the signal aborts', async () => {
  let seenSignal = null;
  const hang = (key, signal) => { seenSignal = signal; return new Promise(() => {}); };
  const started = Date.now();
  assertPlain(await makeHandler(hang, { timeoutMs: 30 })(event(`${BASE}/x/index.html`)), CACHE_CONTROL_FAILED, 'timeout');
  const took = Date.now() - started;
  assert.ok(took >= 25 && took < 1000, `took ${took} ms`);
  assert.ok(seenSignal instanceof AbortSignal, 'reader receives an AbortSignal');
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(seenSignal.aborted, true, 'signal fires so the S3 request is cancelled');
});

test('site-404: a slow read that finishes inside the deadline still serves the page', async () => {
  const slow = (key) => new Promise((r) => setTimeout(() => r(PAGE), 10));
  assertPage(await makeHandler(slow, { timeoutMs: 500 })(event(`${BASE}/x/index.html`)));
});

test('site-404: read cap stays well inside the Lambda timeout', () => {
  assert.equal(READ_TIMEOUT_MS, 2000);
  const fn = block(tf('infra/lambda-edge.tf'), 'resource "aws_lambda_function" "site_404"');
  const timeout = Number(/timeout\s*=\s*(\d+)/.exec(fn)[1]);
  assert.ok(READ_TIMEOUT_MS <= (timeout * 1000) / 2, `read cap ${READ_TIMEOUT_MS} ms vs function timeout ${timeout} s`);
  const src = readFileSync(join(root, 'infra/lambda-edge/site-404.mjs'), 'utf8');
  assert.match(src, /s3\.send\(new GetObjectCommand\([^)]*\), \{ abortSignal: signal \}\)/);
});

// JIN-480: loading @aws-sdk/client-s3 inside the handler took ~4 s on a cold 128 MB container and
// blocked the event loop past the read deadline. The SDK, config and client must load at module init.
test('site-404: S3 SDK, config and client are loaded at module init, not per request', () => {
  const src = readFileSync(join(root, 'infra/lambda-edge/site-404.mjs'), 'utf8');
  const code = src.replace(/^\s*\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '');
  assert.equal((code.match(/import\(/g) || []).length, 1, 'exactly one dynamic import');
  // Column-0 `try {` = module top level; the import, config read and client are its first statements.
  assert.match(code, /^try \{\n  const \{ S3Client, GetObjectCommand \} = await import\('@aws-sdk\/client-s3'\);\n  const config = JSON\.parse\(readFileSync\(new URL\('\.\/config\.json', import\.meta\.url\), 'utf8'\)\);\n  const s3 = new S3Client\(\{ region: config\.region \}\);$/m);
  assert.ok(code.indexOf("await import('@aws-sdk/client-s3')") < code.indexOf('export const handler'));
  assert.match(code, /^export const handler = makeHandler\(readFromS3 \|\| readerUnavailable\);$/m);
});

test('site-404: deployed handler without the SDK (local) -> plain 404, no-store for site URIs, never throws', async () => {
  // The SDK is not installed for the node tests, so the init try/catch leaves no reader.
  let sdk = true;
  try { await import('@aws-sdk/client-s3'); } catch { sdk = false; }
  if (sdk) return; // in an environment with the SDK, config.json is still absent: same path below
  assertPlain(await deployedHandler(event(`${BASE}/x/index.html`)), CACHE_CONTROL_FAILED, 'init');
  assertPlain(await deployedHandler(event('/media/acme/x.png')), CACHE_CONTROL, 'nokey');
  const ok = event(`${BASE}/index.html`, '200');
  assert.equal((await deployedHandler(ok)).status, '200');
});

test('site-404: a missing 404.html itself does not recurse', async () => {
  const r = reader();
  assertPlain(await makeHandler(r.read)(event(`${BASE}/404.html`)), CACHE_CONTROL, 'nokey');
  assert.deepEqual(r.calls, []);
});

test('site-404: oversized page -> plain 404 (Lambda@Edge 1 MB generated-response cap)', async () => {
  const big = 'x'.repeat(MAX_BODY_BYTES + 1);
  assertPlain(await makeHandler(async () => big)(event(`${BASE}/x/index.html`)), CACHE_CONTROL, 'oversize');
  // Multi-byte characters count as bytes, not code units.
  const wide = 'é'.repeat(MAX_BODY_BYTES / 2 + 1);
  assertPlain(await makeHandler(async () => wide)(event(`${BASE}/x/index.html`)), CACHE_CONTROL, 'oversize');
});

test('site-404: URIs outside /{tenant}/{site}/published/current/ never read S3', async () => {
  const bad = [
    '/acme/s1/draft/x/index.html',
    '/acme/s1/published/v3/x/index.html',
    '/acme/s1/published/current',
    '/Acme/s1/published/current/x',
    '/acme/s.1/published/current/x',
    '/acme/s1/../../other/s9/published/current/x',
    '/media/acme/x.png',
    '/acme/x.png',
    '/',
    '',
  ];
  for (const uri of bad) {
    const r = reader();
    assertPlain(await makeHandler(r.read)(event(uri)), CACHE_CONTROL, 'nokey');
    assert.deepEqual(r.calls, [], uri);
  }
});

test('site-404: missing request object -> plain 404', async () => {
  const ev = event(`${BASE}/x`);
  delete ev.Records[0].cf.request;
  assertPlain(await makeHandler(reader().read)(ev), CACHE_CONTROL, 'nokey');
});

test('notFoundKey: tenant / site_id patterns match cf-site-content.js', () => {
  assert.equal(notFoundKey('/a-b_1/S_i-te9/published/current/x'), 'a-b_1/S_i-te9/published/current/404.html');
  assert.equal(notFoundKey('/a/b/published/current/404.html'), '');
  assert.equal(notFoundKey('/a/b/published/current/x/404.html'), 'a/b/published/current/404.html');
  assert.equal(notFoundKey(undefined), '');
  const cf = readFileSync(join(root, 'infra/cf-site-content.js'), 'utf8');
  assert.match(cf, /var TENANT_RE = \/\^\[a-z0-9_-\]\+\$\/;/);
  assert.match(cf, /var SITE_RE = \/\^\[a-zA-Z0-9_-\]\+\$\/;/);
});

// ---------------------------------------------------------------- OpenTofu wiring

// Comments are stripped so only configuration counts.
const tf = (rel) => readFileSync(join(root, rel), 'utf8').replace(/^\s*#.*$/gm, '').replace(/\s#\s.*$/gm, '');

// Body of `<head> {` up to its matching close brace.
function block(src, head) {
  const i = src.indexOf(head);
  assert.ok(i >= 0, `missing ${head}`);
  let depth = 0;
  for (let j = src.indexOf('{', i); j < src.length; j++) {
    if (src[j] === '{') depth++;
    else if (src[j] === '}' && --depth === 0) return src.slice(i, j + 1);
  }
  throw new Error(`unbalanced ${head}`);
}

function behaviour(dist, pattern) {
  const re = /ordered_cache_behavior\s*\{/g;
  let m;
  while ((m = re.exec(dist))) {
    const b = block(dist.slice(m.index), 'ordered_cache_behavior');
    if (new RegExp(`path_pattern\\s*=\\s*"${pattern.replace('*', '\\*')}"`).test(b)) return b;
  }
  throw new Error(`no ordered_cache_behavior for ${pattern}`);
}

const ASSOC = /dynamic "lambda_function_association"\s*\{\s*for_each\s*=\s*var\.site_404_page \? \[aws_lambda_function\.site_404\.qualified_arn\] : \[\]\s*content\s*\{\s*event_type\s*=\s*"origin-response"\s*lambda_arn\s*=\s*lambda_function_association\.value\s*include_body\s*=\s*false\s*\}\s*\}/;

test('cloudfront: origin-response 404 page on the sites default and /site/* behaviours only', () => {
  const src = tf('infra/cloudfront.tf');
  const sites = block(src, 'resource "aws_cloudfront_distribution" "sites"');
  assert.match(block(sites, 'default_cache_behavior'), ASSOC);
  assert.match(behaviour(sites, '/site/*'), ASSOC);
  // /media/* keeps real S3 errors; /preview* is draft-token only.
  assert.doesNotMatch(behaviour(sites, '/media/*'), /lambda_function_association/);
  assert.doesNotMatch(behaviour(sites, '/preview*'), /lambda_function_association/);
  assert.equal((sites.match(/lambda_function_association/g) || []).length, 4, 'two dynamic blocks');
  // No distribution-level error page anywhere: it would bypass cf-site-content.js and cover /media/*.
  assert.doesNotMatch(src, /custom_error_response/);
  // Nothing else in the repo uses the function.
  assert.equal((src.match(/aws_lambda_function\.site_404/g) || []).length, 2);
});

test('lambda-edge.tf: us-east-1, published version, node runtime, no environment', () => {
  const src = tf('infra/lambda-edge.tf');
  const fn = block(src, 'resource "aws_lambda_function" "site_404"');
  assert.match(fn, /provider\s*=\s*aws\.us_east_1/);
  assert.match(fn, /publish\s*=\s*true/);
  assert.match(fn, /runtime\s*=\s*"nodejs\d+\.x"/);
  assert.match(fn, /handler\s*=\s*"index\.handler"/);
  assert.match(fn, /function_name\s*=\s*"9host-site-404"/);
  assert.doesNotMatch(fn, /environment\s*\{/, 'Lambda@Edge rejects environment variables');
  // JIN-480: 128 MB left a ~4 s cold first read. Lambda@Edge origin-response allows up to 10240 MB.
  const mem = Number(/memory_size\s*=\s*(\d+)/.exec(fn)[1]);
  assert.ok(mem >= 512 && mem <= 10240, `memory_size ${mem}`);
  const zip = block(src, 'data "archive_file" "site_404"');
  assert.match(zip, /file\("\$\{path\.module\}\/lambda-edge\/site-404\.mjs"\)\s*filename\s*=\s*"index\.mjs"/);
  assert.match(zip, /jsonencode\(\{ bucket = aws_s3_bucket\.sites\.bucket, region = var\.aws_region \}\)\s*filename\s*=\s*"config\.json"/);
});

test('lambda-edge.tf: role trusts edgelambda and reads only published 404.html', () => {
  const src = tf('infra/lambda-edge.tf');
  const role = block(src, 'resource "aws_iam_role" "site_404_edge"');
  assert.match(role, /Service = \["lambda\.amazonaws\.com", "edgelambda\.amazonaws\.com"\]/);
  const pol = block(src, 'resource "aws_iam_role_policy" "site_404_edge"');
  const s3 = pol.match(/s3:[A-Za-z*]+/g);
  assert.deepEqual(s3, ['s3:GetObject']);
  assert.match(pol, /Resource = "\$\{aws_s3_bucket\.sites\.arn\}\/\*\/published\/current\/404\.html"/);
  assert.equal((pol.match(/aws_s3_bucket\./g) || []).length, 1, 'no other bucket');
});

// AGENTS.md "Privacy and terms": landing/privacy.html says hosted-site visits aren't logged and
// application logs are kept ~90 days. Without logs:* on the role, Lambda@Edge writes no
// per-invocation records, so this function adds no logging. Granting it needs a privacy update first.
test('lambda-edge.tf: role has no CloudWatch Logs permissions (no hosted-site visit logging)', () => {
  const src = tf('infra/lambda-edge.tf');
  const pol = block(src, 'resource "aws_iam_role_policy" "site_404_edge"');
  assert.doesNotMatch(pol, /logs:/);
  assert.equal((pol.match(/Sid\s*=/g) || []).length, 1, 'one statement: ReadPublished404');
  assert.doesNotMatch(src, /aws_iam_role_policy_attachment/, 'no managed policy (e.g. AWSLambdaBasicExecutionRole)');
  assert.doesNotMatch(src, /logs:/);
});

test('iam.tf: deploy role can publish and replicate 9host-* functions', () => {
  const src = tf('infra/iam.tf');
  const deploy = block(src, 'data "aws_iam_policy_document" "deploy"');
  const i = deploy.indexOf('sid    = "Lambda"');
  assert.ok(i >= 0);
  const stmt = deploy.slice(deploy.lastIndexOf('statement', i), deploy.indexOf('}', deploy.indexOf('resources', i)) + 1);
  for (const a of ['lambda:PublishVersion', 'lambda:EnableReplication*', 'lambda:DisableReplication*',
    'lambda:CreateFunction', 'lambda:GetFunction*', 'lambda:UpdateFunction*']) {
    assert.ok(stmt.includes(`"${a}"`), a);
  }
  assert.match(stmt, /resources = \["arn:aws:lambda:\*:\*:function:9host-\*"\]/);
});

// JIN-480 ROLLBACK: the 404 Lambda@Edge is detached (site_404_page = false). Revert this commit to re-attach.
test('variables.tf: site_404_page is off (JIN-480 rollback)', () => {
  const v = block(tf('infra/variables.tf'), 'variable "site_404_page"');
  assert.match(v, /type\s*=\s*bool/);
  assert.match(v, /default\s*=\s*false/);
});
