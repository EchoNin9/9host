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

// JIN-387/JIN-400: landing woff2 fonts get an immutable one-year Cache-Control as S3 object metadata,
// in both workflows, each to its own bucket: sync everything else, then cp the fonts, then invalidate.
const LANDING_STEP = {
  'dev.yml': 'LANDING_PREVIEW_BUCKET',
  'main.yml': 'LANDING_BUCKET',
};
for (const [wf, bucket] of Object.entries(LANDING_STEP)) {
  test(`${wf}: landing sync excludes the woff2 fonts, then cp stamps them immutable, then invalidates`, () => {
    const src = code(`.github/workflows/${wf}`);
    const lines = src.split('\n').map((l) => l.trim());
    const sync = `aws s3 sync landing/ "s3://\${${bucket}}/" --delete --exclude "fonts/*.woff2"`;
    const cp = `aws s3 cp landing/fonts/ "s3://\${${bucket}}/fonts/" --recursive --exclude "*" --include "*.woff2"`
      + ' --content-type font/woff2 --cache-control "public, max-age=31536000, immutable"';
    const iSync = lines.indexOf(sync);
    const iCp = lines.indexOf(cp);
    const iInv = lines.findIndex((l) => l.startsWith('aws cloudfront create-invalidation') && l.includes('LANDING'));
    assert.ok(iSync >= 0, `${wf}: missing ${sync}`);
    assert.ok(iCp > iSync, `${wf}: font cp must follow the sync`);
    assert.ok(iInv > iCp, `${wf}: invalidation must follow the font cp`);
    // landing/ is synced exactly once, and never without the font exclusion
    assert.equal(lines.filter((l) => l.startsWith('aws s3 sync landing/')).length, 1, wf);
    assert.equal(lines.filter((l) => l.startsWith('aws s3 cp landing/')).length, 1, wf);
  });
}

// JIN-400: the www redirect function is smoke-tested in the real runtime after the sites function
// and before the apply that publishes it, in both workflows.
for (const wf of ['dev.yml', 'main.yml']) {
  test(`${wf}: www-redirect test-function step runs after the site-content one and before tofu apply`, () => {
    const lines = code(`.github/workflows/${wf}`).split('\n').map((l) => l.trim());
    const site = lines.indexOf('run: python infra/tests/cf_test_function.py --name 9host-site-content --code infra/cf-site-content.js');
    const www = lines.indexOf('run: python infra/tests/cf_test_function.py --name 9host-www-redirect --code infra/cf-www-redirect.js --suite www-redirect');
    const apply = lines.findIndex((l) => /^run: tofu apply -auto-approve/.test(l) && !l.includes('-target='));
    assert.ok(site >= 0 && www > site && apply > www, `${wf}: site ${site}, www ${www}, apply ${apply}`);
  });
}
