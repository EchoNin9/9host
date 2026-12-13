/**
 * T-53 block variants (ADR-0004 §6). Markup parity is the variant_* goldens in
 * blocks-golden.test.tsx; this covers the spec mirror, the save path (existing docs never gain
 * keys, defaults are never written) and the visual pickers.
 */
import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { makeBlockConfig, resolveBlockFields, toDoc, toPuckData } from "@/editor/puck-config"
import { VARIANT_KEYS, VARIANT_SPECS, variantForSave, variantProps } from "@/editor/variants"
import { VARIANT_PICKERS, VariantPicker, VariantToggle } from "@/editor/variant-fields"
import type { BlockDoc } from "@/editor/block-env"
import type { Field } from "@puckeditor/core"

describe("VARIANT_SPECS mirrors api/blocks/catalog.py BLOCKS (first value = default)", () => {
  it("has the closed enums, bounds and defaults from Part 1", () => {
    const flat = Object.fromEntries(
      Object.entries(VARIANT_SPECS).map(([t, specs]) => [
        t,
        Object.fromEntries(
          Object.entries(specs).map(([k, s]) => [k, s.kind === "enum" ? s.values : s.kind === "int" ? [s.lo, s.hi, s.def] : s.def])
        ),
      ])
    )
    expect(flat).toEqual({
      Hero: { align: ["center", "left", "right"], layout: ["stacked", "split-left", "split-right"], height: ["auto", "medium", "tall", "full"] },
      Gallery: { columns: [2, 5, 3], layout: ["grid", "masonry"], captions: false, aspect: ["auto", "square", "landscape", "portrait"] },
      CallToAction: { layout: ["centered", "split", "boxed"], tone: ["default", "plain", "brand", "accent"] },
      PostList: { display: ["list", "cards"], per_row: [2, 4, 3], show_image: false, show_date: false, show_excerpt: true },
      EventList: { display: ["list", "cards"], per_row: [2, 4, 3], show_date: true, show_venue: true },
    })
  })
})

describe("variantProps (Python validate + post)", () => {
  it("fills defaults for missing props", () => {
    expect(variantProps("PostList", {})).toEqual({ display: "list", per_row: 3, show_image: false, show_date: false, show_excerpt: true })
  })
  it("forces aspect to auto for masonry and per_row to 3 unless cards", () => {
    expect(variantProps("Gallery", { layout: "masonry", aspect: "square" })).toMatchObject({ aspect: "auto" })
    expect(variantProps("EventList", { display: "list", per_row: 4 })).toMatchObject({ per_row: 3 })
    expect(variantProps("EventList", { display: "cards", per_row: 4 })).toMatchObject({ per_row: 4 })
  })
  it.each([
    ["an unknown enum value", "Hero", { height: "huge" }],
    ["an out-of-range integer", "Gallery", { columns: 6 }],
    ["a string integer", "PostList", { per_row: "2" }],
    ["a boolean integer", "PostList", { per_row: true }],
    ["a non-boolean toggle", "EventList", { show_date: "yes" }],
  ])("rejects %s (null: render_doc skips the block)", (_l, type, props) => {
    expect(variantProps(type, props)).toBeNull()
  })
})

const UNTOUCHED: BlockDoc = {
  schema: 1,
  root: { props: { title: "Home", meta_description: "" } },
  content: [
    { type: "Hero", props: { id: "h", heading: "Hi", subheading: "", image: null, cta: null, align: "center" } },
    { type: "Gallery", props: { id: "g", source: "selected", items: [{ media_id: "m1" }], columns: 3 } },
    { type: "CallToAction", props: { id: "c", heading: "Go", text: "", button: null, variant: "primary" } },
    { type: "PostList", props: { id: "p", heading: "News", count: 5 } },
    { type: "EventList", props: { id: "e", heading: "Shows", count: 5 } },
  ],
}

