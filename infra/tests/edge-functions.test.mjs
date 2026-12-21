// Regression tests for the CloudFront Functions. Run: node --test infra/tests/
// (Node 26 rejects a bare directory argument; use `node --test infra/tests/*.test.mjs` there.)
// No dependencies: each function's source is loaded with its `import` lines removed and
// `cf` / `crypto` stubbed (cloudfront-js-2.0 modules are not available under node).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash, createHmac } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));

// kvs: object of key -> string, or a function (key) => string | throws.
function load(file, kvs) {
  const src = readFileSync(join(here, '..', file), 'utf8')
    .replace(/^import cf from 'cloudfront';\s*$/m, '')
    .replace(/^import crypto from 'crypto';\s*$/m, '');
  assert.ok(!/^import /m.test(src), `${file}: unexpected import left in source`);
  const get = async (key) => {
    if (typeof kvs === 'function') return kvs(key);
    if (!(key in kvs)) throw new Error('KeyNotFound');
    return kvs[key];
  };
  const cf = { kvs: () => ({ get }) };
  return new Function('cf', 'crypto', `${src}\nreturn handler;`)(cf, { createHmac });
}

const req = (uri, host, extra = {}) => ({
  request: { uri, headers: host ? { host: { value: host }, ...extra } : { ...extra }, querystring: {} },
});

// ---------------------------------------------------------------- cf-site-content.js
const MAPPING = { 'band.echo9.net': JSON.stringify({ tenant: 'acme', site_id: 's1' }) };
const site = (kvs = MAPPING) => load('cf-site-content.js', kvs);
const BASE = '/acme/s1/published/current';

test('site: mapped host rewrites', async () => {
  const h = site();
  const cases = [['/', '/index.html'], ['/blog/', '/blog/index.html'], ['/blog', '/blog/index.html'],
    ['/style.css', '/style.css']];
  for (const [uri, want] of cases) {
    const out = await h(req(uri, 'band.echo9.net'));
    assert.equal(out.uri, BASE + want, uri);
  }
});

test('site: X-Forwarded-Host takes precedence', async () => {
  const out = await site({ 'myband.com': MAPPING['band.echo9.net'] })(
    req('/', 'proxy.echo9.net', { 'x-forwarded-host': { value: 'myband.com' } }));
  assert.equal(out.uri, BASE + '/index.html');
});

test('site: unmapped host -> 404', async () => {
  const out = await site()(req('/', 'nobody.echo9.net'));
  assert.equal(out.statusCode, 404);
});

test('site: KVS throwing -> 404', async () => {
  const out = await site(() => { throw new Error('boom'); })(req('/', 'band.echo9.net'));
  assert.equal(out.statusCode, 404);
});

test('site: draft path on an unmapped host -> 404 (never passed through)', async () => {
  const out = await site()(req('/acme/s1/draft/index.html', 'nobody.echo9.net'));
  assert.equal(out.statusCode, 404);
});

test('site: legacy /site/{t}/{s}/ rewrite only on a host mapped to that site', async () => {
  const h = site();
  assert.equal((await h(req('/site/acme/s1/', 'band.echo9.net'))).uri, BASE + '/index.html');
  assert.equal((await h(req('/site/acme/s1/blog/post', 'band.echo9.net'))).uri, BASE + '/blog/post/index.html');
});

test('site: SEC-12 /site/{other tenant} on a victim host or unmapped host -> 404', async () => {
  const h = site();
  assert.equal((await h(req('/site/evil/es1/', 'band.echo9.net'))).statusCode, 404);
  assert.equal((await h(req('/site/acme/s2/', 'band.echo9.net'))).statusCode, 404);
  assert.equal((await h(req('/site/acme/s1/', 'x.echo9.net'))).statusCode, 404);
  assert.equal((await site({})(req('/site/acme/s1/', 'band.echo9.net'))).statusCode, 404);
});

test('site: ".." and "%2e%2e" segments -> 404', async () => {
  const h = site();
  for (const uri of ['/../draft/index.html', '/a/%2e%2e/b', '/a/%2E%2e/b', '/a/..%2fb', '/a/..\\b',
    '/site/acme/s1/../../x/y']) {
    assert.equal((await h(req(uri, 'band.echo9.net'))).statusCode, 404, uri);
  }
});

