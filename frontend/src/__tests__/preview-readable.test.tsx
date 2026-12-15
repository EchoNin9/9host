/**
 * JIN-194: readable live previews. StylePreview opens at tablet (768) width, ChromePreview at desktop
 * unless told otherwise; radio groups get unique names; the Menu page's header crop drops the hero
 * and footer, keeps the Menu panel open across header swaps, and sizes the frame to the measured
 * header and open menu.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { StylePreview } from "@/components/site-style/style-preview"
import { ChromePreview } from "@/components/site-chrome/chrome-preview"
import {
  chromePreviewDocument,
  CROP_FALLBACK_HEIGHT,
  HEADER_CROP_CSS,
  measureHeaderCrop,
} from "@/components/site-chrome/chrome-preview-document"

afterEach(cleanup)

const parse = (html: string) => new DOMParser().parseFromString(html, "text/html")
const radio = (scope: HTMLElement, name: string) => within(scope).getByRole("radio", { name }) as HTMLInputElement
const frame = (scope: HTMLElement) => scope.querySelector("iframe") as HTMLIFrameElement

const HEADER =
  '<header class="site-header site-header--classic"><a class="site-brand" href="/"><span class="site-title">Acme</span></a>' +
  '<nav class="site-nav" aria-label="Main"><ul><li><a href="/a/">About</a></li></ul></nav>' +
  '<details class="site-menu"><summary class="site-menu__toggle"><span>Menu</span></summary>' +
  '<nav class="site-menu__nav" aria-label="Main"><ul><li><a href="/a/">About</a></li></ul></nav></details></header>'

function chrome(props: Partial<Parameters<typeof ChromePreview>[0]> = {}) {
  return (
    <ChromePreview cssHref="/api/templates/business-generic/css" css="" headerHtml={HEADER} footerHtml="<footer class='site-footer'></footer>" loading={false} {...props} />
  )
}

describe("default device", () => {
  it("StylePreview opens at tablet width, and the toggle still switches", () => {
    const { container } = render(<StylePreview cssHref="/x.css" css="" siteName="Acme" logoUrl={null} />)
    expect(radio(container, "Tablet").checked).toBe(true)
    expect(frame(container).style.width).toBe("768px")
    fireEvent.click(radio(container, "Desktop"))
    expect(radio(container, "Desktop").checked).toBe(true)
    expect(frame(container).style.width).toBe("1280px")
    fireEvent.click(radio(container, "Mobile"))
    expect(frame(container).style.width).toBe("390px")
  })

  it("ChromePreview opens at desktop width by default (Header and footer)", () => {
    const { container } = render(chrome())
    expect(radio(container, "Desktop").checked).toBe(true)
    expect(frame(container).style.width).toBe("1280px")
  })

  it("ChromePreview honours defaultDevice, and the toggle still switches", () => {
    const { container } = render(chrome({ defaultDevice: "tablet", crop: "header" }))
    expect(radio(container, "Tablet").checked).toBe(true)
    expect(frame(container).style.width).toBe("768px")
    fireEvent.click(radio(container, "Mobile"))
    expect(radio(container, "Mobile").checked).toBe(true)
    expect(frame(container).style.width).toBe("390px")
  })

  it("two previews on one screen have separate radio groups", () => {
    render(
      <>
        <StylePreview cssHref="/x.css" css="" siteName="Acme" logoUrl={null} />
        <StylePreview cssHref="/x.css" css="" siteName="Acme" logoUrl={null} />
        {chrome()}
        {chrome()}
      </>,
    )
    const names = screen.getAllByRole("radiogroup", { name: "Preview width" }).map((g) => (within(g).getAllByRole("radio")[0] as HTMLInputElement).name)
    expect(names.every(Boolean)).toBe(true)
    expect(new Set(names).size).toBe(4)
  })
})

describe("header crop document", () => {
  const doc = parse(chromePreviewDocument({ cssHref: "/x.css", css: "a{}", headerHtml: HEADER, footerHtml: "<footer class='site-footer'>f</footer>", crop: "header" }))

  it("has the header and no hero, filler or footer", () => {
    expect(doc.querySelector("header.site-header")).not.toBeNull()
    expect(doc.querySelector(".b-hero, .b-richtext, main, footer.site-footer")).toBeNull()
  })

  it("adds the min-height override as a second, static style", () => {
    const styles = doc.querySelectorAll("style")
    expect(styles.length).toBe(2)
    expect(styles[0].textContent).toBe("a{}")
    expect(styles[1].textContent).toBe(HEADER_CROP_CSS)
    expect(HEADER_CROP_CSS).toMatch(/html, body, \.site-wrapper \{ min-height: 0 !important \}/)
  })

  it("the page variant is unchanged: hero, filler and footer, one style", () => {
    const page = parse(chromePreviewDocument({ cssHref: "/x.css", css: "", headerHtml: HEADER, footerHtml: "<footer class='site-footer'></footer>" }))
    expect(page.querySelector(".b-hero")).not.toBeNull()
    expect(page.querySelector("footer.site-footer")).not.toBeNull()
    expect(page.querySelectorAll("style").length).toBe(1)
  })
})

describe("measureHeaderCrop", () => {
  const rect = (bottom: number, h = 10) => ({ top: bottom - h, bottom, height: h, width: 100, left: 0, right: 100, x: 0, y: bottom - h, toJSON() {} }) as DOMRect

  it("takes the lowest of the header, the open Menu panel and open dropdowns, rounded up, plus a margin", () => {
    const d = parse(`<body>${HEADER}</body>`)
    ;(d.querySelector("details.site-menu") as HTMLDetailsElement).open = true
    d.querySelector("header")!.getBoundingClientRect = () => rect(80.2)
    d.querySelector(".site-menu__nav")!.getBoundingClientRect = () => rect(240.4)
    expect(measureHeaderCrop(d)).toBe(257)
  })

  it("ignores a closed Menu panel and returns null when nothing has a box", () => {
    const d = parse(`<body>${HEADER}</body>`)
    d.querySelector("header")!.getBoundingClientRect = () => rect(80)
    d.querySelector(".site-menu__nav")!.getBoundingClientRect = () => rect(240)
    expect(measureHeaderCrop(d)).toBe(96)
    expect(measureHeaderCrop(parse(`<body>${HEADER}</body>`))).toBeNull() // jsdom: zero-size boxes
    expect(measureHeaderCrop(null)).toBeNull()
  })
})

describe("ChromePreview header crop", () => {
  /** jsdom never loads srcdoc: write the document into the frame and fire load. */
  function load(iframe: HTMLIFrameElement) {
    const d = iframe.contentDocument!
    d.open()
    d.write(iframe.getAttribute("srcdoc")!)
    d.close()
    fireEvent.load(iframe)
    return d
  }

  it("opens the Menu panel on load, keeps the user's choice across header swaps, and skips the footer", async () => {
    const { container, rerender } = render(chrome({ crop: "header", defaultDevice: "tablet" }))
    const d = load(frame(container))
    expect((d.querySelector("details.site-menu") as HTMLDetailsElement).open).toBe(true)
    expect(d.querySelector("footer")).toBeNull()

    // Editing a label swaps the header: still open.
    rerender(chrome({ crop: "header", defaultDevice: "tablet", headerHtml: HEADER.replace(/About/g, "About us"), footerHtml: "<footer class='site-footer'>x</footer>" }))
    const menu = d.querySelector("details.site-menu") as HTMLDetailsElement
    expect(menu.textContent).toContain("About us")
    expect(menu.open).toBe(true)
    expect(d.querySelector("footer")).toBeNull()

    // The user closes it: the next swap keeps it closed.
    menu.open = false
    menu.dispatchEvent(new Event("toggle"))
    rerender(chrome({ crop: "header", defaultDevice: "tablet", headerHtml: HEADER.replace(/About/g, "Team") }))
    expect((d.querySelector("details.site-menu") as HTMLDetailsElement).open).toBe(false)
    expect(d.querySelector("details.site-menu")!.textContent).toContain("Team")
  })

  it("sizes the box to the measured content, and falls back to a fixed height when it can't measure", async () => {
    vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame"] })
    try {
      const { container } = render(chrome({ crop: "header", defaultDevice: "tablet" }))
      const box = container.querySelector('[data-testid="chrome-preview-box"]') as HTMLElement
      // jsdom has no layout: nothing measurable, so the fallback height applies.
      expect(frame(container).style.height).toBe(`${CROP_FALLBACK_HEIGHT}px`)
      expect(box.style.height).toBe(`${CROP_FALLBACK_HEIGHT}px`)

      const d = load(frame(container))
      d.querySelector("header")!.getBoundingClientRect = () => ({ top: 0, bottom: 120, height: 120, width: 768 }) as DOMRect
      d.querySelector(".site-menu__nav")!.getBoundingClientRect = () => ({ top: 90, bottom: 300, height: 210, width: 200 }) as DOMRect
      d.querySelector("details.site-menu")!.dispatchEvent(new Event("toggle"))
      await act(async () => vi.advanceTimersToNextFrame())
      expect(frame(container).style.height).toBe("316px")
      expect(box.style.height).toBe("316px")
    } finally {
      vi.useRealTimers()
    }
  })

  it("the page crop keeps the box filling the panel and swaps the footer", () => {
    const { container, rerender } = render(chrome())
    const d = load(frame(container))
    expect((container.querySelector('[data-testid="chrome-preview-box"]') as HTMLElement).style.height).toBe("")
    expect(d.querySelector("details.site-menu")!.hasAttribute("open")).toBe(false)
    rerender(chrome({ footerHtml: '<footer class="site-footer">new</footer>' }))
    expect(d.querySelector("footer")!.textContent).toBe("new")
  })
})
