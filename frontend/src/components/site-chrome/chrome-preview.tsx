/**
 * Header and footer preview (T-49). The header and footer are Python's own markup from
 * POST .../chrome-preview (no TypeScript chrome mirror, ADR-0004 §3.2), placed in the chrome v2 page
 * structure and styled by the canvas stylesheet (GET /api/templates/{slug}/css, which carries the
 * chrome module) plus the site style CSS: the same rules the published site gets.
 *
 * The iframe runs no scripts. The mobile menu is a <details>, so it opens in the preview at phone
 * width with no JavaScript, as it does on the live site. Link clicks are cancelled from the parent so
 * the frame never navigates. Header and footer are swapped in place: no reload, no flash.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { Loader2, Monitor, Smartphone, Tablet } from "lucide-react"
import { cn } from "@/lib/utils"
import { CHROME_STYLE_ID, chromePreviewDocument, FOOTER_SLOT, HEADER_SLOT } from "./chrome-preview-document"

const DEVICES = [
  { id: "desktop", label: "Desktop", width: 1280, icon: Monitor },
  { id: "tablet", label: "Tablet", width: 768, icon: Tablet },
  { id: "mobile", label: "Mobile", width: 390, icon: Smartphone },
] as const
type DeviceId = (typeof DEVICES)[number]["id"]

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
}: {
  cssHref: string
  css: string
  headerHtml: string
  footerHtml: string
  loading: boolean
  error?: string | null
  className?: string
}) {
  const [device, setDevice] = useState<DeviceId>("desktop")
  const frameRef = useRef<HTMLIFrameElement>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const [box, setBox] = useState({ w: 0, h: 0 })
  const live = useRef({ css, headerHtml, footerHtml })

  // Rebuilt only when the stylesheet changes, or once the first preview arrives; afterwards the
  // header, footer and css are patched into the live document.
  const ready = !!headerHtml
  const docKey = `${cssHref}\n${ready}`
  const [docState, setDocState] = useState({ key: docKey, css, headerHtml, footerHtml })
  if (docState.key !== docKey) setDocState({ key: docKey, css, headerHtml, footerHtml })
  const srcDoc = useMemo(() => chromePreviewDocument({ cssHref, ...docState }), [cssHref, docState])

  const patch = () => {
    const doc = frameRef.current?.contentDocument
    if (!doc) return
    const { css: c, headerHtml: h, footerHtml: f } = live.current
    const style = doc.getElementById(CHROME_STYLE_ID)
    if (style && style.textContent !== c) style.textContent = c
    swap(doc, "header.site-header", h)
    swap(doc, "footer.site-footer", f)
  }
  useEffect(() => {
    live.current = { css, headerHtml, footerHtml }
    patch()
  }, [css, headerHtml, footerHtml])

  useLayoutEffect(() => {
    const el = boxRef.current
    if (!el || typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(([e]) => setBox({ w: e.contentRect.width, h: e.contentRect.height }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const width = DEVICES.find((d) => d.id === device)!.width
  const scale = box.w ? Math.min(1, box.w / width) : 1

  return (
    <section aria-label="Live preview" className={cn("flex min-h-0 flex-col overflow-hidden rounded-xl border bg-muted/40 shadow-card", className)}>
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
                name="chrome-preview-device"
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
      {error && (
        <p role="status" className="border-b bg-warning/10 px-3 py-1.5 text-xs text-foreground">
          {error}
        </p>
      )}
      <div ref={boxRef} className="relative min-h-0 flex-1 overflow-hidden">
        <iframe
          ref={frameRef}
          title="Preview of your site's header and footer"
          sandbox="allow-same-origin"
          srcDoc={srcDoc}
          onLoad={() => {
            patch()
            frameRef.current?.contentDocument?.addEventListener("click", (e) => {
              if ((e.target as Element | null)?.closest?.("a")) e.preventDefault()
            })
          }}
          className="absolute top-0 left-1/2 origin-top border-0 bg-white"
          style={{ width, height: box.h ? box.h / scale : "100%", transform: `translateX(-50%) scale(${scale})` }}
        />
      </div>
    </section>
  )
}
