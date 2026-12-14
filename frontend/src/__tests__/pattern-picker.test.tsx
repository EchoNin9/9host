/**
 * T-54 pattern pickers and the page-editor insert: categories, search, allowed_blocks, keyboard,
 * insert position, fresh ids, sample images, and a whole layout on an empty page.
 * Puck's store is stubbed (usePuck); the launcher's own logic is what is under test.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

type Item = { type: string; props: Record<string, unknown> }
const puck = vi.hoisted(() => ({
  appState: {
    ui: {} as { itemSelector?: { index: number; zone?: string } | null },
    data: { root: { props: {} as Record<string, unknown> }, content: [] as Item[] },
  },
  dispatch: vi.fn(),
}))
vi.mock("@puckeditor/core", () => ({ usePuck: () => puck }))

import { buildEnv, type BlockItem } from "@/editor/block-env"
import { LayoutPicker, SectionPicker } from "@/editor/pattern-picker"
import { PatternContext, PatternLauncher, ROOT_ZONE, insertionIndex, type PatternSetup } from "@/editor/pattern-insert"
import { PAGE_LAYOUTS, PATTERNS_BY_ID, SECTION_PATTERNS, existingIds, filterPatterns, layoutBlocks, placeholderIds } from "@/patterns"

const env = buildEnv({ editing: true })
const style = { cssHref: "/api/templates/business-generic/css", css: "" }
const V1 = ["Hero", "RichText", "Image", "Gallery", "Columns", "CallToAction", "Divider", "Spacer", "PostList", "EventList", "LinkList", "Embed"]

const cards = () => within(screen.getByTestId("pattern-grid")).getAllByRole("button")
const cardNames = () => cards().map((b) => b.querySelector(".text-sm")?.textContent)

describe("SectionPicker", () => {
  const renderPicker = (over: Partial<Parameters<typeof SectionPicker>[0]> = {}) => {
    const onChoose = vi.fn()
    render(
      <SectionPicker open onOpenChange={() => {}} patterns={SECTION_PATTERNS} hiddenCount={0} env={env} style={style}
        positionLabel="at the end of the page" busy={false} onChoose={onChoose} {...over} />
    )
    return onChoose
  }

  it("shows every pattern with its name, a live preview and a description", () => {
    renderPicker()
    expect(cards()).toHaveLength(SECTION_PATTERNS.length)
    const first = cards()[0]
    expect(first.textContent).toContain(SECTION_PATTERNS[0].name)
    expect(document.getElementById(first.getAttribute("aria-describedby")!)?.textContent).toBe(SECTION_PATTERNS[0].description)
    expect(first.querySelector("iframe")).not.toBeNull()
  })

  it("filters by category", () => {
    renderPicker()
    fireEvent.click(screen.getByRole("radio", { name: /^Pricing/ }))
    expect(cardNames().length).toBe(SECTION_PATTERNS.filter((p) => p.category === "pricing").length)
    fireEvent.click(screen.getByRole("radio", { name: /^All sections/ }))
    expect(cards()).toHaveLength(SECTION_PATTERNS.length)
  })

  it("searches, and says when nothing matches", () => {
    renderPicker()
    fireEvent.change(screen.getByRole("searchbox", { name: "Search sections" }), { target: { value: "map" } })
    expect(cardNames()).toContain(PATTERNS_BY_ID.get("contact-details-map")!.name)
    fireEvent.change(screen.getByRole("searchbox", { name: "Search sections" }), { target: { value: "qqqq" } })
    expect(screen.getByText(/No sections match/)).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }))
    expect(cards()).toHaveLength(SECTION_PATTERNS.length)
  })

  it("only lists the patterns it is given and says how many the template hides", () => {
    const allowed = filterPatterns(SECTION_PATTERNS, { allowed: V1 })
    renderPicker({ patterns: allowed, hiddenCount: SECTION_PATTERNS.length - allowed.length })
    expect(cards()).toHaveLength(allowed.length)
    expect(screen.getByText(new RegExp(`${SECTION_PATTERNS.length - allowed.length} sections use blocks this template`))).toBeTruthy()
    // Categories with nothing allowed are not offered.
    expect(screen.queryByRole("radio", { name: /^Team/ })).toBeNull()
  })

  it("chooses a pattern with a click or the keyboard", () => {
    const onChoose = renderPicker()
    fireEvent.click(cards()[2])
    expect(onChoose).toHaveBeenLastCalledWith(SECTION_PATTERNS[2])
    // A native button: Enter/Space activate it; it is in the tab order.
    expect(cards()[3].tagName).toBe("BUTTON")
    expect(cards()[3].getAttribute("tabindex")).not.toBe("-1")
  })

  it("focuses search when it opens and has a dialog name", () => {
    renderPicker()
    expect(screen.getByRole("dialog", { name: "Add a section" })).toBeTruthy()
    expect(document.activeElement).toBe(screen.getByRole("searchbox", { name: "Search sections" }))
  })
})

describe("LayoutPicker", () => {
  it("previews a layout, then uses it", () => {
    const onChoose = vi.fn()
    render(<LayoutPicker open onOpenChange={() => {}} layouts={PAGE_LAYOUTS} env={env} style={style} busy={false} onChoose={onChoose} />)
    const grid = screen.getByTestId("layout-grid")
    expect(within(grid).getAllByRole("button")).toHaveLength(PAGE_LAYOUTS.length)
    fireEvent.click(within(grid).getByRole("button", { name: new RegExp(PAGE_LAYOUTS[1].name) }))
    expect(screen.getByRole("dialog", { name: PAGE_LAYOUTS[1].name })).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: /All layouts/ }))
    fireEvent.click(within(screen.getByTestId("layout-grid")).getByRole("button", { name: new RegExp(PAGE_LAYOUTS[0].name) }))
    fireEvent.click(screen.getByRole("button", { name: /Use this layout/ }))
    expect(onChoose).toHaveBeenCalledWith(PAGE_LAYOUTS[0])
  })
})

describe("insertionIndex", () => {
  const content: BlockItem[] = [
    { type: "Hero", props: { id: "a" } },
    { type: "Columns", props: { id: "cols", col_0: [{ type: "RichText", props: { id: "inner" } }] } },
    { type: "RichText", props: { id: "c" } },
  ]
  it("goes after the selected block, after the Columns holding the selection, else at the end", () => {
    expect(insertionIndex(content, null)).toBe(3)
    expect(insertionIndex(content, { index: 0, zone: ROOT_ZONE })).toBe(1)
    expect(insertionIndex(content, { index: 2, zone: ROOT_ZONE })).toBe(3)
    expect(insertionIndex(content, { index: 0, zone: "cols:col_0" })).toBe(2)
    expect(insertionIndex(content, { index: 0, zone: "gone:col_0" })).toBe(3)
  })
})

// --- the launcher ----------------------------------------------------------------------------

function setup(over: Partial<PatternSetup> = {}) {
  const upload = vi.fn(async (p: { filename: string }) => ({ id: `site-${p.filename}`, s3_key: `acme/s1/x-pattern-${p.filename}` }))
  const onMediaAdded = vi.fn()
  const value: PatternSetup = {
    allowed: null, env, style, media: [], upload, onMediaAdded, offerLayoutOnOpen: false, ...over,
  }
  render(
    <PatternContext.Provider value={value}>
      <PatternLauncher />
    </PatternContext.Provider>
  )
  return { upload: value.upload as typeof upload, onMediaAdded: value.onMediaAdded as typeof onMediaAdded }
}

/** Apply the setData updater the launcher dispatched to the current stub data. */
function appliedData() {
  const call = puck.dispatch.mock.calls.find(([a]) => a.type === "setData")
  expect(call).toBeTruthy()
  return call![0].data(puck.appState.data) as { content: Item[]; root: { props: Record<string, unknown> } }
}

