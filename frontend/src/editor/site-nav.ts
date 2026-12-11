/**
 * Menu editor model (T-49, ADR-0004 §4). Pure: the editor state is the stored `site.nav` plus a
 * client id per item (stripped by `navPayload`, because Python rejects an `id` key).
 *
 * Python is the truth (api/site_nav.py). Every operation here keeps the one-dropdown-level rule and
 * the item limits, so the editor can't build a menu `validate_nav` rejects; `navErrors` mirrors its
 * checks and messages for what the owner types (labels, web addresses).
 */
import { externalOk, type BlockLink, type LinkKind } from "@/editor/block-env"

export const NAV_LIMITS = { items: 12, children: 8, total: 60, label: 60, bytes: 16 * 1024 } as const
/** Links that may omit a label: they show the page title or the section name (site_nav.LABEL_OPTIONAL). */
export const LABEL_OPTIONAL: readonly LinkKind[] = ["home", "page", "blog", "events", "gallery"]
export const AUTO_LABELS: Partial<Record<LinkKind, string>> = { home: "Home", blog: "Blog", events: "Events", gallery: "Gallery" }

// --- stored shape (PUT /api/tenant/sites/{id} `nav`) ----------------------------------------------

export interface NavLinkJson {
  label?: string
  link: BlockLink
  hidden?: boolean
}
export interface NavGroupJson {
  label: string
  children: NavLinkJson[]
  hidden?: boolean
}
export type NavItemJson = NavLinkJson | NavGroupJson
export interface NavJson {
  auto_add: boolean
  items: NavItemJson[]
}

/** One `nav[]` entry of POST .../chrome-preview (site_nav.NavEntry.preview). */
export interface NavPreviewEntry {
  label: string
  href: string
  source: "listed" | "auto"
  resolved: boolean
  hidden: boolean
  children: NavPreviewEntry[]
}

// --- editor state ----------------------------------------------------------------------------------

export interface MenuItem {
  id: string
  /** As typed; "" = no custom label. */
  label: string
  /** null for a group parent. */
  link: BlockLink | null
  hidden: boolean
  /** Present (possibly empty) only on a group parent; children never have it. */
  children?: MenuItem[]
}
export interface MenuState {
  autoAdd: boolean
  items: MenuItem[]
}

let seq = 0
const newId = () => `m${++seq}`

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v)

/** The link in its sparse form: Python stores {kind, path, url, new_tab} densely. */
export function cleanLink(raw: unknown): BlockLink {
  const l = isObj(raw) ? raw : {}
  const kind = (typeof l.kind === "string" ? l.kind : "page") as LinkKind
  const out: BlockLink =
    kind === "page" || kind === "post"
      ? { kind, path: typeof l.path === "string" ? l.path : "" }
      : kind === "external"
        ? { kind, url: typeof l.url === "string" ? l.url : "" }
        : { kind }
  // Python keeps and renders new_tab on every kind (an own-host web link is stored as a page link
  // with new_tab), so it must survive a load -> save round trip whatever the kind.
  if (l.new_tab === true) out.new_tab = true
  return out
}

function itemFromJson(raw: unknown, child: boolean): MenuItem {
  const r = isObj(raw) ? raw : {}
  const item: MenuItem = {
    id: newId(),
    label: typeof r.label === "string" ? r.label : "",
    link: null,
    hidden: r.hidden === true,
  }
  if (!child && Array.isArray(r.children)) item.children = r.children.map((c) => itemFromJson(c, true))
  else item.link = cleanLink(r.link)
  return item
}

/** Editor state from a stored `site.nav` (as returned by GET /api/tenant/sites/{id}). */
export function fromNav(nav: unknown): MenuState {
  const n = isObj(nav) ? nav : {}
  return {
    autoAdd: n.auto_add !== false,
    items: Array.isArray(n.items) ? n.items.map((i) => itemFromJson(i, false)) : [],
  }
}

/** The automatic link an auto-nav href stands for (site_nav._auto: /{path}/, /blog/, /events/, /gallery/). */
export function linkForAutoHref(href: string): BlockLink | null {
  const path = href.replace(/^\/+|\/+$/g, "")
  if (!path) return { kind: "home" }
  if (path === "blog" || path === "events" || path === "gallery") return { kind: path }
  return /^[a-z0-9][a-z0-9_-]{0,99}$/.test(path) ? { kind: "page", path } : null
}

/**
 * "Customise menu": the automatic menu copied into listed items, labels left blank so renaming a
 * page still updates the menu. `auto_add` stays on, so pages beyond the first 12 still appear.
 */
