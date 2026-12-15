/**
 * The block picker (T-52): Puck's component drawer, grouped by category, with a thumbnail per block
 * and a search box. Only the template version's `allowed_blocks` are offered (blocks already on the
 * page still render). Drag a tile onto the canvas, or use its Add button (keyboard: Tab to it, Enter):
 * the block goes after the selected block, or at the end of the page, and is selected.
 */
// The category table is data for tests and the editors, next to the component that draws it.
/* eslint-disable react-refresh/only-export-components */
import { useId, useMemo, useState, type ReactNode } from "react"
import { Drawer, usePuck } from "@puckeditor/core"
import { Plus, Search } from "lucide-react"
import { Input } from "@/components/ui/input"
import { blockLabel } from "@/editor/block-labels"

export interface BlockCategory {
  id: string
  title: string
  blocks: string[]
}

export const BLOCK_CATEGORIES: BlockCategory[] = [
  { id: "text", title: "Text", blocks: ["Hero", "RichText", "ImageText", "FAQ"] },
  { id: "marketing", title: "Marketing", blocks: ["CallToAction", "Features", "PricingTable", "Testimonials", "Stats", "Banner", "ButtonGroup"] },
  { id: "media", title: "Media", blocks: ["Image", "Gallery", "Embed", "LogoRow"] },
  { id: "lists", title: "Lists", blocks: ["CardGrid", "PostList", "EventList", "LinkList"] },
  { id: "social", title: "People and social", blocks: ["Team", "SocialLinks"] },
  { id: "layout", title: "Layout", blocks: ["Columns", "Divider", "Spacer"] },
]

/** Extra words people search with, per block (the label always matches). */
const KEYWORDS: Record<string, string> = {
  Hero: "header banner intro top title",
  RichText: "paragraph words copy article",
  ImageText: "split media picture photo side",
  FAQ: "questions answers accordion help",
  CallToAction: "cta button contact sign up",
  Features: "benefits services icons grid why",
  PricingTable: "plans prices packages cost",
  Testimonials: "quotes reviews customers feedback",
  Stats: "numbers figures counters facts",
  Banner: "announcement notice alert strip message",
  ButtonGroup: "links actions cta",
  Image: "picture photo",
  Gallery: "pictures photos images grid",
  Embed: "video youtube vimeo map",
  LogoRow: "clients partners sponsors brands logos",
  CardGrid: "services tiles products grid",
  PostList: "blog news articles",
  EventList: "calendar gigs dates",
  LinkList: "navigation menu",
  Team: "people staff about members",
  SocialLinks: "instagram facebook profiles icons follow",
  Columns: "grid side by side",
  Divider: "line rule separator",
  Spacer: "gap space whitespace",
}

/** The V1 catalog: what a site gets when the editor does not know its template's allowed blocks. */
export const V1_BLOCKS = [
  "Hero", "RichText", "Image", "Gallery", "Columns", "CallToAction", "Divider", "Spacer",
  "PostList", "EventList", "LinkList", "Embed",
]

/** `allowed_blocks` (an object of block -> true | tier, or a list) as a list of block names. */
export function allowedList(allowed: Record<string, unknown> | string[] | null | undefined): string[] | null {
  if (!allowed) return null
  return Array.isArray(allowed) ? allowed : Object.keys(allowed).filter((k) => allowed[k])
}

export function matches(type: string, query: string): boolean {
  const q = query.trim().toLowerCase()
  if (!q) return true
  const hay = `${blockLabel(type)} ${type} ${KEYWORDS[type] ?? ""}`.toLowerCase()
  return q.split(/\s+/).every((w) => hay.includes(w))
}

// --- thumbnails (decorative, drawn with the editor's own tokens) ---------------------------------

const PHOTO = "bg-gradient-to-br from-sky-400 via-teal-400 to-amber-300"
const pic = (cls = "") => <span className={`block rounded-[2px] ${PHOTO} ${cls}`} />
const ln = (w: string, cls = "bg-current opacity-70") => <span className={`block h-[3px] rounded-full ${cls} ${w}`} />
const btn = (cls = "bg-primary") => <span className={`block h-1.5 w-5 rounded-full ${cls}`} />
const card = (children: ReactNode, cls = "") => (
  <span className={`flex flex-col gap-0.5 rounded-[2px] border border-current/30 p-0.5 ${cls}`}>{children}</span>
)
const row = (n: number, cell: (i: number) => ReactNode, cls = "gap-0.5") => (
  <span className={`grid w-full ${cls}`} style={{ gridTemplateColumns: `repeat(${n}, minmax(0, 1fr))` }}>
    {Array.from({ length: n }, (_, i) => (
      <span key={i} className="flex min-w-0 flex-col">
        {cell(i)}
      </span>
    ))}
  </span>
)

