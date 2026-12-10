/**
 * T-52 editor fields for the new blocks: list limits match the backend, closed values only, the
 * social-link rule (https:// only, mailto: for email), required logo alt text, and round-trips.
 */
import { fireEvent, render, screen, within } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import { IconPicker, LinesField, NEW_PICKERS, RequiredText, SocialLinksEditor, socialUrlError } from "@/editor/new-block-fields"
import { LIST_LIMITS, NEW_BLOCK_FIELDS, NEW_BLOCK_SAMPLES, NEW_BLOCKS, checkNewBlock, withSiteMedia } from "@/editor/new-block-spec"
import { makeBlockConfig, toDoc, toPuckData } from "@/editor/puck-config"
import { buildEnv, type BlockDoc } from "@/editor/block-env"
import { renderBlock } from "@/editor/blocks"

type ArrayField = { type: string; min?: number; max?: number; defaultItemProps?: unknown }
const config = makeBlockConfig()

describe("Puck config for the new blocks", () => {
  it.each(NEW_BLOCKS)("%s: a field for every prop, plus section", (type) => {
    const fields = config.components[type].fields as Record<string, unknown>
    expect(Object.keys(fields).sort()).toEqual([...Object.keys(NEW_BLOCK_FIELDS[type]), "section"].sort())
  })

  it.each(Object.entries(LIST_LIMITS).flatMap(([t, props]) => Object.keys(props).map((p) => [t, p] as const)))(
    "%s.%s list editor enforces the backend's min and max",
    (type, prop) => {
      const field = (config.components[type].fields as Record<string, ArrayField>)[prop]
      const [min, max] = (LIST_LIMITS as Record<string, Record<string, readonly [number, number]>>)[type][prop]
      if (field.type === "array") {
        expect([field.min, field.max]).toEqual([min, max])
        // A new item is valid on its own: adding one never breaks the block.
        const props = { ...NEW_BLOCK_SAMPLES[type], [prop]: [field.defaultItemProps] }
        if (min <= 1 && type !== "LogoRow") expect(checkNewBlock(type, props).ok, JSON.stringify(checkNewBlock(type, props))).toBe(true)
      } else {
        expect(field.type).toBe("custom") // social links: SocialLinksEditor, tested below
      }
    }
  )

  it.each(NEW_BLOCKS)("%s: a new block starts with its sample content, and it renders", (type) => {
    const defaults = config.components[type].defaultProps as Record<string, unknown>
    const media = [{ id: "m1", caption: "Acme" }, { id: "m2" }]
    const props = withSiteMedia(type, defaults, media)
    expect(checkNewBlock(type, props).ok).toBe(true)
    const env = buildEnv({ media: media.map((m) => ({ ...m, s3_key: `t/s/${m.id}.png` })) })
    expect(renderBlock(type, props, env, () => null)).not.toBeNull()
    expect(JSON.stringify(defaults)).not.toMatch(/lorem|ipsum/i)
  })

  it("ImageText and LogoRow pick up the site's images when inserted", async () => {
    const meta = { metadata: { media: [{ id: "a", caption: "Northwind" }, { id: "b", caption: "" }] }, trigger: "insert" }
    const resolve = (t: string) =>
      (config.components[t].resolveData as (d: unknown, p: unknown) => { props: Record<string, unknown> })(
        { props: config.components[t].defaultProps },
        meta
      )
    expect(resolve("ImageText").props.image).toEqual({ media_id: "a" })
    expect(resolve("LogoRow").props.logos).toEqual([
      { image: { media_id: "a" }, alt: "Northwind", link: null },
      { image: { media_id: "b" }, alt: "Partner name", link: null },
    ])
  })

  it("a doc with every new block survives the editor round trip unchanged", () => {
    const doc: BlockDoc = {
      schema: 1,
      root: { props: { title: "All", meta_description: "" } },
      content: NEW_BLOCKS.map((type, i) => ({ type, props: { id: `b${i}`, ...NEW_BLOCK_SAMPLES[type] } })),
    }
    expect(JSON.stringify(toDoc(toPuckData(doc)))).toBe(JSON.stringify(doc))
  })

  it("every enum picker offers exactly the backend's values", () => {
    const backend: Record<string, string[]> = {
      "Features.columns": ["2", "3", "4"],
      "CardGrid.columns": ["2", "3", "4"],
      "Testimonials.layout": ["grid", "single"],
      "ImageText.side": ["left", "right"],
      "ImageText.valign": ["center", "top", "bottom"],
      "ButtonGroup.align": ["default", "left", "center", "right"],
      "Banner.tone": ["info", "brand", "accent"],
      "SocialLinks.style": ["icons", "icons_labels"],
    }
    const offered = Object.fromEntries(
      Object.entries(NEW_PICKERS).flatMap(([t, props]) => Object.entries(props).map(([p, d]) => [`${t}.${p}`, d.choices.map((c) => c.value).sort()]))
    )
    expect(offered).toEqual(Object.fromEntries(Object.entries(backend).map(([k, v]) => [k, [...v].sort()])))
  })
})

