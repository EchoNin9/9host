/**
 * T-62: per-section heading/body fonts. Normalization and classes mirror api/blocks/catalog.py,
 * sectionFontsCss mirrors section_fonts_css (shared fixture api/tests/fixtures/section_fonts_css.json),
 * the picker writes only role-valid catalogue keys, and the canvas loads every font the doc uses.
 */
import { describe, expect, it, vi } from "vitest"
import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { renderToStaticMarkup } from "react-dom/server"
import { normalizeSection, sectionClasses, sectionForSave } from "@/editor/section"
import { docSectionFonts } from "@/editor/section-fonts"
import { sectionFontsCss } from "@/editor/site-style"
import { fontFaceCss, fontFamilyCss, fontsForRole } from "@/editor/fonts"
import { canvasSiteCss } from "@/editor/canvas-colors"
import { CanvasCss } from "@/editor/canvas-css"
import { SectionField } from "@/editor/section-field"
import { EditorDataContext, type EditorData } from "@/editor/editor-data"
import { renderItems } from "@/editor/blocks"
import { buildEnv, type BlockDoc } from "@/editor/block-env"
import { toDoc, toPuckData } from "@/editor/puck-config"

// --- normalizeSection / sectionClasses -------------------------------------------------------------

describe("normalizeSection with fonts", () => {
  it("keeps role-valid catalogue keys after the enum fields, in Python's dict order", () => {
    const norm = normalizeSection({ body_font: "inter", align: "center", heading_font: "playfair-display", bg: "tint" })
    expect(norm).toEqual({ bg: "tint", align: "center", heading_font: "playfair-display", body_font: "inter" })
    expect(Object.keys(norm!)).toEqual(["bg", "align", "heading_font", "body_font"])
  })

  it("normalizes null fonts away", () => {
    expect(normalizeSection({ heading_font: null, body_font: null })).toBeNull()
    expect(normalizeSection({ bg: "tint", heading_font: null })).toEqual({ bg: "tint" })
  })

  it("treats a font-only section as present", () => {
    expect(normalizeSection({ heading_font: "oswald" })).toEqual({ heading_font: "oswald" })
    expect(normalizeSection({ body_font: "system-serif" })).toEqual({ body_font: "system-serif" })
  })

  it.each([
    ["a display face as body font", { body_font: "oswald" }],
    ["an unknown key", { heading_font: "comic-sans" }],
    ["a non-string", { heading_font: 3 }],
    ["an empty string", { body_font: "" }],
  ])("rejects %s (Python raises; the block renders unwrapped)", (_, value) => {
    expect(normalizeSection(value)).toBeUndefined()
  })
})

describe("sectionClasses with fonts", () => {
  it("appends hf then bf after the align class", () => {
    const s = normalizeSection({ align: "center", heading_font: "playfair-display", body_font: "inter", padding: "lg" })!
    expect(sectionClasses(s, 1, true)).toEqual([
      "b-section--pad-lg",
      "b-section--align-center",
      "b-section--hf-playfair-display",
      "b-section--bf-inter",
    ])
  })

  it("wraps a font-only section, including inside Columns", () => {
    expect(sectionClasses({ body_font: "lora" }, 2, true)).toEqual(["b-section--bf-lora"])
    const doc = {
      schema: 1,
      root: { props: { title: "t" } },
      content: [
        {
          type: "Columns",
          props: {
            id: "c1",
            count: 2,
            col_0: [{ type: "Divider", props: { id: "d1", section: { heading_font: "oswald", width: "wide" } } }],
            col_1: [],
          },
        },
      ],
    } as unknown as BlockDoc
    const env = buildEnv({ basePath: "", mediaBase: "/media/", tenantSlug: "acme", siteId: "s1", media: [], pages: [], posts: [], events: [] })
    const html = renderToStaticMarkup(<>{renderItems(doc.content, env)}</>)
    expect(html).toContain('<div class="b-section b-section--hf-oswald"><div class="b-section__inner"><hr class="b-divider"/>')
    expect(html).not.toContain("style=")
  })

  it("saves fonts through the Puck round trip and drops them when cleared", () => {
    const doc: BlockDoc = {
      schema: 1,
      root: { props: { title: "t", meta_description: "" } },
      content: [{ type: "Hero", props: { id: "h1", heading: "Hi", section: { heading_font: "playfair-display" } } }],
    }
    expect(toDoc(toPuckData(doc)).content[0].props.section).toEqual({ heading_font: "playfair-display" })
    expect(sectionForSave({ heading_font: null }, 1)).toBeUndefined()
  })
})

