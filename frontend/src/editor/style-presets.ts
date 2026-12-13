/**
 * Ready-made palettes and font pairings for the Site style panel (T-46, ADR-0004 §2.1).
 *
 * Pure data: a preset writes only §1.1 style keys, applied in one click and then editable.
 * No preset id is stored; the panel shows a preset as selected while the values still match.
 *
 * To add one, append an entry. style-presets.test.ts checks that every palette passes WCAG AA
 * (text on background, button text on primary) and every pairing uses catalogue fonts.
 */
import type { SiteStyle } from "./site-style"

export interface PaletteColors {
  primary: string
  secondary: string
  accent: string
  bg: string
  text: string
}

export interface StylePalette {
  id: string
  name: string
  colors: PaletteColors
}

export interface FontPairing {
  id: string
  name: string
  /** One short phrase on what it suits; shown under the sample. */
  mood: string
  heading_font: string
  body_font: string
}

export const PALETTES: StylePalette[] = [
  { id: "harbour", name: "Harbour", colors: { primary: "#1d4ed8", secondary: "#0f766e", accent: "#f59e0b", bg: "#ffffff", text: "#111827" } },
  { id: "evergreen", name: "Evergreen", colors: { primary: "#166534", secondary: "#854d0e", accent: "#ca8a04", bg: "#fbfaf5", text: "#1c2a1f" } },
  { id: "terracotta", name: "Terracotta", colors: { primary: "#b4441c", secondary: "#7c2d12", accent: "#e9b949", bg: "#fdf8f3", text: "#2b1d16" } },
  { id: "plum", name: "Plum", colors: { primary: "#6d28d9", secondary: "#be185d", accent: "#f472b6", bg: "#faf7ff", text: "#1e1b2e" } },
  { id: "coastal", name: "Coastal", colors: { primary: "#0e7490", secondary: "#0369a1", accent: "#f97316", bg: "#f5fbfc", text: "#0f2a33" } },
  { id: "rosewood", name: "Rosewood", colors: { primary: "#9f1239", secondary: "#4c0519", accent: "#fb7185", bg: "#fff7f8", text: "#2a1215" } },
  { id: "sandstone", name: "Sandstone", colors: { primary: "#92400e", secondary: "#57534e", accent: "#0d9488", bg: "#faf6ef", text: "#292524" } },
  { id: "sunflower", name: "Sunflower", colors: { primary: "#facc15", secondary: "#1f2937", accent: "#ea580c", bg: "#fffdf5", text: "#1f2937" } },
  { id: "ink", name: "Ink & coral", colors: { primary: "#0f172a", secondary: "#334155", accent: "#f87171", bg: "#f8fafc", text: "#0f172a" } },
  { id: "monochrome", name: "Monochrome", colors: { primary: "#171717", secondary: "#525252", accent: "#e11d48", bg: "#ffffff", text: "#171717" } },
  { id: "midnight", name: "Midnight", colors: { primary: "#8ab4ff", secondary: "#c084fc", accent: "#fbbf24", bg: "#0b1020", text: "#e5e7eb" } },
  { id: "night-forest", name: "Night forest", colors: { primary: "#4ade80", secondary: "#22d3ee", accent: "#facc15", bg: "#0c1410", text: "#e6efe9" } },
]

export const PAIRINGS: FontPairing[] = [
  { id: "editorial", name: "Editorial", mood: "Magazines, studios, portfolios", heading_font: "playfair-display", body_font: "source-sans-3" },
  { id: "clean", name: "Clean", mood: "Products, services, anything", heading_font: "inter", body_font: "inter" },
  { id: "friendly", name: "Friendly", mood: "Cafés, classes, community groups", heading_font: "poppins", body_font: "nunito" },
  { id: "literary", name: "Literary", mood: "Writers, publishers, long reads", heading_font: "eb-garamond", body_font: "source-serif-4" },
  { id: "poster", name: "Poster", mood: "Bands, events, bold launches", heading_font: "bebas-neue", body_font: "work-sans" },
  { id: "studio", name: "Studio", mood: "Designers, galleries, boutiques", heading_font: "dm-serif-display", body_font: "dm-sans" },
  { id: "technical", name: "Technical", mood: "Developers, docs, engineering", heading_font: "jetbrains-mono", body_font: "ibm-plex-sans" },
  { id: "steady", name: "Steady", mood: "Trades, firms, local business", heading_font: "oswald", body_font: "open-sans" },
  { id: "warm", name: "Warm modern", mood: "Food, wellness, lifestyle", heading_font: "fraunces", body_font: "figtree" },
  { id: "handmade", name: "Handmade", mood: "Makers, crafts, personal sites", heading_font: "caveat", body_font: "nunito" },
]

/** The palette whose five colours all equal the style's; null if none does. */
export function matchingPalette(style: SiteStyle): StylePalette | null {
  return PALETTES.find((p) => (Object.keys(p.colors) as (keyof PaletteColors)[]).every((k) => style[k] === p.colors[k])) ?? null
}

/** The pairing whose heading and body fonts both equal the style's; null if none does. */
export function matchingPairing(style: SiteStyle): FontPairing | null {
  return PAIRINGS.find((p) => style.heading_font === p.heading_font && style.body_font === p.body_font) ?? null
}