const THUMBS: Record<string, ReactNode> = {
  Hero: (
    <span className="flex w-full flex-col items-center gap-0.5 rounded-[2px] bg-primary/15 py-1">
      {ln("w-3/5", "bg-current")}
      {ln("w-2/5")}
      {btn()}
    </span>
  ),
  RichText: (
    <span className="flex w-full flex-col gap-0.5">
      {ln("w-full")}
      {ln("w-11/12")}
      {ln("w-full")}
      {ln("w-2/3")}
    </span>
  ),
  ImageText: (
    <span className="flex w-full items-center gap-1">
      {pic("h-7 w-1/2")}
      <span className="flex flex-1 flex-col gap-0.5">
        {ln("w-full", "bg-current")}
        {ln("w-4/5")}
        {btn()}
      </span>
    </span>
  ),
  FAQ: (
    <span className="flex w-full flex-col gap-0.5">
      {[0, 1, 2].map((i) => (
        <span key={i} className="flex items-center justify-between rounded-[2px] border border-current/30 px-0.5 py-[1px]">
          {ln("w-3/5")}
          <span className="text-[7px] leading-none">▸</span>
        </span>
      ))}
    </span>
  ),
  CallToAction: (
    <span className="flex w-full flex-col items-center gap-0.5 rounded-[2px] bg-muted py-1">
      {ln("w-1/2", "bg-current")}
      {btn()}
    </span>
  ),
  Features: row(3, () => (
    <span className="flex flex-col items-center gap-0.5">
      <span className="block size-2 rounded-full bg-primary" />
      {ln("w-full", "bg-current")}
      {ln("w-4/5")}
    </span>
  )),
  PricingTable: row(3, (i) => card(<>{ln("w-2/3")}<span className="text-[7px] leading-none font-bold">$</span>{ln("w-full")}{btn(i === 1 ? "bg-primary" : "bg-current/40")}</>, i === 1 ? "border-primary" : "")),
  Testimonials: row(2, () => card(<><span className="text-[9px] leading-none font-bold">“</span>{ln("w-full")}{ln("w-2/3")}</>)),
  Stats: row(3, () => (
    <span className="flex flex-col items-center gap-0.5">
      <span className="text-[9px] leading-none font-bold">9</span>
      {ln("w-4/5")}
    </span>
  )),
  Banner: (
    <span className="flex w-full items-center justify-between gap-1 rounded-[2px] bg-primary px-1 py-1.5">
      {ln("w-3/5", "bg-primary-foreground/80")}
      {btn("bg-primary-foreground")}
    </span>
  ),
  ButtonGroup: (
    <span className="flex gap-1">
      {btn()}
      <span className="block h-1.5 w-5 rounded-full border border-primary" />
    </span>
  ),
  Image: pic("h-8 w-4/5"),
  Gallery: row(3, () => pic("aspect-square w-full"), "gap-0.5"),
  Embed: (
    <span className="flex h-8 w-4/5 items-center justify-center rounded-[2px] bg-foreground/80">
      <span className="block size-0 border-y-[4px] border-l-[7px] border-y-transparent border-l-background" />
    </span>
  ),
  LogoRow: row(4, () => <span className="block h-2 w-full rounded-full bg-current/40" />, "gap-1"),
  CardGrid: row(3, () => card(<>{pic("h-2.5 w-full")}{ln("w-full", "bg-current")}{ln("w-2/3")}</>)),
  PostList: (
    <span className="flex w-full flex-col gap-1">
      {[0, 1, 2].map((i) => (
        <span key={i} className="flex flex-col gap-0.5">
          {ln("w-3/4", "bg-primary")}
          {ln("w-full")}
        </span>
      ))}
    </span>
  ),
  EventList: (
    <span className="flex w-full flex-col gap-1">
      {[0, 1, 2].map((i) => (
        <span key={i} className="flex items-center gap-1">
          <span className="block size-2 rounded-[1px] bg-primary/60" />
          {ln("w-3/4")}
        </span>
      ))}
    </span>
  ),
  LinkList: (
    <span className="flex w-full flex-col gap-1">
      {[0, 1, 2].map((i) => (
        <span key={i}>{ln("w-1/2", "bg-primary")}</span>
      ))}
    </span>
  ),
  Team: row(3, () => (
    <span className="flex flex-col items-center gap-0.5">
      <span className={`block size-3 rounded-full ${PHOTO}`} />
      {ln("w-4/5", "bg-current")}
    </span>
  )),
  SocialLinks: (
    <span className="flex gap-1">
      {[0, 1, 2, 3].map((i) => (
        <span key={i} className="block size-2.5 rounded-full bg-current/70" />
      ))}
    </span>
  ),
  Columns: row(2, () => <span className="block h-7 rounded-[2px] border border-dashed border-current/50" />, "gap-1"),
  Divider: <span className="block h-px w-4/5 bg-current" />,
  Spacer: (
    <span className="flex h-8 w-4/5 flex-col items-center justify-between">
      <span className="block h-px w-full bg-current/40" />
      <span className="text-[8px] leading-none">↕</span>
      <span className="block h-px w-full bg-current/40" />
    </span>
  ),
}

