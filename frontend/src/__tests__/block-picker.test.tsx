/**
 * T-52 block picker: categories, thumbnails, search, allowed_blocks, and the keyboard Add path.
 * Puck's store is stubbed (usePuck / Drawer); the picker's own logic is what is under test.
 */
import { fireEvent, render, screen, within } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const puck = vi.hoisted(() => ({
  config: { components: {} as Record<string, unknown> },
  appState: { ui: {} as { itemSelector?: { index: number; zone?: string } | null }, data: { content: [{}, {}, {}] } },
  dispatch: vi.fn(),
  resolveDataBySelector: vi.fn(),
}))
vi.mock("@puckeditor/core", () => {
  const Drawer = ({ children }: { children: React.ReactNode }) => <div data-testid="drawer">{children}</div>
  Drawer.Item = ({ children, name }: { children?: (p: { name: string; children: null }) => React.ReactNode; name: string }) => (
    <div data-drawer-item={name}>{children ? children({ name, children: null }) : name}</div>
  )
  return { Drawer, usePuck: () => puck }
})

import { allowedList, BLOCK_CATEGORIES, BlockPicker, blockThumb, matches, V1_BLOCKS } from "@/editor/block-picker"
import { BLOCK_DEFAULTS } from "@/editor/blocks"
import { NEW_BLOCKS } from "@/editor/new-block-spec"

const ALL = Object.keys(BLOCK_DEFAULTS)
const addButtons = () => screen.queryAllByRole("button", { name: /^Add .* block$/ })
const addNames = () => addButtons().map((b) => b.getAttribute("aria-label"))

beforeEach(() => {
  puck.config.components = Object.fromEntries(ALL.map((t) => [t, {}]))
  puck.appState.ui = {}
  puck.dispatch.mockReset()
  puck.resolveDataBySelector.mockReset()
})

describe("block catalogue", () => {
  it("puts every block in exactly one category, each with a thumbnail", () => {
    const listed = BLOCK_CATEGORIES.flatMap((c) => c.blocks)
    expect([...listed].sort()).toEqual([...ALL].sort())
    expect(new Set(listed).size).toBe(listed.length)
    for (const t of ALL) expect(blockThumb(t), t).toBeTruthy()
  })

  it("reads allowed_blocks as an object (true or a tier) or a list", () => {
    expect(allowedList({ Hero: true, Team: "pro", Banner: "" as never })).toEqual(["Hero", "Team"])
    expect(allowedList(["Hero"])).toEqual(["Hero"])
    expect(allowedList(null)).toBeNull()
    expect(V1_BLOCKS.some((b) => NEW_BLOCKS.includes(b))).toBe(false)
  })

  it("search matches labels and the words people use", () => {
    expect(matches("Testimonials", "quotes")).toBe(true)
    expect(matches("PricingTable", "pricing")).toBe(true)
    expect(matches("LogoRow", "partner logos")).toBe(true)
    expect(matches("FAQ", "video")).toBe(false)
  })
})

describe("BlockPicker", () => {
  it("groups the allowed blocks by category, with headings, in a fixed order", () => {
    render(<BlockPicker allowed={ALL} />)
    const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual(BLOCK_CATEGORIES.map((c) => c.title))
    const social = screen.getByRole("region", { name: "People and social" })
    expect(within(social).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "Add Team block",
      "Add Social links block",
    ])
    expect(addButtons()).toHaveLength(ALL.length)
    // Every tile is a Puck drawer item, so it can be dragged onto the canvas too.
    expect(document.querySelectorAll("[data-drawer-item]")).toHaveLength(ALL.length)
  })

  it("leaves out blocks the template version does not allow, and empty categories", () => {
    render(<BlockPicker allowed={V1_BLOCKS} />)
    for (const t of ["Features", "Testimonials", "PricingTable", "FAQ", "Team", "Banner"])
      expect(document.querySelector(`[data-block-tile="${t}"]`), t).toBeNull()
    expect(addButtons()).toHaveLength(V1_BLOCKS.length)
    expect(screen.queryByRole("region", { name: "People and social" })).toBeNull()
  })

  it("never offers a type the Puck config does not have", () => {
    puck.config.components = { Hero: {} }
    render(<BlockPicker allowed={["Hero", "Bogus"]} />)
    expect(addNames()).toEqual(["Add Hero block"])
  })

  it("filters as you type and says when nothing matches", () => {
    render(<BlockPicker allowed={ALL} />)
    const search = screen.getByRole("searchbox", { name: "Search blocks" })
    fireEvent.change(search, { target: { value: "reviews" } })
    expect(addNames()).toEqual(["Add Testimonials block"])
    expect(screen.getByText("1 block found")).toBeTruthy()
    fireEvent.change(search, { target: { value: "zzz" } })
    expect(addButtons()).toHaveLength(0)
    expect(screen.getByText(/No blocks match/)).toBeTruthy()
  })

  it("is keyboard operable: native, named, focusable Add buttons after the search box", () => {
    render(<BlockPicker allowed={ALL} />)
    const search = screen.getByRole("searchbox", { name: "Search blocks" })
    const buttons = addButtons()
    for (const b of buttons) {
      expect(b.tagName).toBe("BUTTON")
      expect(b.getAttribute("type")).toBe("button")
      expect(b.getAttribute("tabindex")).toBeNull()
    }
    // DOM (tab) order: the search box comes first, then the Add buttons category by category.
    expect(search.compareDocumentPosition(buttons[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    buttons[0].focus()
    expect(document.activeElement).toBe(buttons[0])
  })

  it("the + badges are neutral, 24 px targets, not primary-coloured (JIN-187)", () => {
    render(<BlockPicker allowed={ALL} />)
    for (const b of addButtons()) {
      // the button itself; the thumbnails legitimately use bg-primary
      expect(b.className).not.toMatch(/\bbg-primary\b|text-primary-foreground/)
      expect(b.className).toContain("bg-card")
      expect(b.className).toContain("size-6")
    }
  })

  it("Add inserts at the end of the page, selects the block and runs its insert defaults", () => {
    render(<BlockPicker allowed={ALL} />)
    fireEvent.click(screen.getByRole("button", { name: "Add Features block" }))
    expect(puck.dispatch).toHaveBeenNthCalledWith(1, expect.objectContaining({
      type: "insert",
      componentType: "Features",
      destinationIndex: 3,
      destinationZone: "root:default-zone",
    }))
    expect(puck.dispatch).toHaveBeenNthCalledWith(2, { type: "setUi", ui: { itemSelector: { index: 3, zone: "root:default-zone" } } })
    expect(puck.resolveDataBySelector).toHaveBeenCalledWith({ index: 3, zone: "root:default-zone" }, "insert")
    expect(screen.getByText("Features added")).toBeTruthy()
  })

  it("Add puts the block after the selected one, in its zone", () => {
    puck.appState.ui = { itemSelector: { index: 0, zone: "Columns-1:col_1" } }
    render(<BlockPicker allowed={ALL} />)
    fireEvent.click(screen.getByRole("button", { name: "Add Banner block" }))
    expect(puck.dispatch).toHaveBeenNthCalledWith(1, expect.objectContaining({ destinationIndex: 1, destinationZone: "Columns-1:col_1" }))
  })
})
