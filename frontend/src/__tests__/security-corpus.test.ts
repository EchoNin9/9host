/**
 * T-59 security corpus, client side: the editor canvas and the admin previews never turn tenant input
 * into script. Pairs with api/tests/test_security_corpus.py (the published-site side).
 *
 * - sanitizeHtml (the DOM port of api/html_sanitizer) strips every script vector in the corpus.
 * - The srcdoc preview documents escape tenant text and can't be broken out of their <style>.
 * - Every raw-HTML sink (dangerouslySetInnerHTML) is pinned to a reviewed list, and every srcDoc
 *   iframe is sandboxed without allow-scripts, so a new sink fails here until someone reviews it.
 */
import fs from "node:fs"
import path from "node:path"
import { createElement, Fragment } from "react"
import { describe, expect, it } from "vitest"
import { render } from "@testing-library/react"
import { buildEnv, isDangerousUrl, sanitizeHtml } from "../editor/block-env"
import { renderItems } from "../editor/blocks"
import { MENU_ICON, previewDocument } from "../components/site-style/preview-document"
import { chromePreviewDocument, HEADER_CROP_CSS } from "../components/site-chrome/chrome-preview-document"

const PAYLOADS = [
  "<script>alert(1)</script>",
  '"><img src=x onerror=alert(1)>',
  "'><svg onload=alert(1)>",
  '" onmouseover="alert(1)" x="',
  "</style><script>alert(1)</script>",
  ";}body{display:none}",
  "url(javascript:alert(1))",
  "@import url(//evil.example/x.css);",
  '<a href="javascript:alert(1)">x</a>',
  '<a href=" JaVa&#x09;ScRiPt:alert(1)">x</a>',
  '<a href="vbscript:msgbox(1)">x</a>',
  '<a href="data:text/html,<script>alert(1)</script>">x</a>',
  '<iframe src="https://evil.example"></iframe>',
  '<object data="x"></object><embed src="x">',
  '<p style="background:url(//evil.example/x)">x</p>',
  '<p class="evil" id="evil">x</p>',
  "<math><mtext><table><mglyph><style><img src=x onerror=alert(1)>",
  "<svg><foreignObject><img src=x onerror=alert(1)></foreignObject></svg>",
  "<noscript><p title=\"</noscript><img src=x onerror=alert(1)>\">",
  "<form action=\"javascript:alert(1)\"><button>x</button></form>",
  "<base href=\"https://evil.example/\">",
  "<meta http-equiv=\"refresh\" content=\"0;url=https://evil.example\">",
  "a\u0000b‮evil",
]

function problems(doc: Document | DocumentFragment | Element): string[] {
  const out: string[] = []
  const root = "querySelectorAll" in doc ? doc : (doc as Document)
  root.querySelectorAll("script, iframe, object, embed, base, form, meta[http-equiv], svg, math").forEach((el) =>
    out.push(`<${el.tagName.toLowerCase()}>`))
  root.querySelectorAll("*").forEach((el) => {
    for (const attr of Array.from(el.attributes)) {
      if (attr.name.startsWith("on")) out.push(`${el.tagName} ${attr.name}`)
      if (["href", "src", "action", "formaction", "xlink:href"].includes(attr.name) && isDangerousUrl(attr.value))
        out.push(`${el.tagName} ${attr.name}=${attr.value}`)
    }
  })
  return out
}

describe("sanitizeHtml (editor rich text) strips every script vector", () => {
  it.each(PAYLOADS)("%s", (payload) => {
    const tpl = document.createElement("template")
    tpl.innerHTML = sanitizeHtml(payload)
    expect(problems(tpl.content)).toEqual([])
    tpl.content.querySelectorAll("*").forEach((el) => {
      expect(el.hasAttribute("style")).toBe(false)
      expect(el.hasAttribute("class")).toBe(false)
      expect(el.hasAttribute("id")).toBe(false)
    })
  })
})

