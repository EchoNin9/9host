/**
 * Section picker (ADR-0004 §5.3): visual pickers that write only closed-enum values (never
 * defaults), are keyboard operable (native radios with accessible names) and hide width
 * inside Columns.
 */
import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { SectionField } from "@/editor/section-field"
import { EditorDataContext, type EditorData } from "@/editor/editor-data"
import { SECTION_FIELDS, type Section } from "@/editor/section"

const DATA: EditorData = {
  siteId: "s1",
  pages: [],
  posts: [],
  media: [
    { id: "m1", s3_key: "acme/s1/a.jpg", caption: "Beach", displayUrl: "https://x/a.jpg" },
    { id: "m2", s3_key: "acme/s1/b.jpg", caption: "Hills", displayUrl: "https://x/b.jpg" },
  ],
}

function setup(value: Section | undefined, inColumns = false) {
  const onChange = vi.fn()
  const utils = render(
    <EditorDataContext.Provider value={DATA}>
      <SectionField value={value} onChange={onChange} inColumns={inColumns} defaultOpen />
    </EditorDataContext.Provider>
  )
  return { onChange, ...utils }
}

const group = (name: string) => screen.getByRole("radiogroup", { name })

describe("SectionField", () => {
  it("is a collapsible group named Section", () => {
    const onChange = vi.fn()
    render(
      <EditorDataContext.Provider value={DATA}>
        <SectionField value={undefined} onChange={onChange} inColumns={false} />
      </EditorDataContext.Provider>
    )
    const toggle = screen.getByRole("button", { name: /section/i })
    expect(toggle.getAttribute("aria-expanded")).toBe("false")
    expect(screen.queryByRole("radiogroup", { name: "Background" })).toBeNull()
    fireEvent.click(toggle)
    expect(toggle.getAttribute("aria-expanded")).toBe("true")
    expect(group("Background")).toBeTruthy()
  })

  it.each([
    ["Background", "bg", ["none", "tint", "brand"]],
    ["Width", "width", SECTION_FIELDS.width],
    ["Padding", "padding", SECTION_FIELDS.padding],
    ["Alignment", "align", SECTION_FIELDS.align],
  ] as const)("%s writes only non-default values from the closed enum", (name, key, values) => {
    const enumValues = SECTION_FIELDS[key] as readonly string[]
    for (const v of values) {
      const start = v !== enumValues[0] ? undefined : key === "bg" ? { bg: "tint" } : { bg: "tint", [key]: enumValues[1] }
      const { onChange, unmount } = setup(start as Section | undefined)
      const radio = within(group(name)).getAllByRole("radio").find((r) => (r as HTMLInputElement).value === v)!
      expect(radio).toBeDefined()
      expect(within(group(name)).getByRole("radio", { name: radio.getAttribute("aria-label") ?? radio.closest("label")?.textContent ?? "" })).toBe(radio)
      fireEvent.click(radio)
      const out = onChange.mock.calls.at(-1)?.[0] as Section | undefined
      if (v === enumValues[0]) {
        // Choosing the default removes the key; with nothing else left the section is removed.
        if (key === "bg") expect(out).toBeUndefined()
        else expect(out).toEqual({ bg: "tint" })
      } else {
        expect(out).toEqual({ [key]: v })
      }
      for (const [k, val] of Object.entries(out ?? {})) {
        if (k === "bg_image") continue
        expect(SECTION_FIELDS[k as keyof typeof SECTION_FIELDS] as readonly string[]).toContain(val)
        expect(val).not.toBe(SECTION_FIELDS[k as keyof typeof SECTION_FIELDS][0])
      }
      unmount()
    }
  })

  it("only writes an image background once an image is chosen", () => {
    const { onChange } = setup({ padding: "lg" })
    fireEvent.click(within(group("Background")).getByRole("radio", { name: "Image" }))
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: "Hills" }))
    expect(onChange).toHaveBeenLastCalledWith({ bg: "image", bg_image: { media_id: "m2" }, padding: "lg" })
  })

  it("offers overlays with an image and warns without one", () => {
    const { onChange } = setup({ bg: "image", bg_image: { media_id: "m1" } })
    expect((within(group("Overlay")).getByRole("radio", { name: "Dark" }) as HTMLInputElement).checked).toBe(true)
    expect(screen.queryByText("Text contrast isn't guaranteed without an overlay")).toBeNull()
    fireEvent.click(within(group("Overlay")).getByRole("radio", { name: "None" }))
    expect(onChange).toHaveBeenLastCalledWith({ bg: "image", bg_image: { media_id: "m1" }, overlay: "none" })
    fireEvent.click(within(group("Overlay")).getByRole("radio", { name: "Light" }))
    expect(onChange).toHaveBeenLastCalledWith({ bg: "image", bg_image: { media_id: "m1" }, overlay: "light" })
  })

  it("shows the overlay warning for overlay none", () => {
    setup({ bg: "image", bg_image: { media_id: "m1" }, overlay: "none" })
    expect(screen.getByText("Text contrast isn't guaranteed without an overlay")).toBeTruthy()
  })

  it("switching away from an image background drops the image and overlay", () => {
    const { onChange } = setup({ bg: "image", bg_image: { media_id: "m1" }, overlay: "light", align: "left" })
    fireEvent.click(within(group("Background")).getByRole("radio", { name: "Brand colour" }))
    expect(onChange).toHaveBeenLastCalledWith({ bg: "brand", align: "left" })
  })

  it("hides the width picker inside Columns", () => {
    setup({ bg: "tint" }, true)
    expect(screen.queryByRole("radiogroup", { name: "Width" })).toBeNull()
    expect(screen.getByText(/width follows the column/i)).toBeTruthy()
  })

  it("reflects the stored value and resets to no section", () => {
    const { onChange } = setup({ bg: "brand", width: "wide", padding: "xl", align: "right" })
    expect((within(group("Background")).getByRole("radio", { name: "Brand colour" }) as HTMLInputElement).checked).toBe(true)
    expect((within(group("Width")).getByRole("radio", { name: "Wide" }) as HTMLInputElement).checked).toBe(true)
    expect((within(group("Padding")).getByRole("radio", { name: "Extra large" }) as HTMLInputElement).checked).toBe(true)
    expect((within(group("Alignment")).getByRole("radio", { name: "Right" }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole("button", { name: "Reset section" }))
    expect(onChange).toHaveBeenLastCalledWith(undefined)
  })

  it("is keyboard operable: radios are native inputs in one tab stop per group", () => {
    setup(undefined)
    for (const name of ["Background", "Width", "Padding", "Alignment"]) {
      const radios = within(group(name)).getAllByRole("radio") as HTMLInputElement[]
      expect(new Set(radios.map((r) => r.name)).size).toBe(1)
      for (const r of radios) expect(r.tagName).toBe("INPUT")
    }
  })
})

