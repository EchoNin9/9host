/**
 * T-59a: the TypeScript mirrors of the F-6 (C1 and bidi controls) and F-7 (balanced font quotes)
 * backend fixes. Python parity for F-6 is also covered by the spawning tests
 * (site-chrome-python.test.ts, new-block-validation.test.ts).
 */
import { describe, expect, it } from "vitest"
import { externalOk } from "@/editor/block-env"
import { checkNewBlock } from "@/editor/new-block-spec"
import { normalizeSection } from "@/editor/section"
import { fromNav, navErrors } from "@/editor/site-nav"
import { TEMPLATE_DEFAULT_COLORS, effectiveColors, siteStyleCss } from "@/editor/site-style"
import { legacyBrandingCss } from "@/editor/style-form"
import { TOKENS } from "@/lib/template-tokens"

const RLO = "‮"
const CSI = "\u009b"
const STRIPPED = [RLO, CSI, "\u0080", "\u009f", "‪", "⁦", "⁩"]
const KEPT = ["‎", "‏", "؜", "‍", "‌", "­", "﻿"]

describe("F-6: C1 and bidi controls", () => {
  it("externalOk rejects them (core._external_ok)", () => {
    expect(externalOk("https://example.com/a")).toBe(true)
    for (const ch of STRIPPED) expect(externalOk(`https://example.com/${ch}a`), ch).toBe(false)
  })

  it("block text strips them and keeps RTL marks and joiners (core.text)", () => {
    for (const ch of STRIPPED) expect(checkNewBlock("Banner", { text: `${ch}` }).ok, ch).toBe(false) // blank once stripped
    for (const ch of KEPT) expect(checkNewBlock("Banner", { text: `${ch}` }).ok, ch).toBe(true)
  })

  it("section bg_image id strips them (core.media -> core.text)", () => {
    expect(normalizeSection({ bg: "image", bg_image: { media_id: `m${RLO}1${CSI}` } })).toEqual({ bg: "image", bg_image: { media_id: "m1" } })
    expect(normalizeSection({ bg: "image", bg_image: { media_id: `m‏1` } })?.bg_image).toEqual({ media_id: "m‏1" })
  })

  it("navErrors flags them in labels and link strings (rejected on save)", () => {
    const menu = (item: Record<string, unknown>) => fromNav({ items: [item as never] })
    expect(navErrors(menu({ label: `A${RLO}B`, link: { kind: "home" } }))[0]).toMatchObject({
      path: "nav.items[0].label",
      message: "must not contain control characters",
    })
    expect(navErrors(menu({ label: "X", link: { kind: "external", url: `https://a.example/${RLO}` } }))[0]?.path).toBe("nav.items[0].link.url")
    expect(navErrors(menu({ label: `a\u0085b`, link: { kind: "home" } }))).toEqual([]) // U+0085 is whitespace
    for (const ch of KEPT.filter((c) => c !== "﻿")) expect(navErrors(menu({ label: `a${ch}b`, link: { kind: "home" } })), ch).toEqual([])
  })
})

describe("F-7: font names need balanced, non-empty quotes (base_layout._FONT_RE)", () => {
  const REJECTED = ["Arial'", "it's", "''", "'Arial", "a''b", "Open Sans, 'Fira", "'", "Arial\n", "a".repeat(101), ""]
  const ACCEPTED = ["Open Sans, 'Fira-Code'", "Georgia, 'Times New Roman'", "Poppins", "'Lora', serif", "a".repeat(100)]

  it("template tokens (lib/template-tokens FONT_RE)", () => {
    const re = TOKENS.find((t) => t.key === "heading_font")!.re
    for (const f of REJECTED) expect(re.test(f), f).toBe(false)
    for (const f of ACCEPTED) expect(re.test(f), f).toBe(true)
  })

  it("legacy branding (style-form LEGACY_FONT_RE)", () => {
    for (const f of REJECTED) expect(legacyBrandingCss({ font_family: f }), f).toBe("")
    for (const f of ACCEPTED) expect(legacyBrandingCss({ font_family: f })).toBe(`:root {\n  --brand-font: ${f}, sans-serif;\n}\n`)
  })

  it("token heading font in site style (site-style TOKEN_FONT_RE)", () => {
    const style = { body_font: "inter" }
    const eff = effectiveColors(style, null, null, TEMPLATE_DEFAULT_COLORS["business-generic"])
    const rule = "h1,h2,h3,h4{font-family:var(--template-heading-font)}"
    for (const f of REJECTED) expect(siteStyleCss(style, eff, { heading_font: f }), f).not.toContain(rule)
    for (const f of ACCEPTED) expect(siteStyleCss(style, eff, { heading_font: f }), f).toContain(rule)
  })
})