describe("isDangerousUrl matches the Python sanitizer on obfuscated schemes", () => {
  it.each([
    "javascript:alert(1)", "JAVASCRIPT:alert(1)", " javascript:alert(1)", "java\tscript:alert(1)",
    "&#106;avascript:alert(1)", "jav&#x09;ascript:alert(1)", "%6Aavascript:alert(1)",
    "vbscript:msgbox(1)", "data:text/html,<script>alert(1)</script>", "java\u0000script:alert(1)",
    "java\u0001script:alert(1)", "java\u007fscript:alert(1)", "java\u0085script:alert(1)",
  ])("%j is dangerous", (url) => {
    expect(isDangerousUrl(url)).toBe(true)
  })
  it.each(["https://example.com/", "/about/", "mailto:a@b.c", "#top"])("%j is fine", (url) => {
    expect(isDangerousUrl(url)).toBe(false)
  })
})

describe("Embed tolerates tampered provider values (T-59b F-10)", () => {
  it.each(["constructor", "__proto__", "toString", "hasOwnProperty", "evil"])("provider %j renders nothing", (provider) => {
    const items = [{ type: "Embed", props: { id: "e1", provider, embed_id: "dQw4w9WgXcQ" } }]
    const { container } = render(createElement(Fragment, null, ...renderItems(items, buildEnv({}))))
    expect(container.querySelector("iframe")).toBeNull()
  })
})

const parse = (html: string) => new DOMParser().parseFromString(html, "text/html")

/**
 * The Style sample's Menu button (JIN-194) carries Python's constant MENU_ICON, the only <svg> the
 * sample may contain. Pin it, then drop it so problems() still flags any other svg.
 */
function withoutMenuIcon(doc: Document): Document {
  const svgs = doc.querySelectorAll("svg")
  expect(svgs.length).toBe(1)
  expect(svgs[0].parentElement?.matches("details.site-menu > summary.site-menu__toggle")).toBe(true)
  expect(svgs[0].outerHTML).toBe(parse(MENU_ICON).querySelector("svg")!.outerHTML)
  svgs[0].remove()
  return doc
}

const chromeDoc = (crop: "page" | "header", css = "", html = "") =>
  chromePreviewDocument({ cssHref: "/x.css", css, headerHtml: `<header>${html}</header>`, footerHtml: "<footer></footer>", crop })

