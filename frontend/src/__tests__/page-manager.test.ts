import { describe, expect, it } from "vitest"
import {
  SEO_DESCRIPTION_MAX,
  SEO_TITLE_MAX,
  arrangePages,
  effectiveHome,
  emptySeoForm,
  hasCustomMenu,
  homePayload,
  moveItem,
  orderPayload,
  seoCount,
  seoFormFrom,
  seoPayload,
  seoText,
  serpPreview,
  socialPreview,
  truncate,
} from "@/lib/page-manager"

const pages = (...paths: string[]) => paths.map((path) => ({ path, title: path.toUpperCase(), status: "DRAFT" }))

describe("arrangePages (mirrors page_manager.arrange order)", () => {
  it("keeps API order (path order) with no page_order", () => {
    expect(arrangePages(pages("about", "contact", "team"), undefined).map((p) => p.path)).toEqual([
      "about",
      "contact",
      "team",
    ])
  })
  it("puts listed pages first, then the rest in path order; unknown paths are skipped", () => {
    const out = arrangePages(pages("team", "about", "contact", "zeta"), ["contact", "gone", "team"])
    expect(out.map((p) => p.path)).toEqual(["contact", "team", "about", "zeta"])
  })
})

describe("moveItem", () => {
  it("moves an item to a new index", () => {
    expect(moveItem(["a", "b", "c", "d"], 0, 2)).toEqual(["b", "c", "a", "d"])
    expect(moveItem(["a", "b", "c", "d"], 3, 0)).toEqual(["d", "a", "b", "c"])
  })
  it("clamps out-of-range targets and returns the same list for no-ops", () => {
    const list = ["a", "b"]
    expect(moveItem(list, 0, -1)).toBe(list)
    expect(moveItem(list, 1, 5)).toBe(list)
    expect(moveItem(list, 1, 1)).toBe(list)
  })
})

describe("orderPayload (site PUT body)", () => {
  it("sends every stored path, _home included, in the shown order", () => {
    expect(orderPayload(pages("_home", "contact", "about"))).toEqual({ page_order: ["_home", "contact", "about"] })
  })
})

describe("home", () => {
  it("defaults to _home on blocks sites and to the page list (null) on rich-text sites", () => {
    expect(effectiveHome({ editor: "blocks" }, pages("_home", "about"))).toBe("_home")
    expect(effectiveHome({ editor: "richtext" }, pages("about"))).toBeNull()
    expect(effectiveHome({}, pages("about"))).toBeNull()
  })
  it("follows home_page when that page exists, else falls back", () => {
    expect(effectiveHome({ editor: "blocks", home_page: "about" }, pages("_home", "about"))).toBe("about")
    expect(effectiveHome({ editor: "blocks", home_page: "gone" }, pages("_home", "about"))).toBe("_home")
    expect(effectiveHome({ home_page: "about" }, pages("about"))).toBe("about")
  })
  it("set as home: _home and null clear the pointer", () => {
    expect(homePayload("about")).toEqual({ home_page: "about" })
    expect(homePayload("_home")).toEqual({ home_page: null })
    expect(homePayload(null)).toEqual({ home_page: null })
  })
})

describe("hasCustomMenu", () => {
  it("is true only when the site menu lists items", () => {
    expect(hasCustomMenu(undefined)).toBe(false)
    expect(hasCustomMenu({ nav: null })).toBe(false)
    expect(hasCustomMenu({ nav: { items: [] } })).toBe(false)
    expect(hasCustomMenu({ nav: { items: [{ link: { kind: "home" } }] } })).toBe(true)
  })
})

