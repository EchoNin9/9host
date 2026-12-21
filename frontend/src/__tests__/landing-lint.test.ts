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
  it("finds the five landing pages", () => {
    for (const f of ["index.html", "features.html", "404.html", "privacy.html", "terms.html"]) {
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

    it("every url is the page canonical; every echo9.net URL resolves; other URLs are only the GitHub sameAs", () => {
      walkJson(block, (k, v) => {
        if (k === "url") expect(v).toBe(canonical)
      })
      const urls = JSON.stringify(block).match(/https?:\/\/[^"]+/g) ?? []
      for (const u of urls.filter((u) => u.startsWith("https://echo9.net/"))) {
        expect(resolves(targetFile(new URL(u).pathname, page)!), u).toBe(true)
      }
      expect(urls.filter((u) => !u.startsWith("https://echo9.net/") && u !== "https://schema.org" && u !== "https://github.com/EchoNin9")).toEqual([])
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

  it("Organization: visible names, sameAs only the GitHub org, no logo until the owner supplies one", () => {
    expect(one("Organization")).toEqual({
      "@type": "Organization",
      "@id": "https://echo9.net/#organization",
      name: "Echo9",
      legalName: "Echo9 Solutions",
      url: "https://echo9.net/",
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