// T-18: X-Forwarded-Host is only trusted with the Worker's shared secret once configured.
const SECRET = 'proxy-shared-secret-123';
const SECRET_KVS = { ...MAPPING, 'myband.com': MAPPING['band.echo9.net'], __proxy_secret__: SECRET };
const fwd = (host, secret) => ({
  'x-forwarded-host': { value: host },
  ...(secret === undefined ? {} : { 'x-9host-proxy-secret': { value: secret } }),
});

test('site: X-Forwarded-Host with the correct proxy secret is honoured', async () => {
  const ev = req('/', 'sites-origin.echo9.net', fwd('myband.com', SECRET));
  const out = await site(SECRET_KVS)(ev);
  assert.equal(out.uri, BASE + '/index.html');
  assert.ok(!('x-9host-proxy-secret' in out.headers), 'secret header stripped');
});

test('site: X-Forwarded-Host without / with a wrong proxy secret is ignored (Host used)', async () => {
  const h = site(SECRET_KVS);
  for (const secret of [undefined, '', 'wrong', SECRET + 'x', SECRET.slice(0, -1)]) {
    // Spoofing another site's hostname via a public site host -> served as the Host's own site.
    const viaPublic = await h(req('/', 'band.echo9.net', fwd('other.example', secret)));
    assert.equal(viaPublic.uri, BASE + '/index.html', String(secret));
    // Via the bare origin host (unmapped) -> 404, never the forwarded site.
    const viaOrigin = await h(req('/', 'sites-origin.echo9.net', fwd('myband.com', secret)));
    assert.equal(viaOrigin.statusCode, 404, String(secret));
  }
});

test('site: proxy secret is not readable as a hostname mapping', async () => {
  const out = await site(SECRET_KVS)(req('/', '__proxy_secret__', fwd('__proxy_secret__', SECRET)));
  assert.equal(out.statusCode, 404);
});

test('site: no __proxy_secret__ in KVS (rollout) -> X-Forwarded-Host trusted as before', async () => {
  const kvs = { 'myband.com': MAPPING['band.echo9.net'] };
  const out = await site(kvs)(req('/', 'sites-origin.echo9.net', fwd('myband.com', 'anything')));
  assert.equal(out.uri, BASE + '/index.html');
});

test('site: __proxy_secret__ read failing (not just absent) -> X-Forwarded-Host trusted as before', async () => {
  const kvs = (key) => {
    if (key === '__proxy_secret__') throw new Error('KVS unavailable');
    if (key === 'myband.com') return MAPPING['band.echo9.net'];
    throw new Error('KeyNotFound');
  };
  const out = await site(kvs)(req('/', 'sites-origin.echo9.net', fwd('myband.com')));
  assert.equal(out.uri, BASE + '/index.html');
});

// T-21: cloudfront-js-2.0 fails to load a function with `await` inside call arguments or other
// compound expressions ("SyntaxError: await in arguments not supported"), which 503s every
// request although node runs it fine. Only allow `[var] x = await <expr>;` statements.
test('cloudfront functions: await only as a plain assignment (runtime restriction)', () => {
  for (const file of ['cf-site-content.js', 'cf-preview-content.js', 'cf-media-content.js', 'cf-spa-routing.js']) {
    const lines = readFileSync(join(here, '..', file), 'utf8').split('\n');
    lines.forEach((line, i) => {
      const code = line.replace(/\/\/.*$/, '');
      if (!/\bawait\b/.test(code)) return;
      assert.match(code, /^\s*(var\s+)?[\w$.]+\s*=\s*await\s+[\w$.]+\([^()]*\);\s*$/, `${file}:${i + 1}: ${line.trim()}`);
    });
  }
});

// ---------------------------------------------------- cloudflare-worker/custom-domain-proxy.js
function loadWorker() {
  const src = readFileSync(join(here, '..', 'cloudflare-worker', 'custom-domain-proxy.js'), 'utf8')
    .replace(/^export default /m, 'return ');
  const sent = [];
  const fakeFetch = async (url, init) => { sent.push({ url, headers: init.headers, method: init.method }); return 'ok'; };
  return { worker: new Function('fetch', src)(fakeFetch), sent };
}

