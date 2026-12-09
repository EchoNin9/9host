/**
 * T-46: ready-made palettes and font pairings (ADR-0004 §2.1: frontend data in style-presets.ts).
 * Every palette passes WCAG AA for text on background and for button text on primary, computed
 * with the same colour maths Python uses (site-style.ts mirror). Every pairing uses catalogue
 * fonts in the right role.
 */
import { describe, expect, it } from "vitest"
import { PAIRINGS, PALETTES, matchingPairing, matchingPalette } from "@/editor/style-presets"
import { COLOR_KEYS, cleanStyle, contrast, fontFor, onColor } from "@/editor/site-style"

const AA = 4.5

describe("palettes", () => {
  it("has 10–12 named palettes with unique names and ids", () => {
    expect(PALETTES.length).toBeGreaterThanOrEqual(10)
    expect(PALETTES.length).toBeLessThanOrEqual(12)
    expect(new Set(PALETTES.map((p) => p.id)).size).toBe(PALETTES.length)
    expect(new Set(PALETTES.map((p) => p.name)).size).toBe(PALETTES.length)
  })

  it.each(PALETTES.map((p) => [p.name, p] as const))("%s sets all five colours as valid stored values", (_n, p) => {
    for (const k of COLOR_KEYS) expect(p.colors[k]).toMatch(/^#[0-9a-f]{6}$/)
    // Exactly what the API stores after validation (lower-case #rrggbb, no extras).
    expect(cleanStyle(p.colors)).toEqual(p.colors)
  })

  it.each(PALETTES.map((p) => [p.name, p] as const))("%s passes AA for text on background", (_n, p) => {
    expect(contrast(p.colors.text, p.colors.bg)).toBeGreaterThanOrEqual(AA)
  })

  it.each(PALETTES.map((p) => [p.name, p] as const))("%s passes AA for button text on primary", (_n, p) => {
    expect(contrast(onColor(p.colors.primary), p.colors.primary)).toBeGreaterThanOrEqual(AA)
  })

  it("covers light and dark backgrounds", () => {
    const dark = PALETTES.filter((p) => contrast(p.colors.bg, "#000000") < contrast(p.colors.bg, "#ffffff"))
    expect(dark.length).toBeGreaterThanOrEqual(2)
    expect(PALETTES.length - dark.length).toBeGreaterThanOrEqual(6)
  })
})

describe("pairings", () => {
  it("has 8–10 named pairings with unique names", () => {
    expect(PAIRINGS.length).toBeGreaterThanOrEqual(8)
    expect(PAIRINGS.length).toBeLessThanOrEqual(10)
    expect(new Set(PAIRINGS.map((p) => p.name)).size).toBe(PAIRINGS.length)
    expect(new Set(PAIRINGS.map((p) => `${p.heading_font}/${p.body_font}`)).size).toBe(PAIRINGS.length)
  })

  it.each(PAIRINGS.map((p) => [p.name, p] as const))("%s uses catalogue fonts in the right roles", (_n, p) => {
    expect(fontFor(p.heading_font, "heading")).not.toBeNull()
    expect(fontFor(p.body_font, "body")).not.toBeNull()
  })
})

describe("selection follows values (no preset_id is stored)", () => {
  it("a palette is selected when all five colours match", () => {
    const p = PALETTES[3]
    expect(matchingPalette({ ...p.colors, radius: "lg" })?.id).toBe(p.id)
    expect(matchingPalette({ ...p.colors, accent: "#000000" })).toBeNull()
    expect(matchingPalette({})).toBeNull()
  })
  it("a pairing is selected when both fonts match", () => {
    const p = PAIRINGS[2]
    expect(matchingPairing({ heading_font: p.heading_font, body_font: p.body_font })?.id).toBe(p.id)
    expect(matchingPairing({ heading_font: p.heading_font })).toBeNull()
  })
})
