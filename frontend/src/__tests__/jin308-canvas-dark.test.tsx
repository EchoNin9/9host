/**
 * JIN-308: Puck 0.24.0's CopyHostStyles copies the host <html> attributes, `class="dark"` included,
 * into the canvas iframe from its own effect. That pulled the admin's dark tokens and
 * `color-scheme: dark` into the site preview, so a dark-mode admin saw a different canvas from a
 * light-mode admin (and from the published page). Our iframe override is a portal child of
 * CopyHostStyles, so its effect runs first and Puck adds the class afterwards; keepCanvasLight
 * therefore removes it and keeps it removed with a MutationObserver until unmount.
 */
import fs from "node:fs"
import path from "node:path"
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, render } from "@testing-library/react"

// Puck (imported by the preset editor) measures itself at import; jsdom has no ResizeObserver.
vi.hoisted(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})
import { CANVAS_RESET_CSS, CanvasCss } from "@/editor/canvas-css"
import { keepCanvasLight } from "@/editor/keep-canvas-light"
import { CanvasStyles } from "@/editor/template-preset-editor"

afterEach(() => {
  cleanup()
})

/** A separate document standing in for the canvas iframe, with Puck's copied class already on <html>. */
function iframeDoc(): Document {
  const doc = document.implementation.createHTMLDocument("canvas")
  doc.documentElement.className = "dark other"
  return doc
}

/** MutationObserver callbacks are microtasks. */
const flush = () => new Promise<void>((r) => setTimeout(r, 0))

const RENDERERS: [string, (doc: Document) => ReturnType<typeof render>][] = [
  ["CanvasCss (page editor)", (doc) => render(<CanvasCss doc={doc} href="/t.css" colors={null}><p>x</p></CanvasCss>)],
  ["CanvasStyles (template preset editor)", (doc) => render(<CanvasStyles doc={doc} href="/t.css"><p>x</p></CanvasStyles>)],
]

describe.each(RENDERERS)("%s keeps the canvas out of dark mode (JIN-308)", (_name, mount) => {
  it("removes `dark` from the iframe <html> and keeps other classes", () => {
    const doc = iframeDoc()
    mount(doc)
    expect(doc.documentElement.classList.contains("dark")).toBe(false)
    expect(doc.documentElement.classList.contains("other")).toBe(true)
  })

  it("removes `dark` again when Puck re-adds it after mount", async () => {
    const doc = iframeDoc()
    mount(doc)
    doc.documentElement.classList.add("dark")
    await flush()
    expect(doc.documentElement.classList.contains("dark")).toBe(false)
    expect(doc.documentElement.classList.contains("other")).toBe(true)
  })

  it("stops watching after unmount", async () => {
    const doc = iframeDoc()
    mount(doc).unmount()
    doc.documentElement.classList.add("dark")
    await flush()
    expect(doc.documentElement.classList.contains("dark")).toBe(true)
  })
})

describe("keepCanvasLight", () => {
  it("leaves a document without `dark` untouched and does not loop", async () => {
    const doc = document.implementation.createHTMLDocument("canvas")
    doc.documentElement.className = "a b"
    const stop = keepCanvasLight(doc)
    doc.documentElement.classList.add("c")
    await flush()
    expect(doc.documentElement.className).toBe("a b c")
    stop()
  })
})

describe("CANVAS_RESET_CSS (JIN-308)", () => {
  it("resets color-scheme and the admin body colours", () => {
    expect(CANVAS_RESET_CSS).toContain("html,html.dark{color-scheme:normal}")
    expect(CANVAS_RESET_CSS).toContain("body{background-color:initial;color:initial}")
  })

  it("index.css paints the canvas backdrop white in both themes", () => {
    const css = fs.readFileSync(path.resolve(__dirname, "../index.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "")
    expect(css).toMatch(/^\[data-puck-shell\] \{[^}]*--puck-canvas-preview-color-bg:\s*#fff;/m)
  })
})
