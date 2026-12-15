/**
 * Live preview for the Site style panel (T-46). A representative page in the published markup
 * (base_layout chrome classes + api/blocks block markup) styled by the same CSS the site gets:
 * the canvas stylesheet GET /api/templates/{slug}/css, then previewCss() from the Python mirrors.
 *
 * The iframe has no scripts. `allow-same-origin` keeps it same-origin with the app, so the
 * self-hosted /fonts/ files load (ADR-0004 §2.3) and the style element is updated in place:
 * no reload, no flash, on every change.
 */
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react"
import { Monitor, Smartphone, Tablet } from "lucide-react"
import { cn } from "@/lib/utils"
import { PREVIEW_STYLE_ID, previewDocument } from "./preview-document"

const DEVICES = [
  { id: "desktop", label: "Desktop", width: 1280, icon: Monitor },
  { id: "tablet", label: "Tablet", width: 768, icon: Tablet },
  { id: "mobile", label: "Mobile", width: 390, icon: Smartphone },
] as const
export type DeviceId = (typeof DEVICES)[number]["id"]

export function StylePreview({
  cssHref,
  css,
  siteName,
  logoUrl,
  className,
  defaultDevice = "tablet",
}: {
  cssHref: string
  css: string
  siteName: string
  logoUrl: string | null
  className?: string
  /** JIN-194: tablet (768) by default, so the sample reads at about 12-13 px in a 1440 layout. */
  defaultDevice?: DeviceId
}) {
  const [device, setDevice] = useState<DeviceId>(defaultDevice)
  const radioName = useId()
  const frameRef = useRef<HTMLIFrameElement>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const [box, setBox] = useState({ w: 0, h: 0 })
  const cssRef = useRef(css)

  // The document is rebuilt only when the stylesheet, name or logo change (with the css of that
  // moment); after that the css is patched into the live document, so the frame never reloads.
  const docKey = `${cssHref}\n${siteName}\n${logoUrl ?? ""}`
  const [docState, setDocState] = useState({ key: docKey, css })
  if (docState.key !== docKey) setDocState({ key: docKey, css })
  const srcDoc = useMemo(
    () => previewDocument({ cssHref, siteName, logoUrl, css: docState.css }),
    [cssHref, siteName, logoUrl, docState.css],
  )

  useEffect(() => {
    cssRef.current = css
    const el = frameRef.current?.contentDocument?.getElementById(PREVIEW_STYLE_ID)
    if (el && el.textContent !== css) el.textContent = css
  }, [css])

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
        <p className="text-sm font-medium text-foreground">Preview</p>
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
      <div ref={boxRef} className="relative min-h-0 flex-1 overflow-hidden">
        <iframe
          ref={frameRef}
          title="Preview of your site with this style"
          sandbox="allow-same-origin"
          srcDoc={srcDoc}
          onLoad={() => {
            const el = frameRef.current?.contentDocument?.getElementById(PREVIEW_STYLE_ID)
            if (el && el.textContent !== cssRef.current) el.textContent = cssRef.current
          }}
          className="absolute top-0 left-1/2 origin-top border-0 bg-white"
          style={{
            width,
            height: box.h ? box.h / scale : "100%",
            transform: `translateX(-50%) scale(${scale})`,
          }}
        />
      </div>
    </section>
  )
}
