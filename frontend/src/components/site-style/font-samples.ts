/**
 * Font samples for the admin document (ADR-0004 §2.4 "Font picker"): one latin 400 file per
 * family, from the self-hosted /fonts/{version}/ path, added only when a sample is shown. Each
 * family is declared once per document; system stacks need nothing.
 */
import { useEffect } from "react"
import { EDITOR_FONT_BASE, getFont, type CatalogFont } from "@/editor/fonts"

const ATTR = "data-font-sample"

/** The single @font-face used for a family's sample, or "" for system stacks. */
export function fontSampleCss(font: CatalogFont, base: string = EDITOR_FONT_BASE): string {
  if (!font.styles.length || !font.subsets.includes("latin")) return ""
  const [style, weight] = font.styles.find(([s, w]) => s === "normal" && w === 400) ?? font.styles[0]
  return (
    `@font-face{font-family:"${font.family}";font-style:${style};font-weight:${weight};font-display:swap;` +
    `src:url("${base}${font.key}-latin-${weight}-${style}.woff2") format("woff2")}`
  )
}

export function useFontSamples(keys: string[], doc: Document | undefined = typeof document === "undefined" ? undefined : document) {
  const wanted = [...new Set(keys)].sort().join(",")
  useEffect(() => {
    if (!doc || !wanted) return
    for (const key of wanted.split(",")) {
      if (doc.head.querySelector(`style[${ATTR}="${key}"]`)) continue
      const font = getFont(key)
      const css = font ? fontSampleCss(font) : ""
      if (!css) continue
      const el = doc.createElement("style")
      el.setAttribute(ATTR, key)
      el.textContent = css
      doc.head.appendChild(el)
    }
  }, [doc, wanted])
}