test('worker: forwards host, sends the proxy secret and drops a client-supplied one', async () => {
  const { worker, sent } = loadWorker();
  const request = new Request('https://myband.com/blog/?a=1', {
    headers: { 'X-9host-Proxy-Secret': 'attacker', 'X-Forwarded-Host': 'evil.example' },
  });
  await worker.fetch(request, { SITES_ORIGIN_HOST: 'sites-origin.echo9.net', PROXY_SECRET: SECRET });
  assert.equal(sent[0].url, 'https://sites-origin.echo9.net/blog/?a=1');
  assert.equal(sent[0].headers.get('x-forwarded-host'), 'myband.com');
  assert.equal(sent[0].headers.get('x-9host-proxy-secret'), SECRET);

  await worker.fetch(request, {});  // secret not configured: header absent, never the client's
  assert.equal(sent[1].headers.get('x-9host-proxy-secret'), null);
});

// -------------------------------------------------------------- cf-preview-content.js
const RAW_SECRET = 'raw-tuser-signing-secret';
const DERIVED = createHash('sha256').update(`${RAW_SECRET}:9host-preview-v1`).digest('hex');
const b64u = (o) => Buffer.from(typeof o === 'string' ? o : JSON.stringify(o)).toString('base64url');

function token(key, claims = {}, header = { alg: 'HS256', typ: 'JWT' }) {
  const now = Math.floor(Date.now() / 1000);
  const body = { tenant_slug: 'acme', site_id: 's1', host: 'band.echo9.net', type: 'draft', iat: now, exp: now + 3600, ...claims };
  const signing = `${b64u(header)}.${b64u(body)}`;
  return `${signing}.${createHmac('sha256', key).update(signing).digest('base64url')}`;
}

const preview = (kvs = { __preview_jwt_secret__: DERIVED }) => load('cf-preview-content.js', kvs);
const previewReq = (uri, tok, host = 'band.echo9.net') => ({
  request: { uri, headers: host ? { host: { value: host } } : {}, querystring: tok ? { token: { value: tok } } : {} },
});

test('preview: valid token served and rewritten to draft/', async () => {
  const h = preview();
  const t = token(DERIVED);
  assert.equal((await h(previewReq('/preview/', t))).uri, '/acme/s1/draft/index.html');
  assert.equal((await h(previewReq('/preview/blog/', t))).uri, '/acme/s1/draft/blog/index.html');
  assert.equal((await h(previewReq('/preview/style.css', t))).uri, '/acme/s1/draft/style.css');
});

test('preview: bad signature -> 403', async () => {
  const t = token(DERIVED);
  const bad = t.slice(0, -2) + (t.endsWith('AA') ? 'BB' : 'AA');
  assert.equal((await preview()(previewReq('/preview/', bad))).statusCode, 403);
  assert.equal((await preview()(previewReq('/preview/', token('some-other-key')))).statusCode, 403);
});

test('preview: expired -> 403', async () => {
  const t = token(DERIVED, { exp: Math.floor(Date.now() / 1000) - 10 });
  assert.equal((await preview()(previewReq('/preview/', t))).statusCode, 403);
});

test('preview: missing secret in KVS (or KVS failing) -> 403', async () => {
  const t = token(DERIVED);
  assert.equal((await preview({})(previewReq('/preview/', t))).statusCode, 403);
  assert.equal((await preview(() => { throw new Error('boom'); })(previewReq('/preview/', t))).statusCode, 403);
});

test('preview: missing token, alg none, wrong type -> 403', async () => {
  const h = preview();
  assert.equal((await h(previewReq('/preview/', null))).statusCode, 403);
  assert.equal((await h(previewReq('/preview/', token(DERIVED, {}, { alg: 'none' })))).statusCode, 403);
  assert.equal((await h(previewReq('/preview/', token(DERIVED, { type: 'access' })))).statusCode, 403);
});

test('preview: ".." in path rejected even with a valid token', async () => {
  const h = preview();
  const t = token(DERIVED);
  for (const uri of ['/preview/../x/y', '/preview/a/%2e%2e/b', '/preview/%2E%2E/b', '/preview/a/..%2fb']) {
    assert.equal((await h(previewReq(uri, t))).statusCode, 403, uri);
  }
});

