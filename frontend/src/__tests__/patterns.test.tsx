/**
 * T-54 section patterns and page layouts: parity with the Python renderer (goldens written by
 * api/tests/test_patterns.py), the editor round trip, filtering and insertion helpers.
 */
import { describe, expect, it } from "vitest"
import { render } from "@testing-library/react"
import { buildEnv, type BlockItem } from "@/editor/block-env"
import { BLOCK_DEFAULTS, renderItems } from "@/editor/blocks"
import { toDoc, toPuckData } from "@/editor/puck-config"
import {
  PAGE_LAYOUTS,
  PATTERNS_BY_ID,
  PLACEHOLDER_MEDIA,
  SECTION_CATEGORIES,
  SECTION_PATTERNS,
  blockTypes,
  existingIds,
  filterLayouts,
  filterPatterns,
  freshBlocks,
  insertAt,
  layoutBlocks,
  layoutDoc,
  placeholderIds,
} from "@/patterns"
import context from "./fixtures/patterns/context.json"

const goldens = import.meta.glob("./fixtures/patterns/*.html", { eager: true, query: "?raw", import: "default" }) as Record<string, string>

function canon(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE) {
    const t = (node.textContent ?? "").replace(/\s+/g, " ")
    return t.trim() ? t : ""
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return ""
  const el = node as Element
  const attrs = Array.from(el.attributes)
    .map((a) => `${a.name}=${JSON.stringify(a.value)}`)
    .sort()
    .join(" ")
  return `<${el.tagName.toLowerCase()}${attrs ? " " + attrs : ""}>${Array.from(el.childNodes).map(canon).join("")}</>`
}

function normalize(html: string): string {
  const div = document.createElement("div")
  div.innerHTML = html
  return Array.from(div.childNodes).map(canon).join("")
}

const env = buildEnv({
  basePath: context.base_path,
  mediaBase: context.media_base,
  tenantSlug: context.tenant_slug,
  siteId: context.site_id,
  media: context.media,
  pages: context.pages,
  posts: context.posts,
  events: context.events,
})

// The V1 catalog (a template version pinned before T-50/T-51) and the whole catalog today.
const V1_BLOCKS = ["Hero", "RichText", "Image", "Gallery", "Columns", "CallToAction", "Divider", "Spacer", "PostList", "EventList", "LinkList", "Embed"]
const ALL_BLOCKS = Object.keys(BLOCK_DEFAULTS)

let counter = 0
const seqId = (type: string) => `${type}-t${++counter}`

describe("pattern library", () => {
  it("has about 30 sections in every category and 8-10 layouts", () => {
    expect(SECTION_PATTERNS.length).toBeGreaterThanOrEqual(28)
    expect(PAGE_LAYOUTS.length).toBeGreaterThanOrEqual(8)
    expect(PAGE_LAYOUTS.length).toBeLessThanOrEqual(10)
    for (const c of SECTION_CATEGORIES) expect(SECTION_PATTERNS.filter((p) => p.category === c.id).length, c.id).toBeGreaterThanOrEqual(2)
  })

  it("bundles every placeholder image a pattern uses", () => {
    const used = new Set(SECTION_PATTERNS.flatMap((p) => placeholderIds(p.doc.content)))
    expect(used.size).toBeGreaterThan(5)
    for (const id of used) expect(PLACEHOLDER_MEDIA.get(id)?.url, id).toBeTruthy()
  })

  it("every layout's sections exist", () => {
    for (const l of PAGE_LAYOUTS) for (const id of l.sections) expect(PATTERNS_BY_ID.has(id), `${l.id}: ${id}`).toBe(true)
  })
})

describe("pattern parity: React render matches Python render_doc", () => {
  it("has a golden for every pattern", () => {
    for (const p of SECTION_PATTERNS) expect(goldens[`./fixtures/patterns/${p.id}.html`], p.id).toBeTypeOf("string")
  })

  it.each(SECTION_PATTERNS.map((p) => [p.id, p] as const))("%s", (id, p) => {
    const { container } = render(<>{renderItems(p.doc.content, env)}</>)
    const expected = goldens[`./fixtures/patterns/${id}.html`]
    expect(normalize(expected)).not.toBe("")
    expect(normalize(container.innerHTML)).toBe(normalize(expected))
  })
})

describe("editor round trip", () => {
  it.each(SECTION_PATTERNS.map((p) => [p.id, p] as const))("%s keeps every prop through toPuckData -> toDoc", (_id, p) => {
    const saved = toDoc(toPuckData(p.doc))
    expect(saved.content).toEqual(p.doc.content)
  })
})

