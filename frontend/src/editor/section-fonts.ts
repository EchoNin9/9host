/**
 * Section fonts used by a doc (T-62, ADR-0004 §2.4): the catalogue keys every `section.heading_font`
 * / `section.body_font` sets, at any depth, so the canvas can load their @font-face and emit the
 * slot-9 rules (sectionFontsCss). Mirrors the key collection in api/site_compiler.py.
 */
import { SLOTS } from "@/editor/blocks"
import { normalizeSection } from "@/editor/section"

export interface SectionFonts {
  heading: string[]
  body: string[]
}

/** Sorted, de-duplicated section font keys in a block list (Columns slots included). */
export function docSectionFonts(items: unknown): SectionFonts {
  const heading = new Set<string>()
  const body = new Set<string>()
  const walk = (list: unknown, depth: number) => {
    if (!Array.isArray(list) || depth > 3) return
    for (const b of list) {
      const props = b && typeof b === "object" ? (b as { props?: Record<string, unknown> }).props : undefined
      if (!props) continue
      const s = normalizeSection(props.section)
      if (s?.heading_font) heading.add(s.heading_font)
      if (s?.body_font) body.add(s.body_font)
      if ((b as { type?: unknown }).type === "Columns") for (const slot of SLOTS) walk(props[slot], depth + 1)
    }
  }
  walk(items, 1)
  return { heading: [...heading].sort(), body: [...body].sort() }
}
