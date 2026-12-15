/**
 * Header and footer preview (T-49). The header and footer are Python's own markup from
 * POST .../chrome-preview (no TypeScript chrome mirror, ADR-0004 §3.2), placed in the chrome v2 page
 * structure and styled by the canvas stylesheet (GET /api/templates/{slug}/css, which carries the
 * chrome module) plus the site style CSS: the same rules the published site gets.
 *
 * The iframe runs no scripts. The mobile menu is a <details>, so it opens in the preview at phone
 * width with no JavaScript, as it does on the live site. Link clicks are cancelled from the parent so
 * the frame never navigates. Header and footer are swapped in place: no reload, no flash.
 *
 * `crop="header"` (the Menu page, JIN-194): the header alone, no filler and no footer. The parent
 * opens the Menu button's <details> (remembering the user's choice across header swaps), and the
 * panel is sized to the measured bottom of the header, the open menu and any open dropdown. Those
 * are `position: absolute`, so the document height alone would cut them off.
 */
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react"
import { Loader2, Monitor, Smartphone, Tablet } from "lucide-react"
import { cn } from "@/lib/utils"
import {
  CHROME_STYLE_ID,
  chromePreviewDocument,
  type ChromePreviewCrop,
  CROP_FALLBACK_HEIGHT,
  FOOTER_SLOT,
  HEADER_SLOT,
  measureHeaderCrop,
} from "./chrome-preview-document"

const DEVICES = [
  { id: "desktop", label: "Desktop", width: 1280, icon: Monitor },
  { id: "tablet", label: "Tablet", width: 768, icon: Tablet },
  { id: "mobile", label: "Mobile", width: 390, icon: Smartphone },
] as const
export type DeviceId = (typeof DEVICES)[number]["id"]

function swap(doc: Document | null | undefined, selector: string, html: string) {
  const el = doc?.querySelector(selector)
  if (!el || el.outerHTML === html) return
  el.outerHTML = html || (selector.startsWith("header") ? HEADER_SLOT : FOOTER_SLOT)
}

