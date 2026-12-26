/**
 * JIN-167: lint every static page in landing/ (glob, so a new page is covered the day it lands).
 *
 * The landing site ships under a CSP of script-src 'none' with no third-party origins. `develop`
 * deploys landing/ to preview.echo9.net and `main` to echo9.net (T-33), so a page that merges here
 * is public on preview at once and on the apex at the next release. This guards the things a hand-edited page can
 * get wrong: inline script/style (only JSON-LD data blocks are allowed, JIN-382), event handlers, mailto:/tel: links, assets from another origin,
 * internal links to files that don't exist, and unfilled `[[…]]` placeholders.
 *
 * The placeholder check fails while the legal pages still hold the draft text: that is intended,
 * and is a second merge guard on top of the owner's approval.
 */
import crypto from "node:crypto"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import { describe, expect, it } from "vitest"

const LANDING = path.resolve(__dirname, "../../../landing")

/**
 * Every file under `root` with extension `ext`, as posix paths relative to `root`, recursively
 * (JIN-399, gap review JIN-397 M4): a page in a subdirectory gets the same lint as a top-level one.
 */
export function landingFiles(root: string, ext: string): string[] {
  const walk = (rel: string): string[] =>
    fs.readdirSync(path.join(root, rel), { withFileTypes: true }).flatMap((e) => {
      const r = rel ? `${rel}/${e.name}` : e.name
      if (e.isDirectory()) return walk(r)
      return e.isFile() && e.name.endsWith(ext) ? [r] : []
    })
  return walk("").sort()
}

const PAGES = landingFiles(LANDING, ".html")
const STYLESHEETS = landingFiles(LANDING, ".css")
const read = (f: string) => fs.readFileSync(path.join(LANDING, f), "utf8")

/** The one script form landing pages may carry: a JSON-LD data block, which never executes. */
const JSON_LD_OPEN = '<script type="application/ld+json">'

/**
 * Problems with the `<script` elements in a page (JIN-382). The only allowed form is exactly
 * `<script type="application/ld+json">` (no other attributes) whose body parses as JSON and holds
 * no `<` at all, so no `<!--`, `<script` or `</script` that could end the block early or start another.
 */
export function scriptProblems(html: string): string[] {
  const problems: string[] = []
  const lower = html.toLowerCase()
  let i = lower.indexOf("<script")
  while (i !== -1) {
    if (!html.startsWith(JSON_LD_OPEN, i)) {
      problems.push(`disallowed tag: ${html.slice(i, i + 60)}`)
      i = lower.indexOf("<script", i + 7)
      continue
    }
    const bodyStart = i + JSON_LD_OPEN.length
    const end = lower.indexOf("</script>", bodyStart)
    if (end === -1) {
      problems.push("unterminated JSON-LD block")
      break
    }
    const body = html.slice(bodyStart, end)
    // No "<" at all: covers <!--, <script and </script in one rule (escape as \u003c if ever needed).
    if (body.includes("<")) problems.push("< inside a JSON-LD block")
    try {
      JSON.parse(body)
    } catch {
      problems.push("JSON-LD block does not parse as JSON")
    }
    i = lower.indexOf("<script", end + 9)
  }
  return problems
}

/** Parsed JSON-LD blocks of a page (call scriptProblems first). */
export function jsonLd(html: string): unknown[] {
  const out: unknown[] = []
  let i = html.indexOf(JSON_LD_OPEN)
  while (i !== -1) {
    const start = i + JSON_LD_OPEN.length
    const end = html.indexOf("</script>", start)
    out.push(JSON.parse(html.slice(start, end)))
    i = html.indexOf(JSON_LD_OPEN, end)
  }
  return out
}

/** jsonLd() for describe bodies: an invalid block yields [] so the per-test checks report it, not a collection crash. */
const jsonLdOrEmpty = (html: string): unknown[] => {
  try {
    return jsonLd(html)
  } catch {
    return []
  }
}

/** Visible text of an HTML fragment: tags stripped, the entities landing/ uses decoded, whitespace collapsed. */
export function visibleText(fragment: string): string {
  const named: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", rsquo: "’", lsquo: "‘", ldquo: "“", rdquo: "”", mdash: "—", ndash: "–", hellip: "…" }
  return fragment
    .replace(/<[^>]+>/g, "")
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(Number(d)))
    .replace(/&([a-z]+);/gi, (m, n) => named[n.toLowerCase()] ?? m)
    .replace(/[ \t\r\n]+/g, " ")
    .trim()
}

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
  // Only the root maps to index.html: the landing distribution has no directory-index rewrite
  // (default_root_object covers "/" only), so "/dir/" would 404 in prod (JIN-397 M4).
  const rel = abs === "/" ? "/index.html" : abs
  return decodeURIComponent(rel.slice(1))
}