describe("srcdoc preview documents escape tenant text", () => {
  it.each(PAYLOADS)("site name %s", (siteName) => {
    const doc = withoutMenuIcon(parse(previewDocument({ cssHref: "/api/templates/x/css", siteName, logoUrl: siteName, css: "" })))
    expect(problems(doc)).toEqual([])
    // The HTML parser drops NUL from text; everything else round-trips as text.
    expect(doc.querySelector(".site-title")?.textContent).toBe(siteName.replace(/\u0000/g, ""))
  })

  it("the Style sample's Menu button is the static chrome.py structure, closed", () => {
    const doc = parse(previewDocument({ cssHref: "/x.css", siteName: "<b>S</b>", logoUrl: null, css: "" }))
    const menu = doc.querySelector("header.site-header > details.site-menu") as HTMLDetailsElement
    expect(menu.open).toBe(false)
    expect(menu.querySelector(":scope > summary.site-menu__toggle")?.textContent).toBe("Menu")
    const links = [...menu.querySelectorAll(":scope > nav.site-menu__nav[aria-label=Main] > ul > li > a")].map((a) => a.textContent)
    expect(links).toEqual(["About", "Services", "Blog", "Contact"])
    expect(problems(withoutMenuIcon(doc))).toEqual([])
  })

  it.each(["</style><script>alert(1)</script>", "</STYLE ><img src=x onerror=alert(1)>"])("css %s can't leave <style>", (css) => {
    for (const html of [previewDocument({ cssHref: "/x.css", siteName: "S", logoUrl: null, css }), chromeDoc("page", css)]) {
      const doc = parse(html)
      expect(problems(doc.querySelector("svg") ? withoutMenuIcon(doc) : doc)).toEqual([])
      expect(doc.querySelectorAll("style").length).toBe(1)
    }
    // Header crop (JIN-194): a second, static <style> follows the patched one, and nothing else.
    const doc = parse(chromeDoc("header", css))
    expect(problems(doc)).toEqual([])
    const styles = doc.querySelectorAll("style")
    expect(styles.length).toBe(2)
    expect(styles[1].textContent).toBe(HEADER_CROP_CSS)
    expect(styles[1].attributes.length).toBe(0)
  })

  it.each(PAYLOADS)("header crop document keeps server header markup inert: %s", (payload) => {
    // The header is Python's escaped markup; the crop variant adds no sink of its own.
    const esc = payload.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;")
    const doc = parse(chromeDoc("header", "", `<span class="site-title">${esc}</span>`))
    expect(problems(doc)).toEqual([])
    expect(doc.querySelector(".site-title")?.textContent).toBe(payload.split("\u0000").join(""))
    expect(doc.querySelector("main, footer, .b-hero")).toBeNull()
  })

  it("the stylesheet href is attribute-escaped", () => {
    for (const html of [
      previewDocument({ cssHref: '/x.css"><script>alert(1)</script>', siteName: "S", logoUrl: null, css: "" }),
      chromePreviewDocument({ cssHref: '/x.css"><script>alert(1)</script>', css: "", headerHtml: "", footerHtml: "", crop: "header" }),
    ]) {
      const doc = parse(html)
      expect(problems(doc.querySelector("svg") ? withoutMenuIcon(doc) : doc)).toEqual([])
      expect(doc.querySelectorAll("link").length).toBe(1)
    }
  })
})

// --- raw-HTML sinks: pinned, reviewed list ---------------------------------------------------------

const SRC = path.resolve(__dirname, "..")

function sourceFiles(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) return e.name === "__tests__" ? [] : sourceFiles(p)
    return /\.(ts|tsx)$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [p] : []
  })
}

/** Reviewed in T-59. Each sink's input is sanitizeHtml output or a constant SVG looked up by enum. */
const REVIEWED_SINKS: Record<string, number> = {
  "editor/blocks.tsx": 1, // RichText: richTextHtml -> sanitizeHtml
  "editor/new-blocks.tsx": 3, // svg() helper (constant icon/social SVG + escapeHtml label); FAQ answer and ImageText html via richTextHtml
  "editor/new-block-fields.tsx": 1, // icon picker: constant SVG
  "pages/site-header-footer.tsx": 1, // SOCIAL_SVG[network]: constant
}

describe("raw-HTML sinks in the admin SPA", () => {
  const files = sourceFiles(SRC)

  it("dangerouslySetInnerHTML only where reviewed", () => {
    const found: Record<string, number> = {}
    for (const f of files) {
      const n = (fs.readFileSync(f, "utf8").match(/dangerouslySetInnerHTML/g) || []).length
      if (n) found[path.relative(SRC, f).split(path.sep).join("/")] = n
    }
    expect(found).toEqual(REVIEWED_SINKS)
  })

  it("no innerHTML / outerHTML / insertAdjacentHTML / document.write outside the sanitizer", () => {
    const hits: string[] = []
    for (const f of files) {
      const rel = path.relative(SRC, f).split(path.sep).join("/")
      fs.readFileSync(f, "utf8").split("\n").forEach((line, i) => {
        if (/\.(innerHTML|outerHTML)\s*=(?!=)|insertAdjacentHTML|document\.write/.test(line)) hits.push(`${rel}:${i + 1}`)
      })
    }
    // block-env.ts: a <textarea> to decode entities, and the inert <template> sanitizeHtml parses into.
    // chrome-preview.tsx: swaps the server-rendered header/footer inside the sandboxed (no-scripts) iframe.
    expect(hits.map((h) => h.replace(/:\d+$/, ""))).toEqual([
      "components/site-chrome/chrome-preview.tsx", "editor/block-env.ts", "editor/block-env.ts",
    ])
  })

  it("every srcDoc iframe is sandboxed without allow-scripts", () => {
    const bad: string[] = []
    let count = 0
    for (const f of files) {
      const src = fs.readFileSync(f, "utf8")
      for (const m of src.matchAll(/<iframe\b[^>]*>/gs)) {
        if (!/srcDoc=/.test(m[0])) continue
        count++
        const sandbox = m[0].match(/sandbox="([^"]*)"/)
        if (!sandbox || /allow-scripts|allow-top-navigation|allow-popups|allow-forms/.test(sandbox[1]))
          bad.push(`${path.relative(SRC, f)}: ${m[0].replace(/\s+/g, " ").slice(0, 120)}`)
      }
    }
    expect(count).toBeGreaterThan(0)
    expect(bad).toEqual([])
  })
})

