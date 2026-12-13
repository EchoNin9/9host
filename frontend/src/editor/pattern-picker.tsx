/**
 * Section and page-layout pickers (T-54). Presentational: the page editor decides where blocks go
 * and adds the sample images (editor/pattern-insert.tsx).
 *
 * "Add a section": categories, search and a live preview of every pattern in the site's own style.
 * Choosing one (click, or Enter on its card) inserts it. Patterns that need a block the template
 * does not allow are already filtered out by the caller; the count of hidden ones is shown.
 *
 * "Start from a layout": whole pages. Choosing one opens a full preview with "Use this layout".
 */
import { useId, useMemo, useState } from "react"
import { Dialog } from "radix-ui"
import { ArrowLeft, LayoutTemplate, Search, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { BlockEnv } from "@/editor/block-env"
import { PatternPreview, type PreviewStyle } from "@/editor/pattern-preview"
import {
  PATTERNS_BY_ID,
  SECTION_CATEGORIES,
  filterPatterns,
  layoutBlocks,
  type PageLayout,
  type SectionPattern,
} from "@/patterns"
import { cn } from "@/lib/utils"

function Shell({
  open,
  onOpenChange,
  title,
  description,
  children,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description: string
  children: React.ReactNode
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[1000] bg-black/45 backdrop-blur-[1px]" />
        <Dialog.Content
          className="fixed inset-2 z-[1000] flex flex-col overflow-hidden rounded-xl border bg-background shadow-2xl outline-none sm:inset-6 lg:inset-x-[max(1.5rem,calc((100vw-80rem)/2))]"
          data-testid="pattern-dialog"
        >
          <div className="flex items-start justify-between gap-4 border-b px-4 py-3 sm:px-6">
            <div className="min-w-0">
              <Dialog.Title className="text-lg font-semibold text-foreground">{title}</Dialog.Title>
              <Dialog.Description className="text-sm text-muted-foreground">{description}</Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Close">
                <X className="size-4" />
              </Button>
            </Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function Card({
  name,
  description,
  onChoose,
  disabled,
  children,
}: {
  name: string
  description: string
  onChoose: () => void
  disabled?: boolean
  children: React.ReactNode
}) {
  const descId = useId()
  return (
    <li className="min-w-0">
      <button
        type="button"
        onClick={onChoose}
        disabled={disabled}
        aria-describedby={descId}
        className="group flex w-full flex-col overflow-hidden rounded-lg border bg-card text-left shadow-xs transition hover:border-primary hover:shadow-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-wait disabled:opacity-60"
      >
        <span className="block border-b">{children}</span>
        <span className="flex flex-col gap-0.5 px-3 py-2.5">
          <span className="text-sm font-medium text-foreground">{name}</span>
          <span id={descId} className="text-xs text-muted-foreground">
            {description}
          </span>
        </span>
      </button>
    </li>
  )
}

export function SectionPicker({
  open,
  onOpenChange,
  patterns,
  hiddenCount,
  env,
  style,
  positionLabel,
  busy,
  onChoose,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Patterns this template allows. */
  patterns: SectionPattern[]
  /** How many patterns the template's allowed blocks hide. */
  hiddenCount: number
  env: BlockEnv
  style: PreviewStyle
  /** Where the section will go, e.g. "after the selected block". */
  positionLabel: string
  /** A section is being added (sample images uploading). */
  busy: boolean
  onChoose: (p: SectionPattern) => void
}) {
  const [query, setQuery] = useState("")
  const [category, setCategory] = useState<string>("all")
  const searchId = useId()
  const groupName = useId()
  const counts = useMemo(() => {
    const c = new Map<string, number>()
    for (const p of filterPatterns(patterns, { query })) c.set(p.category, (c.get(p.category) ?? 0) + 1)
    return c
  }, [patterns, query])
  const shown = filterPatterns(patterns, { query, category: category === "all" ? null : category })
  const total = [...counts.values()].reduce((a, b) => a + b, 0)
  const cats = [{ id: "all", title: "All sections", n: total }, ...SECTION_CATEGORIES.map((c) => ({ id: c.id, title: c.title, n: counts.get(c.id) ?? 0 }))].filter(
    (c) => c.id === "all" || patterns.some((p) => p.category === c.id)
  )

  return (
    <Shell
      open={open}
      onOpenChange={onOpenChange}
      title="Add a section"
      description={`Ready-made sections in your site's style. Choose one to add it ${positionLabel}; everything in it stays editable.`}
    >
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <div className="flex flex-col gap-3 border-b p-3 md:w-60 md:shrink-0 md:border-r md:border-b-0 md:p-4">
          <div className="relative">
            <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
            <label htmlFor={searchId} className="sr-only">
              Search sections
            </label>
            <Input
              id={searchId}
              type="search"
              placeholder="Search sections"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="pl-8"
              autoFocus
            />
          </div>
          <div role="radiogroup" aria-label="Category" className="-mx-1 flex gap-1 overflow-x-auto px-1 pb-1 md:flex-col md:overflow-visible">
            {cats.map((c) => (
              <label key={c.id} className="shrink-0 cursor-pointer">
                <input
                  type="radio"
                  name={groupName}
                  className="peer sr-only"
                  checked={category === c.id}
                  onChange={() => setCategory(c.id)}
                />
                <span className="flex items-center justify-between gap-3 rounded-md px-2.5 py-1.5 text-sm whitespace-nowrap text-muted-foreground peer-checked:bg-primary/10 peer-checked:font-medium peer-checked:text-foreground peer-focus-visible:outline-2 peer-focus-visible:outline-primary hover:bg-muted">
                  {c.title}
                  <span className="text-xs tabular-nums opacity-70">{c.n}</span>
                </span>
              </label>
            ))}
          </div>
          {hiddenCount > 0 && (
            <p className="hidden text-xs text-muted-foreground md:block">
              {hiddenCount} section{hiddenCount === 1 ? " uses a block" : "s use blocks"} this template doesn’t offer, so {hiddenCount === 1 ? "it is" : "they are"} not shown.
            </p>
          )}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-3 sm:p-5">
          <p className="sr-only" aria-live="polite">
            {busy ? "Adding section…" : `${shown.length} section${shown.length === 1 ? "" : "s"}`}
          </p>
          {shown.length === 0 ? (
            <div className="grid place-items-center gap-3 py-16 text-center">
              <p className="text-sm text-muted-foreground">No sections match “{query}”.</p>
              <Button variant="outline" size="sm" onClick={() => { setQuery(""); setCategory("all") }}>
                Clear search
              </Button>
            </div>
          ) : (
            <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3" aria-label="Sections" data-testid="pattern-grid">
              {shown.map((p) => (
                <Card key={p.id} name={p.name} description={p.description} onChoose={() => onChoose(p)} disabled={busy}>
                  <PatternPreview blocks={p.doc.content} env={env} style={style} className="aspect-[16/10]" />
                </Card>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Shell>
  )
}

export function LayoutPicker({
  open,
  onOpenChange,
  layouts,
  env,
  style,
  busy,
  onChoose,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Layouts this template allows. */
  layouts: PageLayout[]
  env: BlockEnv
  style: PreviewStyle
  busy: boolean
  onChoose: (l: PageLayout) => void
}) {
  const [selected, setSelected] = useState<PageLayout | null>(null)
  const close = (o: boolean) => {
    if (!o) setSelected(null)
    onOpenChange(o)
  }
  return (
    <Shell
      open={open}
      onOpenChange={close}
      title={selected ? selected.name : "Start from a layout"}
      description={
        selected
          ? selected.description
          : "Whole pages built from ready-made sections, in your site's style. Preview one, then use it; you can change everything afterwards."
      }
    >
      {selected ? (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto bg-muted/40 p-3 sm:p-6">
            <PatternPreview
              blocks={layoutBlocks(selected)}
              env={env}
              style={style}
              fit="full"
              lazy={false}
              className="mx-auto max-w-5xl rounded-lg border shadow-sm"
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t px-4 py-3 sm:px-6">
            <Button variant="ghost" onClick={() => setSelected(null)}>
              <ArrowLeft className="size-4" />
              All layouts
            </Button>
            <div className="flex items-center gap-3">
              <p className="hidden text-sm text-muted-foreground sm:block">
                {selected.sections.length} sections: {selected.sections.map((id) => PATTERNS_BY_ID.get(id)?.name).filter(Boolean).join(", ")}
              </p>
              <Button onClick={() => onChoose(selected)} disabled={busy} autoFocus>
                <LayoutTemplate className="size-4" />
                {busy ? "Adding…" : "Use this layout"}
              </Button>
            </div>
          </div>
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto p-3 sm:p-5">
          {layouts.length === 0 ? (
            <p className="py-16 text-center text-sm text-muted-foreground">No layouts are available for this template.</p>
          ) : (
            <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-label="Page layouts" data-testid="layout-grid">
              {layouts.map((l) => (
                <Card key={l.id} name={l.name} description={l.description} onChoose={() => setSelected(l)}>
                  <PatternPreview blocks={layoutBlocks(l)} env={env} style={style} className={cn("aspect-[4/5]")} />
                </Card>
              ))}
            </ul>
          )}
        </div>
      )}
    </Shell>
  )
}
