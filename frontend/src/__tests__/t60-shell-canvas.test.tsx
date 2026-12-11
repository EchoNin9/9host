/**
 * T-60 (visual/accessibility pass on stage):
 * - The app shell's main column can shrink beside the sidebar (no horizontal scroll at 768px).
 * - The page editor canvas resets the admin app's body text size, so blocks render at the
 *   published size (16px, not the admin's 14px), while any template body rule still wins.
 */
import { afterEach, describe, expect, it } from "vitest"
import { cleanup, render } from "@testing-library/react"
import { SidebarInset } from "@/components/ui/sidebar"
import { CanvasCss, CANVAS_RESET_CSS, CANVAS_WRAPPER_CSS } from "@/editor/canvas-css"

afterEach(cleanup)

describe("app shell", () => {
  it("SidebarInset is min-w-0 so wide content can't push it past the viewport", () => {
    const { container } = render(<SidebarInset>x</SidebarInset>)
    expect(container.querySelector("main")!.className.split(/\s+/)).toContain("min-w-0")
  })
})

describe("canvas reset", () => {
  it("is unlayered, resets the admin body/html text rules and nothing that styles blocks", () => {
    expect(CANVAS_RESET_CSS).not.toContain("@layer")
    expect(CANVAS_RESET_CSS).toMatch(/body\s*\{[^}]*font-size:\s*medium/)
    expect(CANVAS_RESET_CSS).toMatch(/html\s*\{[^}]*line-height:\s*normal/)
    expect(CANVAS_RESET_CSS).not.toMatch(/\.b-/)
  })

  it("goes in before the template stylesheet, so the template's own body rules win", () => {
    const doc = document.implementation.createHTMLDocument("canvas")
    render(<CanvasCss doc={doc} href="https://example.test/t.css" colors={null}>x</CanvasCss>)
    const nodes = [...doc.head.children]
    const reset = nodes.findIndex((n) => n.hasAttribute("data-canvas-reset"))
    const link = nodes.findIndex((n) => n.tagName === "LINK")
    expect(reset).toBeGreaterThanOrEqual(0)
    expect(link).toBeGreaterThan(reset)
    expect(nodes[reset].textContent).toBe(CANVAS_RESET_CSS + CANVAS_WRAPPER_CSS)
  })
})

describe("canvas wrappers", () => {
  // Python (api/templates/css_modules.py) butts adjacent full-width sections together with sibling
  // selectors. In the canvas Puck wraps every block in div[data-puck-component], so the canvas
  // repeats those two rules through the wrappers.
  it("mirrors the full-width adjacency rules Python ships", async () => {
    const fs = await import("node:fs")
    const py = fs.readFileSync(`${__dirname}/../../../api/templates/css_modules.py`, "utf8")
    expect(py).toContain(".b-section--w-full + .b-section--w-full { margin-top: 0; }")
    expect(py).toContain(".b-section--w-full:has(+ .b-section--w-full) { margin-bottom: 0; }")
    expect(CANVAS_WRAPPER_CSS).toContain(
      "[data-puck-component]:has(>.b-section--w-full)+[data-puck-component]>.b-section--w-full{margin-top:0}"
    )
    expect(CANVAS_WRAPPER_CSS).toContain(
      "[data-puck-component]:has(>.b-section--w-full):has(+[data-puck-component]>.b-section--w-full)>.b-section--w-full{margin-bottom:0}"
    )
  })

  it("applies in a canvas-shaped DOM: wrapped adjacent full-width sections lose the gap, others keep it", () => {
    const doc = document.implementation.createHTMLDocument("canvas")
    const st = doc.createElement("style")
    st.textContent = ".b-section{margin:24px 0}" + CANVAS_WRAPPER_CSS
    doc.head.appendChild(st)
    doc.body.innerHTML =
      '<div data-puck-component="a"><div class="b-section b-section--w-full" id="a"></div></div>' +
      '<div data-puck-component="b"><div class="b-section b-section--w-full" id="b"></div></div>' +
      '<div data-puck-component="c"><div class="b-section" id="c"></div></div>'
    const q = (id: string) => doc.getElementById(id)!
    expect(q("a").matches("[data-puck-component]:has(>.b-section--w-full):has(+[data-puck-component]>.b-section--w-full)>.b-section--w-full")).toBe(true)
    expect(q("b").matches("[data-puck-component]:has(>.b-section--w-full)+[data-puck-component]>.b-section--w-full")).toBe(true)
    expect(q("b").matches("[data-puck-component]:has(>.b-section--w-full):has(+[data-puck-component]>.b-section--w-full)>.b-section--w-full")).toBe(false)
    expect(q("c").matches("[data-puck-component]:has(>.b-section--w-full)+[data-puck-component]>.b-section--w-full")).toBe(false)
  })
})

describe("accessible names keep the visible text (WCAG 2.5.3, axe label-content-name-mismatch)", () => {
  it("OverrideMark's reset button name starts with what it shows", async () => {
    const { OverrideMark } = await import("@/components/site-chrome/settings-ui")
    const { getByRole } = render(<OverrideMark custom templateLabel="Classic" onReset={() => {}} name="header layout" />)
    const btn = getByRole("button")
    expect(btn.textContent).toBe("Use template default (Classic)")
    expect(btn.getAttribute("aria-label")).toBe("Use template default (Classic) for header layout")
  })
})

describe("menu page muted note", () => {
  it("doesn't fade muted text below AA (no text-muted-foreground/80)", async () => {
    const fs = await import("node:fs")
    const src = fs.readFileSync(`${__dirname}/../pages/site-menu.tsx`, "utf8")
    expect(src).not.toContain("text-muted-foreground/80")
  })
})

describe("tenant switcher", () => {
  it("has no aria-label that replaces its visible name, tier and slug", async () => {
    const fs = await import("node:fs")
    const src = fs.readFileSync(`${__dirname}/../components/tenant-switcher.tsx`, "utf8")
    expect(src).not.toMatch(/aria-label=\{`Current tenant/)
    expect(src).toContain('<span className="sr-only">Switch tenant</span>')
  })
})