describe("SocialLinksEditor", () => {
  const two = [
    { network: "instagram", url: "https://instagram.com/a" },
    { network: "email", url: "mailto:a@b.co" },
  ]

  it("asks for https:// (mailto: for email); http and other schemes are flagged", () => {
    expect(socialUrlError("instagram", "https://instagram.com/a")).toBeNull()
    expect(socialUrlError("instagram", "http://instagram.com/a")).toMatch(/https:\/\//)
    expect(socialUrlError("instagram", "javascript:alert(1)")).toMatch(/https:\/\//)
    expect(socialUrlError("email", "mailto:hi@example.com")).toBeNull()
    expect(socialUrlError("email", "https://example.com")).toMatch(/mailto:/)
    render(<SocialLinksEditor value={[{ network: "x", url: "http://x.com/a" }]} onChange={() => {}} min={1} max={10} />)
    expect(screen.getByRole("textbox", { name: "X address" }).getAttribute("aria-invalid")).toBe("true")
    expect(screen.getByText(/full https:\/\/ address/)).toBeTruthy()
  })

  it("cannot go below min or above max", () => {
    const onChange = vi.fn()
    const { rerender } = render(<SocialLinksEditor value={two.slice(0, 1)} onChange={onChange} min={1} max={2} />)
    expect((screen.getByRole("button", { name: "Remove Instagram" }) as HTMLButtonElement).disabled).toBe(true)
    rerender(<SocialLinksEditor value={two} onChange={onChange} min={1} max={2} />)
    expect((screen.getByRole("button", { name: /Add profile/ }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole("button", { name: "Remove Instagram" }))
    expect(onChange).toHaveBeenLastCalledWith([two[1]])
  })

  it("adds an unused network, reorders, and never offers a network twice", () => {
    const onChange = vi.fn()
    render(<SocialLinksEditor value={two} onChange={onChange} min={0} max={4} />)
    fireEvent.click(screen.getByRole("button", { name: /Add profile/ }))
    expect(onChange).toHaveBeenLastCalledWith([...two, { network: "facebook", url: "https://" }])
    fireEvent.click(screen.getByRole("button", { name: "Move Email up" }))
    expect(onChange).toHaveBeenLastCalledWith([two[1], two[0]])
    const first = screen.getByRole("radiogroup", { name: "Network for link 1" })
    expect((within(first).getByRole("radio", { name: "Email" }) as HTMLInputElement).disabled).toBe(true)
    expect((within(first).getByRole("radio", { name: "GitHub" }) as HTMLInputElement).disabled).toBe(false)
  })

  it("switching to email swaps the address scheme", () => {
    const onChange = vi.fn()
    render(<SocialLinksEditor value={two.slice(0, 1)} onChange={onChange} min={0} max={4} />)
    fireEvent.click(within(screen.getByRole("radiogroup", { name: "Network for link 1" })).getByRole("radio", { name: "Email" }))
    expect(onChange).toHaveBeenLastCalledWith([{ network: "email", url: "mailto:" }])
  })
})

describe("logo alt text (required)", () => {
  it("says it is required and never writes an empty value", () => {
    const onChange = vi.fn()
    render(<RequiredText label="Alt text" hint="Name the organisation." value="Acme" onChange={onChange} maxLength={200} />)
    const input = screen.getByRole("textbox", { name: /Alt text \(required\)/ })
    expect(input.hasAttribute("required")).toBe(true)
    fireEvent.change(input, { target: { value: "Acme Ltd" } })
    expect(onChange).toHaveBeenLastCalledWith("Acme Ltd")
    onChange.mockClear()
    fireEvent.change(input, { target: { value: "  " } })
    expect(onChange).not.toHaveBeenCalled()
    expect(input.getAttribute("aria-invalid")).toBe("true")
    expect(screen.getByText(/can’t be empty/)).toBeTruthy()
  })
})

describe("IconPicker", () => {
  it("searches the shared icon set and writes the icon key", () => {
    const onChange = vi.fn()
    render(<IconPicker value="check" onChange={onChange} />)
    expect((screen.getByRole("radio", { name: "Check" }) as HTMLInputElement).checked).toBe(true)
    fireEvent.change(screen.getByRole("searchbox", { name: "Search icons" }), { target: { value: "phone" } })
    const names = within(screen.getByRole("radiogroup", { name: "Icon" }))
      .getAllByRole("radio")
      .map((r) => r.getAttribute("aria-label"))
    // Labels and keys both match ("phone-mobile" is labelled Mobile).
    expect(names).toEqual(["Phone", "Mobile"])
    fireEvent.click(screen.getByRole("radio", { name: "Mobile" }))
    expect(onChange).toHaveBeenCalledWith("phone-mobile")
  })
})

describe("LinesField (plan features)", () => {
  it("keeps at most `max` lines of at most `maxLength` characters", () => {
    const onChange = vi.fn()
    render(<LinesField label="What’s included" value={[]} onChange={onChange} max={3} maxLength={5} />)
    fireEvent.change(screen.getByRole("textbox", { name: "What’s included" }), { target: { value: "a\nbbbbbbbb\nc\nd" } })
    expect(onChange).toHaveBeenLastCalledWith(["a", "bbbbb", "c"])
  })
})
