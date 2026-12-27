/**
 * JIN-561: block-env.ts port of api/media_urls.py. The block goldens
 * (richtext_presigned.*) check full-render parity; these pin the helper's edge cases,
 * mirroring api/tests/test_presigned_media_urls.py. Every signing value is a fake placeholder.
 */
import { describe, expect, it } from "vitest"
import { isSignedQuery, rewriteBodyMediaUrls, richTextHtml, buildEnv, stripPresignedUrls } from "@/editor/block-env"

const T = "acme"
const S = "s1"
const FILE = "abcd1234-photo.png"
const SIGV2 = "AWSAccessKeyId=ASIAFAKEFAKEFAKE&Signature=c2ln%2B&x-amz-security-token=VE9LRU4&Expires=1"
const SIGV4 =
  "X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=AKIDEXAMPLE%2F20260101%2Fus-east-1%2Fs3%2Faws4_request&X-Amz-Signature=abab"
const amp = (q: string) => q.replace(/&/g, "&amp;")
const S3 = "https://9host-media.s3.amazonaws.com"

describe("stripPresignedUrls (port of media_urls.strip_presigned_urls)", () => {
  it.each([SIGV2, SIGV4, amp(SIGV2), amp(SIGV4)])("own-site signed S3 URL -> stable /media URL (%#)", (q) => {
    expect(isSignedQuery(q)).toBe(true)
    expect(stripPresignedUrls(`<img src="${S3}/${T}/${S}/${FILE}?${q}">`, T, S, "/media/")).toBe(
      `<img src="/media/${T}/${S}/${FILE}">`,
    )
  })

  it("relative /media/ URL with a signed query loses the query", () => {
    expect(stripPresignedUrls(`<img src="/media/${T}/${S}/${FILE}?${amp(SIGV4)}">`, T, S)).toBe(
      `<img src="/media/${T}/${S}/${FILE}">`,
    )
  })

  it("foreign signed URL keeps path and fragment", () => {
    expect(stripPresignedUrls(`<a href="https://o.s3.amazonaws.com/m.pdf?${amp(SIGV4)}#p2">m</a>`, T, S)).toBe(
      '<a href="https://o.s3.amazonaws.com/m.pdf#p2">m</a>',
    )
  })

  it.each([
    '<a href="https://example.com/search?q=1&amp;b=2">n</a>',
    `<img src="/media/${T}/${S}/${FILE}?v=3">`,
    "<p>Never paste X-Amz-Signature or AWSAccessKeyId values.</p>",
  ])("leaves normal URLs and prose alone (%#)", (html) => {
    expect(stripPresignedUrls(html, T, S)).toBe(html)
  })

  it("stops at entity-encoded quotes and never rewrites mid-word paths", () => {
    expect(stripPresignedUrls(`"&quot;${S3}/${T}/${S}/${FILE}?${amp(SIGV2)}&quot;`, T, S)).toBe(
      `"&quot;/media/${T}/${S}/${FILE}&quot;`,
    )
    expect(stripPresignedUrls(`foo/${T}/${S}/${FILE}?${SIGV2}`, T, S)).toBe(`foo/${T}/${S}/${FILE}`)
  })

  it("rewriteBodyMediaUrls keeps a non-signed own-site query, as before", () => {
    expect(rewriteBodyMediaUrls(`<img src="${S3}/${T}/${S}/b.png?sig=1">`, T, S, "/media/")).toBe(
      `<img src="/media/${T}/${S}/b.png?sig=1">`,
    )
  })

  it("maps the stored /media/ form onto an absolute media base, once", () => {
    const cdn = "https://cdn.example/media/"
    const body =
      `<img src="/media/${T}/${S}/${FILE}"><img src="/media/${T}/${S}/b.png?${amp(SIGV4)}">` +
      `<img src="https://cdn.example/media/${T}/${S}/d.png"><a href="/media/other/site/x.png">o</a>`
    expect(rewriteBodyMediaUrls(body, T, S, cdn)).toBe(
      `<img src="https://cdn.example/media/${T}/${S}/${FILE}"><img src="https://cdn.example/media/${T}/${S}/b.png">` +
        `<img src="https://cdn.example/media/${T}/${S}/d.png"><a href="/media/other/site/x.png">o</a>`,
    )
    const plain = `<img src="/media/${T}/${S}/${FILE}">`
    expect(rewriteBodyMediaUrls(plain, T, S, "/media/")).toBe(plain)
  })

  it("legacy rich text without a site still strips (legacy_content_html)", () => {
    const env = buildEnv({ tenantSlug: "", siteId: "", mediaBase: "/media/" })
    expect(richTextHtml(`<img src="${S3}/${T}/${S}/${FILE}?${amp(SIGV2)}">`, true, env)).not.toMatch(/Signature|AWSAccessKeyId/)
  })
})
