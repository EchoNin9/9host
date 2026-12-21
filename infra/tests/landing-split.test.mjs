// T-33 (JIN-227): pins the landing split. develop (dev.yml) publishes landing/ to the preview
// bucket and distribution only (preview.echo9.net); main (main.yml) to the prod pair only
// (echo9.net + www). Run: node --test infra/tests/*.test.mjs.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..', '..');
// Comments are stripped so only commands count.
const code = (rel) => readFileSync(join(root, rel), 'utf8').replace(/^\s*#.*$/gm, '').replace(/\s#\s.*$/gm, '');
const PROD = ['s3_landing_bucket', 'cloudfront_landing_distribution_id'];
const PREVIEW = ['s3_landing_preview_bucket', 'cloudfront_landing_preview_distribution_id'];
const has = (src, name) => new RegExp(`\\b${name}\\b`).test(src);

test('dev.yml publishes landing/ to the preview pair only', () => {
  const dev = code('.github/workflows/dev.yml');
  for (const n of PREVIEW) assert.ok(has(dev, n), `dev.yml lacks ${n}`);
  for (const n of PROD) assert.ok(!has(dev, n), `dev.yml must not reference ${n}`);
  assert.ok(!/s3:\/\/9host-landing\//.test(dev), 'dev.yml must not sync to 9host-landing');
});

test('main.yml publishes landing/ to the prod pair only', () => {
  const main = code('.github/workflows/main.yml');
  for (const n of PROD) assert.ok(has(main, n), `main.yml lacks ${n}`);
  for (const n of PREVIEW) assert.ok(!has(main, n), `main.yml must not reference ${n}`);
  assert.ok(!/9host-landing-preview/.test(main), 'main.yml must not touch 9host-landing-preview');
});

test('aliases: apex + www on landing, preview. on landing_preview', () => {
  const tf = code('infra/landing.tf');
  assert.match(tf, /landing_aliases\s*=\s*\[var\.domains\[0\], "www\.\$\{var\.domains\[0\]\}"\]/);
  assert.match(tf, /aliases\s*=\s*\["preview\.\$\{var\.domains\[0\]\}"\]/);
  assert.equal((tf.match(/preview\.\$\{var\.domains\[0\]\}/g) || []).length, 1, 'preview. alias appears once');
});

test('edge_records.py points preview at the preview distribution', () => {
  const py = readFileSync(join(root, 'infra/cloudns/scripts/edge_records.py'), 'utf8');
  assert.match(py, /"preview":\s*"cloudfront_landing_preview_domain"/);
});