describe("save path: existing docs never gain variant keys", () => {
  it("saves a pre-T-53 doc unchanged", () => {
    expect(JSON.stringify(toDoc(toPuckData(UNTOUCHED)))).toBe(JSON.stringify(UNTOUCHED))
  })

  it("keeps variant keys out of a new block's defaultProps", () => {
    const { components } = makeBlockConfig()
    for (const [type, keys] of Object.entries(VARIANT_KEYS))
      for (const k of keys) expect(components[type].defaultProps ?? {}).not.toHaveProperty(k)
  })

  it("stores a variant set by a picker and drops one reset to the default", () => {
    const data = toPuckData(UNTOUCHED)
    const hero = data.content[0].props as Record<string, unknown>
    const gallery = data.content[1].props as Record<string, unknown>
    hero.layout = variantForSave("Hero", "layout", "split-left")
    hero.height = variantForSave("Hero", "height", "auto")
    gallery.captions = variantForSave("Gallery", "captions", true)
    const out = toDoc(data).content
    expect(out[0].props).toMatchObject({ layout: "split-left" })
    expect(out[0].props).not.toHaveProperty("height")
    expect(out[1].props).toMatchObject({ captions: true })
  })

  it("keeps explicit variant keys a doc already had", () => {
    const doc: BlockDoc = { ...UNTOUCHED, content: [{ type: "PostList", props: { id: "p", heading: "", count: 5, display: "list", show_excerpt: true } }] }
    expect(JSON.stringify(toDoc(toPuckData(doc)))).toBe(JSON.stringify(doc))
  })

  it("always stores pre-T-53 props (Hero align, Gallery columns), defaults included", () => {
    expect(variantForSave("Hero", "align", "center")).toBe("center")
    expect(variantForSave("Gallery", "columns", 3)).toBe(3)
    expect(variantForSave("PostList", "per_row", 3)).toBeUndefined()
    expect(variantForSave("PostList", "show_excerpt", true)).toBeUndefined()
    expect(variantForSave("PostList", "show_excerpt", false)).toBe(false)
  })
})

describe("resolveBlockFields", () => {
  const fields = { a: { type: "text" }, aspect: { type: "text" }, per_row: { type: "text" } } as unknown as Record<string, Field>
  it("hides cards per row unless display is cards", () => {
    expect(resolveBlockFields("PostList", {}, fields, false)).not.toHaveProperty("per_row")
    expect(resolveBlockFields("EventList", { display: "cards" }, fields, false)).toHaveProperty("per_row")
  })
  it("replaces image shape with a note for masonry", () => {
    expect(resolveBlockFields("Gallery", { layout: "masonry" }, fields, false).aspect).not.toBe(fields.aspect)
    expect(resolveBlockFields("Gallery", { layout: "grid" }, fields, false).aspect).toBe(fields.aspect)
  })
})

describe("visual pickers", () => {
  const cases = Object.entries(VARIANT_PICKERS).flatMap(([type, props]) => Object.keys(props).map((prop) => [type, prop] as const))

  it.each(cases)("%s.%s is a named radio group offering exactly the closed values", (type, prop) => {
    render(<VariantPicker type={type} prop={prop} value={undefined} onChange={() => {}} />)
    const group = screen.getByRole("radiogroup", { name: VARIANT_PICKERS[type][prop].legend })
    const values = within(group).getAllByRole("radio").map((r) => (r as HTMLInputElement).value)
    const spec = VARIANT_SPECS[type][prop]
    const expected =
      spec.kind === "enum" ? [...spec.values] : spec.kind === "int" ? Array.from({ length: spec.hi - spec.lo + 1 }, (_, i) => String(spec.lo + i)) : []
    expect([...values].sort()).toEqual([...expected].sort())
    for (const r of within(group).getAllByRole("radio")) expect(r.getAttribute("aria-label")).toBeTruthy()
  })

  it("checks the default when the prop is missing, and writes undefined for the default", () => {
    const onChange = vi.fn()
    render(<VariantPicker type="Hero" prop="height" value="tall" onChange={onChange} />)
    expect((screen.getByRole("radio", { name: "Three quarters" }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole("radio", { name: "Fit content" }))
    expect(onChange).toHaveBeenLastCalledWith(undefined)
    fireEvent.click(screen.getByRole("radio", { name: "Full screen" }))
    expect(onChange).toHaveBeenLastCalledWith("full")
  })

  it("writes integers as numbers", () => {
    const onChange = vi.fn()
    render(<VariantPicker type="PostList" prop="per_row" value={undefined} onChange={onChange} />)
    fireEvent.click(screen.getByRole("radio", { name: "4 cards per row" }))
    expect(onChange).toHaveBeenLastCalledWith(4)
  })

  it("toggles write false / undefined around a true default", () => {
    const onChange = vi.fn()
    const { rerender } = render(<VariantToggle type="PostList" prop="show_excerpt" label="Show excerpt" value={undefined} onChange={onChange} />)
    const sw = screen.getByRole("switch", { name: "Show excerpt" })
    expect(sw.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(sw)
    expect(onChange).toHaveBeenLastCalledWith(false)
    rerender(<VariantToggle type="PostList" prop="show_excerpt" label="Show excerpt" value={false} onChange={onChange} />)
    fireEvent.click(screen.getByRole("switch", { name: "Show excerpt" }))
    expect(onChange).toHaveBeenLastCalledWith(undefined)
  })
})