function resolves(file: string): boolean {
  const p = path.join(LANDING, file)
  if (!p.startsWith(LANDING + path.sep)) return false
  return fs.existsSync(p) && fs.statSync(p).isFile()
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
  it("finds the landing pages, including the wave A intent pages and the wave B consulting page", () => {
    // A contains-list, not a count: a deleted page fails here (JIN-419 S5).
    for (const f of ["index.html", "features.html", "404.html", "privacy.html", "terms.html", "website-builder.html", "custom-domain.html", "musician-website.html", "consulting.html"]) {
      expect(PAGES).toContain(f)
    }
  })

  describe.each(PAGES)("%s", (page) => {
    const html = read(page)
    const all = tags(html)

    it("has no <script> other than JSON-LD, no <style>, inline style or on* event handler", () => {
      expect(scriptProblems(html)).toEqual([])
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
          if (t.attrs.has("imagesrcset")) urls.push(...srcsetUrls(t.attrs.get("imagesrcset")!))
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

  describe.each(["index.html", "features.html", "consulting.html"])("%s", (page) => {
    const html = fs.existsSync(path.join(LANDING, page)) ? read(page) : ""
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

// --- JIN-399 (batch 3a): recursive globs, crawl files, JSON-LD, performance markup ----------------

describe("landingFiles walks subdirectories (JIN-397 M4)", () => {
  it("returns nested pages as posix paths relative to the root", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "landing-walk-"))
    try {
      fs.mkdirSync(path.join(dir, "ai", "deep"), { recursive: true })
      for (const f of ["index.html", "a.css", "ai/index.html", "ai/deep/x.html", "ai/notes.txt"]) {
        fs.writeFileSync(path.join(dir, f), "")
      }
      expect(landingFiles(dir, ".html")).toEqual(["ai/deep/x.html", "ai/index.html", "index.html"])
      expect(landingFiles(dir, ".css")).toEqual(["a.css"])
    } finally {
      fs.rmSync(dir, { recursive: true, force: true })
    }
  })

  it("the real landing/ glob still finds the top-level pages", () => {
    expect(PAGES).toEqual(expect.arrayContaining(["index.html", "features.html", "404.html"]))
  })

  it("only / maps to index.html: a directory link would 404 without an index rewrite", () => {
    expect(targetFile("/", "index.html")).toBe("index.html")
    expect(targetFile("/img/", "index.html")).toBe("img/")
    expect(resolves("img/")).toBe(false)
  })
})

describe("scriptProblems: only JSON-LD data blocks (JIN-382, JIN-397 M2)", () => {
  const ok = `${JSON_LD_OPEN}{"@context":"https://schema.org"}</script>`

  it("accepts a well-formed JSON-LD block and a page with no script", () => {
    expect(scriptProblems(`<head>${ok}</head>`)).toEqual([])
    expect(scriptProblems("<p>no scripts</p>")).toEqual([])
  })

  it.each([
    ["a bare <script>", "<script>alert(1)</script>"],
    ["a module script", '<script type="module" src="/x.js"></script>'],
    ["a src on the JSON-LD tag", '<script type="application/ld+json" src="/x.json"></script>'],
    ["an extra attribute", '<script type="application/ld+json" nonce="x">{}</script>'],
    ["single-quoted type", "<script type='application/ld+json'>{}</script>"],
    ["upper-case SCRIPT", "<SCRIPT>alert(1)</SCRIPT>"],
    ["a script after a valid block", `${ok}<script>alert(1)</script>`],
    ["invalid JSON", `${JSON_LD_OPEN}{not json}</script>`],
    ["<!-- in the body", `${JSON_LD_OPEN}{"a":"<!--"}</script>`],
    ["a nested <script in the body", `${JSON_LD_OPEN}{"a":"<script>"}</script>`],
    ["a </SCRIPT in the body", `${JSON_LD_OPEN}{"a":"</SCRIPT "}</script>`],
    ["any < in the body", `${JSON_LD_OPEN}{"a":"1 < 2"}</script>`],
    ["an unterminated block", `${JSON_LD_OPEN}{}`],
  ])("rejects %s", (_, html) => {
    expect(scriptProblems(html).length).toBeGreaterThan(0)
  })
})

describe("visibleText", () => {
  it("strips tags, decodes entities and collapses whitespace", () => {
    expect(visibleText("  <p>Fonts &amp; <em>colours</em>,\n   visitors&#8217; &rsquo;</p> ")).toBe("Fonts & colours, visitors’ ’")
  })
})

describe("crawl files (JIN-379 part 1)", () => {
  const robots = read("robots.txt")
  const sitemap = read("sitemap.xml")
  const locs = [...sitemap.matchAll(/<loc>([^<]*)<\/loc>/g)].map((m) => m[1])

  it("robots.txt allows everything, disallows nothing, and points at the apex sitemap only", () => {
    const lines = robots.split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#"))
    expect(lines).toEqual(["User-agent: *", "Allow: /", "Sitemap: https://echo9.net/sitemap.xml"])
    expect(robots).not.toMatch(/^\s*Disallow:\s*\S/im)
  })

  it("sitemap.xml is a urlset in the sitemaps.org 0.9 namespace", () => {
    expect(sitemap.startsWith('<?xml version="1.0" encoding="UTF-8"?>')).toBe(true)
    expect(sitemap).toContain('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">')
    expect(sitemap.trim().endsWith("</urlset>")).toBe(true)
    expect([...sitemap.matchAll(/<url>\s*<loc>[^<]+<\/loc>\s*<\/url>/g)]).toHaveLength(locs.length)
    expect(new Set(locs).size).toBe(locs.length)
  })

  it("every sitemap URL is on https://echo9.net/ and resolves to a landing file", () => {
    for (const loc of locs) {
      expect(loc).toMatch(/^https:\/\/echo9\.net\//)
      expect(resolves(targetFile(new URL(loc).pathname, "index.html")!), loc).toBe(true)
    }
  })

  it("lists exactly the canonical URL of every indexable page (none of the noindex ones)", () => {
    const expected = PAGES.filter((p) => !/<meta name="robots" content="[^"]*noindex/i.test(read(p))).map((p) => {
      const canonical = read(p).match(/<link rel="canonical" href="([^"]+)">/)
      expect(canonical, `${p} has a canonical`).not.toBeNull()
      return canonical![1]
    })
    expect([...locs].sort()).toEqual(expected.sort())
    expect(locs).not.toContain("https://echo9.net/404.html")
    expect(locs).toEqual(expect.arrayContaining(["https://echo9.net/", "https://echo9.net/features.html"]))
  })
})

type Node = Record<string, unknown>

/** Pages allowed to carry JSON-LD, one block each (JIN-397 review of JIN-399, M4). */
const JSON_LD_PAGES = ["index.html"]
const GRAPH_TYPES = ["Organization", "WebSite", "SoftwareApplication", "FAQPage"]
const NESTED_TYPES = ["Question", "Answer"]
/** The only off-site URLs structured data may carry: owner-supplied profiles (JIN-382, JIN-402). */
// JIN-403: the owner removed the personal GitHub profile site-wide (JIN-438, "no personal names anywhere").
const SAME_AS = ["https://github.com/EchoNin9"]
/** Commercial claims nobody has supplied: never in structured data, at any depth (JIN-382). */
const FORBIDDEN_KEYS = ["offers", "aggregateRating", "review", "price", "priceCurrency", "award"]

function walkJson(v: unknown, visit: (key: string, value: unknown, node: Node) => void) {
  if (Array.isArray(v)) v.forEach((x) => walkJson(x, visit))
  else if (v && typeof v === "object") {
    for (const [k, x] of Object.entries(v as Node)) {
      visit(k, x, v as Node)
      walkJson(x, visit)
    }
  }
}

describe("JSON-LD on landing pages (JIN-382)", () => {
  it.each(PAGES)("%s carries JSON-LD only if listed, and then exactly one block", (page) => {
    expect(scriptProblems(read(page))).toEqual([])
    expect(jsonLd(read(page))).toHaveLength(JSON_LD_PAGES.includes(page) ? 1 : 0)
  })

  describe.each(JSON_LD_PAGES)("%s", (page) => {
    const html = read(page)
    const [block = {}] = jsonLdOrEmpty(html) as Node[]
    const graph = (block["@graph"] ?? []) as Node[]
    const canonical = html.match(/<link rel="canonical" href="([^"]+)">/)![1]

    it("is an object with the schema.org @context and an @graph of allowed types only", () => {
      expect(typeof block === "object" && block !== null && !Array.isArray(block)).toBe(true)
      expect(Object.keys(block).sort()).toEqual(["@context", "@graph"])
      expect(block["@context"]).toBe("https://schema.org")
      expect(Array.isArray(graph) && graph.length > 0).toBe(true)
      for (const n of graph) expect(GRAPH_TYPES).toContain(n["@type"])
      walkJson(graph.map((n) => Object.fromEntries(Object.entries(n).filter(([k]) => k !== "@type"))), (k, v) => {
        if (k === "@type") expect(NESTED_TYPES).toContain(v)
      })
    })

    it("has no offers, ratings, reviews or prices at any depth", () => {
      const found: string[] = []
      walkJson(block, (k) => {
        if (FORBIDDEN_KEYS.includes(k)) found.push(k)
      })
      expect(found).toEqual([])
    })

    it("every url is the page canonical; every echo9.net URL resolves; other URLs are only the owner-supplied sameAs", () => {
      walkJson(block, (k, v) => {
        if (k === "url") expect(v).toBe(canonical)
      })
      const urls = JSON.stringify(block).match(/https?:\/\/[^"]+/g) ?? []
      for (const u of urls.filter((u) => u.startsWith("https://echo9.net/"))) {
        expect(resolves(targetFile(new URL(u).pathname, page)!), u).toBe(true)
      }
      expect(urls.filter((u) => !u.startsWith("https://echo9.net/") && u !== "https://schema.org" && !SAME_AS.includes(u))).toEqual([])
    })
  })
})

describe("home page JSON-LD content (JIN-382)", () => {
  const html = read("index.html")
  const graph = (((jsonLdOrEmpty(html)[0] ?? {}) as Node)["@graph"] ?? []) as Node[]
  const one = (t: string) => {
    const nodes = graph.filter((n) => n["@type"] === t)
    expect(nodes, t).toHaveLength(1)
    return nodes[0]
  }

  it("has one of each: Organization, WebSite, SoftwareApplication, FAQPage", () => {
    expect(graph.map((n) => n["@type"]).sort()).toEqual([...GRAPH_TYPES].sort())
  })

  it("Organization: visible names, sameAs only the owner-supplied GitHub profiles, no logo until the owner supplies one", () => {
    expect(one("Organization")).toEqual({
      "@type": "Organization",
      "@id": "https://echo9.net/#organization",
      name: "Echo9",
      legalName: "Echo9 Solutions",
      url: "https://echo9.net/",
      // JIN-403: the owner removed the personal profile added in JIN-402 (JIN-438: no personal names on the site).
      sameAs: ["https://github.com/EchoNin9"],
    })
    expect(html).toMatch(/<h2 id="f-echo9">Echo9<\/h2>/)
    expect(read("privacy.html")).toContain("Echo9 Solutions")
  })

  it("WebSite: name and alternate names are the brand strings already on the page", () => {
    const site = one("WebSite")
    expect(site).toEqual({
      "@type": "WebSite",
      "@id": "https://echo9.net/#website",
      name: "Echo9",
      alternateName: ["Echo9 · 9host", "9host by Echo9"],
      url: "https://echo9.net/",
      publisher: { "@id": "https://echo9.net/#organization" },
    })
    expect(meta(html, "og:site_name")).toBe("Echo9 · 9host")
    expect(html).toContain("<title>9host by Echo9 · ")
  })

  it("SoftwareApplication: pinned exactly; description is the meta description, verbatim", () => {
    expect(one("SoftwareApplication")).toEqual({
      "@type": "SoftwareApplication",
      name: "9host",
      url: "https://echo9.net/",
      applicationCategory: "DesignApplication",
      description: visibleText(meta(html, "description") ?? ""),
      publisher: { "@id": "https://echo9.net/#organization" },
    })
  })

  it("FAQPage carries only @type, @id and mainEntity", () => {
    expect(Object.keys(one("FAQPage")).sort()).toEqual(["@id", "@type", "mainEntity"])
  })

  it("FAQPage questions and answers equal the visible FAQ, in order", () => {
    const list = html.match(/<div class="faq-list">([\s\S]*?)\n {8}<\/div>/)
    expect(list).not.toBeNull()
    const items = [...list![1].matchAll(/<details\b[^>]*>([\s\S]*?)<\/details>/g)].map((m) => m[1])
    expect(items.length).toBeGreaterThanOrEqual(8)
    const visible = items.map((inner) => {
      // One <summary> and one <p> per item; a multi-paragraph answer must be a deliberate change here.
      const m = inner.match(/^\s*<summary>([\s\S]*?)<\/summary>\s*<p>([\s\S]*?)<\/p>\s*$/)
      expect(m, inner.slice(0, 80)).not.toBeNull()
      expect(m![2], "one paragraph per answer").not.toMatch(/<\/?p\b/)
      return { "@type": "Question", name: visibleText(m![1]), acceptedAnswer: { "@type": "Answer", text: visibleText(m![2]) } }
    })
    expect(one("FAQPage").mainEntity).toEqual(visible)
  })
})

/**
 * The exact logical complement of a single media feature, for the preload of a <picture>'s fallback
 * <img>. Not "(min-width: N.01px)": Chromium compares lengths with a 1/64 px tolerance, so at N px
 * both preloads would match and download (JIN-408 M1). Anything unrecognised is "unsupported", so
 * an unscoped fallback preload fails instead of meaning "no media needed".
 */
const complement = (media: string) => (/^\([^()]+\)$/.test(media) ? `not all and ${media}` : "unsupported")

/** Font URL (root-relative) → unicode-range of the @font-face in a landing stylesheet that uses it. */
const fontFaceUrls = new Map<string, string>(
  STYLESHEETS.flatMap((sheet) =>
    [...read(sheet).matchAll(/@font-face\s*{[^}]*}/g)].flatMap((f) => {
      const range = f[0].match(/unicode-range:\s*([^;]+);/)?.[1] ?? ""
      return [...f[0].matchAll(/url\(\s*["']?([^"')]+)["']?\s*\)/g)].map(
        (u): [string, string] => [`/${path.posix.normalize(path.posix.join(path.posix.dirname(sheet), u[1]))}`, range]
      )
    })
  )
)

describe("performance markup (JIN-387)", () => {
  describe.each(PAGES)("%s", (page) => {
    const html = read(page)
    const all = tags(html)
    const preloads = all.filter((t) => t.name === "link" && (t.attrs.get("rel") ?? "").split(/\s+/).includes("preload"))

    it("every <img> has numeric width and height", () => {
      const bad = all.filter((t) => t.name === "img" && !(/^\d+$/.test(t.attrs.get("width") ?? "") && /^\d+$/.test(t.attrs.get("height") ?? "")))
      expect(bad.map((t) => t.raw.slice(0, 80))).toEqual([])
    })

    it("font preloads are crossorigin woff2 that an @font-face actually uses", () => {
      for (const t of preloads.filter((t) => t.attrs.get("as") === "font")) {
        const href = t.attrs.get("href") ?? ""
        expect(href.startsWith("/fonts/"), href).toBe(true)
        // Anonymous CORS, as @font-face fetches use; anything else (use-credentials) downloads twice.
        expect(t.attrs.has("crossorigin"), `${href} needs crossorigin`).toBe(true)
        expect(["", "anonymous"]).toContain(t.attrs.get("crossorigin"))
        expect(t.attrs.get("type")).toBe("font/woff2")
        expect(fontFaceUrls.has(href), `${href} is used by an @font-face`).toBe(true)
        // Only the basic-latin subset is worth preloading; latin-ext loads on demand via unicode-range.
        expect(fontFaceUrls.get(href), `${href} is the latin subset`).toMatch(/U\+0000-00FF/)
      }
    })

    it("every image preload mirrors an eager <img>/<source>: same srcset, sizes and media", () => {
      for (const t of preloads) expect(["font", "image"]).toContain(t.attrs.get("as"))
      // Walk <picture>s so a fallback <img> knows its sources' media.
      const media: { el: (typeof all)[number]; media: string | null; img: (typeof all)[number] }[] = []
      for (const pic of html.matchAll(/<picture>([\s\S]*?)<\/picture>/g)) {
        const inner = tags(pic[1])
        const img = inner.find((x) => x.name === "img")!
        const sources = inner.filter((x) => x.name === "source")
        for (const s of sources) media.push({ el: s, media: s.attrs.get("media") ?? null, img })
        const comp = sources.length === 1 ? complement(sources[0].attrs.get("media") ?? "") : sources.length === 0 ? null : "unsupported"
        media.push({ el: img, media: comp, img })
      }
      for (const img of all.filter((x) => x.name === "img")) {
        if (!media.some((m) => m.el.raw === img.raw)) media.push({ el: img, media: null, img })
      }
      for (const pre of preloads.filter((t) => t.attrs.get("as") === "image")) {
        const srcset = pre.attrs.get("imagesrcset")
        expect(srcset, "image preloads use imagesrcset").toBeTruthy()
        expect(pre.attrs.has("href"), "no href: old Safari would fetch it instead of the srcset pick").toBe(false)
        const matches = media.filter((m) => m.el.attrs.get("srcset") === srcset && m.el.attrs.get("sizes") === pre.attrs.get("imagesizes"))
        // The home marquee repeats its cards (aria-hidden copies), so one preload can serve several
        // identical <img>s; they must agree on media, and the one that matters must be eager.
        expect(matches.length, srcset).toBeGreaterThan(0)
        expect([...new Set(matches.map((m) => m.media))]).toEqual([pre.attrs.get("media") ?? null])
        expect(matches.some((m) => m.img.attrs.get("loading") !== "lazy"), "a preloaded image is not lazy").toBe(true)
        for (const u of srcsetUrls(srcset!)) expect(resolves(targetFile(u, page)!), u).toBe(true)
      }
    })

    it("heading levels never skip (h1 → h3 without an h2)", () => {
      const levels = [...html.replace(/<!--[\s\S]*?-->/g, "").matchAll(/<h([1-6])[\s>]/g)].map((m) => Number(m[1]))
      const skips = levels.flatMap((l, i) => (i > 0 && l > levels[i - 1] + 1 ? [`h${levels[i - 1]} → h${l}`] : []))
      expect(skips).toEqual([])
      expect(levels.filter((l) => l === 1)).toHaveLength(1)
    })
  })

  it("complement() is the exact logical complement, with no gap or overlap", () => {
    expect(complement("(max-width: 640px)")).toBe("not all and (max-width: 640px)")
    expect(complement("")).toBe("unsupported")
    expect(complement("(min-width: 1px) and (max-width: 2px)")).toBe("unsupported")
  })

  it("the LCP images are high priority and eager: home showcase card 1, features editor screenshot", () => {
    for (const [page, src] of [["index.html", "/img/template-personal-tech-560.webp"], ["features.html", "/img/editor-blocks-1600.webp"]]) {
      const imgs = tags(read(page)).filter((t) => t.name === "img" && t.attrs.get("fetchpriority") === "high")
      expect(imgs.map((t) => t.attrs.get("src"))).toEqual([src])
      expect(imgs[0].attrs.has("loading")).toBe(false)
    }
    // JIN-408 M2 decision: home font preloads only where the h1 is the LCP element and the font swap
    // shifted it (desktop, >= 867 px, the showcase's large layout). On mobile the LCP is the showcase
    // image, and early fonts slowed it ~0.26 s under throttling for a 0.045 CLS gain.
    const homeFonts = tags(read("index.html")).filter((t) => t.name === "link" && t.attrs.get("as") === "font")
    expect(homeFonts.map((t) => t.attrs.get("media"))).toEqual(["(min-width: 867px)", "(min-width: 867px)"])
    const pre = (page: string) => tags(read(page)).filter((t) => t.name === "link" && t.attrs.get("as") === "image")
    expect(pre("index.html")).toHaveLength(1)
    expect(pre("features.html")).toHaveLength(2)
  })
})

// --- JIN-402 (batch 5 wave A): on-page keywords, intent pages, nav and copy guards ---------------
// Plan rev 2 on JIN-402, adopting Aurelius's gap review JIN-420 (M1–M7).

/** read() that yields "" for a page not written yet, so collection works and the test reports it. */
const readOr = (f: string) => (fs.existsSync(path.join(LANDING, f)) ? read(f) : "")
/** Pages without a robots noindex: the ones the sitemap lists. */
const INDEXABLE = PAGES.filter((p) => !/<meta name="robots" content="[^"]*noindex/i.test(readOr(p)))
/** Marketing pages: og tags mirror title and description. Legal pages keep their own og copy. */
/** JIN-385: the template gallery and one page per template, [demo slug, page, template name]. */
const TEMPLATE_PAGES: [slug: string, page: string, name: string][] = [
  ["personal-tech", "personal-website-template.html", "Personal & Tech"],
  ["personal-resume", "resume-website-template.html", "Résumé"],
  ["musician-band", "music-website-template.html", "Musician & Band"],
  ["professional-services", "professional-services-website-template.html", "Professional Services"],
  ["business-generic", "small-business-website-template.html", "Business"],
  ["cafe-restaurant", "restaurant-website-template.html", "Café & Restaurant"],
  ["writer-journal", "writer-website-template.html", "Writer & Journal"],
  ["boutique-studio", "agency-website-template.html", "Boutique Studio & Agency"],
  ["creative-portfolio", "portfolio-website-template.html", "Creative Portfolio"],
  ["saas-product", "saas-website-template.html", "SaaS & Product Launch"],
]
const MARKETING = [
  "index.html", "features.html", "website-builder.html", "custom-domain.html", "musician-website.html",
  "templates.html", ...TEMPLATE_PAGES.map(([, p]) => p),
]
/** The JIN-384 intent pages of wave A. */
const INTENT = ["website-builder.html", "custom-domain.html", "musician-website.html"]

const decode = (s: string) => visibleText(s)
/** Entities decoded and whitespace collapsed, tags and attributes kept: for phrase scans across the whole source. */
const html_decode = (s: string) =>
  s
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(Number(d)))
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/[\s\u00a0]+/g, " ")
const titleOf = (html: string) => decode(html.match(/<title>([\s\S]*?)<\/title>/)?.[1] ?? "")
const canonicalOf = (html: string) => html.match(/<link rel="canonical" href="([^"]+)">/)?.[1] ?? null
const mainOf = (html: string) => html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/)?.[1] ?? ""
/** <main> without the shared "Keep reading" link list: navigation, repeated on purpose, so not page copy. */
const copyOf = (html: string) => mainOf(html).replace(/<ul class="related">[\s\S]*?<\/ul>/g, "")
const stripComments = (s: string) => s.replace(/<!--[\s\S]*?-->/g, "")
const words = (s: string) => visibleText(s).split(/\s+/).filter((w) => /[a-z0-9]/i.test(w))

