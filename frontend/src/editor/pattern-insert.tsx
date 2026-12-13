/**
 * Patterns in the page editor (T-54): the "Add a section" and "Start from a layout" launchers at
 * the top of the block drawer, and the insert itself.
 *
 * A section goes in at the top level of the page: after the selected block (or after the Columns
 * block holding the selection), else at the end. A layout is offered on an empty page and fills it.
 * Inserted blocks are ordinary blocks with fresh ids. Their sample images are first added to the
 * site's media library (patterns/placeholder-media.ts); the inserted blocks are selected.
 */
// The pure insertion helper is exported next to the component that uses it, for tests.
/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext, useMemo, useState } from "react"
import { usePuck, type Data } from "@puckeditor/core"
import { LayoutTemplate, PanelsTopLeft } from "lucide-react"
import { Button } from "@/components/ui/button"
import type { BlockEnv, BlockItem, MediaRow } from "@/editor/block-env"
import type { PreviewStyle } from "@/editor/pattern-preview"
import { LayoutPicker, SectionPicker } from "@/editor/pattern-picker"
import {
  PAGE_LAYOUTS,
  SECTION_PATTERNS,
  existingIds,
  filterLayouts,
  filterPatterns,
  freshBlocks,
  insertAt,
  layoutBlocks,
  placeholderIds,
  type PageLayout,
  type SectionPattern,
} from "@/patterns"
import { ensurePlaceholderMedia, previewMediaRows, type PlaceholderUpload } from "@/patterns/placeholder-media"

export const ROOT_ZONE = "root:default-zone"

export interface PatternSetup {
  /** The template version's allowed blocks (null: no restriction known). */
  allowed: string[] | null
  /** The editor's block environment (site media, pages, posts…). */
  env: BlockEnv
  style: PreviewStyle
  /** The site's media rows (to reuse sample images added before). */
  media: { id: string; s3_key?: string }[]
  upload: PlaceholderUpload
  /** New media rows from an insert, for the canvas and the image pickers. */
  onMediaAdded: (rows: MediaRow[]) => void
  /** Open "Start from a layout" straight away (a brand-new, empty page). */
  offerLayoutOnOpen: boolean
}

export const PatternContext = createContext<PatternSetup | null>(null)

/** True when `id` is `item` or one of its Columns descendants. */
function contains(item: BlockItem, id: string): boolean {
  if (item.props?.id === id) return true
  return ["col_0", "col_1", "col_2"].some((s) => Array.isArray(item.props?.[s]) && (item.props[s] as BlockItem[]).some((c) => contains(c, id)))
}

/**
 * Where a pattern goes: after the selected top-level block; after the top-level block whose Columns
 * hold the selection (zone `<columnsId>:<slot>`); else at the end of the page.
 */
export function insertionIndex(content: BlockItem[], sel: { index: number; zone?: string } | null | undefined): number {
  if (!sel) return content.length
  if (!sel.zone || sel.zone === ROOT_ZONE) return Math.min(sel.index + 1, content.length)
  const parentId = sel.zone.slice(0, sel.zone.lastIndexOf(":"))
  const top = content.findIndex((b) => contains(b, parentId))
  return top === -1 ? content.length : top + 1
}

