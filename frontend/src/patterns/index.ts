/**
 * Section patterns and page layouts (T-54): ready-made block docs a tenant starts from.
 *
 * One JSON file per pattern (sections/) and per page layout (layouts/), shipped in the bundle. A
 * pattern is an ordinary schema-1 block doc: no special rendering path, no extra CSS, §5.1-normalized
 * `section` props. A layout lists its sections by id; its doc is those sections' blocks in order.
 * api/tests/test_patterns.py validates and renders every file with the Python renderer (the truth),
 * and __tests__/patterns.test.tsx checks the React canvas matches it.
 *
 * Images are bundled placeholders (media/, drawn by scripts/generate_pattern_placeholders.py,
 * docs/PATTERNS.md). Patterns refer to them as `{media_id: "placeholder-<name>"}`; before a
 * pattern goes into a page, those ids are swapped for the site's own media ids (`remapMedia`).
 */
import type { BlockDoc, BlockItem } from "@/editor/block-env"

export interface SectionPattern {
  id: string
  name: string
  category: SectionCategoryId
  tags: string[]
  description: string
  doc: BlockDoc
}

export interface PageLayout {
  id: string
  name: string
  category: string
  tags: string[]
  description: string
  title: string
  meta_description: string
  /** Section pattern ids, top to bottom. */
  sections: string[]
}

export const SECTION_CATEGORIES = [
  { id: "hero", title: "Headers" },
  { id: "features", title: "Services and features" },
  { id: "about", title: "About and story" },
  { id: "testimonials", title: "Reviews" },
  { id: "pricing", title: "Pricing" },
  { id: "faq", title: "Questions" },
  { id: "team", title: "Team" },
  { id: "gallery", title: "Gallery" },
  { id: "cta", title: "Calls to action" },
  { id: "contact", title: "Contact" },
  { id: "stats", title: "Numbers and logos" },
  { id: "blog", title: "Blog and events" },
] as const
export type SectionCategoryId = (typeof SECTION_CATEGORIES)[number]["id"]

const CATEGORY_ORDER = new Map<string, number>(SECTION_CATEGORIES.map((c, i) => [c.id, i]))
const LAYOUT_ORDER = ["home", "about", "services", "pricing", "contact", "portfolio", "landing"]

const sectionFiles = import.meta.glob<SectionPattern>("./sections/*.json", { eager: true, import: "default" })
const layoutFiles = import.meta.glob<PageLayout>("./layouts/*.json", { eager: true, import: "default" })
const mediaFiles = import.meta.glob<string>("./media/*", { eager: true, query: "?url", import: "default" })

/** Every section pattern, grouped by category (in SECTION_CATEGORIES order), then by name. */
export const SECTION_PATTERNS: SectionPattern[] = Object.values(sectionFiles).sort(
  (a, b) => (CATEGORY_ORDER.get(a.category) ?? 99) - (CATEGORY_ORDER.get(b.category) ?? 99) || a.name.localeCompare(b.name)
)
export const PATTERNS_BY_ID = new Map(SECTION_PATTERNS.map((p) => [p.id, p]))

/** Every page layout: home layouts first, then the other page kinds. */
export const PAGE_LAYOUTS: PageLayout[] = Object.values(layoutFiles).sort(
  (a, b) => LAYOUT_ORDER.indexOf(a.category) - LAYOUT_ORDER.indexOf(b.category) || a.name.localeCompare(b.name)
)

// --- placeholder media ----------------------------------------------------------------------

export const PLACEHOLDER_PREFIX = "placeholder-"

export interface PlaceholderMedia {
  /** The media id patterns use, e.g. `placeholder-scene-1`. */
  id: string
  /** File name, e.g. `scene-1.jpg` (uploaded to the site's media under this name). */
  filename: string
  /** Bundled asset URL. */
  url: string
}

export const PLACEHOLDER_MEDIA: Map<string, PlaceholderMedia> = new Map(
  Object.entries(mediaFiles).map(([path, url]) => {
    const filename = path.split("/").pop() as string
    const id = PLACEHOLDER_PREFIX + filename.replace(/\.[a-z]+$/, "")
    return [id, { id, filename, url }]
  })
)

// --- doc helpers -----------------------------------------------------------------------------

const SLOTS = ["col_0", "col_1", "col_2"] as const
type P = Record<string, unknown>

function eachBlock(items: BlockItem[], fn: (b: BlockItem) => void) {
  for (const b of items) {
    fn(b)
    for (const s of SLOTS) if (Array.isArray(b.props?.[s])) eachBlock(b.props[s] as BlockItem[], fn)
  }
}

/** Block types a list of blocks uses, Columns children included. */
export function blockTypes(items: BlockItem[]): Set<string> {
  const out = new Set<string>()
  eachBlock(items, (b) => out.add(b.type))
  return out
}

