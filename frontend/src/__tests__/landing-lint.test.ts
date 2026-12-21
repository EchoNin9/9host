/**
 * JIN-167: lint every static page in landing/ (glob, so a new page is covered the day it lands).
 *
 * The landing site ships under a CSP of script-src 'none' with no third-party origins. `develop`
 * deploys landing/ to preview.echo9.net and `main` to echo9.net (T-33), so a page that merges here
 * is public on preview at once and on the apex at the next release. This guards the things a hand-edited page can
 * get wrong: inline script/style, event handlers, mailto:/tel: links, assets from another origin,
 * internal links to files that don't exist, and unfilled `[[…]]` placeholders.
 *
 * The placeholder check fails while the legal pages still hold the draft text: that is intended,
 * and is a second merge guard on top of the owner's approval.
 */
import fs from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

const LANDING = path.resolve(__dirname, "../../../landing")
const PAGES = fs.readdirSync(LANDING).filter((f) => f.endsWith(".html")).sort()
const STYLESHEETS = fs.readdirSync(LANDING).filter((f) => f.endsWith(".css")).sort()
const read = (f: string) => fs.readFileSync(path.join(LANDING, f), "utf8")

/** Hosts that serve landing/ itself, so absolute links to them must also resolve to a file. */
const OWN_HOSTS = new Set(["echo9.net", "www.echo9.net"])