test('preview: token signed with the raw (non-derived) secret -> 403', async () => {
  const t = token(RAW_SECRET);
  assert.equal((await preview()(previewReq('/preview/', t))).statusCode, 403);
});

test('preview: SEC-12 token only works on its own host', async () => {
  const h = preview();
  const t = token(DERIVED);
  assert.equal((await h(previewReq('/preview/', t, 'BAND.echo9.net:443'))).uri, '/acme/s1/draft/index.html');
  assert.equal((await h(previewReq('/preview/', t, 'victim.echo9.net'))).statusCode, 403);
  assert.equal((await h(previewReq('/preview/', t, null))).statusCode, 403);
  assert.equal((await h(previewReq('/preview/', token(DERIVED, { host: undefined })))).statusCode, 403);
});

test('site: SEC-12 /media/ served only for the host\'s own tenant', async () => {
  const h = site();
  assert.equal((await h(req('/media/acme/s1/ab12-logo.png', 'band.echo9.net'))).uri, '/acme/s1/ab12-logo.png');
  assert.equal((await h(req('/media/acme/s2/x.jpg', 'band.echo9.net'))).uri, '/acme/s2/x.jpg');  // same tenant, other site
  assert.equal((await h(req('/media/evil/es1/x.jpg', 'band.echo9.net'))).statusCode, 404);
  assert.equal((await h(req('/media/acme/s1/x.jpg', 'nobody.echo9.net'))).statusCode, 404);
  assert.equal((await h(req('/media/acme/../evil/x.jpg', 'band.echo9.net'))).statusCode, 404);
  assert.equal((await h(req('/media/acme', 'band.echo9.net'))).statusCode, 404);
  // /site/ + embedded /media/ must stay a published-site path, never a raw-key rewrite (draft leak)
  assert.equal((await h(req('/site/acme/s1/media/acme/s1/draft/index.html', 'band.echo9.net'))).uri,
    BASE + '/media/acme/s1/draft/index.html');
});

// -------------------------------------------------------------- cf-www-redirect.js (JIN-400)
const www = () => load('cf-www-redirect.js', {});
const wwwReq = (uri, host, querystring = {}) => ({
  request: { method: 'GET', uri, headers: host === undefined ? {} : { host: { value: host } }, querystring, cookies: {} },
});
const q = (v) => ({ value: v });
const multi = (...vs) => ({ value: vs[0], multiValue: vs.map(q) });
const assertRedirect = (out, location, msg) => {
  assert.equal(out.statusCode, 301, msg);
  assert.equal(out.statusDescription, 'Moved Permanently', msg);
  assert.deepEqual(out.headers, { location: { value: location }, 'cache-control': { value: 'max-age=3600' } }, msg);
  assert.ok(!('uri' in out), `${msg}: a response, not a request`);
};

test('www: 301 to the apex for /, a path and a query string', () => {
  const h = www();
  assertRedirect(h(wwwReq('/', 'www.echo9.net')), 'https://echo9.net/', '/');
  assertRedirect(h(wwwReq('/x', 'www.echo9.net', { y: q('1') })), 'https://echo9.net/x?y=1', '/x?y=1');
  assertRedirect(h(wwwReq('/features.html', 'www.echo9.net')), 'https://echo9.net/features.html', 'features');
  assertRedirect(h(wwwReq('/fonts/a.woff2', 'www.echo9.net')), 'https://echo9.net/fonts/a.woff2', 'font');
});

test('www: multi-value keys use multiValue only, grouped by key (y=1&z=2&y=3 -> y=1&y=3&z=2)', () => {
  const h = www();
  // node-only key order: the real runtime's key order is not stable, so cf_test_function.py compares order-insensitively
  assertRedirect(h(wwwReq('/x', 'www.echo9.net', { y: multi('1', '3'), z: q('2') })),
    'https://echo9.net/x?y=1&y=3&z=2');
  // multiValue already holds the first value: it is never emitted twice
  assertRedirect(h(wwwReq('/', 'www.echo9.net', { a: multi('1', '1') })), 'https://echo9.net/?a=1&a=1');
  // a multiValue with a single entry
  assertRedirect(h(wwwReq('/', 'www.echo9.net', { a: multi('1') })), 'https://echo9.net/?a=1');
});

