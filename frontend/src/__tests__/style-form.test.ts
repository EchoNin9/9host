/**
 * T-46: Site style form logic. Legacy branding pre-fill (ADR-0004 §1.4), the PUT payload
 * (T-41 API: `style` replaces the whole object, logo stays in `branding`), contrast warnings,
 * and the preview CSS (same pieces, same order as the published style.css §5.4 slots 6–8).
 */
import { describe, expect, it } from "vitest"
import {
  contrastWarnings,
  initialStyleForm,
  legacyBrandingCss,
  previewCss,
  stylePayload,
  styleFromBranding,
} from "@/editor/style-form"
import { TEMPLATE_DEFAULT_COLORS, TEMPLATE_PALETTE_CSS, derivedColorsCss, effectiveColors, primaryInkCss, siteStyleCss } from "@/editor/site-style"
import { fontFaceCss } from "@/editor/fonts"

describe("styleFromBranding (ADR-0004 §1.4 pre-fill)", () => {
  it("maps the legacy colour keys, dropping alpha digits", () => {
    expect(
      styleFromBranding({ primary_color: "#1D4ED8", secondary_color: "#abc", background_color: "#ffffff80", text_color: "#1118" }),
    ).toEqual({ style: { primary: "#1d4ed8", secondary: "#aabbcc", bg: "#ffffff", text: "#111111" }, unmatchedFont: null })
  })
  it("skips 5- and 7-digit and non-hex values", () => {
    expect(styleFromBranding({ primary_color: "#12345", text_color: "#1234567", background_color: "red" }).style).toEqual({})
  })
  it("maps font_family to a catalogue family name, ignoring case", () => {
    expect(styleFromBranding({ font_family: "playfair display" }).style).toEqual({ body_font: "playfair-display" })
    expect(styleFromBranding({ font_family: "Inter" }).style).toEqual({ body_font: "inter" })
  })
  it("maps system stacks: Georgia to system-serif, Arial/Helvetica to system-sans", () => {
    expect(styleFromBranding({ font_family: "Georgia" }).style).toEqual({ body_font: "system-serif" })
    expect(styleFromBranding({ font_family: "arial" }).style).toEqual({ body_font: "system-sans" })
    expect(styleFromBranding({ font_family: "Helvetica" }).style).toEqual({ body_font: "system-sans" })
  })
  it("leaves body_font unset and reports a font not in the list, or a heading-only face", () => {
    expect(styleFromBranding({ font_family: "Comic Sans" })).toEqual({ style: {}, unmatchedFont: "Comic Sans" })
    expect(styleFromBranding({ font_family: "Bebas Neue" })).toEqual({ style: {}, unmatchedFont: "Bebas Neue" })
  })
  it("an empty or missing branding pre-fills nothing", () => {
    expect(styleFromBranding(undefined)).toEqual({ style: {}, unmatchedFont: null })
    expect(styleFromBranding({ logo_s3_key: "acme/logo.png" })).toEqual({ style: {}, unmatchedFont: null })
  })
})

describe("initialStyleForm", () => {
  it("a styled site opens with its clean style; legacy branding is ignored", () => {
    const f = initialStyleForm({ style: { primary: "#ABC", radius: "default", bogus: "x" }, branding: { primary_color: "#ff0000", logo_s3_key: "k" } })
    expect(f).toEqual({ style: { primary: "#aabbcc" }, logo: "k", legacy: false, unmatchedFont: null })
  })
  it("a legacy site opens with its branding values shown", () => {
    const f = initialStyleForm({ branding: { primary_color: "#0d9488", font_family: "Lora" } })
    expect(f).toEqual({ style: { primary: "#0d9488", body_font: "lora" }, logo: "", legacy: true, unmatchedFont: null })
  })
})

