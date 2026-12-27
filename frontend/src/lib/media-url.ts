/**
 * JIN-561: stable media URLs for content.
 *
 * Content HTML must only ever hold the stable `/media/{s3_key}` URL (S3 keys are
 * `{tenant}/{site}/{8hex}-{filename}`). Presigned S3 GET URLs carry the Lambda role's STS
 * credentials (`AWSAccessKeyId=ASIA…`, `x-amz-security-token`), so they are for thumbnails only.
 *
 * `/media/*` is served by every CloudFront distribution (admin SPA and public sites), so the
 * same root-relative URL renders in the deployed editor and on the published site. Local
 * `vite dev` proxies `/media/*` when MEDIA_PROXY_TARGET is set (see vite.config.ts).
 */

/** Mirrors api/templates/base_layout.py `media_url(s3_key, "/media/")`. */
export function stableMediaUrl(s3Key: string): string {
  return `/media/${s3Key.replace(/^\/+/, "")}`
}

/** Query params that make a URL a credential-bearing presigned URL (compared lowercase). */
const SIGNING_PARAMS = new Set([
  "awsaccesskeyid",
  "x-amz-signature",
  "x-amz-credential",
  "x-amz-security-token",
])
/** Companions of a signature: stripped only when the URL is actually signed. */
const SIGNING_COMPANIONS = new Set([
  "signature",
  "expires",
  "x-amz-algorithm",
  "x-amz-date",
  "x-amz-expires",
  "x-amz-signedheaders",
])

const paramName = (pair: string) => {
  const raw = pair.split("=", 1)[0]
  try {
    return decodeURIComponent(raw).toLowerCase()
  } catch {
    return raw.toLowerCase()
  }
}

/**
 * Remove S3 signing params (SigV2 and SigV4) from a URL. URLs that carry none of them are
 * returned unchanged, byte for byte; other params and the fragment are kept.
 */
export function stripSigningParams(url: string): string {
  const q = url.indexOf("?")
  if (q < 0) return url
  const hashAt = url.indexOf("#", q)
  const query = url.slice(q + 1, hashAt < 0 ? undefined : hashAt)
  const hash = hashAt < 0 ? "" : url.slice(hashAt)
  const pairs = query.split("&").filter(Boolean)
  if (!pairs.some((p) => SIGNING_PARAMS.has(paramName(p)))) return url
  const kept = pairs.filter((p) => {
    const name = paramName(p)
    return !SIGNING_PARAMS.has(name) && !SIGNING_COMPANIONS.has(name)
  })
  return url.slice(0, q) + (kept.length ? `?${kept.join("&")}` : "") + hash
}