beforeEach(() => {
  puck.dispatch.mockReset()
  puck.appState.ui = {}
  puck.appState.data = { root: { props: {} }, content: [] }
})

describe("PatternLauncher", () => {
  it("on an empty page offers a layout; on a page with blocks only sections", () => {
    setup()
    expect(screen.getByText("This page is empty")).toBeTruthy()
    expect(screen.getByRole("button", { name: /Start from a layout/ })).toBeTruthy()
  })

  it("is never primary: both launchers are outline on empty and non-empty pages (JIN-187)", () => {
    setup()
    expect(screen.getByRole("button", { name: /Start from a layout/ }).getAttribute("data-variant")).toBe("outline")
    expect(screen.getByRole("button", { name: /Add a section/ }).getAttribute("data-variant")).toBe("outline")
    cleanup()
    puck.appState.data.content = [{ type: "Hero", props: { id: "h" } }]
    setup()
    expect(screen.getByRole("button", { name: /Add a section/ }).getAttribute("data-variant")).toBe("outline")
    expect(document.querySelectorAll('[data-variant="default"]')).toHaveLength(0)
  })

  it("does not offer layouts once the page has blocks", () => {
    puck.appState.data.content = [{ type: "Hero", props: { id: "h" } }]
    setup()
    expect(screen.queryByRole("button", { name: /Start from a layout/ })).toBeNull()
    expect(screen.getByRole("button", { name: /Add a section/ })).toBeTruthy()
  })

  it("opens the layout picker at once for a brand-new empty page", () => {
    setup({ offerLayoutOnOpen: true })
    expect(screen.getByRole("dialog", { name: "Start from a layout" })).toBeTruthy()
  })

  it("inserts a section after the selected block with fresh ids and the site's media ids", async () => {
    puck.appState.data.content = [
      { type: "Hero", props: { id: "h" } },
      { type: "RichText", props: { id: "r" } },
    ]
    puck.appState.ui = { itemSelector: { index: 0, zone: ROOT_ZONE } }
    const { upload, onMediaAdded } = setup()
    fireEvent.click(screen.getByRole("button", { name: /Add a section/ }))
    const pattern = PATTERNS_BY_ID.get("about-story-photo")!
    fireEvent.click(within(screen.getByTestId("pattern-grid")).getByRole("button", { name: new RegExp(pattern.name) }))
    await waitFor(() => expect(puck.dispatch).toHaveBeenCalledWith(expect.objectContaining({ type: "setUi" })))
    const data = appliedData()
    expect(data.content.map((b) => b.type)).toEqual(["Hero", "ImageText", "RichText"])
    const inserted = data.content[1]
    expect(inserted.props.id).not.toBe(pattern.doc.content[0].props.id)
    expect(inserted.props.image).toEqual({ media_id: "site-scene-3.jpg" })
    expect(upload).toHaveBeenCalledTimes(placeholderIds(pattern.doc.content).length)
    expect(onMediaAdded).toHaveBeenCalledWith([expect.objectContaining({ id: "site-scene-3.jpg" })])
    expect(puck.dispatch).toHaveBeenCalledWith({ type: "setUi", ui: { itemSelector: { index: 1, zone: ROOT_ZONE } } })
    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("reuses sample images the site already has", async () => {
    const { upload } = setup({ media: [{ id: "own-3", s3_key: "acme/s1/ab-pattern-scene-3.jpg" }] })
    fireEvent.click(screen.getByRole("button", { name: /Add a section/ }))
    fireEvent.click(within(screen.getByTestId("pattern-grid")).getByRole("button", { name: /Our story with a photo/ }))
    await waitFor(() => expect(puck.dispatch).toHaveBeenCalled())
    expect(upload).not.toHaveBeenCalled()
    expect(appliedData().content[0].props.image).toEqual({ media_id: "own-3" })
  })

  it("still inserts when sample images can't be uploaded, and says so", async () => {
    setup({ upload: vi.fn(async () => null) })
    fireEvent.click(screen.getByRole("button", { name: /Add a section/ }))
    fireEvent.click(within(screen.getByTestId("pattern-grid")).getByRole("button", { name: /Our story with a photo/ }))
    expect(await screen.findByText(/sample images could not be uploaded/)).toBeTruthy()
    expect(appliedData().content).toHaveLength(1)
  })

  it("inserting the same section twice never reuses an id", async () => {
    const pattern = PATTERNS_BY_ID.get("about-mission-values")!
    setup()
    fireEvent.click(screen.getByRole("button", { name: /Add a section/ }))
    fireEvent.click(within(screen.getByTestId("pattern-grid")).getByRole("button", { name: new RegExp(pattern.name) }))
    await waitFor(() => expect(puck.dispatch).toHaveBeenCalled())
    const once = appliedData().content
    // Second insert onto the page that now holds the first.
    puck.dispatch.mockReset()
    puck.appState.data = { root: { props: {} }, content: once }
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Add a section/ }))
    })
    fireEvent.click(within(screen.getByTestId("pattern-grid")).getByRole("button", { name: new RegExp(pattern.name) }))
    await waitFor(() => expect(puck.dispatch).toHaveBeenCalled())
    const twice = appliedData().content
    const ids = [...existingIds(twice as BlockItem[])]
    expect(ids.length).toBe(2 * existingIds(pattern.doc.content).size)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it("fills an empty page with a whole layout and its title", async () => {
    const layout = PAGE_LAYOUTS.find((l) => l.id === "home-classic")!
    setup()
    fireEvent.click(screen.getByRole("button", { name: /Start from a layout/ }))
    fireEvent.click(within(screen.getByTestId("layout-grid")).getByRole("button", { name: new RegExp(layout.name) }))
    fireEvent.click(screen.getByRole("button", { name: /Use this layout/ }))
    await waitFor(() => expect(puck.dispatch).toHaveBeenCalledWith(expect.objectContaining({ type: "setUi" })))
    const data = appliedData()
    expect(data.content.map((b) => b.type)).toEqual(layoutBlocks(layout).map((b) => b.type))
    expect(data.root.props).toEqual({ title: layout.title, meta_description: layout.meta_description })
  })

  it("keeps a page title the owner already set", async () => {
    puck.appState.data.root.props = { title: "Our place", meta_description: "" }
    setup()
    fireEvent.click(screen.getByRole("button", { name: /Start from a layout/ }))
    fireEvent.click(within(screen.getByTestId("layout-grid")).getAllByRole("button")[0])
    fireEvent.click(screen.getByRole("button", { name: /Use this layout/ }))
    await waitFor(() => expect(puck.dispatch).toHaveBeenCalled())
    expect(appliedData().root.props.title).toBe("Our place")
  })

  it("hides patterns and layouts that use blocks the template does not allow", () => {
    setup({ allowed: V1 })
    fireEvent.click(screen.getByRole("button", { name: /Add a section/ }))
    expect(cards()).toHaveLength(filterPatterns(SECTION_PATTERNS, { allowed: V1 }).length)
  })
})