// --- sectionFontsCss ---------------------------------------------------------------------------------

type CssCase = { heading_keys: string[]; body_keys: string[]; css: string }
const fixture = Object.values(
  import.meta.glob("../../../api/tests/fixtures/section_fonts_css.json", { eager: true, import: "default" }),
)[0] as CssCase[] | undefined

const HEADING_RULE =
  'h1,h2,h3,h4,h5,h6,.site-title,.page-title,.hero-title,.content h1,.content h2,.content h3,.content h4,.content h5,.content h6,.b-hero__heading'
    .split(",")
    .map((sel) => `.b-section[class*="b-section--hf-"] ${sel}`)
    .join(",") + "{font-family:var(--section-heading-font)}"

describe("sectionFontsCss (slot 9)", () => {
  it("is empty when no section sets a font, so existing sites are byte-identical", () => {
    expect(sectionFontsCss([], [])).toBe("")
  })

  it("sets a custom property per heading key (so an inner section wins) plus one scoped heading rule", () => {
    const css = sectionFontsCss(["playfair-display", "oswald", "oswald"], [])
    const oswald = `.b-section--hf-oswald{--section-heading-font:${fontFamilyCss("oswald")}}`
    const playfair = `.b-section--hf-playfair-display{--section-heading-font:${fontFamilyCss("playfair-display")}}`
    expect(css.indexOf(oswald)).toBeGreaterThan(-1)
    expect(css.indexOf(playfair)).toBeGreaterThan(css.indexOf(oswald))
    expect(css.split(HEADING_RULE)).toHaveLength(2)
    expect(css).not.toMatch(/:is\(/)
  })

  it("sets font-family directly per body key, system stacks included", () => {
    const css = sectionFontsCss([], ["system-serif", "inter"])
    expect(css).toContain(`.b-section--bf-inter{font-family:${fontFamilyCss("inter")}}`)
    expect(css).toContain(`.b-section--bf-system-serif{font-family:${fontFamilyCss("system-serif")}}`)
    expect(css).not.toContain("--section-heading-font")
  })

  it.runIf(!!fixture)("matches every case in api/tests/fixtures/section_fonts_css.json", () => {
    for (const c of fixture!) expect(sectionFontsCss(c.heading_keys, c.body_keys)).toBe(c.css)
  })
})

// --- doc section fonts and canvas CSS ----------------------------------------------------------------

describe("docSectionFonts", () => {
  it("collects keys at every depth, sorted and de-duplicated, ignoring invalid sections", () => {
    const content = [
      { type: "Hero", props: { section: { heading_font: "playfair-display", body_font: "lora" } } },
      { type: "RichText", props: { section: { body_font: "oswald" } } },
      {
        type: "Columns",
        props: { col_0: [{ type: "CTA", props: { section: { heading_font: "bebas-neue" } } }], col_2: [{ type: "Spacer", props: { section: { body_font: "lora" } } }] },
      },
    ]
    expect(docSectionFonts(content)).toEqual({ heading: ["bebas-neue", "playfair-display"], body: ["lora"] })
  })
})

const DEFAULTS = { primary: "#2563eb", bg: "#fafbfc", text: "#1f2937" }

describe("canvas CSS", () => {
  it("loads @font-face for the Site style fonts and the section fonts, then appends the section rules last", () => {
    const site = { style: { heading_font: "inter" }, renderer: "business-generic" }
    const css = canvasSiteCss(site, DEFAULTS, { heading: ["playfair-display"], body: [] })
    expect(css.startsWith(fontFaceCss(["inter", "playfair-display"]))).toBe(true)
    expect(css.endsWith(sectionFontsCss(["playfair-display"], []))).toBe(true)
    expect(css).toContain("--brand-heading-font:")
  })

  it("adds a section-only font's @font-face live and drops it when the font is cleared", () => {
    const vars = document.createElement("style")
    vars.textContent = ":root{--template-primary:#2563eb;--template-bg:#fafbfc;--template-text:#1f2937}"
    document.head.appendChild(vars)
    const href = "https://api.test/api/templates/business-generic/css"
    const { rerender } = render(
      <CanvasCss doc={document} href={href} colors={null} sections={{ heading: [], body: [] }}>
        <p>canvas</p>
      </CanvasCss>,
    )
    act(() => {
      document.head.querySelector<HTMLLinkElement>("link[rel=stylesheet]")!.dispatchEvent(new Event("load"))
    })
    const style = () => document.head.querySelector("style[data-site-css]")!
    expect(style().textContent).not.toContain('font-family:"Playfair Display"')
    rerender(
      <CanvasCss doc={document} href={href} colors={null} sections={{ heading: ["playfair-display"], body: [] }}>
        <p>canvas</p>
      </CanvasCss>,
    )
    expect(style().textContent).toContain('@font-face{font-family:"Playfair Display"')
    expect(style().textContent).toContain(".b-section--hf-playfair-display{")
    rerender(
      <CanvasCss doc={document} href={href} colors={null} sections={{ heading: [], body: [] }}>
        <p>canvas</p>
      </CanvasCss>,
    )
    expect(style().textContent).not.toContain("Playfair Display")
    expect(document.head.querySelectorAll("style[data-site-css]")).toHaveLength(1)
  })
})

// --- picker --------------------------------------------------------------------------------------------

const DATA: EditorData = { siteId: "s1", pages: [], posts: [], media: [] }

function setup(value: unknown, inColumns = false) {
  const onChange = vi.fn()
  render(
    <EditorDataContext.Provider value={DATA}>
      <SectionField value={value} onChange={onChange} inColumns={inColumns} defaultOpen />
    </EditorDataContext.Provider>,
  )
  return onChange
}

const fonts = () => screen.getByRole("group", { name: "Fonts" })
const opener = (name: RegExp) => within(fonts()).getByRole("button", { name })

describe("SectionField fonts", () => {
  it("has labelled heading and body pickers that start at Site default", () => {
    setup(undefined)
    expect(opener(/^Heading font: Site default$/)).toBeTruthy()
    expect(opener(/^Body font: Site default$/)).toBeTruthy()
  })

  it("picking a heading font sets the key, keeping other section settings", () => {
    const onChange = setup({ bg: "tint" })
    fireEvent.click(opener(/^Heading font/))
    const group = screen.getByRole("radiogroup", { name: "Heading font" })
    fireEvent.click(within(group).getByRole("radio", { name: "Playfair Display" }))
    expect(onChange).toHaveBeenLastCalledWith({ bg: "tint", heading_font: "playfair-display" })
  })

  it("Site default (the first option) removes the key, and the prop when nothing else is set", () => {
    const onChange = setup({ heading_font: "oswald" })
    fireEvent.click(opener(/^Heading font: Oswald$/))
    const radios = within(screen.getByRole("radiogroup", { name: "Heading font" })).getAllByRole("radio")
    expect(radios[0].getAttribute("aria-label")).toBe("Site default")
    fireEvent.click(radios[0])
    expect(onChange).toHaveBeenLastCalledWith(undefined)
  })

  it("offers only body-role fonts for body (no display faces)", () => {
    setup(undefined)
    fireEvent.click(opener(/^Body font/))
    const names = within(screen.getByRole("radiogroup", { name: "Body font" }))
      .getAllByRole("radio")
      .map((r) => r.getAttribute("aria-label"))
    expect(names).toEqual(["Site default", ...fontsForRole("body").map((f) => f.name)])
    expect(names).not.toContain("Oswald")
  })

  it("is keyboard operable: the opener is a button and fonts are native radios", () => {
    const onChange = setup(undefined, true)
    const btn = opener(/^Body font/)
    btn.focus()
    expect(document.activeElement).toBe(btn)
    fireEvent.click(btn) // Enter/Space on a native button
    const lora = within(screen.getByRole("radiogroup", { name: "Body font" })).getByRole("radio", { name: "Lora" })
    lora.focus()
    fireEvent.click(lora) // Space on a native radio
    expect(onChange).toHaveBeenLastCalledWith({ body_font: "lora" })
  })

  it("shows the chosen fonts in the collapsed summary", () => {
    render(
      <EditorDataContext.Provider value={DATA}>
        <SectionField value={{ align: "center", heading_font: "playfair-display", body_font: "inter" }} onChange={vi.fn()} inColumns={false} />
      </EditorDataContext.Provider>,
    )
    const toggle = screen.getByRole("button", { name: /^Section/ })
    expect(toggle.textContent).toContain("Headings Playfair Display")
    expect(toggle.textContent).toContain("Body Inter")
  })
})