/** Opening tags with their attributes, comments removed. */
function tags(html: string): { name: string; attrs: Map<string, string>; raw: string }[] {
  const out: { name: string; attrs: Map<string, string>; raw: string }[] = []
  const src = html.replace(/<!--[\s\S]*?-->/g, "")
  for (const m of src.matchAll(/<([a-zA-Z][a-zA-Z0-9-]*)(\s[^>]*)?>/g)) {
    const attrs = new Map<string, string>()
    for (const a of (m[2] ?? "").matchAll(/([^\s=/>"']+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g)) {
      attrs.set(a[1].toLowerCase(), a[2] ?? a[3] ?? a[4] ?? "")
    }
    out.push({ name: m[1].toLowerCase(), attrs, raw: m[0] })
  }
  return out
}

/** Relative or root-relative (same origin), not protocol-relative and not schemed. */
const isSameOrigin = (url: string) => !/^[a-z][a-z0-9+.-]*:/i.test(url) && !url.startsWith("//")

const srcsetUrls = (v: string) =>
  v.split(",").map((s) => s.trim().split(/\s+/)[0]).filter(Boolean)

/** The landing/ file a same-origin URL path points at, or null for a pure fragment. */
function targetFile(urlPath: string, fromPage: string): string | null {
  const bare = urlPath.split("#")[0].split("?")[0]
  if (bare === "") return null
  const abs = bare.startsWith("/") ? bare : path.posix.join("/", path.posix.dirname(fromPage), bare)
  const rel = abs.endsWith("/") ? `${abs}index.html` : abs
  return decodeURIComponent(rel.slice(1))
}

function resolves(file: string): boolean {
  const p = path.join(LANDING, file)
  if (!p.startsWith(LANDING + path.sep)) return false
  if (fs.existsSync(p) && fs.statSync(p).isFile()) return true
  return fs.existsSync(path.join(p, "index.html"))
}

/** Every `[[` in a page, with a little context: any token, closed or not, not only `[[DATE]]`. */
const placeholders = (html: string) => [...html.matchAll(/\[\[[^[]{0,30}/g)].map((m) => m[0])

describe("placeholder guard (JIN-167)", () => {
  it("catches any [[…]] token, not only [[DATE]]", () => {
    expect(placeholders("<p>Last updated: [[DATE]]</p>")).toHaveLength(1)
    expect(placeholders("<p>[[COMPANY]] and [[ADDRESS]]</p>")).toHaveLength(2)
    expect(placeholders("<p>[[unclosed</p>")).toHaveLength(1)
    expect(placeholders("<p>a [b] c</p>")).toEqual([])
  })
})

describe("landing/*.html lint (JIN-167)", () => {
  it("finds the five landing pages", () => {
    for (const f of ["index.html", "features.html", "404.html", "privacy.html", "terms.html"]) {
      expect(PAGES).toContain(f)
    }
  })

  describe.each(PAGES)("%s", (page) => {
    const html = read(page)
    const all = tags(html)

    it("has no <script>, <style>, inline style or on* event handler", () => {
      expect(html).not.toMatch(/<script/i)
      expect(html).not.toMatch(/<style/i)
      const bad = all.flatMap((t) =>
        [...t.attrs.keys()].filter((k) => k === "style" || /^on[a-z]+$/.test(k)).map((k) => `<${t.name} ${k}=…>`)
      )
      expect(bad).toEqual([])
    })

    it("has no mailto: or tel: links", () => {
      expect(html).not.toMatch(/\bmailto:/i)
      expect(html).not.toMatch(/\btel:/i)
    })

    it("loads stylesheets, images, sources and fonts from its own origin only", () => {
      const urls: string[] = []
      for (const t of all) {
        if (t.name === "link") {
          const rel = (t.attrs.get("rel") ?? "").toLowerCase().split(/\s+/)
          const as = (t.attrs.get("as") ?? "").toLowerCase()
          if (rel.includes("stylesheet") || rel.includes("preload") || rel.includes("modulepreload") || as === "font" || rel.includes("icon")) {
            urls.push(t.attrs.get("href") ?? "")
          }
        }
        if (t.name === "img" || t.name === "source") {
          if (t.attrs.has("src")) urls.push(t.attrs.get("src")!)
          if (t.attrs.has("srcset")) urls.push(...srcsetUrls(t.attrs.get("srcset")!))
        }
      }
      expect(urls.length).toBeGreaterThan(0)
      expect(urls.filter((u) => !isSameOrigin(u))).toEqual([])
    })

    it("links only to landing files that exist (fragments allowed)", () => {
      const missing: string[] = []
      for (const t of all) {
        if (!t.attrs.has("href")) continue
        const href = t.attrs.get("href")!
        let file: string | null
        if (isSameOrigin(href)) {
          file = targetFile(href, page)
        } else {
          let u: URL
          try {
            u = new URL(href)
          } catch {
            missing.push(href)
            continue
          }
          if (!OWN_HOSTS.has(u.hostname)) continue
          file = targetFile(u.pathname, page)
        }
        if (file !== null && !resolves(file)) missing.push(href)
      }
      expect(missing).toEqual([])
    })

    it("has no unfilled [[…]] placeholder", () => {
      expect(placeholders(html)).toEqual([])
    })

    it("links to Privacy and Terms in the footer-base line", () => {
      const base = html.match(/<div class="wrap footer-base">([\s\S]*?)<\/div>/)
      expect(base).not.toBeNull()
      expect(base![1]).toMatch(/<a href="\/privacy\.html"( aria-current="page")?>Privacy<\/a>/)
      expect(base![1]).toMatch(/<a href="\/terms\.html"( aria-current="page")?>Terms<\/a>/)
    })
  })

  describe.each(STYLESHEETS)("%s", (sheet) => {
    it("loads fonts and images from its own origin only", () => {
      const css = read(sheet)
      const urls = [...css.matchAll(/url\(\s*["']?([^"')]+)["']?\s*\)/g)].map((m) => m[1])
      expect(urls.filter((u) => !u.startsWith("data:") && !isSameOrigin(u))).toEqual([])
      expect(css).not.toMatch(/@import/i)
    })
  })
})

/** content of `<meta property|name="key">`, or null. */
function meta(html: string, key: string): string | null {
  const t = tags(html).find((t) => t.name === "meta" && (t.attrs.get("property") === key || t.attrs.get("name") === key))
  return t ? (t.attrs.get("content") ?? "") : null
}

/** Width and height from a PNG's IHDR chunk, or null if the bytes are not a PNG. */
function pngSize(buf: Buffer): { width: number; height: number } | null {
  const sig = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
  if (buf.length < 24 || !buf.subarray(0, 8).equals(sig) || buf.toString("latin1", 12, 16) !== "IHDR") return null
  return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) }
}

describe("share card (JIN-225, JIN-372 M3)", () => {
  const OG_MAX_BYTES = 208 * 1024

  it("pngSize reads IHDR and rejects non-PNG bytes", () => {
    const ihdr = Buffer.alloc(24)
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]).copy(ihdr)
    ihdr.write("IHDR", 12, "latin1")
    ihdr.writeUInt32BE(1200, 16)
    ihdr.writeUInt32BE(630, 20)
    expect(pngSize(ihdr)).toEqual({ width: 1200, height: 630 })
    expect(pngSize(Buffer.from("RIFF0000WEBPVP8 0000000000"))).toBeNull()
  })

  describe.each(["index.html", "features.html"])("%s", (page) => {
    const html = read(page)
    const og = meta(html, "og:image")

    it("og:image is a ≤ 208 KB 1200×630 PNG under landing/", () => {
      expect(og).toMatch(/^https:\/\/echo9\.net\/[^?#]+\.png$/)
      const file = og!.replace(/^https:\/\/echo9\.net\//, "")
      expect(resolves(file)).toBe(true)
      const buf = fs.readFileSync(path.join(LANDING, file))
      expect(pngSize(buf)).toEqual({ width: 1200, height: 630 })
      expect(buf.length).toBeLessThanOrEqual(OG_MAX_BYTES)
      expect(meta(html, "og:image:width")).toBe("1200")
      expect(meta(html, "og:image:height")).toBe("630")
    })

    it("twitter:image matches og:image, and both alts match and are non-empty", () => {
      expect(meta(html, "twitter:image")).toBe(og)
      const alt = meta(html, "og:image:alt")
      expect(alt?.trim()).toBeTruthy()
      expect(meta(html, "twitter:image:alt")).toBe(alt)
    })
  })
})

describe("legal pages: document basics (JIN-167)", () => {
  it.each([
    ["privacy.html", "Privacy Policy"],
    ["terms.html", "Terms of Service"],
  ])("%s has lang, title, description, canonical and one h1", (page, heading) => {
    const html = read(page)
    expect(html).toMatch(/<html lang="en">/)
    expect(html).toMatch(new RegExp(`<title>${heading} · 9host by Echo9</title>`))
    expect(html).toMatch(/<meta name="description" content="[^"]{40,}">/)
    expect(html).toContain(`<link rel="canonical" href="https://echo9.net/${page}">`)
    const h1s = [...html.matchAll(/<h1[\s>][\s\S]*?<\/h1>/g)].map((m) => m[0].replace(/<[^>]+>/g, ""))
    expect(h1s).toEqual([heading])
    expect(html).toContain('<link rel="stylesheet" href="/site-v2.css">')
    expect(html).toContain('<header class="site-header">')
    expect(html).toContain('<footer class="site-footer">')
  })
})
