import { useEffect, useRef, useState, type ReactNode } from "react"
import { canvasSiteCss, templateDefaultColors, type CanvasSiteColors } from "./canvas-colors"
import type { SectionFonts } from "./section-fonts"

const NO_SECTION_FONTS: SectionFonts = { heading: [], body: [] }

/**
 * Adds the template stylesheet to the Puck canvas iframe, then (once it has loaded, so the template's
 * --template-primary/bg/text are readable) one <style> with what Python appends to style.css: the
 * @font-face rules, derived colours, Site style and section font rules (ADR-0004 §1.2, §2.4, §5.4).
 * The <style> is updated in place, so picking a section font applies live without reordering.
 */
export function CanvasCss({ doc, href, colors, sections = NO_SECTION_FONTS, children }: {
  doc?: Document
  href: string
  colors: CanvasSiteColors | null
  /** Section fonts used in the current doc (T-62). */
  sections?: SectionFonts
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
  const css = current ? canvasSiteCss(colors, current, sections) : ""

  // Created after the template <link> has loaded, so it always follows it.
  const styleRef = useRef<HTMLStyleElement | null>(null)
  const ready = !!current
  useEffect(() => {
    if (!doc || !ready) return
    const style = doc.createElement("style")
    style.setAttribute("data-site-css", "")
    doc.head.appendChild(style)
    styleRef.current = style
    return () => {
      style.remove()
      styleRef.current = null
    }
  }, [doc, href, ready])
  // Runs after the effect above, so the <style> exists.
  useEffect(() => {
    if (styleRef.current) styleRef.current.textContent = css
  }, [css, doc, href, ready])
  return <>{children}</>
}
