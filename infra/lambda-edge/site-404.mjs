/**
 * Lambda@Edge (origin-response, Node.js): SitePageNotFound — JIN-483.
 *
 * Attached to the sites distribution's default and /site/* behaviours (infra/cloudfront.tf), after
 * cf-site-content.js has rewritten the viewer URI to /{tenant}/{site_id}/published/current/<path>.
 * S3 answers a missing key with 403 (OAC has no s3:ListBucket) or 404. For those, this returns
 * HTTP 404 with the site's own published 404.html (api/site_compiler.py, renderer.render_404).
 *
 * Why not a distribution custom_error_response: CloudFront does not run viewer-request functions
 * when it fetches a custom error page, so /404.html would never be rewritten per host, and the
 * page would be one object for every host (and would also hit /media/*).
 *
 * FAIL CLOSED: the S3 key is only ever {tenant}/{site_id}/published/current/404.html, built from a
 * URI that matches the same tenant / site_id patterns as cf-site-content.js. Anything else (no
 * match, 404.html missing or unreadable, oversized) gets the plain-text 404 that cf-site-content.js
 * already returns. Responses other than 403/404 pass through untouched.
 *
 * Lambda@Edge has no environment variables: the bucket and region come from config.json, written
 * next to this file by data.archive_file.site_404 (infra/lambda-edge.tf).
 *
 * COLD START (JIN-480): the S3 SDK, config.json and the S3Client are loaded at module init (top-level
 * await), never inside the handler. Loading @aws-sdk/client-s3 on the first request took ~4 s at
 * 128 MB: module evaluation is synchronous, so it blocked the event loop and the READ_TIMEOUT_MS
 * timer could not fire, leaving a cold request ~1 s from the 5 s function timeout (a CloudFront 503).
 *
 * CACHING: a read failure is never cached. When the 404 page could not be read (timeout, abort,
 * AccessDenied, network, 5xx, empty body, SDK unavailable) the plain 404 carries no-store. With no
 * s3:ListBucket a missing key and a broken permission are both AccessDenied, so AccessDenied counts
 * as a read failure; only an explicit NoSuchKey (S3 404) is "page truly missing". Deterministic
 * outcomes (page served, not a site URI, NoSuchKey, oversized page) keep max-age=60.
 * CloudFront caches 4xx for 10 s by default even with no custom_error_response; no-store escapes that
 * through its documented exception for 404/410/414/501 responses carrying no-store/no-cache/private.
 *
 * The plain 404 carries X-Site-404: <reason> (nokey|missing|oversize|timeout|read|empty|init) so a
 * fallback is visible from outside: this function has no logs (see infra/lambda-edge.tf).
 */
import { readFileSync } from 'node:fs';

const SITE_URI_RE = /^\/([a-z0-9_-]+)\/([a-zA-Z0-9_-]+)\/published\/current\//;
// Lambda@Edge caps a generated origin-response at 1 MB (headers + body). 404 pages are a few KB.
export const MAX_BODY_BYTES = 1000000;
// Matches the default behaviour's default_ttl: published/current/ is overwritten in place.
export const CACHE_CONTROL = 'max-age=60';
// Plain 404 after a read failure: CloudFront must not keep it (404 + no-store is never cached).
export const CACHE_CONTROL_FAILED = 'no-store';
// Cap on reading the 404 page; aws_lambda_function.site_404 has timeout = 5 (infra/lambda-edge.tf).
export const READ_TIMEOUT_MS = 2000;

const PLAIN_BODY = 'Not Found';

// Headers describing the S3 error object; they must not leak onto the generated page.
const DROP_HEADERS = ['content-length', 'content-encoding', 'etag', 'last-modified', 'accept-ranges',
  'x-amz-request-id', 'x-amz-id-2', 'x-amz-error-code', 'x-amz-error-message', 'x-amz-error-detail-key',
  'x-amz-version-id', 'x-amz-server-side-encryption'];

const setHeader = (headers, key, value) => {
  headers[key.toLowerCase()] = [{ key, value }];
};

// The {tenant}/{site_id}/published/current/404.html key for an origin URI, or '' when the URI is
// not a published-site URI (or is that 404.html itself, so a missing page never recurses).
export function notFoundKey(uri) {
  const m = SITE_URI_RE.exec(String(uri || ''));
  if (!m) return '';
  const key = `${m[1]}/${m[2]}/published/current/404.html`;
  return uri === `/${key}` ? '' : key;
}

