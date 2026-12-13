/**
 * Live preview of a pattern or page layout (T-54): its blocks drawn by the canvas renderer (the
 * React mirror of Python render_doc) inside an iframe that loads the site's template stylesheet and
 * its site style CSS, so a thumbnail always shows the pattern in the site's own template, colours
 * and fonts. The iframe has no scripts; `allow-same-origin` lets React portal into it and lets the
 * self-hosted fonts load (as the Site style preview). Rendered at desktop width and scaled down.
 */
// The document shell is exported for tests, next to the component that uses it.
/* eslint-disable react-refresh/only-export-components */
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react"
import { createPortal } from "react-dom"
import type { BlockEnv, BlockItem } from "@/editor/block-env"
import { renderItems } from "@/editor/blocks"
import { cn } from "@/lib/utils"

export interface PreviewStyle {
  /** The template stylesheet (GET /api/templates/{slug}/css at the pinned version). */
  cssHref: string
  /** Site style CSS (fonts, colours) placed after it, as in the published head. */
  css: string
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!)

/** The preview document shell: the published head order, an empty main for the blocks. */
export function previewShell(style: PreviewStyle, center = false): string {
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${esc(style.cssHref)}"><style>${style.css.replace(/<\//g, "<\\/")}</style>
<style>html,body{overflow:hidden}body{pointer-events:none}.site-wrapper{min-height:0!important}${center ? "html,body,.site-wrapper{height:100%}.site-wrapper{display:flex;flex-direction:column;justify-content:safe center}" : ""}</style></head>
<body><div class="site-wrapper"><main class="main-content" id="pattern-preview-root"></main></div></body></html>`
}

/** True once the element has come near the viewport (always true without IntersectionObserver). */
function useNearViewport<T extends Element>(lazy: boolean) {
  const ref = useRef<T>(null)
  const [near, setNear] = useState(!lazy || typeof IntersectionObserver === "undefined")
  useEffect(() => {
    if (near || !ref.current) return
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) setNear(true)
    }, { rootMargin: "300px" })
    io.observe(ref.current)
    return () => io.disconnect()
  }, [near])
  return [ref, near] as const
}

export function PatternPreview({
  blocks,
  env,
  style,
  width = 1024,
  fit = "crop",
  lazy = true,
  className,
  boxStyle,
}: {
  blocks: BlockItem[]
  env: BlockEnv
  style: PreviewStyle
  /** The width the page is laid out at before scaling (desktop by default). */
  width?: number
  /** crop: fixed box, top of the pattern shown; full: the box grows to the whole pattern. */
  fit?: "crop" | "full"
  lazy?: boolean
  className?: string
  boxStyle?: CSSProperties
}) {
  const [boxRef, near] = useNearViewport<HTMLDivElement>(lazy)
  const frameRef = useRef<HTMLIFrameElement>(null)
  const [root, setRoot] = useState<HTMLElement | null>(null)
  const [box, setBox] = useState({ w: 0, h: 0 })
  const boxW = box.w
  const [contentH, setContentH] = useState(0)

  useLayoutEffect(() => {
    const el = boxRef.current
    if (!el) return
    setBox({ w: el.clientWidth, h: el.clientHeight })
    if (typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(([e]) => setBox({ w: e.contentRect.width, h: e.contentRect.height }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [boxRef])

  // Track the rendered height (images and fonts load late), for `fit="full"`.
  useEffect(() => {
    const doc = root?.ownerDocument
    if (!doc || typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(() => setContentH(doc.documentElement.scrollHeight))
    ro.observe(doc.body)
    return () => ro.disconnect()
  }, [root])

  const scale = boxW ? boxW / width : 0.25
  // crop: the frame fills the box (site background throughout) and short patterns sit in the middle.
  const frameH = fit === "crop" ? Math.max(box.h / scale, 300) : Math.max(contentH, 300)
  const srcDoc = near ? previewShell(style, fit === "crop") : undefined

  return (
    <div
      ref={boxRef}
      aria-hidden="true"
      className={cn("relative overflow-hidden bg-white", className)}
      style={fit === "full" ? { height: contentH ? contentH * scale : 240, ...boxStyle } : boxStyle}
    >
      {near && (
        <iframe
          ref={frameRef}
          title=""
          tabIndex={-1}
          sandbox="allow-same-origin"
          srcDoc={srcDoc}
          onLoad={() => setRoot(frameRef.current?.contentDocument?.getElementById("pattern-preview-root") ?? null)}
          className="pointer-events-none absolute top-0 left-0 origin-top-left border-0"
          style={{ width, height: frameH, transform: `scale(${scale})` }}
        />
      )}
      {root && createPortal(<>{renderItems(blocks, env)}</>, root)}
    </div>
  )
}