export function fromAutoEntries(entries: NavPreviewEntry[]): MenuState {
  const items: MenuItem[] = []
  for (const e of entries) {
    if (e.source !== "auto" || items.length >= NAV_LIMITS.items) continue
    const link = linkForAutoHref(e.href)
    if (link) items.push({ id: newId(), label: "", link, hidden: false })
  }
  return { autoAdd: true, items }
}

/** Python's nav_label normalisation: whitespace runs collapse to one space, ends stripped. */
export const collapseLabel = (s: string) => s.split(PY_SPACE_RE).filter(Boolean).join(" ")
/** Python's str.split() separators (str.isspace), which differ from JS \s on U+001C-1F, U+0085, U+FEFF. */
// eslint-disable-next-line no-control-regex
const PY_SPACE_RE = /[\t\n\x0b\x0c\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/

function linkJson(item: MenuItem): NavLinkJson {
  // Key order as Python stores it: label, link, hidden.
  const label = collapseLabel(item.label)
  const out: NavLinkJson = label ? { label, link: cleanLink(item.link) } : { link: cleanLink(item.link) }
  if (item.hidden) out.hidden = true
  return out
}

/** The PUT / chrome-preview body: ids stripped, blank labels and `hidden: false` dropped. */
export function navPayload(state: MenuState): NavJson {
  return {
    auto_add: state.autoAdd,
    items: state.items.map((item): NavItemJson => {
      if (!item.children) return linkJson(item)
      const out: NavGroupJson = { label: collapseLabel(item.label), children: item.children.map(linkJson) }
      if (item.hidden) out.hidden = true
      return out
    }),
  }
}

// --- lookups -------------------------------------------------------------------------------------

interface Loc {
  parent: MenuItem | null
  list: MenuItem[]
  index: number
  item: MenuItem
}

export function locate(state: MenuState, id: string): Loc | null {
  for (let i = 0; i < state.items.length; i++) {
    const item = state.items[i]
    if (item.id === id) return { parent: null, list: state.items, index: i, item }
    const kids = item.children ?? []
    for (let j = 0; j < kids.length; j++) if (kids[j].id === id) return { parent: item, list: kids, index: j, item: kids[j] }
  }
  return null
}

/** Applies `fn` to a deep copy (items and child arrays copied, so React sees new references). */
function edit(state: MenuState, fn: (items: MenuItem[]) => boolean | void): MenuState {
  const items = state.items.map((i) => (i.children ? { ...i, children: [...i.children] } : { ...i }))
  return fn(items) === false ? state : { ...state, items }
}

function find(items: MenuItem[], id: string): Loc | null {
  return locate({ autoAdd: true, items }, id)
}

const refKey = (link: BlockLink | null) => (link ? `${link.kind}:${link.path ?? link.url ?? ""}` : "")

// --- operations ----------------------------------------------------------------------------------

/** Move up (-1) or down (+1) within its own list. */
export function move(state: MenuState, id: string, delta: -1 | 1): MenuState {
  return edit(state, (items) => {
    const loc = find(items, id)
    if (!loc) return false
    const to = loc.index + delta
    if (to < 0 || to >= loc.list.length) return false
    loc.list.splice(loc.index, 1)
    loc.list.splice(to, 0, loc.item)
  })
}

/**
 * Drag and drop: put `id` at `index` in `parentId`'s children (a group), or at the top level when
 * `parentId` is null. Refused (same state back) if it would nest a group, target a link item or
 * break a limit.
 */
export function moveTo(state: MenuState, id: string, parentId: string | null, index: number): MenuState {
  const from = locate(state, id)
  if (!from || id === parentId) return state
  if (parentId !== null) {
    const target = locate(state, parentId)
    if (!target || target.parent || !target.item.children || from.item.children) return state
    if (from.parent?.id !== parentId && target.item.children.length >= NAV_LIMITS.children) return state
  } else if (from.parent && state.items.length >= NAV_LIMITS.items) return state
  return edit(state, (items) => {
    const loc = find(items, id)!
    loc.list.splice(loc.index, 1)
    const list = parentId === null ? items : find(items, parentId)!.item.children!
    list.splice(Math.max(0, Math.min(index, list.length)), 0, loc.item)
  })
}

/** Drop handler: `id` goes before position `before` of the target list as it is now (pre-move). */
export function dropAt(state: MenuState, id: string, parentId: string | null, before: number): MenuState {
  const from = locate(state, id)
  if (!from) return state
  const sameList = (from.parent?.id ?? null) === parentId
  return moveTo(state, id, parentId, sameList && from.index < before ? before - 1 : before)
}

export function rename(state: MenuState, id: string, label: string): MenuState {
  return edit(state, (items) => {
    const loc = find(items, id)
    if (!loc) return false
    loc.list[loc.index] = { ...loc.item, label }
  })
}

export function setLink(state: MenuState, id: string, link: BlockLink): MenuState {
  return edit(state, (items) => {
    const loc = find(items, id)
    if (!loc || loc.item.children) return false
    loc.list[loc.index] = { ...loc.item, link }
  })
}

export function toggleHidden(state: MenuState, id: string): MenuState {
  return edit(state, (items) => {
    const loc = find(items, id)
    if (!loc) return false
    loc.list[loc.index] = { ...loc.item, hidden: !loc.item.hidden }
  })
}

export function remove(state: MenuState, id: string): MenuState {
  return edit(state, (items) => {
    const loc = find(items, id)
    if (!loc) return false
    loc.list.splice(loc.index, 1)
  })
}

export function canAdd(state: MenuState): boolean {
  return state.items.length < NAV_LIMITS.items && totalItems(state) < NAV_LIMITS.total
}

/** Adds a link item at the end of the menu (or a group when `children` is given). */
export function addItem(state: MenuState, item: { label?: string; link?: BlockLink; group?: boolean }): MenuState {
  if (!canAdd(state)) return state
  const next: MenuItem = item.group
    ? { id: newId(), label: item.label ?? "", link: null, hidden: false, children: [] }
    : { id: newId(), label: item.label ?? "", link: item.link ?? { kind: "home" }, hidden: false }
  return { ...state, items: [...state.items, next] }
}

export function setAutoAdd(state: MenuState, autoAdd: boolean): MenuState {
  return { ...state, autoAdd }
}

export function totalItems(state: MenuState): number {
  return state.items.reduce((n, i) => n + 1 + (i.children?.length ?? 0), 0)
}

/** Nest under the previous top-level item: only a top-level link item, never a group or a child. */
export function canIndent(state: MenuState, id: string): boolean {
  const loc = locate(state, id)
  if (!loc || loc.parent || loc.item.children || loc.index === 0) return false
  const prev = state.items[loc.index - 1]
  // Nesting under a link adds one item (its link moves into a first child): keep the 60 total.
  if (!prev.children) return totalItems(state) < NAV_LIMITS.total
  return prev.children.length < NAV_LIMITS.children
}

export function canOutdent(state: MenuState, id: string): boolean {
  const loc = locate(state, id)
  return !!loc?.parent && state.items.length < NAV_LIMITS.items
}

/**
 * Nest `id` under the item above it. When that item is a link, it becomes a group with the same
 * label and its link moves into a first child with the same label, so no link is lost (§4).
 * `titles` names page/section links by `kind:path` so a label-less parent still gets one.
 */
export function indent(state: MenuState, id: string, titles: Record<string, string> = {}): MenuState {
  if (!canIndent(state, id)) return state
  return edit(state, (items) => {
    const loc = find(items, id)!
    const prev = items[loc.index - 1]
    items.splice(loc.index, 1)
    if (prev.children) {
      prev.children.push(loc.item)
      return
    }
    // The dropdown needs a label: the parent's own, else its page title (cut to the 60-character
    // limit). The first child keeps the parent's label as it was, so a blank one still follows the page.
    const derived = titles[refKey(prev.link)] || AUTO_LABELS[prev.link!.kind] || prev.link?.path || "Menu"
    const label = collapseLabel(prev.label) || [...collapseLabel(derived)].slice(0, NAV_LIMITS.label).join("").trim() || "Menu"
    items[loc.index - 1] = {
      id: prev.id,
      label,
      link: null,
      hidden: prev.hidden,
      children: [{ id: newId(), label: prev.label, link: prev.link, hidden: false }, loc.item],
    }
  })
}

/** Un-nest a child: it moves to just after its group. */
export function outdent(state: MenuState, id: string): MenuState {
  if (!canOutdent(state, id)) return state
  return edit(state, (items) => {
    const loc = find(items, id)!
    loc.list.splice(loc.index, 1)
    const g = items.findIndex((i) => i.id === loc.parent!.id)
    items.splice(g + 1, 0, loc.item)
  })
}

// --- validation (site_nav.validate_nav) ----------------------------------------------------------

export interface NavError {
  /** Menu item the error belongs to; null for whole-menu errors. */
  id: string | null
  path: string
  message: string
}

// site_nav._CONTROL_RE plus core.BIDI_C1, which the site PUT rejects in a menu (site_nav.reject_save_controls,
// T-59a F-6). Save-side only: the canvas menu is the server's chrome-preview, and render keeps a stored menu.
// eslint-disable-next-line no-control-regex
const CONTROL_RE = /[\x00-\x1f\x7f\x80-\x9f\u202a-\u202e\u2066-\u2069]/
const PATH_RE = /^[a-z0-9][a-z0-9_-]{0,99}$/
const pyLen = (s: string) => [...s].length

function labelError(raw: string, required: string | null): string | null {
  // Checked on what is sent: navPayload collapses whitespace (tabs, newlines) first.
  const label = collapseLabel(raw)
  if (CONTROL_RE.test(label)) return "must not contain control characters"
  if (!label) return required
  if (pyLen(label) > NAV_LIMITS.label) return `longer than ${NAV_LIMITS.label} characters`
  return null
}

function itemErrors(item: MenuItem, path: string, out: NavError[]) {
  const push = (p: string, message: string) => out.push({ id: item.id, path: p, message })
  if (item.children) {
    const e = labelError(item.label, "must not be empty") // the label is always sent for a group
    if (e) push(`${path}.label`, e)
    if (item.children.length > NAV_LIMITS.children)
      out.push({ id: item.id, path: `${path}.children`, message: `more than ${NAV_LIMITS.children} items` })
    item.children.forEach((c, i) => itemErrors(c, `${path}.children[${i}]`, out))
    return
  }
  const link = cleanLink(item.link)
  for (const key of ["path", "url"] as const) {
    if (CONTROL_RE.test(link[key] ?? "")) return push(`${path}.link.${key}`, "must not contain control characters")
  }
  const kindLabel = LABEL_OPTIONAL.includes(link.kind) ? null : `required for ${link.kind} links`
  if ((link.kind === "page" || link.kind === "post") && !PATH_RE.test(link.path ?? "")) push(`${path}.link.path`, "invalid path")
  else if (link.kind === "external" && !externalOk(link.url ?? "")) push(`${path}.link.url`, "external links must be http(s):// or mailto:")
  const e = labelError(item.label, kindLabel)
  if (e) push(`${path}.label`, e)
}

/** Dense size as Python measures it (validate_nav normalises links to {kind, path, url, new_tab}). */
function navBytes(state: MenuState): number {
  const dense = (l: BlockLink) => ({ kind: l.kind, path: l.path ?? "", url: l.url ?? "", new_tab: !!l.new_tab })
  const j = navPayload(state)
  const items = j.items.map((i) =>
    "children" in i
      ? { ...i, children: i.children.map((c) => ({ ...c, link: dense(c.link) })) }
      : { ...i, link: dense(i.link) },
  )
  return new TextEncoder().encode(JSON.stringify({ auto_add: j.auto_add, items })).length
}

/** Every problem `validate_nav` would report, in path order, each tied to its item. */
export function navErrors(state: MenuState): NavError[] {
  const out: NavError[] = []
  if (state.items.length > NAV_LIMITS.items) out.push({ id: null, path: "nav.items", message: `more than ${NAV_LIMITS.items} items` })
  state.items.forEach((item, i) => itemErrors(item, `nav.items[${i}]`, out))
  if (!out.length && totalItems(state) > NAV_LIMITS.total)
    out.push({ id: null, path: "nav.items", message: `more than ${NAV_LIMITS.total} items in total` })
  if (!out.length && navBytes(state) > NAV_LIMITS.bytes) out.push({ id: null, path: "nav", message: "larger than 16 KB" })
  return out
}

/** The item a server error path (`nav.items[2].children[0].link.url`) refers to. */
export function itemForPath(state: MenuState, path: string): string | null {
  const m = /^nav\.items\[(\d+)\](?:\.children\[(\d+)\])?/.exec(path)
  if (!m) return null
  const top = state.items[Number(m[1])]
  if (!top) return null
  if (m[2] === undefined) return top.id
  return top.children?.[Number(m[2])]?.id ?? top.id
}

/** Preview entries for listed items, index-aligned with `state.items` (and children). */
export function listedPreview(state: MenuState, entries: NavPreviewEntry[] | null): Map<string, NavPreviewEntry> {
  const out = new Map<string, NavPreviewEntry>()
  if (!entries) return out
  const listed = entries.filter((e) => e.source === "listed")
  state.items.forEach((item, i) => {
    const e = listed[i]
    if (!e) return
    out.set(item.id, e)
    item.children?.forEach((c, j) => {
      if (e.children[j]) out.set(c.id, e.children[j])
    })
  })
  return out
}

/** Display name for a link (used when the item has no custom label and the preview hasn't loaded). */
export function linkName(link: BlockLink | null, titles: Record<string, string> = {}): string {
  if (!link) return ""
  return titles[refKey(link)] || AUTO_LABELS[link.kind] || link.path || link.url || ""
}

export { refKey }
