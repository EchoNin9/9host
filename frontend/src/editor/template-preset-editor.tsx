/**
 * Puck editor for one template preset doc (T-32b, ADR-0003 §5). Same block config as the
 * site page editor (T-31); the component list is limited to the template's allowed blocks,
 * and the canvas iframe loads the base renderer CSS plus the draft tokens as --template-*.
 * Lazy-loaded by the template editor page so Puck stays out of the admin chunk when unused.
 */
import { Puck, type Config, type Data } from "@puckeditor/core"
import "@puckeditor/core/no-external.css"
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import type { BlockDoc } from "@/editor/block-env"
import { makeBlockConfig, PUCK_UI, PUCK_VIEWPORTS, toDoc, toPuckData } from "@/editor/puck-config"
import { BlockPicker } from "@/editor/block-picker"
import { CANVAS_RESET_CSS, CANVAS_WRAPPER_CSS } from "@/editor/canvas-css"
import { keepCanvasLight } from "@/editor/keep-canvas-light"

const TokensCssContext = createContext("")

export function CanvasStyles({ doc, href, children }: { doc?: Document; href: string; children: ReactNode }) {
  const tokensCss = useContext(TokensCssContext)
  const styleRef = useRef<HTMLStyleElement | null>(null)
  // Same as the page editor canvas: the admin's dark theme stays out of the site preview (JIN-308).
  useEffect(() => (doc ? keepCanvasLight(doc) : undefined), [doc])
  useEffect(() => {
    if (!doc) return
    // Same reset as the page editor canvas, so the admin stylesheet Puck copies in can't restyle blocks.
    const reset = doc.createElement("style")
    reset.setAttribute("data-canvas-reset", "")
    reset.textContent = CANVAS_RESET_CSS + CANVAS_WRAPPER_CSS
    const link = doc.createElement("link")
    link.rel = "stylesheet"
    link.href = href
    const s = doc.createElement("style")
    doc.head.append(reset, link, s)
    styleRef.current = s
    return () => {
      reset.remove()
      link.remove()
      s.remove()
      styleRef.current = null
    }
  }, [doc, href])
  // Runs after the effect above, so the <style> exists; tokens update live without remounting.
  useEffect(() => {
    if (styleRef.current) styleRef.current.textContent = tokensCss
  }, [doc, href, tokensCss])
  return <>{children}</>
}

export default function TemplatePresetEditor({
  doc,
  onChange,
  cssHref,
  tokensCss,
  allowedBlocks,
  title,
  path,
}: {
  doc: BlockDoc
  onChange: (doc: BlockDoc) => void
  cssHref: string
  tokensCss: string
  allowedBlocks: string[]
  title: string
  path: string
}) {
  // Puck owns the data after mount; the parent remounts it (key) per preset/version.
  const [initial] = useState<Data>(() => toPuckData(doc))
  const allowedKey = allowedBlocks.join(",")
  const config = useMemo(() => makeBlockConfig() as Config, [])
  // Only allowed blocks are offered (the categorised picker); blocks already in the preset still render.
  const allowed = useMemo(() => (allowedKey ? allowedKey.split(",") : []), [allowedKey])
  const overrides = useMemo(
    () => ({
      iframe: ({ children, document }: { children: ReactNode; document?: Document }) => (
        <CanvasStyles doc={document} href={cssHref}>
          {children}
        </CanvasStyles>
      ),
      headerActions: () => <></>,
      drawer: () => <BlockPicker allowed={allowed} />,
    }),
    [cssHref, allowed]
  )
  return (
    <TokensCssContext.Provider value={tokensCss}>
      {/* data-puck-shell scopes the touch-target overrides for Puck's chrome (index.css). */}
      <div data-puck-shell className="contents">
      <Puck
        config={config}
        data={initial}
        onChange={(d) => onChange(toDoc(d))}
        overrides={overrides}
        iframe={{ enabled: true }}
        viewports={PUCK_VIEWPORTS}
        ui={PUCK_UI}
        headerTitle={title}
        headerPath={path}
        height="100%"
      />
      </div>
    </TokensCssContext.Provider>
  )
}