describe("SEO fields and limits", () => {
  it("limits match the API", () => {
    expect(SEO_TITLE_MAX).toBe(70)
    expect(SEO_DESCRIPTION_MAX).toBe(200)
  })
  it("seoText collapses whitespace like the API", () => {
    expect(seoText("  Hello \n  world\t ")).toBe("Hello world")
  })
  it("seoCount counts the collapsed text and flags over-limit", () => {
    expect(seoCount("a  b", SEO_TITLE_MAX)).toEqual({ length: 3, max: 70, over: false })
    expect(seoCount("x".repeat(71), SEO_TITLE_MAX)).toEqual({ length: 71, max: 70, over: true })
  })
  it("seoFormFrom reads stored seo; emptySeoForm is blank", () => {
    expect(seoFormFrom(undefined)).toEqual(emptySeoForm())
    expect(seoFormFrom({ title: "T", image: { media_id: "m1" }, noindex: true })).toEqual({
      title: "T",
      description: "",
      imageId: "m1",
      noindex: true,
    })
  })
})

describe("seoPayload", () => {
  it("an empty panel on a page without seo sends nothing", () => {
    expect(seoPayload(emptySeoForm(), undefined)).toBeUndefined()
    expect(seoPayload({ title: "   ", description: "\n", imageId: null, noindex: false }, undefined)).toBeUndefined()
  })
  it("clearing every field of stored seo sends null (removes it)", () => {
    expect(seoPayload(emptySeoForm(), { title: "Old" })).toBeNull()
  })
  it("sends only the set fields, normalized", () => {
    expect(
      seoPayload({ title: " Our  team ", description: "", imageId: "m1", noindex: false }, undefined)
    ).toEqual({ title: "Our team", image: { media_id: "m1" } })
    expect(seoPayload({ title: "", description: "D", imageId: null, noindex: true }, undefined)).toEqual({
      description: "D",
      noindex: true,
    })
  })
  it("an unchanged panel sends nothing", () => {
    const stored = { title: "T", description: "D", image: { media_id: "m1" }, noindex: true }
    expect(seoPayload(seoFormFrom(stored), stored)).toBeUndefined()
  })
})

describe("truncate", () => {
  it("leaves short text alone", () => {
    expect(truncate("Short", 10)).toBe("Short")
    expect(truncate("x".repeat(10), 10)).toBe("x".repeat(10))
  })
  it("cuts at a word boundary and adds an ellipsis within the limit", () => {
    const out = truncate("The quick brown fox jumps over the lazy dog", 20)
    expect(out).toBe("The quick brown fox…")
    expect(out.length).toBeLessThanOrEqual(20)
  })
  it("hard-cuts a single long word", () => {
    expect(truncate("abcdefghijklmnop", 8)).toBe("abcdefg…")
  })
})

describe("previews", () => {
  const site = { name: "Acme Bakery", slug: "acme" }
  it("search result: SEO title, URL breadcrumb and description, truncated", () => {
    const p = serpPreview({ title: "x ".repeat(50), description: "word ".repeat(60) }, { path: "about", title: "About" }, site, false)
    expect(p.title.length).toBeLessThanOrEqual(60)
    expect(p.title.endsWith("…")).toBe(true)
    expect(p.description.length).toBeLessThanOrEqual(160)
    expect(p.description.endsWith("…")).toBe(true)
    expect(p.url).toBe("acme.echo9.net › about")
  })
  it("falls back to 'Title — Site' like the renderer, and the home page shows the bare host", () => {
    const p = serpPreview({ title: "", description: "" }, { path: "about", title: "About" }, site, true)
    expect(p.title).toBe("About — Acme Bakery")
    expect(p.description).toBe("")
    expect(p.url).toBe("acme.echo9.net")
  })
  it("a demoted _home is shown at its public path", () => {
    const p = serpPreview({ title: "", description: "" }, { path: "_home", public_path: "welcome", title: "Welcome" }, site, false)
    expect(p.url).toBe("acme.echo9.net › welcome")
  })
  it("social card: host, title and a shorter description", () => {
    const c = socialPreview({ title: "T", description: "word ".repeat(60) }, { path: "about", title: "About" }, site)
    expect(c.host).toBe("acme.echo9.net")
    expect(c.title).toBe("T")
    expect(c.description.length).toBeLessThanOrEqual(110)
  })
})