// True only when S3 says explicitly that the 404.html object does not exist (NoSuchKey / 404).
// AccessDenied (403) is NOT treated as missing: without s3:ListBucket it is also what a broken
// permission looks like, and that must not be cached.
export function isMissingObject(err) {
  if (!err) return false;
  if (err.name === 'NoSuchKey') return true;
  return Boolean(err.$metadata && err.$metadata.httpStatusCode === 404);
}

// X-Site-404 reason for a read that rejected.
export function failureReason(err) {
  if (isMissingObject(err)) return 'missing';
  const name = err && err.name;
  if (name === 'TimeoutError' || name === 'AbortError') return 'timeout';
  if (name === 'ReaderUnavailable') return 'init';
  return 'read';
}

function rewrite(response, status, contentType, body, cacheControl = CACHE_CONTROL, reason = '') {
  const headers = response.headers || {};
  for (const h of DROP_HEADERS) delete headers[h];
  setHeader(headers, 'Content-Type', contentType);
  setHeader(headers, 'Cache-Control', cacheControl);
  if (reason) setHeader(headers, 'X-Site-404', reason);
  response.headers = headers;
  response.status = String(status);
  response.statusDescription = 'Not Found';
  response.body = body;
  response.bodyEncoding = 'text';
  return response;
}

// Resolves like `promise`, or rejects with a TimeoutError after `ms`. The timer is always cleared,
// so a fast read never keeps the event loop alive.
function withDeadline(promise, ms) {
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(Object.assign(new Error('read timed out'), { name: 'TimeoutError' })), ms);
  });
  return Promise.race([promise, deadline]).finally(() => clearTimeout(timer));
}

// readPage(key, signal) -> Promise<string>; rejects (or resolves '') when the object is missing.
// The whole read (GetObject, body) is capped at timeoutMs, well inside the function's
// 5 s timeout: a slow read becomes the plain 404 instead of a CloudFront 503 LambdaExecutionError.
export function makeHandler(readPage, { timeoutMs = READ_TIMEOUT_MS } = {}) {
  return async function handler(event) {
    const cf = event.Records[0].cf;
    const response = cf.response;
    const status = Number(response.status);
    if (status !== 403 && status !== 404) return response;

    const key = notFoundKey(cf.request && cf.request.uri);
    if (!key) return rewrite(response, 404, 'text/plain; charset=utf-8', PLAIN_BODY, CACHE_CONTROL, 'nokey');

    let page = '';
    let reason = '';
    const signal = AbortSignal.timeout(timeoutMs);
    try {
      page = String((await withDeadline(readPage(key, signal), timeoutMs)) || '');
      if (!page) reason = 'empty';
    } catch (e) {
      page = '';
      reason = failureReason(e);
    }
    if (page && Buffer.byteLength(page, 'utf8') <= MAX_BODY_BYTES) {
      return rewrite(response, 404, 'text/html; charset=utf-8', page);
    }
    if (page) reason = 'oversize';
    // Deterministic outcomes are cacheable; a read failure is not.
    const cacheControl = reason === 'missing' || reason === 'oversize' ? CACHE_CONTROL : CACHE_CONTROL_FAILED;
    return rewrite(response, 404, 'text/plain; charset=utf-8', PLAIN_BODY, cacheControl, reason);
  };
}

// Init phase (JIN-480): runs once per container, before the first request, outside the handler's
// timeout. The try keeps this module importable where the SDK or config.json is absent (the node
// tests); the handler then answers the plain 404 with no-store instead of crashing.
// The abort signal cancels the S3 request itself when the deadline passes, so the socket is not
// left running after the handler has already answered with the plain 404.
let readFromS3 = null;
try {
  const { S3Client, GetObjectCommand } = await import('@aws-sdk/client-s3');
  const config = JSON.parse(readFileSync(new URL('./config.json', import.meta.url), 'utf8'));
  const s3 = new S3Client({ region: config.region });
  readFromS3 = async (key, signal) => {
    const out = await s3.send(new GetObjectCommand({ Bucket: config.bucket, Key: key }), { abortSignal: signal });
    return out.Body.transformToString('utf-8');
  };
} catch (e) {
  readFromS3 = null;
}

async function readerUnavailable() {
  throw Object.assign(new Error('S3 reader unavailable'), { name: 'ReaderUnavailable' });
}

export const handler = makeHandler(readFromS3 || readerUnavailable);
