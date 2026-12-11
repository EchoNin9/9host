// JIN-135 (CSP rollout plan rev 3, §7.5): pins the Content-Security-Policy in infra/cloudfront.tf.
// Run: node --test infra/tests/*.test.mjs. No dependencies: the locals are parsed from the .tf text and
// rendered the same way the HCL does, with realistic values for the tofu references.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const cf = readFileSync(join(here, '..', 'cloudfront.tf'), 'utf8');
const landingTf = readFileSync(join(here, '..', 'landing.tf'), 'utf8');

// Longest realistic values for the references (used for the 1783-character limit).
const REFS = {
  'aws_apigatewayv2_api.main.api_endpoint': 'https://abcdefghij.execute-api.ap-southeast-2.amazonaws.com',
  'var.domains[0]': 'echo9.net',
  cognito: 'https://cognito-idp.ap-southeast-2.amazonaws.com',
  media: 'https://9host-media.s3.amazonaws.com https://9host-media.s3.ap-southeast-2.amazonaws.com',
};
const MAX_CSP = 1783; // CloudFront's limit for a header value in a response headers policy
const POLICIES = ['app_stage', 'app', 'site', 'site_preview', 'landing'];
const MODES = ['off', 'report_only', 'enforce'];

// --- tiny HCL helpers -------------------------------------------------------------------------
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
const strings = (text) => [...text.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((m) => m[1].replace(/\\"/g, '"'));
const locals = block(cf, 'locals {\n  # Origins come from tofu references');

function scalar(name) {
  const m = locals.match(new RegExp(`\\n\\s*${name}\\s*=\\s*(.+)`));
  assert.ok(m, `missing local ${name}`);
  return m[1].replace(/\s+#.*$/, '').trim();
}
function list(name) {
  const m = locals.match(new RegExp(`\\n\\s*${name}\\s*=\\s*\\[([\\s\\S]*?)\\n\\s*\\]`));
  assert.ok(m, `missing list local ${name}`);
  return strings(m[1]);
}

// Resolve the scalar locals the templates use.
const L = {};
L.csp_api = (() => { const v = scalar('csp_api'); assert.equal(v, 'aws_apigatewayv2_api.main.api_endpoint'); return REFS[v]; })();
assert.equal(scalar('csp_cognito'), '"https://${split("/", aws_cognito_user_pool.main.endpoint)[0]}"');
L.csp_cognito = REFS.cognito;
assert.equal(scalar('csp_media_s3'),
  '"https://${aws_s3_bucket.media.bucket_domain_name} https://${aws_s3_bucket.media.bucket_regional_domain_name}"');
L.csp_media_s3 = REFS.media;
for (const n of ['csp_embeds', 'csp_gfonts_style', 'csp_gfonts_font', 'csp_rsms', 'csp_preview_script_hash']) {
  L[n] = strings(scalar(n))[0];
}
const interp = (s) => s
  .replace(/\$\{local\.(\w+)\}/g, (_, n) => { assert.ok(n in L, `unknown local ${n}`); return L[n]; })
  .replace(/\$\{var\.domains\[0\]\}/g, REFS['var.domains[0]']);

// App inputs, one block per policy.
function appInputs(name) {
  const b = block(locals, `    ${name} = {`);
  const field = (f) => { const m = b.match(new RegExp(`\\n\\s*${f}\\s*=\\s*(.+)`)); assert.ok(m, `${name}.${f}`); return m[1].replace(/\s+#.*$/, '').trim(); };
  const refs = (f) => { const v = field(f); assert.match(v, /^\[.*\]$/); return [...v.matchAll(/local\.(\w+)/g)].map((m) => L[m[1]]); };
  return { mode: strings(field('mode'))[0], origin: interp(strings(field('origin'))[0]),
    extra_style_hosts: refs('extra_style_hosts'), extra_font_hosts: refs('extra_font_hosts') };
}
const inputs = { app_stage: appInputs('app_stage'), app: appInputs('app') };
const appTemplate = list('csp_app_template').map(interp);
const siteTemplate = list('csp_site_template').map(interp);
const landingTemplate = list('csp_landing_template').map(interp);

// The HCL render expressions this file re-implements; fail loudly if they drift.
const policiesSrc = locals.slice(locals.indexOf('csp_policies = merge(')); // last local in the block
for (const expr of [
  'for d in local.csp_app_template : trimspace(replace(replace(replace(d,',
  '"ORIGIN", p.origin)', '"EXTRA_STYLE_HOSTS", join(" ", p.extra_style_hosts))',
  '"EXTRA_FONT_HOSTS", join(" ", p.extra_font_hosts)))])',
  'join("; ", [for d in local.csp_site_template : replace(d, "SCRIPT_SRC", "\'none\'")])',
  'join("; ", [for d in local.csp_site_template : replace(d, "SCRIPT_SRC", local.csp_preview_script_hash)])',
  'join("; ", local.csp_landing_template)',
]) assert.ok(policiesSrc.includes(expr), `csp_policies render changed: ${expr}`);
const siteMode = (n) => strings(block(policiesSrc, `${n} = {`).match(/mode\s*=\s*(".*?")/)[1])[0];

const rendered = {};
for (const [n, p] of Object.entries(inputs)) {
  rendered[n] = { mode: p.mode, value: appTemplate.map((d) => d
    .replace('ORIGIN', p.origin).replace('EXTRA_STYLE_HOSTS', p.extra_style_hosts.join(' '))
    .replace('EXTRA_FONT_HOSTS', p.extra_font_hosts.join(' ')).trim()).join('; ') };
}
rendered.site = { mode: siteMode('site'), value: siteTemplate.map((d) => d.replace('SCRIPT_SRC', "'none'")).join('; ') };
rendered.site_preview = { mode: siteMode('site_preview'), value: siteTemplate.map((d) => d.replace('SCRIPT_SRC', L.csp_preview_script_hash)).join('; ') };
rendered.landing = { mode: siteMode('landing'), value: landingTemplate.join('; ') };

if (process.env.CSP_PRINT) console.log(JSON.stringify(rendered, null, 1)); // CSP_PRINT=1 to see the rendered policies

const directives = (csp) => Object.fromEntries(csp.split(';').map((d) => d.trim()).filter(Boolean)
  .map((d) => { const [k, ...v] = d.split(/\s+/); return [k, v]; }));

// --- §7.5 assertions --------------------------------------------------------------------------
test('every policy has a valid mode and a rendered CSP', () => {
  assert.deepEqual(Object.keys(rendered).sort(), [...POLICIES].sort());
  for (const [n, p] of Object.entries(rendered)) {
    assert.ok(MODES.includes(p.mode), `${n}: mode ${p.mode}`);
    assert.ok(!/ORIGIN|EXTRA_|SCRIPT_SRC|\$\{/.test(p.value), `${n}: unrendered token in ${p.value}`);
    assert.ok(!/\s;|\s{2}/.test(p.value), `${n}: stray whitespace`);
  }
});

test('script-src: no unsafe-eval, wildcards, schemes or inline; exactly self / none / one hash', () => {
  const want = { app_stage: ["'self'"], app: ["'self'"], site: ["'none'"], landing: ["'none'"] };
  for (const [n, { value }] of Object.entries(rendered)) {
    assert.ok(!value.includes("'unsafe-eval'"), `${n}: unsafe-eval`);
    const s = directives(value)['script-src'];
    assert.ok(s, `${n}: no script-src`);
    for (const src of s) {
      assert.ok(!/\*|^https?:$|^data:$|^blob:$|'unsafe-inline'/.test(src), `${n}: script-src ${src}`);
    }
    if (n === 'site_preview') {
      assert.equal(s.length, 1);
      assert.match(s[0], /^'sha256-[A-Za-z0-9+/]{43}='$/);
    } else assert.deepEqual(s, want[n], n);
  }
});

test('no wildcard sources anywhere', () => {
  for (const [n, { value }] of Object.entries(rendered)) {
    for (const [d, srcs] of Object.entries(directives(value))) {
      for (const src of srcs) assert.ok(!src.includes('*'), `${n} ${d}: ${src}`);
    }
  }
});

test("object-src 'none' everywhere; frame-ancestors 'none' (app, landing) or 'self' (sites)", () => {
  const fa = { app_stage: "'none'", app: "'none'", landing: "'none'", site: "'self'", site_preview: "'self'" };
  for (const [n, { value }] of Object.entries(rendered)) {
    const d = directives(value);
    assert.deepEqual(d['object-src'], ["'none'"], n);
    assert.deepEqual(d['frame-ancestors'], [fa[n]], n);
    assert.deepEqual(d['base-uri'], ["'self'"], n);
    assert.deepEqual(d['form-action'], ["'self'"], n);
  }
});

test('no report-uri or report-to (owner decision 4)', () => {
  for (const [n, { value }] of Object.entries(rendered)) assert.ok(!/report-(uri|to)/.test(value), n);
  assert.ok(!/report-uri|report-to|Reporting-Endpoints|Report-To/i.test(cf.replace(/^\s*#.*$/gm, '').replace(/Content-Security-Policy-Report-Only/g, '')),
    'cloudfront.tf mentions a reporting endpoint');
});

test(`each rendered CSP is under ${MAX_CSP} characters`, () => {
  for (const [n, { value }] of Object.entries(rendered)) {
    assert.ok(value.length < MAX_CSP, `${n}: ${value.length} chars`);
  }
});

test('img-src (decision 2) and the app sources the bundle needs', () => {
  for (const n of ['app_stage', 'app', 'site', 'site_preview']) {
    assert.deepEqual(directives(rendered[n].value)['img-src'], ["'self'", 'data:', 'https:'], n);
  }
  assert.deepEqual(directives(rendered.landing.value)['img-src'], ["'self'", 'data:']);
  for (const n of ['app_stage', 'app']) {
    const d = directives(rendered[n].value);
    assert.ok(d['style-src'].includes(L.csp_api), `${n}: template CSS host in style-src`);
    assert.ok(d['style-src'].includes(inputs[n].origin), `${n}: explicit ORIGIN in style-src`);
    assert.ok(d['font-src'].includes(inputs[n].origin), `${n}: explicit ORIGIN in font-src`);
    for (const h of [L.csp_api, L.csp_cognito, ...L.csp_media_s3.split(' ')]) {
      assert.ok(d['connect-src'].includes(h), `${n}: connect-src ${h}`);
    }
    assert.deepEqual(d['frame-src'], ["'self'", ...L.csp_embeds.split(' ')], n);
  }
  for (const n of ['site', 'site_preview']) {
    assert.deepEqual(directives(rendered[n].value)['frame-src'], L.csp_embeds.split(' '), n);
  }
});

test('app_stage and app take separate mode and extra-host inputs (plan §2 condition)', () => {
  for (const n of ['app_stage', 'app']) {
    for (const k of ['mode', 'origin', 'extra_style_hosts', 'extra_font_hosts']) assert.ok(k in inputs[n], `${n}.${k}`);
  }
  assert.equal(inputs.app_stage.origin, 'https://stage.echo9.net');
  assert.equal(inputs.app.origin, 'https://app.echo9.net');
  // Each resource reads only its own entry, in both the enforcing and the report-only block.
  for (const n of POLICIES) {
    const r = block(cf, `resource "aws_cloudfront_response_headers_policy" "${n}" {`);
    const refs = [...r.matchAll(/local\.csp_policies\["(\w+)"\]/g)].map((m) => m[1]);
    assert.equal(refs.length, 4, `${n}: expected 4 csp_policies refs`);
    assert.ok(refs.every((x) => x === n), `${n} reads ${refs}`);
    assert.match(r, /dynamic "content_security_policy"[\s\S]*?mode == "enforce"/);
    assert.match(r, /dynamic "custom_headers_config"[\s\S]*?mode == "report_only"[\s\S]*?header\s*=\s*"Content-Security-Policy-Report-Only"/);
  }
});

test('transitional hosts per plan §3.1: never Google Fonts on app_stage, landing or sites', () => {
  const gfonts = [L.csp_gfonts_style, L.csp_gfonts_font];
  for (const n of ['app_stage', 'site', 'site_preview', 'landing']) {
    for (const h of gfonts) assert.ok(!rendered[n].value.includes(h), `${n} allows ${h}`);
  }
  for (const n of ['app_stage', 'site', 'site_preview', 'landing']) assert.ok(!rendered[n].value.includes(L.csp_rsms), n);
  // PR-0b (#67) is live on stage: app_stage carries no transitional hosts at all.
  assert.deepEqual(inputs.app_stage.extra_style_hosts, []);
  assert.deepEqual(inputs.app_stage.extra_font_hosts, []);
  // Prod app keeps the transitional hosts until JIN-112 and PR-0b are live on app.echo9.net (PR-D).
  if (rendered.app.mode !== 'enforce') {
    for (const h of [...gfonts, L.csp_rsms]) assert.ok(rendered.app.value.includes(h), `app needs ${h}`);
  }
});

test('PR-C phase: stage app, sites, /preview and landing enforce; prod app report-only', () => {
  assert.equal(rendered.app.mode, 'report_only');
  for (const n of ['app_stage', 'site', 'site_preview', 'landing']) assert.equal(rendered[n].mode, 'enforce', n);
});

// PR-C changes only the two app header modes. app_stage enforces exactly what it served as
// Report-Only after PR-A; prod app still carries the transitional hosts until PR-D (plan §3.1).
test('PR-C: app_stage enforces with no transitional hosts; prod app reports with them', () => {
  const stage = directives(rendered.app_stage.value);
  for (const d of ['style-src', 'font-src']) {
    assert.ok(!stage[d].some((h) => /rsms\.me|fonts\.(googleapis|gstatic)\.com/.test(h)), `app_stage ${d}`);
  }
  assert.deepEqual(stage['script-src'], ["'self'"]);
  const prod = directives(rendered.app.value);
  assert.ok(prod['style-src'].includes('https://fonts.googleapis.com') && prod['style-src'].includes('https://rsms.me'));
  assert.ok(prod['font-src'].includes('https://fonts.gstatic.com') && prod['font-src'].includes('https://rsms.me'));
});

// PR-B changes only the header mode. These are the exact values served as
// Content-Security-Policy-Report-Only after PR-A (curl -I, 11 Dec 2026), so enforcing them changes no directive.
test('PR-B enforces the same directive values that were live as Report-Only', () => {
  const embeds = 'frame-src https://www.youtube-nocookie.com https://player.vimeo.com https://www.google.com';
  const siteTail = `style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self'; media-src 'self'; ${embeds}; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'`;
  assert.equal(rendered.site.value, `default-src 'self'; script-src 'none'; ${siteTail}`);
  assert.equal(rendered.site_preview.value,
    `default-src 'self'; script-src 'sha256-Tes8tuCbHAdoo8BVSo8mXrCoxfHDKA6qAGeSAP/lqxE='; ${siteTail}`);
  assert.equal(rendered.landing.value,
    "default-src 'self'; script-src 'none'; style-src 'self'; font-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'");
});

test('site keeps script-src \'none\' with no Cloudflare beacon host (owner decision; allowing it is JIN-140)', () => {
  for (const n of ['site', 'site_preview', 'landing']) {
    assert.ok(!/cloudflareinsights\.com/.test(rendered[n].value), `${n} allows cloudflareinsights.com`);
  }
  assert.deepEqual(directives(rendered.site.value)['script-src'], ["'none'"]);
});

test('attachments: staging→app_stage, production→app, sites→site/site_preview, landing→landing, /media/*→media', () => {
  const policyOf = (b) => b.match(/response_headers_policy_id\s*=\s*aws_cloudfront_response_headers_policy\.(\w+)\.id/)[1];
  const behaviours = (src, dist) => {
    const d = block(src, `resource "aws_cloudfront_distribution" "${dist}" {`);
    const out = { default: policyOf(block(d, 'default_cache_behavior {')) };
    let i = 0;
    for (;;) {
      const at = d.indexOf('ordered_cache_behavior {', i);
      if (at < 0) break;
      const b = block(d.slice(at), 'ordered_cache_behavior {');
      out[b.match(/path_pattern\s*=\s*"([^"]+)"/)[1]] = policyOf(b);
      i = at + b.length;
    }
    return out;
  };
  assert.deepEqual(behaviours(cf, 'staging'), { default: 'app_stage', '/media/*': 'media' });
  assert.deepEqual(behaviours(cf, 'production'), { default: 'app', '/media/*': 'media' });
  assert.deepEqual(behaviours(cf, 'sites'),
    { default: 'site', '/media/*': 'media', '/preview*': 'site_preview', '/site/*': 'site' });
  assert.deepEqual(behaviours(landingTf, 'landing'), { default: 'landing' });
});

test('media policy keeps nosniff (content_type_options override) and its sandbox CSP', () => {
  const m = block(cf, 'resource "aws_cloudfront_response_headers_policy" "media" {');
  assert.match(m, /content_type_options\s*\{\s*override\s*=\s*true\s*\}/);
  assert.match(m, /content_security_policy\s*=\s*"sandbox; default-src 'none';/);
});
