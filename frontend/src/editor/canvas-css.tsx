import { useEffect, useState, type ReactNode } from "react"
import { canvasDerivedColorsCss, templateDefaultColors, type CanvasSiteColors } from "./canvas-colors"

/**
 * Adds the template stylesheet to the Puck canvas iframe, then (once it has loaded, so the template's
 * --template-primary/bg/text are readable) the derived colours block Python emits for the sections
 * module (ADR-0004 §1.2, §5.4 item 7).
 */
export function CanvasCss({ doc, href, colors, children }: {
  doc?: Document
  href: string
  colors: CanvasSiteColors | null
  children: ReactNode
}) {
  // Defaults read from a loaded stylesheet, tagged with its document and URL so a stale read never applies.
  const [loadedCss, setLoadedCss] = useState<{ doc: Document; href: string; defaults: Record<string, string> } | null>(null)
  useEffect(() => {
    if (!doc) return
    const link = doc.createElement("link")
    link.rel = "stylesheet"
    link.href = href
    const onLoad = () => setLoadedCss({ doc, href, defaults: templateDefaultColors(doc) })
    link.addEventListener("load", onLoad)
    doc.head.appendChild(link)
    return () => {
      link.removeEventListener("load", onLoad)
      link.remove()
    }
  }, [doc, href])
  const current = loadedCss && loadedCss.doc === doc && loadedCss.href === href ? loadedCss.defaults : null
  const derived = current ? canvasDerivedColorsCss(colors, current) : ""
  useEffect(() => {
    if (!doc || !derived) return
    const style = doc.createElement("style")
    style.setAttribute("data-derived-colors", "")
    style.textContent = derived
    doc.head.appendChild(style)
    return () => style.remove()
  }, [doc, derived])
  return <>{children}</>
}