describe("stylePayload (T-41 PUT body)", () => {
  const legacySite = { branding: { logo_s3_key: "acme/logo.png", primary_color: "#0d9488", font_family: "Lora" } }

  it("legacy site saved untouched sends nothing, so published output cannot change", () => {
    const init = initialStyleForm(legacySite)
    expect(stylePayload(legacySite, init, { style: { ...init.style }, logo: init.logo })).toBeNull()
  })

  it("legacy site with only a new logo keeps its legacy colour and font and sends no style", () => {
    const init = initialStyleForm(legacySite)
    expect(stylePayload(legacySite, init, { style: init.style, logo: "acme/new.png" })).toEqual({
      branding: { logo_s3_key: "acme/new.png", primary_color: "#0d9488", font_family: "Lora" },
    })
  })

  it("a style change writes the whole style object and a logo-only branding", () => {
    const init = initialStyleForm(legacySite)
    const body = stylePayload(legacySite, init, { style: { ...init.style, radius: "lg" }, logo: init.logo })
    expect(body).toEqual({
      style: { primary: "#0d9488", body_font: "lora", radius: "lg" },
      branding: { logo_s3_key: "acme/logo.png" },
    })
  })

  it("reset on a legacy site writes style {} (template defaults; legacy colours switched off)", () => {
    const init = initialStyleForm(legacySite)
    expect(stylePayload(legacySite, init, { style: {}, logo: init.logo })).toEqual({
      style: {},
      branding: { logo_s3_key: "acme/logo.png" },
    })
  })

  it("styled site: removing the logo sends an empty branding", () => {
    const site = { style: { primary: "#111111" }, branding: { logo_s3_key: "k" } }
    const init = initialStyleForm(site)
    expect(stylePayload(site, init, { style: init.style, logo: "" })).toEqual({ branding: {} })
  })

  it("never sends invalid or default values", () => {
    const site = { style: {} }
    const init = initialStyleForm(site)
    const body = stylePayload(site, init, {
      style: { primary: "#AbCdEf", radius: "default" as never, spacing: "compact", button: "solid" as never },
      logo: "",
    })
    expect(body).toEqual({ style: { primary: "#abcdef", spacing: "compact" }, branding: {} })
  })
})

describe("contrastWarnings", () => {
  const defaults = TEMPLATE_DEFAULT_COLORS["business-generic"]
  it("none for template defaults or a passing custom pair", () => {
    expect(contrastWarnings({}, defaults)).toEqual([])
    expect(contrastWarnings({ text: "#111111", bg: "#ffffff", primary: "#1d4ed8" }, defaults)).toEqual([])
  })
  it("warns when text on background fails AA", () => {
    const w = contrastWarnings({ text: "#999999", bg: "#ffffff" }, defaults)
    expect(w.map((x) => x.id)).toEqual(["text-bg"])
    expect(w[0].ratio).toBeLessThan(4.5)
  })
  it("warns when no button text colour reaches AA on the primary", () => {
    // Mid grey: about 3.9:1 with white and 4.4:1 with dark text, so neither reaches 4.5.
    expect(contrastWarnings({ primary: "#808080" }, defaults).map((x) => x.id)).toEqual(["button"])
  })
})

describe("legacyBrandingCss (mirror of base_layout.branding_styles, inner CSS)", () => {
  it("matches the Python output for every key, in order", () => {
    expect(
      legacyBrandingCss({ primary_color: "#123", secondary_color: "#456", font_family: "Lora", background_color: "#fff", text_color: "#000" }),
    ).toBe(
      ":root {\n  --brand-primary: #123;\n  --brand-secondary: #456;\n  --brand-font: Lora, sans-serif;\n" +
        "  --brand-bg: #fff;\n  --brand-text: #000;\n}\n",
    )
  })
  it("drops invalid values and returns empty when nothing is left", () => {
    expect(legacyBrandingCss({ primary_color: "red", font_family: "x;}" })).toBe("")
    expect(legacyBrandingCss(undefined)).toBe("")
  })
})

describe("previewCss", () => {
  it("styled: fonts, derived colours, then site style with the renderer's palette_css", () => {
    const style = { primary: "#1d4ed8", bg: "#0b1020", text: "#e5e7eb", heading_font: "playfair-display", radius: "lg" }
    const eff = effectiveColors(style, null, null, TEMPLATE_DEFAULT_COLORS["musician-band"])
    expect(previewCss(style, null, "musician-band")).toBe(
      fontFaceCss(["playfair-display"]) +
        derivedColorsCss(eff) +
        siteStyleCss(style, eff, null, TEMPLATE_PALETTE_CSS["musician-band"]) +
        primaryInkCss(style, eff, "musician-band"),
    )
  })
  it("legacy: derived colours from branding, then the branding overrides", () => {
    const branding = { primary_color: "#0d9488" }
    const eff = effectiveColors(null, branding, null, TEMPLATE_DEFAULT_COLORS["business-generic"])
    expect(previewCss(null, branding, "business-generic")).toBe(derivedColorsCss(eff) + legacyBrandingCss(branding))
  })
  it("an unknown renderer falls back to business-generic defaults, no palette_css and only the shared ink rules", () => {
    const style = { bg: "#ffffff" }
    const eff = effectiveColors(style, null, null, TEMPLATE_DEFAULT_COLORS["business-generic"])
    expect(previewCss(style, null, "custom-thing")).toBe(
      derivedColorsCss(eff) + siteStyleCss(style, eff, null, "") + primaryInkCss(style, eff, null),
    )
  })
  it("never references a third-party font host", () => {
    const css = previewCss({ heading_font: "inter", body_font: "lora" }, null, "business-generic")
    expect(css).toContain('url("/fonts/')
    expect(css).not.toMatch(/googleapis|gstatic|@import|url\("http/)
  })
})