export const blockThumb = (type: string) => THUMBS[type]

function Tile({ type }: { type: string }) {
  return (
    <span className="flex flex-col gap-1">
      <span
        aria-hidden="true"
        className="flex h-14 items-center justify-center overflow-hidden rounded-md border border-input bg-background px-2 text-muted-foreground"
      >
        {THUMBS[type] ?? null}
      </span>
      <span className="text-xs leading-tight font-medium text-balance break-words text-foreground">{blockLabel(type)}</span>
    </span>
  )
}

/**
 * Puck `drawer` override. `allowed`: the block types this page may add (null: every type in the
 * config). Types not in the Puck config are never offered.
 */
export function BlockPicker({ allowed }: { allowed: string[] | null }) {
  const { config, appState, dispatch, resolveDataBySelector } = usePuck()
  const [query, setQuery] = useState("")
  const [announce, setAnnounce] = useState("")
  const searchId = useId()
  const offered = useMemo(() => {
    const ok = new Set((allowed ?? Object.keys(config.components)).filter((t) => t in config.components))
    return BLOCK_CATEGORIES.map((c) => ({ ...c, blocks: c.blocks.filter((b) => ok.has(b)) })).filter((c) => c.blocks.length)
  }, [allowed, config.components])
  const shown = offered
    .map((c) => ({ ...c, blocks: c.blocks.filter((b) => matches(b, query)) }))
    .filter((c) => c.blocks.length)
  const count = shown.reduce((n, c) => n + c.blocks.length, 0)

  const add = (type: string) => {
    const sel = appState.ui.itemSelector
    const zone = sel?.zone ?? "root:default-zone"
    const index = sel ? sel.index + 1 : appState.data.content.length
    dispatch({ type: "insert", componentType: type, destinationIndex: index, destinationZone: zone, recordHistory: true } as never)
    const itemSelector = { index, zone }
    dispatch({ type: "setUi", ui: { itemSelector } })
    resolveDataBySelector(itemSelector, "insert")
    setAnnounce(`${blockLabel(type)} added`)
  }

  return (
    <div className="grid gap-3 p-2" data-testid="block-picker">
      <div className="relative">
        <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <label htmlFor={searchId} className="sr-only">
          Search blocks
        </label>
        <Input
          id={searchId}
          type="search"
          placeholder="Search blocks"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="h-8 pl-7 text-sm"
        />
      </div>
      <p className="sr-only" aria-live="polite">
        {announce || (query ? `${count} block${count === 1 ? "" : "s"} found` : "")}
      </p>
      {!count && <p className="px-1 text-xs text-muted-foreground">No blocks match “{query}”.</p>}
      {shown.map((c) => (
        <section key={c.id} aria-labelledby={`${searchId}-${c.id}`} className="grid gap-1.5">
          <h3 id={`${searchId}-${c.id}`} className="px-1 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
            {c.title}
          </h3>
          <Drawer>
            <div className="grid grid-cols-2 gap-2">
              {c.blocks.map((type) => (
                <div key={type} className="relative" data-block-tile={type}>
                  <Drawer.Item name={type} label={blockLabel(type)}>
                    {() => <Tile type={type} />}
                  </Drawer.Item>
                  <button
                    type="button"
                    aria-label={`Add ${blockLabel(type)} block`}
                    title={`Add ${blockLabel(type)}`}
                    onClick={() => add(type)}
                    className="absolute top-1 right-1 grid size-6 place-items-center rounded-full pointer-coarse:static pointer-coarse:mt-1 pointer-coarse:h-11 pointer-coarse:w-full pointer-coarse:rounded-md border border-border bg-card text-foreground shadow-sm hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground"
                  >
                    <Plus aria-hidden="true" className="size-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </Drawer>
        </section>
      ))}
    </div>
  )
}