describe("filterPatterns", () => {
  it("filters by category", () => {
    const heroes = filterPatterns(SECTION_PATTERNS, { category: "hero" })
    expect(heroes.length).toBeGreaterThanOrEqual(2)
    expect(heroes.every((p) => p.category === "hero")).toBe(true)
  })

  it("searches name, description, tags and category title", () => {
    expect(filterPatterns(SECTION_PATTERNS, { query: "pricing plans" }).map((p) => p.category)).toContain("pricing")
    expect(filterPatterns(SECTION_PATTERNS, { query: "REVIEWS" }).some((p) => p.category === "testimonials")).toBe(true)
    expect(filterPatterns(SECTION_PATTERNS, { query: "map" }).map((p) => p.id)).toContain("contact-details-map")
    expect(filterPatterns(SECTION_PATTERNS, { query: "zzz-nothing" })).toEqual([])
    expect(filterPatterns(SECTION_PATTERNS, { query: "  " })).toHaveLength(SECTION_PATTERNS.length)
  })

  it("combines category and search", () => {
    const r = filterPatterns(SECTION_PATTERNS, { category: "cta", query: "photo" })
    expect(r.map((p) => p.id)).toEqual(["cta-photo-background"])
  })

  it("hides patterns that use blocks the template does not allow", () => {
    const v1 = filterPatterns(SECTION_PATTERNS, { allowed: V1_BLOCKS })
    expect(v1.length).toBeGreaterThan(0)
    expect(v1.length).toBeLessThan(SECTION_PATTERNS.length)
    for (const p of v1) for (const t of blockTypes(p.doc.content)) expect(V1_BLOCKS).toContain(t)
    expect(v1.map((p) => p.id)).not.toContain("features-three-icons")
    // Columns children count: contact-details-map nests an Embed.
    expect(filterPatterns(SECTION_PATTERNS, { allowed: V1_BLOCKS.filter((b) => b !== "Embed") }).map((p) => p.id)).not.toContain("contact-details-map")
    expect(filterPatterns(SECTION_PATTERNS, { allowed: ALL_BLOCKS })).toHaveLength(SECTION_PATTERNS.length)
    expect(filterPatterns(SECTION_PATTERNS, { allowed: null })).toHaveLength(SECTION_PATTERNS.length)
    expect(filterPatterns(SECTION_PATTERNS, { allowed: [] })).toEqual([])
  })

  it("hides layouts with any disallowed section", () => {
    expect(filterLayouts(PAGE_LAYOUTS, ALL_BLOCKS)).toHaveLength(PAGE_LAYOUTS.length)
    const noFaq = filterLayouts(PAGE_LAYOUTS, ALL_BLOCKS.filter((b) => b !== "FAQ"))
    expect(noFaq.length).toBeLessThan(PAGE_LAYOUTS.length)
    for (const l of noFaq) expect(blockTypes(layoutBlocks(l)).has("FAQ")).toBe(false)
  })
})

describe("freshBlocks and insertAt", () => {
  const pattern = PATTERNS_BY_ID.get("about-mission-values")! // Columns with children
  const page: BlockItem[] = [
    { type: "Hero", props: { id: "Hero-a", heading: "Hi" } },
    { type: "RichText", props: { id: "RichText-b", html: "<p>x</p>" } },
  ]

  it("gives every block, Columns children included, a new id", () => {
    const out = freshBlocks(pattern.doc.content, { makeId: seqId })
    const before = existingIds(pattern.doc.content)
    const after = existingIds(out)
    expect(after.size).toBe(before.size)
    for (const id of after) expect(before.has(id)).toBe(false)
    expect((out[0].props.col_0 as BlockItem[])[0].props.id).toMatch(/^RichText-t/)
  })

  it("never mutates the pattern", () => {
    const snapshot = JSON.stringify(pattern.doc)
    const out = freshBlocks(pattern.doc.content, { media: new Map([["placeholder-scene-1", "m1"]]) })
    ;(out[0].props.col_0 as BlockItem[])[0].props.html = "changed"
    expect(JSON.stringify(pattern.doc)).toBe(snapshot)
  })

  it("inserting the same pattern twice does not collide", () => {
    const first = freshBlocks(pattern.doc.content, { taken: existingIds(page) })
    const once = insertAt(page, 1, first)
    const second = freshBlocks(pattern.doc.content, { taken: existingIds(once) })
    const twice = insertAt(once, 1, second)
    const ids: string[] = []
    const walk = (items: BlockItem[]) =>
      items.forEach((b) => {
        ids.push(b.props.id as string)
        for (const s of ["col_0", "col_1", "col_2"]) if (Array.isArray(b.props[s])) walk(b.props[s] as BlockItem[])
      })
    walk(twice)
    expect(new Set(ids).size).toBe(ids.length)
    expect(ids.length).toBe(2 + 2 * existingIds(pattern.doc.content).size)
  })

  it("retries an id that is already taken", () => {
    const ids = ["Columns-x", "Columns-x", "Columns-y", "RichText-1", "RichText-2"]
    const out = freshBlocks(pattern.doc.content, { taken: new Set(["Columns-x"]), makeId: () => ids.shift()! })
    expect(out[0].props.id).toBe("Columns-y")
  })

  it("swaps placeholder media for the site's media ids", () => {
    const p = PATTERNS_BY_ID.get("hero-photo-background")!
    const out = freshBlocks(p.doc.content, { media: new Map([["placeholder-scene-6", "site-media-9"]]) })
    expect(out[0].props.section).toMatchObject({ bg: "image", bg_image: { media_id: "site-media-9" } })
    expect(placeholderIds(out)).toEqual([])
  })

  it("inserts at the given position", () => {
    const blocks = freshBlocks(PATTERNS_BY_ID.get("cta-boxed-accent")!.doc.content)
    expect(insertAt(page, 1, blocks).map((b) => b.type)).toEqual(["Hero", "CallToAction", "RichText"])
    expect(insertAt(page, 0, blocks).map((b) => b.type)).toEqual(["CallToAction", "Hero", "RichText"])
    expect(insertAt(page, 99, blocks).map((b) => b.type)).toEqual(["Hero", "RichText", "CallToAction"])
    expect(insertAt(page, -3, blocks)[0].type).toBe("CallToAction")
    expect(page).toHaveLength(2) // not mutated
  })

  it("inserts a whole page layout on an empty page", () => {
    const layout = PAGE_LAYOUTS.find((l) => l.id === "home-classic")!
    const content = insertAt([], 0, freshBlocks(layoutBlocks(layout)))
    expect(content.map((b) => b.type)).toEqual(layoutBlocks(layout).map((b) => b.type))
    expect(layoutDoc(layout).root.props).toEqual({ title: "Home", meta_description: layout.meta_description })
    // The editor saves exactly these blocks back.
    const saved = toDoc(toPuckData({ ...layoutDoc(layout), content }))
    expect(saved.content).toHaveLength(content.length)
  })
})
