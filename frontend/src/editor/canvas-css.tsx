import { useEffect, useRef, useState, type ReactNode } from "react"
import { canvasSiteCss, templateDefaultColors, type CanvasSiteColors } from "./canvas-colors"
import type { SectionFonts } from "./section-fonts"

const NO_SECTION_FONTS: SectionFonts = { heading: [], body: [] }

/**
 * Puck copies the admin app's stylesheets into the canvas iframe, so the admin's base layer
 * (`body { font-size: var(--text-sm) }`, Tailwind's html font and line-height) would apply to the
 * blocks, which then render at 14px instead of the published 16px (T-60). This puts those back to
 * the browser defaults a published page starts from. It is unlayered, so it beats the admin's
 * `@layer base`, and it goes in before the template stylesheet, so any template body/html rule wins.
 */
export const CANVAS_RESET_CSS =
  "html{font-family:initial;line-height:normal;-webkit-text-size-adjust:auto;tab-size:8}body{font-size:medium;line-height:normal}" +
  /*
   * JIN-308: the admin's dark theme (`html.dark{color-scheme:dark}`, and `body{bg-background
   * text-foreground}` reading the .dark tokens) must not reach the site preview. keepCanvasLight
   * strips the copied `dark` class; these are the belt to that: a published page starts from the
   * browser's light scheme and an uncoloured body, so the canvas does too, whatever the admin theme.
   * Unlayered (beats the admin's @layer base) and ahead of the template stylesheet, so a template's
   * own html/body colours still win.
   */
  "html,html.dark{color-scheme:normal}body{background-color:initial;color:initial}" +
  /*
   * The admin also declares --brand-* tokens for its own UI (index.css :root, and .dark for the dark
   * theme). Published CSS reads --brand-primary/--brand-accent as "the site chose a colour"
   * (`var(--brand-primary, var(--template-primary))`), so a site with no colour of its own showed the
   * admin's terracotta in the canvas (T-60h, P15). `initial` is the guaranteed-invalid value, so var()
   * falls back to the template exactly as on the published page. Same specificity as the site's own
   * `:root{--brand-primary:…}`, which comes later in the iframe and still wins.
   */
  ":root,.dark{--brand-coral:initial;--brand-primary:initial;--brand-primary-foreground:initial;--brand-accent:initial;--brand-muted:initial}"

/**
 * Python butts adjacent full-width sections together with sibling selectors (css_modules.py:
 * `.b-section--w-full + .b-section--w-full`, `.b-section--w-full:has(+ .b-section--w-full)`). Puck
 * wraps each canvas block in div[data-puck-component], so those never match there and the canvas
 * showed a gap the published page doesn't have (T-60). Same rules, through the wrappers; their
 * specificity beats the section margins wherever they sit.
 */
export const CANVAS_WRAPPER_CSS =
  "[data-puck-component]:has(>.b-section--w-full)+[data-puck-component]>.b-section--w-full{margin-top:0}" +
  "[data-puck-component]:has(>.b-section--w-full):has(+[data-puck-component]>.b-section--w-full)>.b-section--w-full{margin-bottom:0}"

/**
 * JIN-308: Puck 0.24.0's CopyHostStyles copies the host <html> attributes into the canvas iframe,
 * `class="dark"` included, which pulls the admin's dark theme into the site preview. Our iframe
 * override renders as a portal child of CopyHostStyles, so our effect runs before Puck's and a
 * one-off remove gets undone; this removes `dark` now and again whenever the class attribute changes,
 * touching nothing else (so it can't loop). Returns the cleanup that stops watching.
 */
export function keepCanvasLight(doc: Document): () => void {
  const html = doc.documentElement
  html.classList.remove("dark")
  const observer = new MutationObserver(() => {
    if (html.classList.contains("dark")) html.classList.remove("dark")
  })
  observer.observe(html, { attributes: true, attributeFilter: ["class"] })
  return () => observer.disconnect()
}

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
  useEffect(() => (doc ? keepCanvasLight(doc) : undefined), [doc])
  useEffect(() => {
    if (!doc) return
    const reset = doc.createElement("style")
    reset.setAttribute("data-canvas-reset", "")
    reset.textContent = CANVAS_RESET_CSS + CANVAS_WRAPPER_CSS
    doc.head.appendChild(reset)
    const link = doc.createElement("link")
    link.rel = "stylesheet"
    link.href = href
    const onLoad = () => setLoadedCss({ doc, href, defaults: templateDefaultColors(doc) })
    link.addEventListener("load", onLoad)
    doc.head.appendChild(link)
    return () => {
      link.removeEventListener("load", onLoad)
      link.remove()
      reset.remove()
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