test('www: values stay as received (percent-encoding, +, %0d%0a not decoded)', () => {
  const h = www();
  assertRedirect(h(wwwReq('/s', 'www.echo9.net', { q: q('a%20b%26c'), r: q('a+b') })),
    'https://echo9.net/s?q=a%20b%26c&r=a+b');
  assertRedirect(h(wwwReq('/s', 'www.echo9.net', { x: q('%0d%0aSet-Cookie:%20a=b') })),
    'https://echo9.net/s?x=%0d%0aSet-Cookie:%20a=b');
  // empty values: written as the bare key
  assertRedirect(h(wwwReq('/', 'www.echo9.net', { a: q(''), b: q(''), c: q('1') })), 'https://echo9.net/?a&b&c=1');
  // the empty querystring object CloudFront sends with no query: no "?"
  assertRedirect(h(wwwReq('/p', 'www.echo9.net', {})), 'https://echo9.net/p');
});

test('www: anything outside printable ASCII in the query drops the query string', () => {
  const h = www();
  for (const v of ['a b', 'a\r\nSet-Cookie: x=y', 'café', 'a\tb', 'a\u0000b', ' ']) {
    assertRedirect(h(wwwReq('/x', 'www.echo9.net', { y: q(v) })), 'https://echo9.net/x', JSON.stringify(v));
  }
  assertRedirect(h(wwwReq('/x', 'www.echo9.net', { 'k y': q('1') })), 'https://echo9.net/x', 'key with a space');
  assertRedirect(h(wwwReq('/x', 'www.echo9.net', { y: multi('1', 'a\nb') })), 'https://echo9.net/x', 'multiValue');
});

test('www: Host match is case-insensitive', () => {
  const h = www();
  for (const host of ['WWW.ECHO9.NET', 'Www.Echo9.Net']) {
    assertRedirect(h(wwwReq('/x', host, { y: q('1') })), 'https://echo9.net/x?y=1', host);
  }
});

test('www: the redirect origin is constant; //evil.com/x stays on https://echo9.net', () => {
  const h = www();
  assertRedirect(h(wwwReq('//evil.com/x', 'www.echo9.net')), 'https://echo9.net//evil.com/x');
  assertRedirect(h(wwwReq('/\\evil.com', 'www.echo9.net')), 'https://echo9.net/\\evil.com');
  assertRedirect(h(wwwReq('/@evil.com', 'www.echo9.net')), 'https://echo9.net/@evil.com');
  // other headers never reach the location
  const ev = wwwReq('/x', 'www.echo9.net');
  ev.request.headers['x-forwarded-host'] = { value: 'evil.com' };
  assertRedirect(h(ev), 'https://echo9.net/x');
});

test('www: apex, preview, hostile and missing Host return the identical request object, untouched', () => {
  const h = www();
  for (const host of ['echo9.net', 'ECHO9.NET', 'preview.echo9.net', 'www.echo9.net.evil.com', 'evil.com',
    'wwwXecho9.net', 'www.echo9.net:443', 'xwww.echo9.net', '', undefined]) {
    for (const [uri, qs] of [['/', {}], ['/x', { y: q('1') }], ['/fonts/a.woff2', {}], ['//evil.com/x', {}],
      ['/dir/', {}], ['/a', { y: multi('1', '3'), z: q('2') }]]) {
      const ev = wwwReq(uri, host, qs);
      const snapshot = JSON.stringify(ev);
      const out = h(ev);
      assert.equal(out, ev.request, `${host} ${uri}: same object`);
      assert.equal(JSON.stringify(ev), snapshot, `${host} ${uri}: not modified`);
      assert.ok(!JSON.stringify(out).includes('Moved'), `${host} ${uri}`);
    }
  }
  // hostile hosts never appear in any output
  for (const host of ['www.echo9.net.evil.com', 'evil.com']) {
    const out = h(wwwReq('/x', host));
    assert.ok(!('statusCode' in out) && !('location' in (out.headers || {})), host);
  }
});

test('www: no /dir/ rewrite on any host (M2)', () => {
  const h = www();
  assert.equal(h(wwwReq('/dir/', 'echo9.net')).uri, '/dir/');
  assert.equal(h(wwwReq('/dir', 'echo9.net')).uri, '/dir');
  assertRedirect(h(wwwReq('/dir/', 'www.echo9.net')), 'https://echo9.net/dir/');
});

