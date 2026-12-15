/**
 * A template's sample page as a card thumbnail (JIN-189 C1). The page is laid out at a fixed
 * 1024 x 768 CSS px and scaled to the card width (as PatternPreview does), so the crop is the same
 * at every breakpoint and the templates' narrow-screen rules never apply inside the card.
 * Decorative only: sandboxed without scripts, hidden from assistive tech, not focusable or clickable.
 */
import { useLayoutEffect, useRef, useState } from "react"
import { cn } from "@/lib/utils"
import { templateSampleDocument } from "./index"

export const SAMPLE_WIDTH = 1024
export const SAMPLE_HEIGHT = 768

export function TemplateSamplePreview({
  renderer,
  cssHref,
  css,
  siteName,
  className,
}: {
  renderer: string
  cssHref: string
  css: string
  siteName: string
  className?: string
}) {
  const boxRef = useRef<HTMLSpanElement>(null)
  const [width, setWidth] = useState(0)

  useLayoutEffect(() => {
    const el = boxRef.current
    if (!el) return
    setWidth(el.clientWidth)
    if (typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const scale = width ? width / SAMPLE_WIDTH : 0.25
  return (
    <span
      ref={boxRef}
      inert
      aria-hidden="true"
      className={cn("relative block aspect-[4/3] overflow-hidden bg-white", className)}
    >
      <iframe
        title=""
        sandbox=""
        loading="lazy"
        tabIndex={-1}
        aria-hidden="true"
        srcDoc={templateSampleDocument({ renderer, cssHref, css, siteName })}
        className="pointer-events-none absolute top-0 left-0 origin-top-left border-0"
        style={{ width: SAMPLE_WIDTH, height: SAMPLE_HEIGHT, transform: `scale(${scale})` }}
      />
    </span>
  )
}
