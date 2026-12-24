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
  it("finds the landing pages, including the wave A intent pages and the wave B hub pages", () => {
    // A contains-list, not a count: a deleted page fails here (JIN-419 S5).
    for (const f of ["index.html", "features.html", "404.html", "privacy.html", "terms.html", "website-builder.html", "custom-domain.html", "musician-website.html", "ai.html", "leadership.html"]) {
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

  describe.each(["index.html", "features.html", "ai.html", "leadership.html"])("%s", (page) => {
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
const SAME_AS = ["https://github.com/EchoNin9", "https://github.com/adamjinks"]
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
      // JIN-402: the owner added the adamjinks GitHub profile (JIN-396 card e46b0154, "profiles").
      sameAs: ["https://github.com/EchoNin9", "https://github.com/adamjinks"],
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
const MARKETING = ["index.html", "features.html", "website-builder.html", "custom-domain.html", "musician-website.html"]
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

/** Owner card 7aab7d68 (dont_claim): no price-like wording on the marketing pages, anywhere in the source. */
const FREE_WORDS =
  /\bfree\b|no[ -](?:extra |additional )?(?:cost|charge|fee)s?\b|without (?:a )?(?:charge|cost|fee)|costs? nothing|\$0\b|\bgratis\b|\bcomplimentary\b/i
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

// --- JIN-403 (batch 5 wave B): Echo9 hub pages /ai.html and /leadership.html ---------------------
// Plan rev 2 on JIN-403, adopting Aurelius's gap review JIN-419 (B1–B2, S1–S10, N1–N3).
// Owner decisions (JIN-403 comment 92fceba1): flat .html pages; ai.html linked from the footer;
// leadership.html in the sitemap but linked from nowhere, topic-only, no offer of any kind.

const HUB = ["ai.html", "leadership.html"]
/** Neutral Echo9 share card for the hub pages: the 9host card would mislabel them (JIN-419 S10). */
const HUB_OG = "https://echo9.net/og-echo9.png"
/** Non-breaking spaces become plain spaces, so "Echo9&nbsp;Solutions" can't dodge a phrase guard (JIN-433 S5). */
const nb = (s: string) => s.replace(/\u00a0/g, " ")
const textOf = (html: string) => nb(visibleText(mainOf(html)))
/** Title, description and og:description of a page, decoded and nbsp-normalised. */
const headOf = (html: string) => nb([titleOf(html), meta(html, "description"), meta(html, "og:description")].map((s) => decode(s ?? "")).join(" "))
/** Brand tokens that carry a digit but are names, not figures. */
const BRAND_DIGITS = /echo9\.ai|echo9\.net|echo9|9host/gi
/** Off-site names echo9.ai mentions (vendors, a client, competitors): none belong on echo9.net (JIN-419 S4). */
const THIRD_PARTY =
  /eleven ?labs|11 ?labs|\bclaude\b|\bgpt\b|openai|gemini|\bhum\b|rask|deepdub|heygen|\bveed\b|\bdescript\b|maestra|kapwing|camb\.?ai|dubformer|papercup|panjaya|dubverse|\bvozo\b|zoo digital|stellar suite|ooona|captionhub|anthropic|microsoft|azure|\bgoogle\b/i
/** Anything that would turn the leadership page into an offer, a claim or a quotation (owner decision; JIN-419 S4). */
const LEADERSHIP_BANNED =
  /programme|program|certif|accredit|credential|facilitat|testimonial|price|pricing|\$|\bbook|contact|enrol|regist|sign up|seminar|retreat|workshop|course|coach|consult|client|hogan|\bdisc\b|mbti|myers|briggs|birkman|research|survey|according to|\bsaid\b|\bstud(?:y|ies)\b|percent|%|\b(?:we|our|us|ours|i|my|me)\b|[“”"‘«]|\bsessions?\b|available|on request|get in touch|reach out|e-?mail|@|https?:|www\.|\.(?:com|net|ca|ai)\b|training|offsite|keynote|assessment|\bfees?\b|\brates?\b|cliftonstrengths|enneagram|belbin|situational leadership/i
/** Spelled-out figures: the digit guard can't see them (JIN-433 S7). */
const NUMBER_WORDS =
  /\b(?:twice|double[sd]?|half|halves|hundreds?|thousands?|millions?|billions?|dozens?|ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\b|\btimes (?:faster|cheaper|more|less)\b/i
/**
 * SHA-256 of each hub page's visible <main> text: the owner-approved copy (JIN-433 S6). A word list can't
 * prove a page makes no offer, so any copy change must update this hash in the same PR, where review sees it.
 */
const APPROVED_COPY: Record<string, string> = {
  // Copy submitted to the owner copy gate (JIN-403, after Aurelius JIN-433). If the owner edits it, re-pin here.
  "ai.html": "ab20c5e063cb0127ec5a52a5aea31357671ae9a6a6002a59de7af0c7c73175eb",
  "leadership.html": "0605c3bcb9e2bdef60846967ba30e76a700f1834b9c5af8eb49f6ac2f08c7b02",
}
const copyHash = (html: string) => crypto.createHash("sha256").update(textOf(html)).digest("hex")


describe("wave B hub pages: in the sitemap, indexable (JIN-403)", () => {
  it.each(HUB)("%s exists, has no robots noindex and is listed in the sitemap", (page) => {
    expect(PAGES).toContain(page)
    expect(readOr(page)).not.toMatch(/<meta name="robots"/i)
    expect(readOr("sitemap.xml")).toContain(`<loc>https://echo9.net/${page}</loc>`)
  })
})

describe("hub page head: Echo9 convention and share card (JIN-419 N2, S10)", () => {
  describe.each(HUB)("%s", (page) => {
    const html = readOr(page)
    it("title ends with ' · Echo9', og:site_name is Echo9, og tags mirror the page", () => {
      expect(titleOf(html)).toMatch(/^[^·]+ · Echo9$/)
      expect(meta(html, "og:site_name")).toBe("Echo9")
      expect(meta(html, "og:type")).toBe("website")
      expect(decode(meta(html, "og:title") ?? "")).toBe(titleOf(html))
      expect(decode(meta(html, "og:description") ?? "")).toBe(decode(meta(html, "description") ?? ""))
      expect(meta(html, "og:url")).toBe(canonicalOf(html))
      expect(meta(html, "og:image")).toBe(HUB_OG)
      expect(meta(html, "twitter:card")).toBe("summary_large_image")
    })
    it("carries no JSON-LD (JIN-419 B1: JSON_LD_PAGES stays index.html only)", () => {
      expect(html).not.toContain("application/ld+json")
    })
  })
  it("the Echo9 card's alt describes only the brand mark and name", () => {
    for (const page of HUB) {
      expect(meta(readOr(page), "og:image:alt")).toBe("Echo9: the e9 mark and the name Echo9 in white on a dark background with a mint glow.")
    }
  })
})

describe("hub pages state no figures and no unsupplied claims (JIN-419 S4, S2)", () => {
  describe.each(HUB)("%s", (page) => {
    const html = readOr(page)
    const head = headOf(html)
    it("has no digit in <main>, title or descriptions once brand names are removed", () => {
      expect(`${textOf(html)} ${head}`.replace(BRAND_DIGITS, "").match(/\d+/g)).toBeNull()
    })
    it("has no spelled-out figure either (JIN-433 S7)", () => {
      expect(`${textOf(html)} ${head}`.match(new RegExp(NUMBER_WORDS.source, "gi"))).toBeNull()
    })
    it("<main> has no image, quotation or disclosure element: text that hides in attributes or folds (JIN-433 S6, S7)", () => {
      expect(mainOf(html)).not.toMatch(/<(img|svg|picture|q|cite|details|blockquote)\b/i)
    })
    it("<main> copy is the owner-approved text (hash pin, JIN-433 S6)", () => {
      expect(copyHash(html), "copy changed: update APPROVED_COPY only with an owner-approved copy gate").toBe(APPROVED_COPY[page])
    })
    it("never says free, trial, uptime, SLA, unlimited or guarantee", () => {
      const src = html_decode(stripComments(html))
      expect(src.match(new RegExp(FREE_WORDS.source, "gi"))).toBeNull()
      expect(src.match(new RegExp(FORBIDDEN_CLAIMS.source, "gi"))).toBeNull()
      expect(src.match(/\btrials?\b/gi)).toBeNull()
    })
    it("names no third-party vendor, client or competitor", () => {
      expect(`${textOf(html)} ${head}`.match(new RegExp(THIRD_PARTY.source, "gi"))).toBeNull()
    })
    it("never names the legal entity, a location or 'same team' (owner fact not yet supplied, JIN-419 S3)", () => {
      expect(`${textOf(html)} ${head}`).not.toMatch(/Echo9 Solutions|British Columbia|Canada|Vancouver|same team/i)
    })
  })
  it("the third-party guard catches the names echo9.ai uses", () => {
    for (const s of ["ElevenLabs", "11Labs", "Claude", "GPT-4", "Gemini", "HUM TV", "CAMB.AI", "ZOO Digital", "vs. VEED"]) expect(s).toMatch(THIRD_PARTY)
    for (const s of ["human review", "humble", "rasp", "veeder", "description", "descriptive"]) expect(s).not.toMatch(THIRD_PARTY)
  })
  it("the number-word guard catches spelled-out figures and allows ordinary prose", () => {
    for (const s of ["ten times faster", "halves the cost", "over a hundred languages", "thousands of hours", "twice as fast"]) expect(s).toMatch(NUMBER_WORDS)
    for (const s of ["more than one engine", "one after another", "from one source", "the timing"]) expect(s).not.toMatch(NUMBER_WORDS)
  })
  it("phrase guards see through non-breaking spaces", () => {
    expect(nb(visibleText("<p>Echo9&nbsp;Solutions</p>"))).toMatch(/Echo9 Solutions/)
  })
})

describe("ai.html: a brand-led bridge to echo9.ai (JIN-391, JIN-419 S1)", () => {
  const html = readOr("ai.html")
  const anchors = tags(mainOf(html)).filter((t) => t.name === "a")
  const external = anchors.filter((t) => !isSameOrigin(t.attrs.get("href") ?? ""))

  it("title and h1 lead with the brand and leave echo9.ai's commercial head terms to echo9.ai", () => {
    const t = titleOf(html)
    expect(t).toMatch(/^Echo9 AI\b/)
    expect(t).not.toMatch(/AI subtitling|AI dubbing|localization platform|platform for/i)
    const h1 = visibleText(html.match(/<h1[^>]*>([\s\S]*?)<\/h1>/)?.[1] ?? "")
    expect(h1).toMatch(/Echo9 AI/)
    // JIN-433 N5: the h1 and description are held to the same rule as the title.
    for (const s of [h1, decode(meta(html, "description") ?? "")]) {
      expect(s).not.toMatch(/AI subtitling|AI dubbing|localization platform|platform for/i)
    }
  })

  it("has 300–500 words in <main>", () => {
    const n = words(mainOf(html)).length
    expect(n).toBeGreaterThanOrEqual(300)
    expect(n).toBeLessThanOrEqual(500)
  })

  it("links out only to https://echo9.ai, in a new tab with noopener and an sr-only notice", () => {
    expect(external.length).toBeGreaterThan(0)
    for (const a of external) {
      const u = new URL(a.attrs.get("href")!)
      expect(u.protocol).toBe("https:")
      expect(u.hostname).toBe("echo9.ai")
      expect(u.pathname.endsWith("/"), "trailing-slash form: the bare form 308s").toBe(true)
      expect(a.attrs.get("target")).toBe("_blank")
      expect((a.attrs.get("rel") ?? "").split(/\s+/)).toContain("noopener")
    }
    const opens = [...mainOf(html).matchAll(/<a [^>]*target="_blank"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => m[1])
    for (const inner of opens) expect(inner).toContain('<span class="sr-only"> (opens in a new tab)</span>')
  })

  it("links the echo9.ai home, the consultation page and the dubbing, subbing and managed-services pages", () => {
    const paths = new Set(external.map((a) => new URL(a.attrs.get("href")!).pathname))
    expect([...paths].sort()).toEqual(["/", "/consultation/", "/dubbing/", "/managed-services/", "/subbing/"])
  })

  it("links back to 9host on echo9.net from <main>", () => {
    expect(anchors.some((a) => a.attrs.get("href") === "/")).toBe(true)
  })
})

describe("leadership.html: topic only, no offer (JIN-394, JIN-419 B2, S4, S6)", () => {
  const html = readOr("leadership.html")
  const main = mainOf(html)

  it("<main> has no link, form, button or input: nothing to act on", () => {
    expect(main).not.toMatch(/<(a|form|button|input|select|textarea|iframe)\b/i)
  })

  it("<main> has no blockquote and no offer, credential, price, contact, first-person or named-framework wording", () => {
    expect(main).not.toMatch(/<blockquote/i)
    expect(textOf(html).match(new RegExp(LEADERSHIP_BANNED.source, "gi"))).toBeNull()
  })

  it("<main> never mentions Echo9 or 9host: nothing may tie the topic to an Echo9 offer (JIN-433 S4)", () => {
    expect(textOf(html)).not.toMatch(/echo9|9host/i)
  })

  it("the head says no more than <main> does", () => {
    const head = nb([titleOf(html), meta(html, "description")].map((s) => decode(s ?? "")).join(" "))
    expect(head.match(new RegExp(LEADERSHIP_BANNED.source, "gi"))).toBeNull()
  })

  it("is a real explainer of 500–700 words, with a title and h1 aimed at an informational query", () => {
    const n = words(main).length
    expect(n).toBeGreaterThanOrEqual(500)
    expect(n).toBeLessThanOrEqual(700)
    expect(titleOf(html)).toMatch(/leadership development/i)
    expect(visibleText(html.match(/<h1[^>]*>([\s\S]*?)<\/h1>/)?.[1] ?? "")).toMatch(/leadership development/i)
  })

  it("the banned-word guard catches what it should, and allows plain topic prose", () => {
    for (const s of ["our programme", "We run retreats", "certified facilitators", "Book a call", "$499", "Contact us", "DiSC profile", "MBTI", "Research shows", "“A quote”", "coaching sessions", "past clients",
      // JIN-433 S6 probes that passed the first list:
      "Half-day sessions are available for teams of any size, on request.", "get in touch", "reach out by email", "hello@echo9.net", "echo9.net/leadership-sessions",
      "Training days, offsites, keynotes and leadership assessments", "Fees depend on group size", "rates are quoted per day", "I have led teams", "my approach",
      "Surveys suggest", "research has shown", "As Peter Drucker said", "according to", "‘This changed how the whole team works.’", "CliftonStrengths", "the Enneagram", "Belbin team roles", "Situational Leadership"]) {
      expect(s).toMatch(LEADERSHIP_BANNED)
    }
    for (const s of ["Leaders set direction.", "Feedback works best when it is specific.", "A team discusses trade-offs.", "focus", "status"]) {
      expect(s).not.toMatch(LEADERSHIP_BANNED)
    }
  })
})

describe("leadership.html stays an orphan: sitemap only (owner decision, JIN-419 S5)", () => {
  it.each(PAGES.filter((p) => p !== "leadership.html"))("%s never mentions leadership", (page) => {
    expect(readOr(page).toLowerCase()).not.toContain("leadership")
  })
  it("the sitemap is the one place that lists it", () => {
    expect(readOr("sitemap.xml")).toContain("<loc>https://echo9.net/leadership.html</loc>")
    expect(readOr("robots.txt").toLowerCase()).not.toContain("leadership")
  })
})

describe("footer links the AI page from the Echo9 column (JIN-391, JIN-419 N1)", () => {
  it.each(PAGES.filter((p) => /id="f-echo9"/.test(readOr(p))))("%s", (page) => {
    const col = readOr(page).match(/<h2 id="f-echo9">Echo9<\/h2>([\s\S]*?)<\/nav>/)
    expect(col).not.toBeNull()
    expect(col![1]).toMatch(/<a href="\/ai\.html"( aria-current="page")?>Echo9 AI<\/a>/)
  })
  it("ai.html marks its own footer link as the current page", () => {
    expect(readOr("ai.html")).toContain('<a href="/ai.html" aria-current="page">Echo9 AI</a>')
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