describe("wave A pages exist (JIN-384)", () => {
  it.each(INTENT)("%s exists and is in the sitemap", (page) => {
    expect(PAGES).toContain(page)
    expect(readOr("sitemap.xml")).toContain(`<loc>https://echo9.net/${page}</loc>`)
  })
})

describe("indexable page basics (JIN-402 §5.1)", () => {
  describe.each(INDEXABLE)("%s", (page) => {
    const html = readOr(page)
    it("has lang, a decoded title of at most 60 characters and a 70–155 character description", () => {
      expect(html).toMatch(/<html lang="en">/)
      expect([...html.matchAll(/<title>/g)]).toHaveLength(1)
      const t = titleOf(html)
      expect(t.length, t).toBeGreaterThan(0)
      expect(t.length, t).toBeLessThanOrEqual(60)
      const d = decode(meta(html, "description") ?? "")
      expect(d.length, d).toBeGreaterThanOrEqual(70)
      expect(d.length, d).toBeLessThanOrEqual(155)
    })
    it("has a self canonical and exactly one h1", () => {
      expect(canonicalOf(html)).toBe(page === "index.html" ? "https://echo9.net/" : `https://echo9.net/${page}`)
      expect([...stripComments(html).matchAll(/<h1[\s>]/g)]).toHaveLength(1)
    })
  })

  it("titles and descriptions are unique across indexable pages", () => {
    const titles = INDEXABLE.map((p) => titleOf(readOr(p)))
    const descs = INDEXABLE.map((p) => decode(meta(readOr(p), "description") ?? ""))
    expect(new Set(titles).size).toBe(titles.length)
    expect(new Set(descs).size).toBe(descs.length)
  })

  describe.each(MARKETING)("%s og/twitter tags mirror the page", (page) => {
    const html = readOr(page)
    it("og:title, og:description and og:url equal title, description and canonical", () => {
      expect(decode(meta(html, "og:title") ?? "")).toBe(titleOf(html))
      expect(decode(meta(html, "og:description") ?? "")).toBe(decode(meta(html, "description") ?? ""))
      expect(meta(html, "og:url")).toBe(canonicalOf(html))
      expect(meta(html, "og:image")).toBe("https://echo9.net/og-image-v2.png")
      expect(meta(html, "twitter:image")).toBe(meta(html, "og:image"))
      expect(meta(html, "twitter:image:alt")).toBe(meta(html, "og:image:alt"))
      expect(meta(html, "twitter:card")).toBe("summary_large_image")
    })
  })
})

describe("page → term map: one primary term per title (JIN-402 M1)", () => {
  const TERMS: [string, RegExp][] = [
    ["index.html", /website builder with hosting/i],
    ["features.html", /website builder features/i],
    ["website-builder.html", /drag-and-drop website builder/i],
    ["custom-domain.html", /custom domain/i],
    ["musician-website.html", /musician|band/i],
  ]
  it.each(TERMS)("%s owns its term, and no other page's title uses it", (page, term) => {
    const owners = INDEXABLE.filter((p) => term.test(titleOf(readOr(p))))
    expect(owners).toEqual([page])
  })
})

describe("internal links to the intent pages (JIN-402 M6 #1, Q1)", () => {
  const href = (page: string) => new RegExp(`href="/${page.replace(".", "\\.")}"`)
  it.each(INTENT)("%s is linked from inside <main> on features", (page) => {
    expect(mainOf(readOr("features.html")), page).toMatch(href(page))
  })
  it.each(INTENT.filter((p) => p !== "musician-website.html"))("%s is linked from inside <main> on index", (page) => {
    expect(mainOf(readOr("index.html")), page).toMatch(href(page))
  })
  it("index <main> does not link the band page: owner removed the gallery-card link (JIN-402 copy card item 9)", () => {
    expect(mainOf(readOr("index.html"))).not.toMatch(href("musician-website.html"))
  })
  it.each(INTENT)("%s links to the other intent pages and features from <main>", (page) => {
    const main = mainOf(readOr(page))
    for (const other of [...INTENT.filter((p) => p !== page), "features.html"]) {
      expect(main, other).toMatch(new RegExp(`href="/${other.replace(".", "\\.")}"`))
    }
    expect(main).toContain('href="https://app.echo9.net/signup"')
  })
  it.each(PAGES.filter((p) => p !== "404.html"))("%s footer Learn column lists the intent pages", (page) => {
    const col = readOr(page).match(/<h2 id="f-learn">Learn<\/h2>([\s\S]*?)<\/nav>/)
    expect(col).not.toBeNull()
    for (const p of INTENT) expect(col![1]).toMatch(new RegExp(`href="/${p.replace(".", "\\.")}"`))
  })
})