test('www: malformed events never throw and pass the request through (fail open)', () => {
  const h = www();
  const host = { host: { value: 'www.echo9.net' } };
  const cases = [
    { request: { uri: '/x', querystring: {} } }, // no headers
    { request: { uri: '/x', headers: null, querystring: {} } },
    { request: { uri: '/x', headers: { host: null }, querystring: {} } },
    { request: { uri: '/x', headers: { host: {} }, querystring: {} } },
    { request: { uri: '/x', headers: { host: { value: 42 } }, querystring: {} } },
    { request: { uri: '/x', headers: host } }, // no querystring
    { request: { uri: '/x', headers: host, querystring: null } },
    { request: { uri: '/x', headers: host, querystring: 'y=1' } },
    { request: { uri: '/x', headers: host, querystring: { y: null } } },
    { request: { uri: '/x', headers: host, querystring: { y: {} } } },
    { request: { uri: '/x', headers: host, querystring: { y: { value: 1 } } } },
    { request: { uri: '/x', headers: host, querystring: { y: { multiValue: [{}] } } } }, // entry without value
    { request: { uri: '/x', headers: host, querystring: { y: { value: '1', multiValue: [{ value: '1' }, null] } } } },
    { request: { uri: '/x', headers: host, querystring: { y: { value: '1', multiValue: [{ value: '1' }, { value: 3 }] } } } },
    { request: { uri: '/x', headers: host, querystring: { y: { multiValue: {} } } } },
    { request: { headers: host, querystring: {} } }, // no uri
    { request: { uri: 'x', headers: host, querystring: {} } },
    { request: { uri: '', headers: host, querystring: {} } },
    { request: { uri: '/café', headers: host, querystring: {} } }, // path not printable ASCII
    { request: { uri: '/a\r\nb', headers: host, querystring: {} } },
  ];
  for (const ev of cases) {
    let out;
    assert.doesNotThrow(() => { out = h(ev); }, JSON.stringify(ev));
    assert.equal(out, ev.request, JSON.stringify(ev));
  }
  for (const ev of [{}, { request: null }, { request: undefined }, undefined, null]) {
    assert.doesNotThrow(() => h(ev), JSON.stringify(ev));
  }
});

test('www: source has no imports, KVS or async/await (cloudfront-js-2.0, M3)', () => {
  const src = readFileSync(join(here, '..', 'cf-www-redirect.js'), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|\s)\/\/.*$/gm, '');
  assert.ok(!/\basync\b|\bawait\b/.test(src), 'async/await');
  assert.ok(!/\bimport\b|\brequire\s*\(|\bkvs\b/.test(src), 'import/require/kvs');
  assert.ok(!/=>|`|\blet\b|\bconst\b|\bclass\b/.test(src), 'ES5 only');
  assert.match(src, /catch \(e\)/, 'catch binding');
  assert.match(src, /var APEX_ORIGIN = 'https:\/\/echo9\.net';/);
});

test('www: tf resource is cloudfront-js-2.0, published, no KVS, and loads cf-www-redirect.js', () => {
  const tf = readFileSync(join(here, '..', 'landing.tf'), 'utf8');
  const start = tf.indexOf('resource "aws_cloudfront_function" "www_redirect" {');
  assert.ok(start >= 0, 'missing aws_cloudfront_function.www_redirect');
  const body = tf.slice(start, tf.indexOf('\n}\n', start) + 2).replace(/\s+#.*$/gm, '');
  assert.match(body, /\n\s*name\s*=\s*"9host-www-redirect"\n/);
  assert.match(body, /\n\s*runtime\s*=\s*"cloudfront-js-2\.0"\n/);
  assert.match(body, /\n\s*publish\s*=\s*true\n/);
  assert.match(body, /\n\s*code\s*=\s*file\("\$\{path\.module\}\/cf-www-redirect\.js"\)\n/);
  assert.ok(!/key_value_store/.test(body), 'no KVS association');
  // the CI scratch copy is created with the same runtime
  const py = readFileSync(join(here, 'cf_test_function.py'), 'utf8');
  assert.match(py, /^RUNTIME = "cloudfront-js-2\.0"$/m);
});