export function PatternLauncher() {
  const setup = useContext(PatternContext)
  const { appState, dispatch } = usePuck()
  const content = appState.data.content as unknown as BlockItem[]
  const empty = content.length === 0
  const [mode, setMode] = useState<"section" | "layout" | null>(setup?.offerLayoutOnOpen && empty ? "layout" : null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState("")
  const [announce, setAnnounce] = useState("")

  const allowed = setup?.allowed ?? null
  const patterns = useMemo(() => filterPatterns(SECTION_PATTERNS, { allowed }), [allowed])
  const layouts = useMemo(() => filterLayouts(PAGE_LAYOUTS, allowed), [allowed])
  // Previews show the bundled sample images (what the insert adds to the site), never editor placeholders.
  const previewEnv = useMemo<BlockEnv | null>(() => {
    if (!setup) return null
    const media = new Map(setup.env.media)
    for (const r of previewMediaRows()) media.set(r.id, r)
    return { ...setup.env, editing: false, media }
  }, [setup])
  if (!setup || !previewEnv) return null

  const sel = appState.ui.itemSelector
  const index = insertionIndex(content, sel)

  async function add(blocks: BlockItem[], at: number, label: string, layout?: PageLayout) {
    if (!setup) return
    setBusy(true)
    try {
      const media = await ensurePlaceholderMedia(placeholderIds(blocks), setup.media, setup.upload)
      if (media.added.length) setup.onMediaAdded(media.added)
      const fresh = freshBlocks(blocks, { taken: existingIds(content), media: media.map })
      dispatch({
        type: "setData",
        data: (prev: Data) => ({
          ...prev,
          content: insertAt(prev.content, at, fresh as unknown as typeof prev.content),
          ...(layout && {
            root: {
              ...prev.root,
              props: {
                ...prev.root?.props,
                title: (prev.root?.props as Record<string, unknown> | undefined)?.title || layout.title,
                meta_description: (prev.root?.props as Record<string, unknown> | undefined)?.meta_description || layout.meta_description,
              },
            },
          }),
        }),
        recordHistory: true,
      } as never)
      dispatch({ type: "setUi", ui: { itemSelector: { index: at, zone: ROOT_ZONE } } })
      setNotice(
        media.failed.length
          ? `${label} was added, but its sample images could not be uploaded to your media library. Choose your own images in its settings.`
          : ""
      )
      setAnnounce(`${label} added`)
      setMode(null)
    } finally {
      setBusy(false)
    }
  }

  const chooseSection = (p: SectionPattern) => void add(p.doc.content, index, p.name)
  const chooseLayout = (l: PageLayout) => void add(layoutBlocks(l), 0, `The ${l.name} layout`, l)

  return (
    <div className="grid gap-2 border-b p-2" data-testid="pattern-launcher">
      {empty && layouts.length > 0 && (
        <div className="grid gap-2 rounded-lg border border-primary/30 bg-primary/5 p-3">
          <p className="text-sm font-medium text-foreground">This page is empty</p>
          <p className="text-xs text-muted-foreground">Start from a ready-made page, or add sections one at a time.</p>
          <Button size="sm" onClick={() => setMode("layout")}>
            <LayoutTemplate className="size-4" />
            Start from a layout
          </Button>
        </div>
      )}
      <Button size="sm" variant={empty ? "outline" : "default"} onClick={() => setMode("section")} disabled={patterns.length === 0}>
        <PanelsTopLeft className="size-4" />
        Add a section
      </Button>
      <p className="sr-only" aria-live="polite">
        {announce}
      </p>
      {notice && (
        <div role="status" className="grid gap-1.5 rounded-md border border-amber-500/40 bg-amber-50 p-2 text-xs text-amber-950 dark:bg-amber-950/30 dark:text-amber-100">
          <p>{notice}</p>
          <Button size="sm" variant="ghost" className="h-6 justify-self-end px-2 text-xs" onClick={() => setNotice("")}>
            Dismiss
          </Button>
        </div>
      )}
      <SectionPicker
        open={mode === "section"}
        onOpenChange={(o) => setMode(o ? "section" : null)}
        patterns={patterns}
        hiddenCount={SECTION_PATTERNS.length - patterns.length}
        env={previewEnv}
        style={setup.style}
        positionLabel={sel ? "after the selected block" : "at the end of the page"}
        busy={busy}
        onChoose={chooseSection}
      />
      <LayoutPicker
        open={mode === "layout"}
        onOpenChange={(o) => setMode(o ? "layout" : null)}
        layouts={layouts}
        env={previewEnv}
        style={setup.style}
        busy={busy}
        onChoose={chooseLayout}
      />
    </div>
  )
}
