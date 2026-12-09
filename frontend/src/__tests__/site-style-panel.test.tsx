/**
 * T-46: Site style panel. Each control writes the right field with a valid value; a palette
 * click sets all five colours; a pairing click sets both fonts; reset clears overrides; the
 * payload matches the T-41 API; a legacy-branding site saved untouched sends nothing.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import { SiteStylePanel } from "@/pages/site-style"
import { PAIRINGS, PALETTES } from "@/editor/style-presets"
import { styleCssHref, type StylePayload } from "@/editor/style-form"

afterEach(cleanup)

function setup(site: { style?: unknown; branding?: Record<string, unknown> }, canEdit = true) {
  const onSave = vi.fn<(body: StylePayload) => Promise<boolean>>(async () => true)
  const router = createMemoryRouter(
    [
      {
        path: "/",
        element: (
          <SiteStylePanel
            site={{ id: "s1", name: "Acme", ...site }}
            renderer="business-generic"
            cssHref="/api/templates/business-generic/css"
            canEdit={canEdit}
            onSave={onSave}
            onUploadLogo={async () => null}
            backTo="/acme/sites/s1/edit"
          />
        ),
      },
      { path: "/acme/sites/s1/edit", element: <h1>Content</h1> },
    ],
    { initialEntries: ["/"] },
  )
  render(<RouterProvider router={router} />)
  const save = () => screen.getByRole("button", { name: /save style/i })
  return { onSave, save, router }
}

const hex = (label: string) => screen.getByRole("textbox", { name: label }) as HTMLInputElement
const lastBody = (fn: { mock: { calls: unknown[][] } }) => fn.mock.calls.at(-1)![0] as StylePayload

describe("SiteStylePanel", () => {
  it("a palette click sets all five colours", async () => {
    const { onSave, save } = setup({ style: {} })
    const p = PALETTES[1]
    fireEvent.click(screen.getByRole("radio", { name: `${p.name} palette` }))
    expect(hex("Primary").value).toBe(p.colors.primary)
    expect(hex("Secondary").value).toBe(p.colors.secondary)
    expect(hex("Accent").value).toBe(p.colors.accent)
    expect(hex("Background").value).toBe(p.colors.bg)
    expect(hex("Text").value).toBe(p.colors.text)
    expect((screen.getByRole("radio", { name: `${p.name} palette` }) as HTMLInputElement).checked).toBe(true)
    await act(async () => fireEvent.click(save()))
    expect(lastBody(onSave)).toEqual({ style: { ...p.colors }, branding: {} })
  })

  it("a pairing click sets both fonts", async () => {
    const { onSave, save } = setup({ style: { primary: "#111111" } })
    const p = PAIRINGS[0]
    fireEvent.click(screen.getByRole("radio", { name: new RegExp(`^${p.name} pairing`) }))
    await act(async () => fireEvent.click(save()))
    expect(lastBody(onSave)).toEqual({
      style: { primary: "#111111", heading_font: p.heading_font, body_font: p.body_font },
      branding: {},
    })
  })

  it("a hex entry writes a normalized colour; an invalid one is not written", async () => {
    const { onSave, save } = setup({ style: {} })
    fireEvent.change(hex("Accent"), { target: { value: "#F5A" } })
    fireEvent.blur(hex("Accent"))
    fireEvent.change(hex("Text"), { target: { value: "red" } })
    fireEvent.blur(hex("Text"))
    expect(screen.getByText(/use a hex colour/i)).toBeTruthy()
    await act(async () => fireEvent.click(save()))
    expect(lastBody(onSave)).toEqual({ style: { accent: "#ff55aa" }, branding: {} })
  })

  it("typing a 6-digit hex one key at a time is not cut short by the 3-digit form", async () => {
    const { onSave, save } = setup({ style: {} })
    const input = hex("Primary")
    let typed = ""
    for (const ch of "#1d4ed8") {
      typed = input.value + ch
      fireEvent.change(input, { target: { value: typed } })
    }
    expect(input.value).toBe("#1d4ed8")
    fireEvent.blur(input)
    await act(async () => fireEvent.click(save()))
    expect(lastBody(onSave)).toEqual({ style: { primary: "#1d4ed8" }, branding: {} })
  })

  it("radius, spacing, button and font pickers write closed-enum values and catalogue keys", async () => {
    const { onSave, save } = setup({ style: {} })
    const group = (name: string) => within(screen.getByRole("radiogroup", { name }))
    fireEvent.click(group("Corners").getByRole("radio", { name: "Soft" }))
    fireEvent.click(group("Spacing").getByRole("radio", { name: "Compact" }))
    fireEvent.click(group("Buttons").getByRole("radio", { name: "Outline" }))
    fireEvent.click(screen.getByRole("button", { name: /heading font/i }))
    fireEvent.click(screen.getByRole("radio", { name: "Bebas Neue" }))
    fireEvent.click(screen.getByRole("button", { name: /body font/i }))
    // Display faces are heading-only: not offered for body text.
    const bodyGroup = within(screen.getAllByRole("radiogroup", { name: /body font/i })[0])
    expect(bodyGroup.queryByRole("radio", { name: "Bebas Neue" })).toBeNull()
    fireEvent.click(bodyGroup.getByRole("radio", { name: "Lora" }))
    await act(async () => fireEvent.click(save()))
    expect(lastBody(onSave)).toEqual({
      style: { radius: "lg", spacing: "compact", button: "outline", heading_font: "bebas-neue", body_font: "lora" },
      branding: {},
    })
  })

  it("choosing Template default drops the value (default is never stored)", async () => {
    const { onSave, save } = setup({ style: { radius: "lg", button: "pill" } })
    fireEvent.click(within(screen.getByRole("radiogroup", { name: "Corners" })).getByRole("radio", { name: "Template" }))
    fireEvent.click(within(screen.getByRole("radiogroup", { name: "Buttons" })).getByRole("radio", { name: "Solid" }))
    await act(async () => fireEvent.click(save()))
    expect(lastBody(onSave)).toEqual({ style: {}, branding: {} })
  })

  it("reset to template defaults clears every override", async () => {
    const { onSave, save } = setup({
      style: { primary: "#123456", heading_font: "inter", radius: "sm", spacing: "relaxed", button: "soft" },
      branding: { logo_s3_key: "acme/logo.png" },
    })
    fireEvent.click(screen.getByRole("button", { name: /reset to template defaults/i }))
    expect(hex("Primary").value).toBe("")
    await act(async () => fireEvent.click(save()))
    expect(lastBody(onSave)).toEqual({ style: {}, branding: { logo_s3_key: "acme/logo.png" } })
  })

  it("legacy branding site opens with its values shown and has nothing to save untouched", async () => {
    const { onSave, save } = setup({ branding: { primary_color: "#0d9488", font_family: "Comic Sans" } })
    expect(hex("Primary").value).toBe("#0d9488")
    expect(screen.getByText(/isn.t in the font list/i).textContent).toContain("Comic Sans")
    expect((save() as HTMLButtonElement).disabled).toBe(true)
    await act(async () => fireEvent.click(save()))
    expect(onSave).not.toHaveBeenCalled()
  })

  it("shows a contrast warning for a failing combination but still saves", async () => {
    const { onSave, save } = setup({ style: {} })
    fireEvent.change(hex("Text"), { target: { value: "#cccccc" } })
    fireEvent.change(hex("Background"), { target: { value: "#ffffff" } })
    expect(screen.getByText(/text on background is/i)).toBeTruthy()
    await act(async () => fireEvent.click(save()))
    expect(lastBody(onSave)).toEqual({ style: { text: "#cccccc", bg: "#ffffff" }, branding: {} })
  })

  it("the preview gets the published CSS for the current values", () => {
    setup({ style: {} })
    fireEvent.click(screen.getByRole("radio", { name: `${PALETTES[0].name} palette` }))
    const frame = screen.getByTitle(/preview of your site/i) as HTMLIFrameElement
    expect(frame.getAttribute("srcdoc")).toContain('href="/api/templates/business-generic/css"')
    expect(frame.getAttribute("sandbox")).toBe("allow-same-origin")
  })

  it("read-only roles see the panel with every control disabled", () => {
    setup({ style: {} }, false)
    // Disabled through the enclosing <fieldset disabled>, so check :disabled, not the property.
    expect(screen.getByRole("radio", { name: `${PALETTES[0].name} palette` }).matches(":disabled")).toBe(true)
    expect(screen.getByRole("textbox", { name: "Primary" }).matches(":disabled")).toBe(true)
    expect(screen.queryByRole("button", { name: /save style/i })).toBeNull()
  })
})

describe("styleCssHref", () => {
  it("uses the site's pinned template version, as the page editor canvas does (T-47)", () => {
    expect(styleCssHref({ template_id: "personal-tech", template_version: 3 })).toMatch(/\/api\/templates\/personal-tech\/css\?version=3$/)
  })
  it("falls back to the unversioned canvas CSS and the default template", () => {
    expect(styleCssHref({ template_id: "personal-tech" })).toMatch(/\/api\/templates\/personal-tech\/css$/)
    expect(styleCssHref({})).toMatch(/\/api\/templates\/business-generic\/css$/)
  })
})