/** Placeholder media ids a list of blocks refers to (in first-use order). */
export function placeholderIds(items: BlockItem[]): string[] {
  const out = new Set<string>()
  const walk = (v: unknown) => {
    if (Array.isArray(v)) v.forEach(walk)
    else if (v && typeof v === "object") {
      const o = v as P
      if (typeof o.media_id === "string" && o.media_id.startsWith(PLACEHOLDER_PREFIX)) out.add(o.media_id)
      Object.values(o).forEach(walk)
    }
  }
  walk(items)
  return [...out]
}

/** A page layout's blocks: its sections' blocks, top to bottom. Unknown section ids are skipped. */
export function layoutBlocks(layout: PageLayout): BlockItem[] {
  return layout.sections.flatMap((id) => PATTERNS_BY_ID.get(id)?.doc.content ?? [])
}

/** A page layout as a doc (title and search description included). */
export function layoutDoc(layout: PageLayout): BlockDoc {
  return {
    schema: 1,
    root: { props: { title: layout.title, meta_description: layout.meta_description } },
    content: layoutBlocks(layout),
  }
}

/** True when every block the items use is one the template allows (null: no restriction known). */
export function usesOnly(items: BlockItem[], allowed: Iterable<string> | null): boolean {
  if (!allowed) return true
  const ok = new Set(allowed)
  for (const t of blockTypes(items)) if (!ok.has(t)) return false
  return true
}

function haystack(p: { name: string; description: string; tags: string[]; category: string }) {
  const cat = SECTION_CATEGORIES.find((c) => c.id === p.category)?.title ?? ""
  return `${p.name} ${p.description} ${p.tags.join(" ")} ${p.category} ${cat}`.toLowerCase()
}

/** Every word of the query appears in the pattern's name, description, tags or category. */
export function matchesQuery(p: { name: string; description: string; tags: string[]; category: string }, query: string) {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return true
  const hay = haystack(p)
  return words.every((w) => hay.includes(w))
}

/**
 * The patterns the picker shows. Patterns that use a block the template does not allow are hidden
 * (`allowed` null: show all); `category` null: every category.
 */
export function filterPatterns(
  patterns: SectionPattern[],
  { category = null, query = "", allowed = null }: { category?: string | null; query?: string; allowed?: Iterable<string> | null }
): SectionPattern[] {
  const ok = allowed ? new Set(allowed) : null
  return patterns.filter(
    (p) => (!category || p.category === category) && usesOnly(p.doc.content, ok) && matchesQuery(p, query)
  )
}

/** The page layouts a template can use (every section's blocks allowed). */
export function filterLayouts(layouts: PageLayout[], allowed: Iterable<string> | null): PageLayout[] {
  const ok = allowed ? new Set(allowed) : null
  return layouts.filter((l) => l.sections.every((id) => PATTERNS_BY_ID.has(id)) && usesOnly(layoutBlocks(l), ok))
}

// --- insertion -------------------------------------------------------------------------------

/** A new block id: `${type}-${uuid}`, the shape Puck uses for blocks it creates. */
export const newBlockId = (type: string) => `${type}-${crypto.randomUUID()}`

/**
 * Deep copies of `items` with a new id on every block (Columns children too), never one of
 * `taken`, and swapped media ids (`media`: placeholder id -> site media id). Never mutates `items`.
 */
export function freshBlocks(
  items: BlockItem[],
  { taken = new Set<string>(), media = new Map<string, string>(), makeId = newBlockId }: {
    taken?: Set<string>
    media?: Map<string, string>
    makeId?: (type: string) => string
  } = {}
): BlockItem[] {
  const used = new Set(taken)
  const copy = (b: BlockItem): BlockItem => {
    let id = makeId(b.type)
    while (used.has(id)) id = makeId(b.type)
    used.add(id)
    const props: P = remapMedia(structuredClone(b.props ?? {}), media) as P
    props.id = id
    for (const s of SLOTS) if (Array.isArray(b.props?.[s])) props[s] = (b.props[s] as BlockItem[]).map(copy)
    return { type: b.type, props }
  }
  return items.map(copy)
}

/** `value` with every `{media_id}` found in `media` swapped (in place on a copy you own). */
export function remapMedia(value: unknown, media: Map<string, string>): unknown {
  if (!media.size) return value
  if (Array.isArray(value)) return value.map((v) => remapMedia(v, media))
  if (value && typeof value === "object") {
    const o = value as P
    const out: P = {}
    for (const [k, v] of Object.entries(o)) out[k] = remapMedia(v, media)
    if (typeof o.media_id === "string" && media.has(o.media_id)) out.media_id = media.get(o.media_id)
    return out
  }
  return value
}

/** Every block id already on the page (Columns children too). */
export function existingIds(items: BlockItem[]): Set<string> {
  const out = new Set<string>()
  eachBlock(items, (b) => {
    if (typeof b.props?.id === "string") out.add(b.props.id)
  })
  return out
}

/**
 * `content` with `blocks` inserted at `index` (clamped to the list; patterns always go in at the
 * top level of the page, never inside Columns). Returns a new array.
 */
export function insertAt<T>(content: T[], index: number, blocks: T[]): T[] {
  const i = Math.max(0, Math.min(Number.isFinite(index) ? index : content.length, content.length))
  return [...content.slice(0, i), ...blocks, ...content.slice(i)]
}