// --- no third-party font requests (T-59b F-2, ADR-0004 §2.3) ----------------------------------------
// Puck copies every host <link rel="stylesheet"> into the canvas iframe, so the admin shell's font
// links end up in the canvas. The admin UI and the landing site self-host their fonts.

const REPO = path.resolve(__dirname, "../../..")
// Every landing page and stylesheet by glob (JIN-167), recursively (JIN-399, JIN-397 M4), so a new
// page can't skip the check, even in a subdirectory.
const LANDING_FILES = (fs.readdirSync(path.join(REPO, "landing"), { recursive: true }) as string[])
  .map((f) => f.split(path.sep).join("/"))
  .filter((f) => f.endsWith(".html") || f.endsWith(".css"))
  .sort()
  .map((f) => `landing/${f}`)
const SHELL_FILES = ["frontend/index.html", "frontend/src/index.css", "frontend/src/app-fonts.css", ...LANDING_FILES]
const THIRD_PARTY = /fonts\.googleapis\.com|fonts\.gstatic\.com|use\.typekit\.net|fonts\.bunny\.net|@import\s+url\(\s*["']?(https?:)?\/\//i

describe("admin and landing fonts are self-hosted", () => {
  it("covers every landing page by glob", () => {
    for (const f of ["index.html", "features.html", "404.html", "privacy.html", "terms.html", "site-v2.css"]) {
      expect(SHELL_FILES).toContain(`landing/${f}`)
    }
  })

  it.each(SHELL_FILES)("%s has no third-party font host", (rel) => {
    const src = fs.readFileSync(path.join(REPO, rel), "utf8")
    expect(src).not.toMatch(THIRD_PARTY)
    expect(src).not.toMatch(/<link[^>]+rel=["']?preconnect/i)
  })

  it.each([["frontend/src/app-fonts.css", ["Geist", "Geist Mono"]], ["landing/site-v2.css", ["Geist", "Geist Mono", "Instrument Serif"]]] as const)(
    "%s declares its families with local woff2 files that exist",
    (rel, families) => {
      const css = fs.readFileSync(path.join(REPO, rel), "utf8")
      const faces = [...css.matchAll(/@font-face\s*{([^}]*)}/g)].map((m) => m[1])
      for (const fam of families) expect(faces.some((f) => f.includes(`font-family: "${fam}"`))).toBe(true)
      const urls = faces.flatMap((f) => [...f.matchAll(/url\(\s*"([^"]+)"\s*\)/g)].map((m) => m[1]))
      expect(urls.length).toBeGreaterThan(0)
      for (const u of urls) {
        expect(u).toMatch(/^\.{0,2}\/?[\w./-]+\.woff2$/)
        expect(fs.existsSync(path.resolve(path.dirname(path.join(REPO, rel)), u))).toBe(true)
      }
    },
  )
})