/** Header nav and footer grid, with aria-current and in-page vs root anchors normalised. */
const chrome = (html: string) => {
  const n = (s: string) => s.replace(/ aria-current="page"/g, "").replace(/href="\/?#/g, 'href="/#')
  const header = html.match(/<header class="site-header">[\s\S]*?<\/header>/)?.[0] ?? ""
  const footer = html.match(/<footer class="site-footer">[\s\S]*?<\/footer>/)?.[0] ?? ""
  return { header: n(header), footer: n(footer) }
}

describe("header and footer are the same on every page (JIN-402 M6 #9)", () => {
  const pages = PAGES.filter((p) => p !== "404.html")
  const ref = chrome(readOr("index.html"))
  it.each(pages)("%s", (page) => {
    const c = chrome(readOr(page))
    expect(c.header).toBe(ref.header)
    expect(c.footer).toBe(ref.footer)
    expect(ref.header.length).toBeGreaterThan(100)
  })
})

/**
 * Owner card 7aab7d68 (dont_claim): no price-like wording on the marketing pages, anywhere in the source.
 * The one exception is "ad-free" / "ad free", which the owner asked us to emphasise (JIN-378 fa934f41, JIN-426).
 */
const FREE_WORDS =
  /(?<!\bad[\s\u2010\u2011-])\bfree\b|no[ -](?:extra |additional )?(?:cost|charge|fee)s?\b|without (?:a )?(?:charge|cost|fee)|costs? nothing|\$0\b|\bgratis\b|\bcomplimentary\b/i
/** Claims nobody supplied (research ground truth; gap review M6 #5). */
const FORBIDDEN_CLAIMS = /\buptime\b|\bSLA\b|99\.9|\bguarantee|\bunlimited\b|canadian (hosting|servers|data)|proxy\.echonin9\.com/i

describe("copy guards (JIN-402 M6 #2–#5)", () => {
  it("the guard patterns catch what they should", () => {
    for (const s of ["Free plan", "at no cost", "no-charge", "$0/month", "gratis", "complimentary domain", "no additional cost", "without charge", "it costs nothing", "no fees"]) {
      expect(s).toMatch(FREE_WORDS)
    }
    for (const s of ["freedom", "carefree", "no costume", "nothing costs more"]) expect(s).not.toMatch(FREE_WORDS)
    // "free-form" does match \bfree\b, deliberately: the guard errs strict.
    expect("free-form").toMatch(FREE_WORDS)
    for (const s of ["99.9% uptime", "an SLA", "unlimited sites", "Canadian servers", "CNAME to proxy.echonin9.com", "guaranteed"]) {
      expect(s).toMatch(FORBIDDEN_CLAIMS)
    }
  })
  // privacy.html and terms.html too: the owner removed "free" from them (JIN-402 copy card item 4).
  it.each([...MARKETING, "privacy.html", "terms.html"])("%s never says free (or a synonym), in its source or its decoded text", (page) => {
    const src = stripComments(readOr(page))
    // Decoded too, so entity-separated phrasings ("no&nbsp;cost") can't slip through the raw scan.
    const decoded = html_decode(src)
    expect(src.match(new RegExp(FREE_WORDS.source, "gi"))).toBeNull()
    expect(decoded.match(new RegExp(FREE_WORDS.source, "gi"))).toBeNull()
  })
  // Owner copy card item 7 (JIN-425): home keeps custom domains simple; the DNS steps live on /custom-domain.html.
  it("index.html carries no DNS record steps and says connecting a domain is easy", () => {
    const decoded = html_decode(stripComments(readOr("index.html")))
    expect(decoded.match(/\b(?:TXT|CNAME|ALIAS|ANAME)\b|DNS record/gi)).toBeNull()
    expect(decoded).toMatch(/adding your own custom domain is super easy/)
  })
  it("the decoded scan catches entity-separated phrasings", () => {
    expect(html_decode("no&nbsp;cost")).toMatch(FREE_WORDS)
    expect(html_decode("at no&#160;charge")).toMatch(FREE_WORDS)
  })
  it.each(MARKETING)("%s makes no uptime, SLA, unlimited, residency or proxy-target claims", (page) => {
    expect(stripComments(readOr(page)).match(new RegExp(FORBIDDEN_CLAIMS.source, "gi"))).toBeNull()
    expect(html_decode(stripComments(readOr(page))).match(new RegExp(FORBIDDEN_CLAIMS.source, "gi"))).toBeNull()
  })
  it.each(INTENT)("%s has at least 300 words in <main>", (page) => {
    expect(words(copyOf(readOr(page))).length).toBeGreaterThanOrEqual(300)
  })
  it("no sentence of 8+ words is shared between the intent pages, home and features", () => {
    const sentences = (page: string) =>
      new Set(
        visibleText(copyOf(readOr(page)).replace(/<\/(p|li|h[1-6]|summary|figcaption)>/g, ". "))
          .split(/(?<=[.!?])\s+/)
          .map((s) => s.trim().toLowerCase())
          .filter((s) => s.split(/\s+/).length >= 8)
      )
    const all = [...INTENT, "index.html", "features.html"]
    const dupes: string[] = []
    for (let i = 0; i < all.length; i++) {
      for (let j = i + 1; j < all.length; j++) {
        const b = sentences(all[j])
        for (const s of sentences(all[i])) if (b.has(s)) dupes.push(`${all[i]} & ${all[j]}: ${s}`)
      }
    }
    expect(dupes).toEqual([])
  })
})

describe("shared \"Keep reading\" list stays navigation (JIN-421 m12)", () => {
  it.each(INTENT)("%s: each related item is one link of at most 20 words", (page) => {
    const lists = [...readOr(page).matchAll(/<ul class="related">([\s\S]*?)<\/ul>/g)].map((m) => m[1])
    expect(lists).toHaveLength(1)
    const items = [...lists[0].matchAll(/<li>([\s\S]*?)<\/li>/g)].map((m) => m[1])
    expect(items.length).toBeGreaterThanOrEqual(2)
    for (const it of items) {
      expect(it.trim(), it).toMatch(/^<a href="\/[a-z-]+\.html">[\s\S]*<\/a>$/)
      expect([...it.matchAll(/<a\b/g)]).toHaveLength(1)
      expect(words(it).length, it).toBeLessThanOrEqual(20)
    }
  })
})

describe("product counts agree across pages (JIN-402 M6 #10)", () => {
  const COUNTS: [RegExp, string][] = [
    [/(\d+) blocks\b/g, "24"],
    [/(\d+) (?:ready-made )?section(?: pattern)?s\b/g, "37"],
    [/(\d+) (?:colour )?palettes\b/g, "12"],
    [/(\d+) font pairings\b/g, "10"],
    [/(\d+) fonts\b/g, "27"],
    [/(\d+) (?:full-page|page) layouts\b/g, "9"],
  ]
  it.each(MARKETING)("%s", (page) => {
    const src = stripComments(readOr(page))
    const headText = [meta(src, "description"), meta(src, "og:description"), ...jsonLdOrEmpty(src).map((b) => JSON.stringify(b))]
      .filter(Boolean)
      .join(" ")
    const text = `${visibleText(src.replace(/<head>[\s\S]*?<\/head>/, ""))} ${decode(headText)}`
    for (const [re, n] of COUNTS) for (const m of text.matchAll(re)) expect(m[1], m[0]).toBe(n)
  })
})

/** <img> alt problems: every img needs alt; empty alt only on the home marquee's aria-hidden copies. */
export function altProblems(html: string): string[] {
  const out: string[] = []
  const src = stripComments(html)
  const hiddenCards = [...src.matchAll(/<li class="showcase-card" aria-hidden="true">([\s\S]*?)<\/li>/g)].map((m) => m[1])
  for (const t of tags(src).filter((t) => t.name === "img")) {
    if (!t.attrs.has("alt")) out.push(`no alt: ${t.raw.slice(0, 60)}`)
    else if (!t.attrs.get("alt")!.trim() && !hiddenCards.some((c) => c.includes(t.raw))) out.push(`empty alt: ${t.raw.slice(0, 60)}`)
  }
  return out
}

describe("alt text (JIN-381, JIN-402 M6 #7)", () => {
  it("altProblems rejects missing and stray empty alts, allows the hidden marquee copies", () => {
    expect(altProblems('<img src="/a.webp" alt="A cat">')).toEqual([])
    expect(altProblems('<img src="/a.webp">')).toHaveLength(1)
    expect(altProblems('<img src="/a.webp" alt="">')).toHaveLength(1)
    expect(altProblems('<li class="showcase-card"><img src="/a.webp" alt=""></li>')).toHaveLength(1)
    expect(altProblems('<li class="showcase-card" aria-hidden="true"><img src="/a.webp" alt=""></li>')).toEqual([])
  })
  it.each(PAGES)("%s", (page) => {
    expect(altProblems(readOr(page))).toEqual([])
  })
})

describe("LCP markup on the intent pages (JIN-402 M6 #6)", () => {
  const LCP: [string, string | null][] = [
    ["website-builder.html", "/img/template-personal-tech-1600.webp"],
    ["custom-domain.html", null],
    ["musician-website.html", "/img/template-musician-1120.webp"],
  ]
  it.each(LCP)("%s: high-priority image %s", (page, src) => {
    const all = tags(readOr(page))
    const hi = all.filter((t) => t.name === "img" && t.attrs.get("fetchpriority") === "high")
    const pre = all.filter((t) => t.name === "link" && t.attrs.get("as") === "image")
    if (src === null) {
      expect(hi).toEqual([])
      expect(pre).toEqual([])
    } else {
      expect(hi.map((t) => t.attrs.get("src"))).toEqual([src])
      expect(hi[0].attrs.has("loading")).toBe(false)
      expect(pre).toHaveLength(1)
      expect(pre[0].attrs.get("imagesrcset")).toBe(hi[0].attrs.get("srcset"))
      expect(pre[0].attrs.get("imagesizes")).toBe(hi[0].attrs.get("sizes"))
    }
  })
})

// --- JIN-403 (batch 5 wave B): /consulting.html, Echo9 Consulting ---------------------------------
// Plan rev 3 on JIN-403, with Aurelius's reviews JIN-436 and JIN-437 applied. Owner decisions (JIN-434,
// interaction fe736b75, JIN-438): the echo9.ai site belongs to an unrelated third party with no connection
// to echo9.net and is never mentioned or linked; the page is "Echo9 Consulting" (AI consulting and AWS
// platform engineering), vague but true, with no contact route; no personal names anywhere on the site;
// /leadership.html is removed; echo9.net says "Sign in to Echo9".

const PAGE = "consulting.html"
/** Neutral Echo9 share card (owner-approved, JIN-434). */
const HUB_OG = "https://echo9.net/og-echo9.png"
/** Hosts any landing link may point to (JIN-437 T4, T5). Anything else, however encoded, fails. */
/** The ten live template demo sites (JIN-440, linked by JIN-451): a closed list, not a *.echo9.net wildcard. */
const DEMO_SLUGS = [
  "personal-tech", "personal-resume", "musician-band", "professional-services", "business-generic",
  "cafe-restaurant", "writer-journal", "boutique-studio", "creative-portfolio", "saas-product",
] as const
const ALLOWED_HOSTS = new Set(["app.echo9.net", "echo9.net", "www.echo9.net", "tools.e9.cx", ...DEMO_SLUGS.map((s) => `${s}.echo9.net`)])
/** Non-breaking spaces become plain spaces, so "no&nbsp;downtime" can't dodge a phrase guard (JIN-433 S5). */
const nb = (s: string) => s.replace(/ /g, " ")
/**
 * Entities decoded (numeric with or without ";", and the named ones a disguise would use), Unicode
 * NFKC-normalised (fullwidth dots) and zero-width characters removed (JIN-437 T5).
 */
const NAMED: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", period: ".", sol: "/", colon: ":", commat: "@", dot: ".", hyphen: "-" }
export const unmask = (s: string) =>
  s
    .replace(/&#x([0-9a-f]+);?/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);?/g, (_, d) => String.fromCodePoint(Number(d)))
    .replace(/&([a-z]+);/gi, (m, n) => NAMED[n.toLowerCase()] ?? m)
    .normalize("NFKC")
    .replace(/[​-‍⁠﻿­]/g, "")
const textOf = (html: string) => nb(visibleText(mainOf(html)))
/** Title, description and og:description, decoded and nbsp-normalised. */
const headOf = (html: string) => nb([titleOf(html), meta(html, "description"), meta(html, "og:description")].map((s) => decode(s ?? "")).join(" "))
/** The whole <head>, whitespace collapsed: every meta and link, not only the ones a test names (JIN-437 T2). */
const headSource = (html: string) => (html.match(/<head>([\s\S]*?)<\/head>/)?.[1] ?? "").replace(/\s+/g, " ").trim()
/** Names that carry a digit but are not figures. Only "Amazon S3", not a bare "S3" (JIN-436 S6). */
const BRAND_DIGITS = /echo9|9host|\bAmazon S3\b/gi
const figures = (s: string) => s.replace(BRAND_DIGITS, "").match(/\d+/g)
/** The unrelated third party's domain, in plain and spelled-out forms (JIN-437 T5). "Echo9. AI" stays legal. */
const COMPETITOR = /echo9\s*\.ai|echo9\s+dot\s+ai|echo\s*nine/i
/** Vendor, client and competitor names that have no place on echo9.net. */
const THIRD_PARTY =
  /eleven ?labs|11 ?labs|\bclaude\b|\bgpt\b|chatgpt|copilot|openai|gemini|\bhum\b|rask|deepdub|heygen|\bveed\b|\bdescript\b|maestra|kapwing|camb\.?ai|dubformer|papercup|panjaya|dubverse|\bvozo\b|zoo digital|stellar suite|ooona|captionhub|anthropic|microsoft|azure|\bgoogle\b/i
/**
 * Personal names, a client and personal project names behind the source material, banned site-wide (owner,
 * JIN-438). Stored as SHA-256 of lower-case words and word pairs so this public file doesn't spell the names
 * out. That keeps them out of the file, not secret: short names can be guessed from their hash.
 */
const NAME_HASHES = new Set([
  "f7f376a1fcd0d0e11a10ed1b6577c99784d3a6bbe669b1d13fae43eb64634f6e",
  "e7c3dfdfa9d405cbadf2a961c5f5675377e546c66d60006d7fea50d8bc473812",
  "c2dd0a9020f3122dcb09af810f377eef95354fdd62268be002bae305c21e4892",
  "13b1f7ec5beaefc781e43a3b344371cd49923a8a05edd71844b92f56f6a08d38",
  "5bfee0b88422d5db5ee5ced94413b2629a85a677bdb5a40c23b5f16c966f42f0",
  "bd256c7b2c0dfe356e6e73e4551bf49478fd753010eb7be29a209d356797071a",
  "3db5ef9d6ab2b84e2cfd5e05047e90a17c6e822c77d885011a813f8b2dad96e8",
  "2e548064596f5d490254e971100822f52efbc2a8913f90c0c61e17518b12d4fd",
])
const sha = (s: string) => crypto.createHash("sha256").update(s).digest("hex")
export function nameHits(text: string, banned: Set<string> = NAME_HASHES): string[] {
  const w = unmask(text).toLowerCase().split(/[^a-z0-9]+/).filter(Boolean)
  const grams = [...w, ...w.slice(1).map((x, i) => `${w[i]} ${x}`)]
  return grams.filter((g) => banned.has(sha(g)))
}
/** The owner chose no contact route at all (interaction fe736b75). */
const CONTACT = /mailto:|tel:|@|contact|get in touch|reach out|e-?mail|\bbook|enquir|inquir|linkedin|schedule/i
/** "Don't describe how an engagement works" (owner, fe736b75): pricing, terms and sales wording (JIN-437). */
const ENGAGEMENT = /pric|\brates?\b|\bfees?\b|retainer|engagement|proposal|\bcall (?:us|me)\b|phone|talk to|\bhire\b|\bquote/i
/** First person reads as a track record nobody supplied (JIN-436 S3, JIN-437). */
const FIRST_PERSON = /\b(?:we|our|us|ours|i|my|me)\b/i
/** The AWS-only experience claim must not drift onto AI (JIN-436 B1, JIN-437). */
const AI_EXPERIENCE = /\bAI\b[^.]{0,60}\bexperience\b|\bexperience\b[^.]{0,60}\bAI\b/
/** Claims nobody supplied: clients, trust, credentials, and the source's figures in word form (JIN-436 S6). */
const CLAIM_CREEP = /\bclients?\b|\bcustomers?\b|trusted|partner|certif|accredit|award|testimonial|case stud|decades?|\byears?\b|\bzero\b|outage|downtime/i
/** Spelled-out figures: the digit guard can't see them (JIN-433 S7, JIN-437). */
const NUMBER_WORDS =
  /\b(?:twice|double[sd]?|half|halves|hundreds?|thousands?|millions?|billions?|dozens?|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\b|\btimes (?:faster|cheaper|more|less)\b/i
/** Words from the rejected competitor-product version of the page, banned on every page (JIN-437 T5). */
const COMPETITOR_RESIDUE = /subtitl|dubb|localiz|lip-?sync|rephrase|voice bank|broadcaster/i
/** The six search terms the page is for (JIN-436 S1). An edit at the copy gate must not drop one silently. */
const SEO_TERMS = ["AI consulting", "AWS platform engineering", "AWS consulting", "platform engineering consulting", "cloud leadership", "Echo9 leadership"]
/** The approved section headings (JIN-437 T3): turning them into paragraphs would drop terms from headings. */
const H2S = ["AI consulting.", "AWS platform engineering consulting.", "Cloud leadership.", "Where the AWS experience comes from.", "An example you can see: 9host."]
/**
 * SHA-256 of the page's visible <main> text, its title and descriptions, and its whole <head>: the copy
 * submitted to the owner copy gate (JIN-436 S5, JIN-437 T2). Any copy change must update this hash in the
 * same PR, where review sees it.
 */
const APPROVED_COPY: Record<string, string> = {
  // Renamed copy for the short owner card (JIN-438 answer 3). Re-pin only with that sign-off.
  "consulting.html": "a7989e254fea45f168380c0340aafc36820dff27fa04cf2cd451d8b9d2c16360",
  // Legal pages after the owner's JIN-378 fa934f41 direction (JIN-426). Includes the owner's JIN-530 answers (card 4f8e35d4) and Aurelius's JIN-539 revisions. Re-pin only with the JIN-426/JIN-530 copy gate.
  "privacy.html": "3a87c6e952a93c710caeed06c2726144880392b39e8ace31061a2eea1c68f3ac",
  "terms.html": "909164454b46ddab4852f9335e4b907aaca7b0f6bc48ee3d705466868c250e9a",
}
const copyHash = (html: string) => sha(`${textOf(html)}\n${headOf(html)}\n${headSource(html)}`)
const match = (re: RegExp, s: string) => s.match(new RegExp(re.source, re.flags.includes("i") ? "gi" : "g"))
const BINARY = /\.(png|webp|jpe?g|gif|ico|woff2?)$/i
const TEXT_FILES = landingFiles(LANDING, "").filter((f) => !BINARY.test(f))
/** Every <a href> on a page, entity-decoded, so "echo9&period;ai" in a link is seen as a host. */
const hrefsOf = (html: string) => tags(html).filter((t) => t.name === "a" && t.attrs.has("href")).map((t) => unmask(t.attrs.get("href")!))

describe("the unrelated echo9.ai site is never mentioned or linked anywhere in landing/ (owner, JIN-434)", () => {
  it("scans every text file, not only pages", () => {
    expect(TEXT_FILES).toEqual(expect.arrayContaining(["index.html", PAGE, "site-v2.css", "sitemap.xml", "robots.txt", "favicon.svg"]))
  })
  it.each(TEXT_FILES)("%s: not in the source, the decoded source or the visible text", (f) => {
    const src = read(f)
    for (const view of [src, unmask(src), nb(visibleText(unmask(src)))]) expect(match(COMPETITOR, view)).toBeNull()
  })
  it.each(PAGES)("%s: every link goes to echo9.net, app.echo9.net or tools.e9.cx (JIN-437 T4, T5)", (page) => {
    const bad = hrefsOf(readOr(page)).filter((h) => {
      if (isSameOrigin(h)) return false
      try {
        return !ALLOWED_HOSTS.has(new URL(h).hostname)
      } catch {
        return true
      }
    })
    expect(bad).toEqual([])
  })
  it.each(PAGES)("%s: none of the rejected competitor-product wording", (page) => {
    expect(match(COMPETITOR_RESIDUE, nb(visibleText(unmask(readOr(page)))))).toBeNull()
  })
  it("the guards catch disguised forms and leave Echo9's own names alone", () => {
    for (const s of ["echo9.ai", "ECHO9.AI", "echo9&#46;ai", "echo9&#46ai", "echo9&period;ai", "echo9&#8203;.ai", "echo9．ai", "echo9 .ai", "echo9 dot ai", "Echo Nine", "echonine.co"]) {
      expect(unmask(s), s).toMatch(COMPETITOR)
    }
    expect(nb(visibleText(unmask("echo9<wbr>.ai and echo9.<b>ai</b>")))).toMatch(COMPETITOR)
    for (const s of ["Echo9 AI", "Echo9. AI consulting", "echonin9", "proxy.echonin9.com", "Echo9 Tools", "Echo9 Consulting"]) expect(unmask(s), s).not.toMatch(COMPETITOR)
    expect(new URL(unmask("https://echo9%2Eai/")).hostname).toBe("echo9.ai")
    expect(new URL(unmask("https://echo9&period;ai/")).hostname).toBe("echo9.ai")
  })
})

describe("no personal names anywhere on the site (owner, JIN-438)", () => {
  it.each(TEXT_FILES)("%s", (f) => {
    const src = read(f)
    expect(nameHits(src)).toEqual([])
    expect(nameHits(visibleText(unmask(src)))).toEqual([])
  })
  it("the hashed-word matcher finds words and word pairs, through entities and case", () => {
    const zebra = new Set([sha("zebra"), sha("zebra crossing")])
    expect(nameHits("A ZEBRA&#46; here", zebra)).toEqual(["zebra"])
    expect(nameHits("github.com/zebra", zebra)).toEqual(["zebra"])
    expect(nameHits("the zebra crossing", zebra)).toEqual(["zebra", "zebra crossing"])
    expect(nameHits("zebras and zebrafish", zebra)).toEqual([])
  })
})

describe("/leadership.html and /ai.html are gone (owner, JIN-434, JIN-438)", () => {
  it("neither file exists, the sitemap lists neither and no page links to either", () => {
    for (const f of ["leadership.html", "ai.html"]) {
      expect(fs.existsSync(path.join(LANDING, f)), f).toBe(false)
      expect(readOr("sitemap.xml")).not.toContain(f)
      for (const p of PAGES) expect(readOr(p), `${p} → ${f}`).not.toContain(`/${f}`)
    }
  })
})

describe("consulting.html: indexable, in the sitemap, Echo9 head convention and share card (JIN-403)", () => {
  const html = readOr(PAGE)
  it("exists, has no robots meta and is listed in the sitemap", () => {
    expect(PAGES).toContain(PAGE)
    expect(html).not.toMatch(/<meta name="robots"/i)
    expect(readOr("sitemap.xml")).toContain(`<loc>https://echo9.net/${PAGE}</loc>`)
  })
  it("title ends with ' · Echo9', og:site_name is Echo9, og tags mirror the page", () => {
    expect(titleOf(html)).toMatch(/^[^·]+ · Echo9$/)
    expect(meta(html, "og:site_name")).toBe("Echo9")
    expect(meta(html, "og:type")).toBe("website")
    expect(decode(meta(html, "og:title") ?? "")).toBe(titleOf(html))
    expect(decode(meta(html, "og:description") ?? "")).toBe(decode(meta(html, "description") ?? ""))
    expect(meta(html, "og:url")).toBe(canonicalOf(html))
    expect(meta(html, "og:image")).toBe(HUB_OG)
    expect(meta(html, "twitter:card")).toBe("summary_large_image")
    expect(meta(html, "og:image:alt")).toBe("Echo9: the e9 mark and the name Echo9 in white on a dark background with a mint glow.")
  })
  it("carries no JSON-LD (JSON_LD_PAGES stays index.html only) and no HTML comment", () => {
    expect(html).not.toContain("application/ld+json")
    expect(html).not.toContain("<!--")
  })
})

describe("consulting.html: the owner's consulting page, vague but true (JIN-391, JIN-436, JIN-437)", () => {
  const html = readOr(PAGE)
  const main = mainOf(html)
  const text = `${textOf(html)} ${headOf(html)}`
  const pageText = nb(visibleText(unmask(html.replace(/<head>[\s\S]*?<\/head>/, ""))))

  it("title and h1 lead with Echo9 Consulting", () => {
    expect(titleOf(html)).toMatch(/^Echo9 Consulting\b/)
    expect(visibleText(html.match(/<h1[^>]*>([\s\S]*?)<\/h1>/)?.[1] ?? "")).toMatch(/^Echo9 Consulting\b/)
    expect(text).not.toMatch(/Echo9 AI/i)
  })
  it("has 300–500 words in <main>", () => {
    const n = words(main).length
    expect(n).toBeGreaterThanOrEqual(300)
    expect(n).toBeLessThanOrEqual(500)
  })
  it("carries all six search terms, and the five approved headings (JIN-436 S1, JIN-437 T3)", () => {
    for (const term of SEO_TERMS) expect(text.toLowerCase(), term).toContain(term.toLowerCase())
    const h2s = [...main.matchAll(/<h2\b[^>]*>([\s\S]*?)<\/h2>/g)].map((m) => visibleText(m[1]))
    expect(h2s).toEqual(H2S)
  })
  it("states no figure, in digits or in words", () => {
    expect(figures(text)).toBeNull()
    expect(match(NUMBER_WORDS, text)).toBeNull()
  })
  it("makes no unsupplied claim: clients, trust, credentials, first person, AI experience, free, uptime", () => {
    expect(match(CLAIM_CREEP, text)).toBeNull()
    expect(match(FIRST_PERSON, text)).toBeNull()
    expect(match(AI_EXPERIENCE, text)).toBeNull()
    const src = html_decode(stripComments(html))
    expect(match(FREE_WORDS, src)).toBeNull()
    expect(match(FORBIDDEN_CLAIMS, src)).toBeNull()
    expect(src.match(/\btrials?\b/gi)).toBeNull()
  })
  it("doesn't describe how an engagement works: no pricing, terms or sales wording (owner, fe736b75)", () => {
    expect(match(ENGAGEMENT, text)).toBeNull()
  })
  it("names no vendor, client or competitor, and no legal entity or location", () => {
    expect(match(THIRD_PARTY, text)).toBeNull()
    expect(text).not.toMatch(/Echo9 Solutions|British Columbia|Canad|Vancouver|Toronto/i)
  })
  it("offers no contact route anywhere in the file: text, links or <main> markup (owner chose none; JIN-437 T4)", () => {
    expect(match(CONTACT, pageText)).toBeNull()
    expect(match(CONTACT, hrefsOf(html).join(" "))).toBeNull()
    expect([...new Set(hrefsOf(main))].sort()).toEqual(["/", "/features.html"])
  })
  it("has nothing between the shared chrome and <main> (JIN-437 T1)", () => {
    const body = html.match(/<body>([\s\S]*?)<\/body>/)?.[1] ?? ""
    const rest = body
      .replace(/<a class="skip-link"[^>]*>[\s\S]*?<\/a>/, "")
      .replace(/<header class="site-header">[\s\S]*?<\/header>/, "")
      .replace(/<main\b[^>]*>[\s\S]*?<\/main>/, "")
      .replace(/<footer class="site-footer">[\s\S]*?<\/footer>/, "")
    expect(rest.trim()).toBe("")
  })
  it("<main> uses only plain text elements and attributes, so nothing hides in markup (JIN-437 T3)", () => {
    const inner = tags(main)
    expect([...new Set(inner.map((t) => t.name))].sort()).toEqual(["a", "div", "h1", "h2", "li", "p", "section", "ul"])
    expect([...new Set(inner.flatMap((t) => [...t.attrs.keys()]))].sort()).toEqual(["aria-labelledby", "class", "href", "id"])
  })
  it("copy, title, descriptions and the whole <head> are the owner-approved text (hash pin, JIN-436 S5, JIN-437 T2)", () => {
    expect(copyHash(html), "copy changed: update APPROVED_COPY only with an owner-approved copy gate").toBe(APPROVED_COPY[PAGE])
  })
})

describe("JIN-403 guard patterns catch what they should", () => {
  it("figures, including the source's, in digits; Amazon S3 alone is a name", () => {
    for (const s of ["S3 across 40 accounts", "100+ accounts", "20+ years", "22-app workspace"]) expect(figures(s), s).not.toBeNull()
    expect(figures("Amazon S3 stores the sites; Echo9 and 9host")).toBeNull()
  })
  it("spelled-out figures, claim creep, first person, AI experience and engagement wording", () => {
    for (const s of ["ten times faster", "halves the cost", "over a hundred languages", "twice as fast", "fifteen AWS accounts", "three national carriers"]) expect(s).toMatch(NUMBER_WORDS)
    for (const s of ["more than one engine", "from one source", "the timing", "someone"]) expect(s).not.toMatch(NUMBER_WORDS)
    for (const s of ["over two decades", "20 years", "zero-downtime migrations", "zero unplanned outages", "trusted by teams", "AWS partner", "certified architects", "a case study"]) {
      expect(s).toMatch(CLAIM_CREEP)
    }
    for (const s of ["production use calls for", "planned to keep services running", "many AWS accounts"]) expect(s).not.toMatch(CLAIM_CREEP)
    for (const s of ["We have delivered", "our engineers", "talk to us"]) expect(s).toMatch(FIRST_PERSON)
    for (const s of ["The AI and AWS experience behind it", "experience with AI agents"]) expect(s).toMatch(AI_EXPERIENCE)
    expect("The AWS experience behind it is deep.").not.toMatch(AI_EXPERIENCE)
    for (const s of ["a fixed-price proposal", "day rates", "a monthly retainer", "how an engagement runs", "call us", "phone", "talk to", "hire", "request a quote"]) expect(s).toMatch(ENGAGEMENT)
    for (const s of ["production use calls for", "Practical help with bringing AI into real systems"]) expect(s).not.toMatch(ENGAGEMENT)
  })
  it("contact routes, vendors and competitor residue", () => {
    for (const s of ["mailto:x", "hello@echo9.net", "Contact us", "get in touch", "reach out", "email", "Book a call", "LinkedIn", "schedule a chat", "enquiries"]) expect(s).toMatch(CONTACT)
    for (const s of ["production use calls for", "Sign in to Echo9", "Get started"]) expect(s).not.toMatch(CONTACT)
    for (const s of ["ElevenLabs", "Claude", "GPT-4", "ChatGPT", "Copilot", "Gemini", "HUM TV", "Azure", "Google"]) expect(s).toMatch(THIRD_PARTY)
    for (const s of ["description", "descriptive", "human review", "humble"]) expect(s).not.toMatch(THIRD_PARTY)
    for (const s of ["AI subtitling", "dubbing", "localization", "lip-sync", "Rephrase-Fit", "voice bank", "TV broadcasters"]) expect(s).toMatch(COMPETITOR_RESIDUE)
  })
  it("phrase guards see through non-breaking spaces", () => {
    expect(nb(visibleText("<p>zero&nbsp;downtime</p>"))).toMatch(CLAIM_CREEP)
    expect(nb(visibleText("<p>get&nbsp;in&nbsp;touch</p>"))).toMatch(CONTACT)
  })
})

describe("'Sign in to Echo9' on echo9.net, for 'echo 9 sign in' searches (owner, interaction fe736b75)", () => {
  const withFooter = PAGES.filter((p) => /id="f-account"/.test(readOr(p)))
  it.each(withFooter)("%s footer Account column says 'Sign in to Echo9'", (page) => {
    const col = readOr(page).match(/<h2 id="f-account">Account<\/h2>([\s\S]*?)<\/nav>/)
    expect(col).not.toBeNull()
    expect(col![1]).toContain('<a href="https://app.echo9.net">Sign in to Echo9</a>')
  })
  it.each(PAGES.filter((p) => /class="nav-menu-signin"/.test(readOr(p))))("%s mobile menu says 'Sign in to Echo9'", (page) => {
    expect(readOr(page)).toContain('<li class="nav-menu-signin"><a href="https://app.echo9.net">Sign in to Echo9</a></li>')
  })
  it.each(PAGES.filter((p) => /class="nav-signin"/.test(readOr(p))))("%s header pill stays 'Sign in' (JIN-307 width)", (page) => {
    expect(readOr(page)).toContain('<a class="nav-signin" href="https://app.echo9.net">Sign in</a>')
  })
  it("the home page's <main> links 'Sign in to Echo9' to the console (JIN-437 T6)", () => {
    expect(mainOf(readOr("index.html"))).toContain('<a class="text-cta" href="https://app.echo9.net">Sign in to Echo9 <span aria-hidden="true">→</span></a>')
  })
  it.each(PAGES)("%s: any text link to the console reads 'Sign in to Echo9'", (page) => {
    for (const m of readOr(page).matchAll(/<a class="text-cta" href="https:\/\/app\.echo9\.net">([\s\S]*?)<\/a>/g)) {
      expect(visibleText(m[1])).toBe("Sign in to Echo9 →")
    }
  })
})

describe("footer links the consulting page from the Echo9 column (JIN-391, JIN-419 N1)", () => {
  it.each(PAGES.filter((p) => /id="f-echo9"/.test(readOr(p))))("%s", (page) => {
    const col = readOr(page).match(/<h2 id="f-echo9">Echo9<\/h2>([\s\S]*?)<\/nav>/)
    expect(col).not.toBeNull()
    expect(col![1]).toMatch(/<a href="\/consulting\.html"( aria-current="page")?>Echo9 Consulting<\/a>/)
  })
  it("consulting.html marks its own footer link as the current page", () => {
    expect(readOr(PAGE)).toContain('<a href="/consulting.html" aria-current="page">Echo9 Consulting</a>')
  })
})

describe("every new-tab link has noopener (JIN-419 N3)", () => {
  it.each(PAGES)("%s", (page) => {
    const bad = tags(readOr(page)).filter(
      (t) => t.name === "a" && t.attrs.get("target") === "_blank" && !(t.attrs.get("rel") ?? "").split(/\s+/).includes("noopener")
    )
    expect(bad.map((t) => t.raw.slice(0, 80))).toEqual([])
  })
})

/**
 * JIN-451: echo9.net links to the ten live template demo sites (JIN-440), each at https://<slug>.echo9.net/.
 * The links are ours, so no nofollow/ugc/sponsored, and the anchor text names the template (SEO wave, JIN-385).
 */
describe("live template demos (JIN-451)", () => {
  const DEMOS: [slug: string, name: string][] = [
    ["personal-tech", "Personal & Tech"],
    ["personal-resume", "Résumé"],
    ["musician-band", "Musician & Band"],
    ["professional-services", "Professional Services"],
    ["business-generic", "Business"],
    ["cafe-restaurant", "Café & Restaurant"],
    ["writer-journal", "Writer & Journal"],
    ["boutique-studio", "Boutique Studio & Agency"],
    ["creative-portfolio", "Creative Portfolio"],
    ["saas-product", "SaaS & Product Launch"],
  ]
  const demoUrl = (slug: string) => `https://${slug}.echo9.net/`
  /** Every <a> in an HTML fragment whose href is a demo host, with its visible text. */
  const demoLinks = (html: string) =>
    [...stripComments(html).matchAll(/<a\s([^>]*)>([\s\S]*?)<\/a>/g)]
      .map((m) => ({ attrs: tags(`<a ${m[1]}>`)[0].attrs, text: visibleText(m[2]) }))
      .filter((a) => {
        const m = (a.attrs.get("href") ?? "").match(/^https:\/\/([a-z-]+)\.echo9\.net\//)
        return m !== null && m[1] !== "app" && m[1] !== "www"
      })
  const index = readOr("index.html")
  const links = demoLinks(mainOf(index))
  const section = mainOf(index).match(/<div class="demos"[\s\S]*?<\/div>\s*<!-- \/demos -->/)?.[0] ?? ""

  it("the test's template list and the host allowlist name the same ten slugs", () => {
    expect(DEMOS.map(([s]) => s)).toEqual([...DEMO_SLUGS])
  })

  it("index links only to the ten demo hosts, each with a trailing-slash https URL", () => {
    const hosts = new Set(links.map((a) => a.attrs.get("href")))
    expect([...hosts].sort()).toEqual(DEMOS.map(([s]) => demoUrl(s)).sort())
  })

  it.each(DEMOS)("the Live demos list links %s with anchor text that names the template", (slug, name) => {
    const a = demoLinks(section).filter((l) => l.attrs.get("href") === demoUrl(slug))
    expect(a).toHaveLength(1)
    expect(a[0].text).toContain(name)
    expect(a[0].text).toContain(`${slug}.echo9.net`)
  })

  it("every gallery card has a See it live link to its own template's demo", () => {
    const cards = [...mainOf(index).matchAll(/<li class="gallery-card[^"]*">([\s\S]*?)<\/li>/g)].map((m) => m[1])
    expect(cards).toHaveLength(5)
    for (const card of cards) {
      const name = visibleText(card.match(/<h3>([\s\S]*?)<\/h3>/)![1])
      const slug = DEMOS.find(([, n]) => n === name)?.[0]
      expect(slug, name).toBeDefined()
      const a = demoLinks(card)
      expect(a.map((l) => l.attrs.get("href")), name).toEqual([demoUrl(slug!)])
      expect(a[0].text).toMatch(/^See it live/)
      expect(a[0].text, "the accessible name says which demo").toContain(name)
    }
  })

  it.each(["index.html", "musician-website.html"])("%s demo links carry no nofollow, ugc or sponsored", (page) => {
    for (const a of demoLinks(readOr(page))) expect(a.attrs.get("rel") ?? "").not.toMatch(/nofollow|ugc|sponsored/)
  })

  it("the band intent page links the Musician & Band demo with descriptive text", () => {
    const a = demoLinks(mainOf(readOr("musician-website.html")))
    expect(a.map((l) => l.attrs.get("href"))).toEqual([demoUrl("musician-band")])
    expect(a[0].text).toMatch(/Musician & Band demo/)
  })

  it("demo hosts are not in the sitemap (it lists echo9.net pages only)", () => {
    expect(read("sitemap.xml")).not.toMatch(/https:\/\/[a-z-]+\.echo9\.net/)
  })
})

/**
 * JIN-385: an indexable template gallery. /templates.html lists every template; each template has its own page with
 * a screenshot of its live demo, who it's for, the demo's pages and sections, a demo link and a signup CTA.
 * Owner (JIN-440, 4c805aaf): the ten demos at https://<slug>.echo9.net/ are public and indexable.
 */
describe("template gallery and template pages (JIN-385)", () => {
  const demoUrl = (slug: string) => `https://${slug}.echo9.net/`
  const sitemap = read("sitemap.xml")
  const gallery = readOr("templates.html")
  const hrefs = (html: string) => [...stripComments(html).matchAll(/<a\s[^>]*href="([^"]+)"/g)].map((m) => m[1])

  it("covers the same ten templates as the demo host allowlist and the demo-sites content", () => {
    expect(TEMPLATE_PAGES.map(([s]) => s).sort()).toEqual([...DEMO_SLUGS].sort())
    const content = fs.readdirSync(path.resolve(LANDING, "../demo-sites/content")).filter((f) => /^[a-z].*\.json$/.test(f))
    expect(content.map((f) => f.replace(/\.json$/, "")).sort()).toEqual([...DEMO_SLUGS].sort())
  })

  it("templates.html is indexable and in the sitemap", () => {
    expect(gallery).not.toMatch(/<meta name="robots"/)
    expect(sitemap).toContain("<loc>https://echo9.net/templates.html</loc>")
  })

  it("the header and footer Templates links go to /templates.html on every page with the shared chrome", () => {
    const c = chrome(readOr("index.html"))
    expect(c.header).toMatch(/<a href="\/templates\.html">Templates<\/a>/)
    expect(c.footer).toMatch(/<a href="\/templates\.html">Templates<\/a>/)
    // chrome() drops aria-current, so check the gallery's own header on the raw source.
    expect(gallery.match(/<header class="site-header">[\s\S]*?<\/header>/)![0]).toMatch(/<a href="\/templates\.html" aria-current="page">Templates<\/a>/)
  })

  it.each(TEMPLATE_PAGES)("templates.html has a card for %s: its page, its demo, a screenshot and its name", (slug, page, name) => {
    const card = [...mainOf(gallery).matchAll(/<li class="tpl-card">([\s\S]*?)<\/li>/g)].map((m) => m[1]).find((c) => c.includes(`href="/${page}"`))
    expect(card, page).toBeDefined()
    expect(visibleText(card!.match(/<h3>([\s\S]*?)<\/h3>/)![1])).toBe(name)
    expect(hrefs(card!)).toEqual([`/${page}`, demoUrl(slug)])
    const img = tags(card!).find((t) => t.name === "img")!
    expect(img.attrs.get("src")).toBe(`/img/demo-${slug}-560.webp`)
    expect(decode(img.attrs.get("alt") ?? "")).toContain(name)
  })

  describe.each(TEMPLATE_PAGES)("%s → %s", (slug, page, name) => {
    const html = readOr(page)
    const main = mainOf(html)
    it("exists, is indexable and is in the sitemap", () => {
      expect(PAGES).toContain(page)
      expect(html).not.toMatch(/<meta name="robots"/)
      expect(sitemap).toContain(`<loc>https://echo9.net/${page}</loc>`)
    })
    it("breadcrumb links back to the gallery, and the page links the gallery from its related list", () => {
      expect(main).toMatch(/<nav class="crumbs" aria-label="Breadcrumb">[\s\S]*?<a href="\/templates\.html">Templates<\/a>/)
      expect(main.match(/<ul class="related">([\s\S]*?)<\/ul>/)![1]).toContain('href="/templates.html"')
    })
    it("shows the live demo's screenshot as the high-priority image, with alt text that names the template", () => {
      const imgs = tags(main).filter((t) => t.name === "img")
      expect(imgs.map((t) => t.attrs.get("src"))).toEqual([`/img/demo-${slug}-1120.webp`])
      expect(imgs[0].attrs.get("fetchpriority")).toBe("high")
      expect(imgs[0].attrs.has("loading")).toBe(false)
      expect(decode(imgs[0].attrs.get("alt") ?? "")).toContain(`The ${name} demo`)
      const pre = tags(html).filter((t) => t.name === "link" && t.attrs.get("as") === "image")
      expect(pre.map((t) => t.attrs.get("imagesrcset"))).toEqual([imgs[0].attrs.get("srcset")])
    })
    it("links only its own demo host, with plain links (no nofollow), and has a Start with this template CTA to signup", () => {
      const demos = hrefs(main).filter((h) => /^https:\/\/[a-z-]+\.echo9\.net\//.test(h) && !/^https:\/\/(app|www)\./.test(h))
      expect(new Set(demos)).toEqual(new Set([demoUrl(slug)]))
      for (const t of tags(main).filter((t) => t.name === "a" && (t.attrs.get("href") ?? "").startsWith(demoUrl(slug)))) {
        expect(t.attrs.get("rel") ?? "").not.toMatch(/nofollow|ugc|sponsored/)
      }
      const ctas = [...main.matchAll(/<a\s[^>]*href="https:\/\/app\.echo9\.net\/signup"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => visibleText(m[1]))
      expect(ctas).toContain("Start with this template")
    })
    it("lists the demo's pages, from demo-sites/content (so the page can't drift from the demo)", () => {
      const doc = JSON.parse(fs.readFileSync(path.resolve(LANDING, `../demo-sites/content/${slug}.json`), "utf8")) as {
        pages: { title: string; seo: { noindex?: boolean } }[]
      }
      const expected = doc.pages.filter((p) => !p.seo.noindex).map((p) => p.title)
      const dts = [...main.matchAll(/<dt>([\s\S]*?)<\/dt>/g)].map((m) => decode(m[1]))
      expect(dts).toEqual(expected)
    })
    it("the demo link under the page list is a light-ground link, not the dark-ground .text-cta (review of #192)", () => {
      const sec = main.match(/<section class="section tpl-demo-section"[\s\S]*?<\/section>/)![0]
      expect(sec).not.toMatch(/class="text-cta"/)
      expect(sec).toMatch(new RegExp(`<p class="tpl-pages-link"><a href="${demoUrl(slug).replace(/\./g, "\\.")}">`))
    })
    it("Keep reading items are one link of at most 20 words each", () => {
      const items = [...main.match(/<ul class="related">([\s\S]*?)<\/ul>/)![1].matchAll(/<li>([\s\S]*?)<\/li>/g)].map((m) => m[1])
      expect(items.length).toBeGreaterThanOrEqual(2)
      for (const it of items) {
        expect(it.trim(), it).toMatch(/^<a href="\/[a-z-]+\.html">[\s\S]*<\/a>$/)
        expect([...it.matchAll(/<a\b/g)]).toHaveLength(1)
        expect(words(it).length, it).toBeLessThanOrEqual(20)
      }
    })
    it("has at least 300 words in <main>, without the related links", () => {
      expect(words(copyOf(html)).length).toBeGreaterThanOrEqual(300)
    })
  })

  it("the band intent page and the music template page link each other", () => {
    expect(mainOf(readOr("music-website-template.html"))).toContain('href="/musician-website.html"')
    expect(readOr("musician-website.html")).toContain('href="/templates.html"')
    expect(mainOf(readOr("musician-website.html"))).toContain('href="/music-website-template.html"')
  })
})

// --- JIN-426: owner's legal and positioning direction (JIN-378 comment fa934f41) ------------------

/** Any AWS region code ("us-east-1", "ca-central-1", "eu-west-2", …) or the word "region". */
const AWS_REGION = /\b(?:us|eu|ap|ca|sa|me|af|il|mx|cn)-(?:gov-)?(?:north|south|east|west|central)(?:east|west)?-\d\b|\bregions?\b/i
const BRITISH_COLUMBIA = /british\s+columbia|\bOIPC\b|\bB\.C\.(?=\s|$)/i
/** Bare "BC" is checked case-sensitively, so words like "abc" or "bc" in a URL don't trip it. */
const BARE_BC = /\bBC\b/
const NO_PAID_PLANS = /no[\s-]+paid[\s-]+plans?|no-paid-plans/i
const SLA_CLAIMS = /\bSLA\b|service[\s-]+level|\buptime\b|99\.\d/i
const legalText = (page: string) => html_decode(stripComments(read(page)))

describe("legal pages follow the owner's direction (JIN-426)", () => {
  it("the legal guard patterns catch what they should and leave ordinary words alone", () => {
    for (const s of ["us-east-1", "the ca-central-1 region", "eu-west-2", "ap-southeast-2", "us-gov-west-1", "AWS region"]) expect(s).toMatch(AWS_REGION)
    for (const s of ["Amazon Web Services (AWS)", "user-east", "regional"]) expect(s).not.toMatch(AWS_REGION)
    for (const s of ["British Columbia", "British&nbsp;Columbia", "the OIPC"]) expect(html_decode(s)).toMatch(BRITISH_COLUMBIA)
    for (const s of ["a BC court", "BC, Canada"]) expect(s).toMatch(BARE_BC)
    for (const s of ["abc", "bc", "BCD"]) expect(s).not.toMatch(BARE_BC)
    for (const s of ["no paid plans", "No paid plan", 'id="no-paid-plans"', "no&nbsp;paid plans"]) expect(html_decode(s)).toMatch(NO_PAID_PLANS)
    for (const s of ["an SLA", "service level agreement", "99.9% uptime"]) expect(s).toMatch(SLA_CLAIMS)
  })
  it("privacy.html names no AWS region and does not claim British Columbia", () => {
    expect(legalText("privacy.html").match(new RegExp(AWS_REGION.source, "gi"))).toBeNull()
    expect(legalText("privacy.html").match(new RegExp(BRITISH_COLUMBIA.source, "gi"))).toBeNull()
    expect(visibleText(legalText("privacy.html")).match(new RegExp(BARE_BC.source, "g"))).toBeNull()
  })
  it("privacy.html still names AWS as the infrastructure provider", () => {
    expect(legalText("privacy.html")).toMatch(/<strong>Amazon Web Services \(AWS\)<\/strong> stores and serves everything/)
  })
  it.each(["privacy.html", "terms.html"])("%s never says 'no paid plans'", (page) => {
    expect(legalText(page).match(new RegExp(NO_PAID_PLANS.source, "gi"))).toBeNull()
  })
  // infra/tests/site-404-edge.test.mjs relies on these two statements (no hosted-site visit logging).
  it("privacy.html keeps the no-visit-logging and ~90-day log retention statements", () => {
    const t = legalText("privacy.html")
    expect(t).toContain("9host doesn't collect analytics about you or keep a log of your visit")
    expect(t).toContain("<strong>Application logs</strong> are kept for about 90 days, then deleted.")
  })
  // Embeds (YouTube, Vimeo, Maps) bring third-party scripts and cookies, so the claim is scoped to what 9host adds (Capper, PR #194).
  // Aurelius m7 (JIN-539): "of their own" plus a pointer to the Embeds section.
  it("privacy.html scopes the no-scripts/no-cookies statement and points to the Embeds section", () => {
    const t = visibleText(legalText("privacy.html"))
    expect(t).toContain("echo9.net and hosted sites run no scripts and set no cookies of their own (see \"Embeds and outside content on hosted sites\" below).")
    expect(legalText("privacy.html")).toMatch(/set no cookies of their own \(see <a href="#embeds-and-outside-content-on-hosted-sites">/)
    expect(t).not.toMatch(/hosted sites run no scripts and set no cookies\./)
  })
  // Aurelius B1 (JIN-539): a cross-border disclosure that names no region or country.
  it("privacy.html discloses that providers store and process information outside Canada", () => {
    const t = visibleText(legalText("privacy.html"))
    expect(t).toContain("outside Canada")
    expect(t).toContain("These providers store and process information outside Canada. It may be subject to the laws of other countries, including lawful access by their courts and authorities.")
  })
  // Aurelius M1 (JIN-539): a complaint route with no provincial regulator named.
  it("privacy.html names the federal Privacy Commissioner and the local regulator as complaint routes", () => {
    expect(visibleText(legalText("privacy.html"))).toContain(
      "If you are not satisfied with our answer, you can complain to the Office of the Privacy Commissioner of Canada, or to the privacy regulator where you live.",
    )
  })
  // Aurelius M2 (JIN-539): the trust row claims only what 9host controls.
  it("index.html trust row says 'No ads added by 9host', not 'No ads on any site'", () => {
    expect(read("index.html")).toContain("<li>No ads added by 9host</li>")
    expect(read("index.html")).not.toContain("No ads on any site")
  })
  it.each(["privacy.html", "terms.html"])("%s copy and <head> are the owner-approved text (hash pin)", (page) => {
    expect(copyHash(read(page)), "copy changed: update APPROVED_COPY only with an owner-approved copy gate").toBe(APPROVED_COPY[page])
  })
  // Owner (JIN-530 card 4f8e35d4): drop BC from the intro, keep the BC governing-law and courts clause.
  it("terms.html names British Columbia only in the governing-law section", () => {
    const t = legalText("terms.html")
    const law = t.match(/<h2 id="governing-law">[\s\S]*?(?=<h2 )/)?.[0] ?? ""
    expect(law).toContain("governed by the laws of the Province of British Columbia")
    expect(law).toContain("goes to the courts of British Columbia")
    expect(t.replace(law, "").match(new RegExp(BRITISH_COLUMBIA.source, "gi"))).toBeNull()
    expect(visibleText(t.replace(law, "")).match(new RegExp(BARE_BC.source, "g"))).toBeNull()
  })
  it("terms.html keeps 'as is' and 'as available' and mentions no SLA or uptime", () => {
    expect(legalText("terms.html")).toContain('9host is provided "as is" and "as available".')
    expect(legalText("terms.html").match(new RegExp(SLA_CLAIMS.source, "gi"))).toBeNull()
  })
})

describe("positioning: rock solid, ad-free hosting (owner, JIN-378 fa934f41; JIN-426)", () => {
  it("'ad-free' is the one 'free' compound the price guard allows", () => {
    for (const s of ["ad-free hosting", "Ad free", "ad&#8209;free"]) expect(html_decode(s)).not.toMatch(FREE_WORDS)
    for (const s of ["free hosting", "ad-free and free", "bad-free", "add free"]) expect(s).toMatch(FREE_WORDS)
  })
  it.each(["index.html", "features.html"])("%s says 'rock solid hosting' and 'no ads' or 'ad-free' in its visible copy", (page) => {
    const text = visibleText(mainOf(read(page))).toLowerCase()
    expect(text).toMatch(/rock[\s-]solid/)
    expect(text).toMatch(/\bno ads\b|\bad-free\b/)
  })
})
