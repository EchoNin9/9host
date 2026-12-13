/**
 * Font catalogue for the editor (ADR-0004 §2). The data is font-catalog.json, exported from the
 * Python source of truth (api/fonts/catalog.py) by scripts/export_font_catalog.py; never edit it
 * by hand. fontFaceCss mirrors the Python font_face_css exactly, gated by the shared goldens in
 * api/tests/fixtures/fonts/.
 *
 * The editor loads files from the SPA at /fonts/{version}/ (copied there by the Vite plugin in
 * vite.config.ts). @font-face in the parent document is not visible inside the Puck iframe, so
 * the editor injects fontFaceCss into both (§2.4).
 */
import catalog from "./font-catalog.json"

export type FontRole = "heading" | "body"

export interface CatalogFont {
  key: string
  name: string
  /** CSS family name; "" for system stacks. */
  family: string
  category: "sans" | "serif" | "display" | "mono" | "system"
  roles: FontRole[]
  stack: string
  /** [style, weight] pairs shipped; empty for system stacks. */
  styles: [string, number][]
  subsets: string[]
  licence: string | null
  files: string[]
}

export const FONT_CATALOG_VERSION: string = catalog.version
export const FONTS = catalog.fonts as CatalogFont[]
const UNICODE_RANGES: Record<string, string> = catalog.unicode_ranges
const BY_KEY = new Map(FONTS.map((f) => [f.key, f]))

/** Root-relative font prefix on app./stage. (SPA bucket). Sites use /media/{tenant}/_fonts/{version}/. */
export const EDITOR_FONT_BASE = `/fonts/${FONT_CATALOG_VERSION}/`

export function getFont(key: string): CatalogFont | undefined {
  return BY_KEY.get(key)
}

/** Fonts offered for a role, in catalogue order. Display faces are heading-only. */
export function fontsForRole(role: FontRole): CatalogFont[] {
  return FONTS.filter((f) => f.roles.includes(role))
}

/** CSS font-family value for a key: `"Inter", <stack>`, or the stack alone for system fonts. */
export function fontFamilyCss(key: string): string | null {
  const font = BY_KEY.get(key)
  if (!font) return null
  return font.family ? `"${font.family}", ${font.stack}` : font.stack
}

type Entry = [subset: string, weight: number, style: string]

function cmp(a: string | number, b: string | number): number {
  return a < b ? -1 : a > b ? 1 : 0
}

function entries(font: CatalogFont): Entry[] {
  const out: Entry[] = []
  for (const subset of font.subsets) for (const [style, weight] of font.styles) out.push([subset, weight, style])
  return out.sort((a, b) => cmp(a[0], b[0]) || cmp(a[1], b[1]) || cmp(a[2], b[2]))
}

function webKeys(keys: Iterable<string>): string[] {
  const set = new Set<string>()
  for (const k of keys) if (typeof k === "string" && (BY_KEY.get(k)?.styles.length ?? 0) > 0) set.add(k)
  return [...set].sort(cmp)
}

function fileName(key: string, [subset, weight, style]: Entry): string {
  return `${key}-${subset}-${weight}-${style}.woff2`
}

/** woff2 file names fontFaceCss(keys) references, in the same order. */
export function fontFiles(keys: Iterable<string>): string[] {
  return webKeys(keys).flatMap((k) => entries(BY_KEY.get(k)!).map((e) => fileName(k, e)))
}

/**
 * One @font-face rule per file for the catalogue web fonts in `keys` ("" when none). Sorted by
 * key, subset, weight, style. Single-weight families declare `font-weight:100 900` (no faux bold).
 */
export function fontFaceCss(keys: Iterable<string>, fontBase: string = EDITOR_FONT_BASE): string {
  const rules: string[] = []
  for (const key of webKeys(keys)) {
    const font = BY_KEY.get(key)!
    const single = new Set(font.styles.map(([, w]) => w)).size === 1
    for (const e of entries(font)) {
      const [subset, weight, style] = e
      rules.push(
        `@font-face{font-family:"${font.family}";font-style:${style};` +
          `font-weight:${single ? "100 900" : weight};font-display:swap;` +
          `src:url("${fontBase}${fileName(key, e)}") format("woff2");` +
          `unicode-range:${UNICODE_RANGES[subset]}}`,
      )
    }
  }
  return rules.length ? "\n" + rules.join("\n") + "\n" : ""
}