export function ChromePreview({
  cssHref,
  css,
  headerHtml,
  footerHtml,
  loading,
  error,
  className,
  defaultDevice = "desktop",
  crop = "page",
}: {
  cssHref: string
  css: string
  headerHtml: string
  footerHtml: string
  loading: boolean
  error?: string | null
  className?: string
  defaultDevice?: DeviceId
  crop?: ChromePreviewCrop
}) {
  const [device, setDevice] = useState<DeviceId>(defaultDevice)
  const radioName = useId()
  const frameRef = useRef<HTMLIFrameElement>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const sectionRef = useRef<HTMLElement>(null)
  const [box, setBox] = useState({ w: 0, h: 0 })
  // Header crop: the panel's inner width (never narrowed by a scrollbar) and the most the box can
  // grow before the panel's max-height caps it.
  const [outer, setOuter] = useState({ w: 0, avail: Infinity })
  const live = useRef({ css, headerHtml, footerHtml })
  const headerOnly = crop === "header"
  // Header crop: the Menu panel is open until the user closes it, across header swaps.
  const menuOpen = useRef(true)
  const [contentH, setContentH] = useState<number | null>(null)

  // Rebuilt only when the stylesheet changes, or once the first preview arrives; afterwards the
  // header, footer and css are patched into the live document.
  const ready = !!headerHtml
  const docKey = `${cssHref}\n${ready}`
  const [docState, setDocState] = useState({ key: docKey, css, headerHtml, footerHtml })
  if (docState.key !== docKey) setDocState({ key: docKey, css, headerHtml, footerHtml })
  const srcDoc = useMemo(() => chromePreviewDocument({ cssHref, ...docState, crop }), [cssHref, docState, crop])

  // Measured in the next frame (after layout), at most once per frame.
  const measureFrame = useRef(0)
  const measure = useCallback(() => {
    if (!headerOnly || measureFrame.current) return
    measureFrame.current = requestAnimationFrame(() => {
      measureFrame.current = 0
      let h: number | null = null
      try {
        h = measureHeaderCrop(frameRef.current?.contentDocument)
      } catch {
        h = null
      }
      // Rounded up in measureHeaderCrop; sub-pixel changes are ignored so the panel never jitters.
      setContentH((prev) => (h === null ? prev : prev !== null && Math.abs(prev - h) < 1 ? prev : h))
    })
  }, [headerOnly])
  useEffect(() => () => cancelAnimationFrame(measureFrame.current), [])

  const patch = useCallback(() => {
    const doc = frameRef.current?.contentDocument
    if (!doc) return
    const { css: c, headerHtml: h, footerHtml: f } = live.current
    const style = doc.getElementById(CHROME_STYLE_ID)
    if (style && style.textContent !== c) style.textContent = c
    swap(doc, "header.site-header", h)
    if (headerOnly) {
      const menu = doc.querySelector<HTMLDetailsElement>("details.site-menu")
      if (menu) menu.open = menuOpen.current
      measure()
    } else swap(doc, "footer.site-footer", f)
  }, [headerOnly, measure])
  useEffect(() => {
    live.current = { css, headerHtml, footerHtml }
    patch()
  }, [css, headerHtml, footerHtml, patch])

  useLayoutEffect(() => {
    const el = boxRef.current
    if (!el || typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(() => {
      setBox({ w: el.clientWidth, h: el.clientHeight })
      const sec = sectionRef.current
      if (!sec) return
      const max = parseFloat(getComputedStyle(sec).maxHeight)
      const avail = Number.isFinite(max) ? max - (sec.offsetHeight - el.offsetHeight) : Infinity
      setOuter((o) => (o.w === sec.clientWidth && Math.abs(o.avail - avail) < 1 ? o : { w: sec.clientWidth, avail }))
    })
    ro.observe(el)
    if (sectionRef.current) ro.observe(sectionRef.current)
    return () => ro.disconnect()
  }, [])

  const width = DEVICES.find((d) => d.id === device)!.width
  const scale = box.w ? Math.min(1, box.w / width) : 1

  // A new device width reflows the header: measure once the frame has its new width.
  useLayoutEffect(() => {
    measure()
  }, [width, box.w, measure])

  const frameH = headerOnly ? (contentH ?? CROP_FALLBACK_HEIGHT) : null
  // Capped: reserve the scrollbar's space so its appearing never changes the fit width. Decided from
  // the scrollbar-free width, so the decision can't flip back and forth with the scale.
  const capped = frameH !== null && outer.w > 0 && frameH * Math.min(1, outer.w / width) > outer.avail + 0.5

  return (
    <section ref={sectionRef} aria-label="Live preview" className={cn("flex min-h-0 flex-col overflow-hidden rounded-xl border bg-muted/40 shadow-card", className)}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b bg-card px-3 py-2">
        <p className="flex items-center gap-2 text-sm font-medium text-foreground">
          Preview
          {loading && <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-label="Updating preview" />}
        </p>
        <div role="radiogroup" aria-label="Preview width" className="flex items-center gap-0.5 rounded-md bg-muted p-0.5">
          {DEVICES.map((d) => (
            <label key={d.id} className="cursor-pointer" title={d.label}>
              <input
                type="radio"
                className="peer sr-only"
                name={radioName}
                aria-label={d.label}
                checked={device === d.id}
                onChange={() => setDevice(d.id)}
              />
              <span
                aria-hidden="true"
                className="flex size-7 items-center justify-center rounded text-muted-foreground pointer-coarse:size-11 peer-checked:bg-card peer-checked:text-foreground peer-checked:shadow-xs peer-focus-visible:outline-2 peer-focus-visible:outline-foreground"
              >
                <d.icon className="size-4" />
              </span>
            </label>
          ))}
        </div>
      </div>
      {headerOnly && (
        <p className="border-b bg-card px-3 py-1.5 text-xs text-muted-foreground">
          At tablet and phone widths your site shows a Menu button. Click it here to open or close the menu.
        </p>
      )}
      {error && (
        <p role="status" className="border-b bg-warning/10 px-3 py-1.5 text-xs text-foreground">
          {error}
        </p>
      )}
      <div
        ref={boxRef}
        data-testid="chrome-preview-box"
        // Header crop: the box is sized to the measured header and scrolls past the panel's max height.
        className={cn(
          "relative min-h-0 flex-1",
          headerOnly ? "overflow-x-hidden overflow-y-auto" : "overflow-hidden",
          capped && "[scrollbar-gutter:stable]",
        )}
        style={frameH !== null ? { height: Math.ceil(frameH * scale), flex: "0 1 auto" } : undefined}
      >
        <iframe
          ref={frameRef}
          title={headerOnly ? "Preview of your site's header and menu" : "Preview of your site's header and footer"}
          sandbox="allow-same-origin"
          srcDoc={srcDoc}
          onLoad={() => {
            patch()
            const doc = frameRef.current?.contentDocument
            doc?.addEventListener("click", (e) => {
              if ((e.target as Element | null)?.closest?.("a")) e.preventDefault()
            })
            if (!headerOnly || !doc) return
            // <details> toggle events don't bubble: listen in the capture phase.
            doc.addEventListener(
              "toggle",
              (e) => {
                const t = e.target as Element | null
                if (t?.matches?.("details.site-menu")) menuOpen.current = (t as HTMLDetailsElement).open
                measure()
              },
              true,
            )
            doc.fonts?.ready.then(measure, () => {})
          }}
          className="absolute top-0 left-1/2 origin-top border-0 bg-white"
          style={{
            width,
            height: frameH ?? (box.h ? box.h / scale : "100%"),
            transform: `translateX(-50%) scale(${scale})`,
          }}
        />
      </div>
    </section>
  )
}