describe("Puck config: section on every block", () => {
  it("attaches the Section field last on every block and drops width inside Columns", async () => {
    const { makeBlockConfig, sectionFields } = await import("@/editor/puck-config")
    const { BLOCK_DEFAULTS } = await import("@/editor/blocks")
    const config = makeBlockConfig()
    for (const type of Object.keys(BLOCK_DEFAULTS)) {
      const c = config.components[type] as unknown as {
        fields: Record<string, unknown>
        resolveFields: (d: unknown, p: { parent: { type: string } | null; fields: Record<string, unknown> }) => Record<string, unknown>
      }
      const keys = Object.keys(c.fields).filter((k) => !/^col_\d$/.test(k))
      expect(keys.at(-1)).toBe("section")
      expect(c.fields.section).toBe(sectionFields.page)
      expect(c.resolveFields({}, { parent: null, fields: c.fields }).section).toBe(sectionFields.page)
      expect(c.resolveFields({}, { parent: { type: "Columns" }, fields: c.fields }).section).toBe(sectionFields.inColumns)
    }
  })

  it("renders the canvas root as .site-wrapper > main.main-content", async () => {
    const { makeBlockConfig } = await import("@/editor/puck-config")
    const root = makeBlockConfig().root as unknown as { render: (p: { children: React.ReactNode }) => React.ReactElement }
    const { container } = render(root.render({ children: <p>x</p> }))
    expect(container.innerHTML).toBe('<div class="site-wrapper"><main class="main-content"><p>x</p></main></div>')
  })

  it("wraps canvas blocks in the section markup, ignoring width inside Columns", async () => {
    const { BlockCanvas } = await import("@/editor/fields")
    // Stands in for Puck's slot component, which renders its children inside the column div.
    const Child = ({ className }: { className?: string }) => (
      <div className={className}>
        <BlockCanvas type="Divider" props={{ section: { width: "full", bg: "tint" } }} />
      </div>
    )
    const { container } = render(
      <BlockCanvas type="Columns" props={{ count: 2, section: { width: "wide" }, col_0: Child, col_1: Child }} />
    )
    const outer = container.firstElementChild!
    expect(outer.className).toBe("b-section b-section--w-wide")
    const inner = container.querySelectorAll(".b-columns__col .b-section")
    expect(inner).toHaveLength(2)
    for (const el of inner) expect(el.className).toBe("b-section b-section--bg-tint")
  })
})
