/**
 * Menu editor (T-49, ADR-0004 §4). Arrange the site menu and see it in the real header.
 *
 * With no custom `nav` the site uses the automatic menu (every page, then Blog, Events, Gallery);
 * "Customise menu" copies it into a custom one and "Reset to automatic" removes it. Reorder by
 * dragging the handle, or focus the handle and use the arrow keys (Left / Right nest and un-nest), or
 * use the row buttons. One dropdown level only: the model refuses anything deeper.
 *
 * Opening and leaving the page writes nothing; only "Save menu" sends a PUT, with `nav` alone.
 */
import { useCallback, useMemo, useRef, useState, type DragEvent, type KeyboardEvent } from "react"
import { Link, useParams } from "react-router-dom"
import {
  ArrowDown,
  ArrowUp,
  CornerDownRight,
  CornerLeftUp,
  ExternalLink,
  Eye,
  EyeOff,
  FileQuestion,
  GripVertical,
  ListTree,
  Plus,
  RotateCcw,
  Trash2,
  TriangleAlert,
  Wand2,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { Switch } from "@/components/ui/switch"
import { EmptyState, LoadingState, Notice } from "@/components/page"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { useSiteCrumb } from "@/context/site-crumb-context"
import { useTenantScope } from "@/context/tenant-scope-context"
import { useTenantRole } from "@/hooks/use-tenant-role"
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes-guard"
import { getToken, saveSiteChrome, type Site } from "@/lib/api"
import { cn } from "@/lib/utils"
import type { BlockLink, LinkKind, PageRow, PostRow } from "@/editor/block-env"
import {
  addItem,
  canAdd,
  canIndent,
  canOutdent,
  dropAt,
  fromAutoEntries,
  fromNav,
  indent,
  itemForPath,
  linkName,
  listedPreview,
  locate,
  move,
  navErrors,
  navPayload,
  NAV_LIMITS,
  outdent,
  remove,
  rename,
  setAutoAdd,
  setLink,
  toggleHidden,
  totalItems,
  type MenuItem,
  type MenuState,
  type NavError,
  type NavPreviewEntry,
} from "@/editor/site-nav"
import { MAX_SITE_SETTINGS_BYTES, settingsBytes, SETTINGS_TOO_LARGE } from "@/editor/site-chrome"
import { ChromePreview } from "@/components/site-chrome/chrome-preview"
import { useChromePreview, useSiteCss, useSiteSettings } from "@/components/site-chrome/use-site-chrome"
import { LegacyChromeNotice, SettingsSection } from "@/components/site-chrome/settings-ui"

export interface SaveResult {
  ok: boolean
  error?: string
  path?: string
  site?: Site
}

const BUILT_IN: Partial<Record<LinkKind, string>> = { home: "Home page", blog: "Blog", events: "Events", gallery: "Gallery" }

function describeLink(link: BlockLink | null): string {
  if (!link) return "Dropdown heading"
  switch (link.kind) {
    case "page":
      return `Page · /${link.path}/`
    case "post":
      return `Blog post · /posts/${link.path}/`
    case "external":
      return link.url || "Web address"
    default:
      return BUILT_IN[link.kind] ?? link.kind
  }
}

function brokenReason(link: BlockLink | null): string {
  switch (link?.kind) {
    case "page":
      return "Page deleted"
    case "post":
      return "Post not found"
    case "blog":
      return "No blog posts yet"
    case "events":
      return "No events yet"
    case "gallery":
      return "No gallery on this site"
    default:
      return "Not shown"
  }
}

const sameNav = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

// --- one row -------------------------------------------------------------------------------------

interface RowProps {
  item: MenuItem
  depth: 0 | 1
  state: MenuState
  titles: Record<string, string>
  preview: NavPreviewEntry | undefined
  errors: NavError[]
  serverError: string | null
  serverPath?: string
  disabled: boolean
  dragging: string | null
  onChange: (next: MenuState, announce: string, focusId?: string) => void
  onDragStart: (id: string) => void
  onDragEnd: () => void
  onDrop: (parentId: string | null, before: number) => void
  parentId: string | null
  index: number
}

const ERROR_TEXT: Record<string, string> = {
  "must not be empty": "Give this dropdown a name.",
  "required for external links": "Add a label for this link.",
  "required for post links": "Add a label for this link.",
  "invalid path": "Choose a page.",
  "external links must be http(s):// or mailto:": "Use a full web address starting with https:// (or mailto: for email).",
}

function MenuRow(p: RowProps) {
  const { item, depth, state, titles, preview, disabled } = p
  const name = item.label.trim() || preview?.label || linkName(item.link, titles) || "Untitled"
  const group = !!item.children
  const loc = locate(state, item.id)!
  // Distinct names: a dropdown and its first child often share a label.
  const handleName = group ? `${name} dropdown` : loc.parent ? `${name} in the ${loc.parent.label || "untitled"} dropdown` : name
  const broken = !group && preview && !preview.resolved
  const errs = p.errors.filter((e) => e.id === item.id)
  const errorText = [...errs.map((e) => ERROR_TEXT[e.message] ?? e.message), ...(p.serverError ? [p.serverError] : [])]
  const errId = `menu-err-${item.id}`
  // The field the error is about: the web address for `.link.url`, else the label.
  const errPaths = [...errs.map((e) => e.path), ...(p.serverError ? [p.serverPath ?? ""] : [])]
  const urlBad = errPaths.some((x) => x.endsWith(".link.url"))
  const labelBad = errPaths.some((x) => !x.endsWith(".link.url"))
  const [over, setOver] = useState<"before" | "after" | "into" | null>(null)
  const optional = !group && item.link && ["home", "page", "blog", "events", "gallery"].includes(item.link.kind)

  const up = () => p.onChange(move(state, item.id, -1), `${name} moved up, position ${loc.index} of ${loc.list.length}.`, item.id)
  const down = () => p.onChange(move(state, item.id, 1), `${name} moved down, position ${loc.index + 2} of ${loc.list.length}.`, item.id)
  const nest = () => {
    const parent = state.items[loc.index - 1]
    const parentName = parent?.label.trim() || linkName(parent?.link ?? null, titles)
    p.onChange(indent(state, item.id, titles), `${name} moved into the ${parentName} dropdown.`, item.id)
  }
  const unnest = () => p.onChange(outdent(state, item.id), `${name} moved out of the ${loc.parent?.label} dropdown.`, item.id)

  const onHandleKey = (e: KeyboardEvent) => {
    const map: Record<string, (() => void) | null> = {
      ArrowUp: loc.index > 0 ? up : null,
      ArrowDown: loc.index < loc.list.length - 1 ? down : null,
      ArrowRight: canIndent(state, item.id) ? nest : null,
      ArrowLeft: canOutdent(state, item.id) ? unnest : null,
    }
    if (!(e.key in map)) return
    e.preventDefault()
    map[e.key]?.()
  }

  const dragOver = (e: DragEvent) => {
    if (!p.dragging || p.dragging === item.id) return
    e.preventDefault()
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    const y = (e.clientY - r.top) / (r.height || 1)
    const draggedIsGroup = !!locate(state, p.dragging)?.item.children
    // On a dropdown row the middle third drops into it; the top and bottom thirds go before / after.
    const into = group && !draggedIsGroup && y > 1 / 3 && y < 2 / 3
    setOver(into ? "into" : y < 0.5 ? "before" : "after")
  }
  const drop = (e: DragEvent) => {
    e.preventDefault()
    const where = over
    setOver(null)
    if (where === "into") p.onDrop(item.id, item.children!.length)
    else p.onDrop(p.parentId, p.index + (where === "after" ? 1 : 0))
  }

  const iconBtn = "size-8 pointer-coarse:size-11 text-muted-foreground hover:text-foreground"
  // Every link kind can open in a new tab (Python stores and renders new_tab on all of them).
  const newTab = item.link && (
    <label className="flex items-center gap-1.5 text-xs text-muted-foreground pointer-coarse:min-h-11 pointer-coarse:min-w-11">
      <input
        type="checkbox"
        aria-label={`Open ${handleName} in a new tab`}
        checked={!!item.link.new_tab}
        disabled={disabled}
        onChange={(e) => p.onChange(setLink(state, item.id, { ...item.link!, new_tab: e.target.checked || undefined }), "")}
      />
      New tab
    </label>
  )

  return (
    <li
      className={cn("relative", depth === 1 && "ml-6 sm:ml-9")}
      onDragOver={dragOver}
      onDragLeave={() => setOver(null)}
      onDrop={drop}
      data-testid="menu-row"
    >
      {over === "before" && <span aria-hidden className="absolute -top-1 right-0 left-0 h-0.5 rounded bg-primary" />}
      {over === "after" && <span aria-hidden className="absolute right-0 -bottom-1 left-0 h-0.5 rounded bg-primary" />}
      <div
        className={cn(
          // lg+: the 30rem column (JIN-194). With touch-size (44 px) buttons the row can't fit on one line,
          // so the buttons wrap below rather than squeezing the label; with a mouse it stays on one line.
          "flex flex-wrap items-start gap-2 rounded-lg border bg-card p-2 transition-colors sm:flex-nowrap lg:flex-wrap",
          item.hidden && "bg-muted/50",
          broken && "border-warning/60",
          errorText.length > 0 && "border-destructive/60",
          over === "into" && "ring-2 ring-primary/40",
          p.dragging === item.id && "opacity-50",
        )}
      >
        {/* A span, not a <button>: Firefox won't start a drag from a button. */}
        <span
          role="button"
          tabIndex={disabled ? -1 : 0}
          draggable={!disabled}
          aria-disabled={disabled || undefined}
          aria-label={`Reorder ${handleName}`}
          aria-describedby="menu-handle-help"
          onKeyDown={onHandleKey}
          onDragStart={(e) => {
            e.dataTransfer.effectAllowed = "move"
            // A private type: dropping on a text field outside the list inserts nothing.
            e.dataTransfer.setData("application/x-9host-menu-item", item.id)
            const row = (e.currentTarget as HTMLElement).closest("li")
            if (row) e.dataTransfer.setDragImage(row, 16, 16)
            p.onDragStart(item.id)
          }}
          onDragEnd={p.onDragEnd}
          data-menu-handle={item.id}
          className="mt-1 flex size-8 shrink-0 cursor-grab pointer-coarse:mt-0 pointer-coarse:size-11 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring active:cursor-grabbing aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
        >
          <GripVertical className="size-4" />
        </span>

        <div className="min-w-0 flex-1 basis-48 space-y-1.5">
          <div className="flex items-center gap-2">
            {group && <ListTree className="size-4 shrink-0 text-muted-foreground" aria-hidden />}
            <Input
              value={item.label}
              placeholder={optional ? (preview?.label || linkName(item.link, titles)) : group ? "Dropdown name" : "Label"}
              aria-label={`Label for ${handleName}`}
              aria-invalid={labelBad || undefined}
              aria-describedby={labelBad ? errId : undefined}
              maxLength={200}
              disabled={disabled}
              onChange={(e) => p.onChange(rename(state, item.id, e.target.value), "")}
              className="h-8"
            />
          </div>
          {item.link?.kind === "external" ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <Input
                value={item.link.url ?? ""}
                aria-label={`Web address for ${name}`}
                aria-invalid={urlBad || undefined}
                aria-describedby={urlBad ? errId : undefined}
                placeholder="https://example.com"
                disabled={disabled}
                onChange={(e) => p.onChange(setLink(state, item.id, { ...item.link!, url: e.target.value }), "")}
                className="h-8 min-w-0 flex-1 basis-48 font-mono text-xs"
              />
              {newTab}
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
              <p className="flex min-w-0 flex-wrap items-center gap-x-2">
                <span className="truncate">{group ? `Dropdown · ${item.children!.length} of ${NAV_LIMITS.children} items` : describeLink(item.link)}</span>
                {optional && !item.label.trim() && <span>· name follows the page</span>}
              </p>
              {!group && newTab}
            </div>
          )}
          <div className="flex flex-wrap gap-1.5 empty:hidden">
            {item.hidden && (
              <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                <EyeOff className="size-3" aria-hidden /> Hidden
              </span>
            )}
            {broken && (
              <span className="inline-flex items-center gap-1 rounded-full bg-warning/15 px-2 py-0.5 text-[11px] font-medium text-foreground">
                <TriangleAlert className="size-3 text-warning" aria-hidden /> {brokenReason(item.link)} · not shown on your site
              </span>
            )}
          </div>
          {errorText.length > 0 && (
            <p id={errId} className="text-xs font-medium text-destructive">
              {errorText.join(" ")}
            </p>
          )}
        </div>

        <div className="flex shrink-0 items-center pointer-coarse:gap-1">
          <Button type="button" variant="ghost" size="icon" className={iconBtn} disabled={disabled || loc.index === 0} onClick={up} aria-label={`Move ${handleName} up`} title="Move up">
            <ArrowUp />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={iconBtn}
            disabled={disabled || loc.index === loc.list.length - 1}
            onClick={down}
            aria-label={`Move ${handleName} down`}
            title="Move down"
          >
            <ArrowDown />
          </Button>
          {depth === 0 ? (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className={iconBtn}
              disabled={disabled || !canIndent(state, item.id)}
              onClick={nest}
              aria-label={`Put ${name} in a dropdown under the item above`}
              title={group ? "A dropdown can't go inside another dropdown" : "Put in a dropdown under the item above"}
            >
              <CornerDownRight />
            </Button>
          ) : (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className={iconBtn}
              disabled={disabled || !canOutdent(state, item.id)}
              onClick={unnest}
              aria-label={`Move ${name} out of the dropdown`}
              title="Move out of the dropdown"
            >
              <CornerLeftUp />
            </Button>
          )}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={iconBtn}
            disabled={disabled}
            onClick={() => p.onChange(toggleHidden(state, item.id), item.hidden ? `${name} shown.` : `${name} hidden.`, item.id)}
            aria-label={item.hidden ? `Show ${handleName}` : `Hide ${handleName}`}
            aria-pressed={item.hidden}
            title={item.hidden ? "Show in the menu" : "Hide from the menu"}
          >
            {item.hidden ? <EyeOff /> : <Eye />}
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={cn(iconBtn, "hover:text-destructive", broken && "text-destructive")}
            disabled={disabled}
            onClick={() =>
              p.onChange(
                remove(state, item.id),
                `${name} removed${group ? " with its dropdown items" : ""}.`,
                loc.list[loc.index + 1]?.id ?? loc.list[loc.index - 1]?.id ?? loc.parent?.id ?? "add",
              )
            }
            aria-label={`Remove ${handleName}`}
            title={group ? "Remove, with its dropdown items" : "Remove from the menu"}
          >
            <Trash2 />
          </Button>
        </div>
      </div>
    </li>
  )
}

// --- add form ------------------------------------------------------------------------------------

type AddKind = "page" | "home" | "blog" | "events" | "gallery" | "post" | "external" | "group"

function AddItemForm({
  pages,
  posts,
  disabled,
  onAdd,
}: {
  pages: PageRow[]
  posts: PostRow[]
  disabled: boolean
  onAdd: (item: { label?: string; link?: BlockLink; group?: boolean }) => void
}) {
  const [kind, setKind] = useState<AddKind>("page")
  const [path, setPath] = useState("")
  const [label, setLabel] = useState("")
  const [url, setUrl] = useState("https://")
  const choosable = pages.filter((p) => p.path !== "_home")
  const needsLabel = kind === "external" || kind === "post" || kind === "group"
  const ready =
    (kind === "page" || kind === "post" ? !!path : true) && (!needsLabel || !!label.trim()) && (kind !== "external" || url.length > 8)

  const submit = () => {
    if (!ready) return
    if (kind === "group") onAdd({ label, group: true })
    else if (kind === "external") onAdd({ label, link: { kind, url } })
    else if (kind === "page" || kind === "post") onAdd({ label: kind === "post" ? label : "", link: { kind, path } })
    else onAdd({ link: { kind } })
    setLabel("")
    setPath("")
    setUrl("https://")
  }

  return (
    <div className="grid gap-3 rounded-lg border border-dashed bg-muted/30 p-3">
      <div className="grid gap-3 sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)]">
        <div className="grid gap-1.5">
          <Label htmlFor="menu-add-kind">Add</Label>
          <NativeSelect
            id="menu-add-kind"
            data-menu-focus="add"
            value={kind}
            disabled={disabled}
            onChange={(e) => {
              setKind(e.target.value as AddKind)
              setPath("")
            }}
          >
            <option value="page">A page</option>
            <option value="home">Home page</option>
            <option value="blog">Blog</option>
            <option value="events">Events</option>
            <option value="gallery">Gallery</option>
            <option value="post">A blog post</option>
            <option value="external">A web link</option>
            <option value="group">A dropdown heading</option>
          </NativeSelect>
        </div>
        <div className="grid gap-1.5">
          {kind === "page" && (
            <>
              <Label htmlFor="menu-add-page">Page</Label>
              <NativeSelect id="menu-add-page" value={path} disabled={disabled} onChange={(e) => setPath(e.target.value)}>
                <option value="">Choose a page…</option>
                {choosable.map((pg) => (
                  <option key={pg.path} value={pg.path}>
                    {pg.title || pg.path} (/{pg.path}/)
                  </option>
                ))}
              </NativeSelect>
            </>
          )}
          {kind === "post" && (
            <>
              <Label htmlFor="menu-add-post">Post</Label>
              <NativeSelect id="menu-add-post" value={path} disabled={disabled} onChange={(e) => setPath(e.target.value)}>
                <option value="">Choose a post…</option>
                {posts.map((pt) => (
                  <option key={pt.slug} value={pt.slug}>
                    {pt.title || pt.slug}
                  </option>
                ))}
              </NativeSelect>
            </>
          )}
          {kind === "external" && (
            <>
              <Label htmlFor="menu-add-url">Web address</Label>
              <Input id="menu-add-url" value={url} disabled={disabled} onChange={(e) => setUrl(e.target.value)} className="font-mono text-xs" />
            </>
          )}
          {(kind === "home" || kind === "blog" || kind === "events" || kind === "gallery") && (
            <p className="self-end pb-2 text-sm text-muted-foreground">Shown as “{BUILT_IN[kind]?.replace(" page", "")}”. You can rename it after adding.</p>
          )}
        </div>
      </div>
      {needsLabel && (
        <div className="grid gap-1.5">
          <Label htmlFor="menu-add-label">{kind === "group" ? "Dropdown name" : "Label"}</Label>
          <Input id="menu-add-label" value={label} maxLength={200} disabled={disabled} onChange={(e) => setLabel(e.target.value)} />
        </div>
      )}
      <div>
        <Button type="button" variant="outline" size="sm" disabled={disabled || !ready} onClick={submit}>
          <Plus />
          Add to menu
        </Button>
      </div>
    </div>
  )
}

// --- panel ---------------------------------------------------------------------------------------

export function SiteMenuPanel({
  site,
  pages,
  posts,
  cssHref,
  css,
  canEdit,
  onSave,
  backTo,
}: {
  site: Site
  pages: PageRow[]
  posts: PostRow[]
  cssHref: string
  css: string
  canEdit: boolean
  onSave: (body: { nav: object | null }) => Promise<SaveResult>
  backTo: string
}) {
  const stored = site.nav ?? null
  const [baseline, setBaseline] = useState<unknown>(() => (stored ? navPayload(fromNav(stored)) : null))
  const [menu, setMenu] = useState<MenuState | null>(() => (stored ? fromNav(stored) : null))
  const [saving, setSaving] = useState(false)
  const [savedAt, setSavedAt] = useState<number | null>(null)
  const [error, setError] = useState<{ message: string; path: string } | null>(null)
  const [announce, setAnnounce] = useState("")
  const [dragging, setDragging] = useState<string | null>(null)
  const listRef = useRef<HTMLUListElement>(null)

  const payload = menu ? navPayload(menu) : null
  const dirty = !sameNav(payload, baseline)
  const guard = useUnsavedChangesGuard(dirty && !saving)
  const errors = useMemo(() => (menu ? navErrors(menu) : []), [menu])
  // The §7 combined limit (style + header + footer + nav), as the API measures it after this save.
  const tooLarge = settingsBytes({ style: site.style, header: site.header, footer: site.footer, nav: payload ?? undefined }) > MAX_SITE_SETTINGS_BYTES

  // Preview: the edited menu (only while it validates), or the automatic one. The hook keys on the
  // serialized body, so a new object with the same content doesn't refetch.
  const preview = useChromePreview(site.id, errors.length ? null : { nav: payload })
  const entries = preview.data?.nav ?? null
  // Broken / title badges come only from a preview of exactly this menu: an older one is
  // index-aligned with older items.
  const current = preview.dataKey === JSON.stringify({ nav: payload })
  const byItem = useMemo(() => (menu && current ? listedPreview(menu, entries) : new Map()), [menu, entries, current])
  // Auto entries only from the preview of this exact menu: right after "Reset to automatic" the last
  // response still belongs to the old custom menu, and copying it would build the wrong menu.
  const autoEntries = current ? (entries ?? []).filter((e) => e.source === "auto") : []

  const titles = useMemo(() => {
    const t: Record<string, string> = {}
    for (const pg of pages) t[`page:${pg.path}`] = pg.title || pg.path
    for (const pt of posts) t[`post:${pt.slug}`] = pt.title || pt.slug
    return t
  }, [pages, posts])

  const serverItem = error && menu ? itemForPath(menu, error.path) : null

  const change = useCallback((next: MenuState | null, message: string, focusId?: string) => {
    setMenu(next)
    setSavedAt(null)
    setError(null)
    if (message) setAnnounce(message)
    // Keep keyboard focus: the moved / neighbouring item's handle, else a named control.
    if (focusId)
      requestAnimationFrame(() =>
        document.querySelector<HTMLElement>(`[data-menu-handle="${focusId}"], [data-menu-focus="${focusId}"]`)?.focus(),
      )
  }, [])

  const save = async () => {
    if (!dirty || errors.length || tooLarge) return
    setSaving(true)
    setError(null)
    const r = await onSave({ nav: payload }).catch(() => ({ ok: false, error: "Network error" }) as SaveResult)
    setSaving(false)
    if (!r.ok) {
      setError({ message: r.error ?? "Could not save the menu.", path: r.path ?? "" })
      return
    }
    setBaseline(payload)
    setSavedAt(Date.now())
    setAnnounce("Menu saved.")
  }

  const disabled = !canEdit || saving
  const custom = menu !== null

  return (
    <TenantPage className="max-w-[100rem]">
      {guard}
      <TenantPageHeader
        title="Menu"
        description="Choose what your site menu shows and in which order. Group items into dropdowns, rename them, or hide pages you don't want listed."
        actions={
          canEdit && (
            <div className="flex flex-wrap items-center gap-2">
              <p aria-live="polite" className="text-sm text-muted-foreground">
                {saving ? "Saving…" : dirty ? "Unsaved changes" : savedAt ? "Saved. Publish to update the live site." : ""}
              </p>
              {custom && (
                <Button
                  type="button"
                  variant="outline"
                  disabled={disabled}
                  onClick={() => change(null, "Menu reset to automatic. Save to apply.", "customise")}
                >
                  <RotateCcw />
                  Reset to automatic
                </Button>
              )}
              <Button type="button" onClick={() => void save()} disabled={!dirty || saving || errors.length > 0 || tooLarge}>
                {saving ? "Saving…" : "Save menu"}
              </Button>
            </div>
          )
        }
      />
      <p className="sr-only" aria-live="assertive" role="status">
        {announce}
      </p>
      {tooLarge && (
        <Notice tone="danger">
          {`${SETTINGS_TOO_LARGE}: your style, menu, header and footer together are over the limit. Shorten labels or remove items to save.`}
        </Notice>
      )}
      {error && !serverItem && (
        <Notice tone="danger">
          {error.message}
          {error.path ? ` (${error.path})` : ""}
        </Notice>
      )}
      {!site.header && !site.footer && !site.nav && <LegacyChromeNotice />}

      <div className="grid gap-6 lg:grid-cols-[minmax(22rem,30rem)_minmax(0,1fr)] lg:items-start">
        <div className="min-w-0 space-y-7 rounded-xl border bg-card p-4 shadow-card sm:p-6">
          {!custom ? (
            <SettingsSection title="Automatic menu" description="Every page in order, then Blog, Events and Gallery when your site has them. New pages are added for you.">
              <ul aria-label="Automatic menu items" className="divide-y rounded-lg border">
                {!current && <li className="p-3 text-sm text-muted-foreground">Loading your menu…</li>}
                {autoEntries.map((e, i) => (
                  <li key={`${e.href}-${i}`} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                    <span className="truncate font-medium text-foreground">{e.label}</span>
                    <span className="truncate font-mono text-xs text-muted-foreground">{e.href}</span>
                  </li>
                ))}
                {current && autoEntries.length === 0 && (
                  <li className="p-3 text-sm text-muted-foreground">No pages yet. Add pages and they appear here.</li>
                )}
              </ul>
              {canEdit && (
                <Button
                  type="button"
                  variant="outline"
                  data-menu-focus="customise"
                  onClick={() => {
                    if (!current) return
                    const next = fromAutoEntries(autoEntries)
                    change(next, "Menu copied. You can now reorder, rename and group items.", next.items[0]?.id ?? "add")
                  }}
                  // aria-disabled, not disabled: it keeps focus after "Reset to automatic" while loading.
                  aria-disabled={!current || undefined}
                  className="aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
                >
                  <Wand2 />
                  Customise menu
                </Button>
              )}
            </SettingsSection>
          ) : (
            <SettingsSection
              title="Menu items"
              description={`${menu.items.length} of ${NAV_LIMITS.items} top-level items · ${totalItems(menu)} of ${NAV_LIMITS.total} in total`}
            >
              <p id="menu-handle-help" className="text-xs text-muted-foreground">
                Drag the handle to reorder. With the keyboard, focus a handle and use the up and down arrows to move, right
                arrow to put an item in a dropdown, left arrow to take it out.
              </p>
              {menu.items.length === 0 ? (
                <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
                  Your menu is empty{menu.autoAdd ? ", so it shows your pages automatically" : ""}. Add items below.
                </p>
              ) : (
                <ul ref={listRef} aria-label="Menu items" className="space-y-2">
                  {menu.items.map((item, i) => (
                    <MenuItemTree
                      key={item.id}
                      item={item}
                      index={i}
                      state={menu}
                      titles={titles}
                      byItem={byItem}
                      errors={errors}
                      serverItem={serverItem}
                      serverError={error?.message ?? null}
                      serverPath={error?.path}
                      disabled={disabled}
                      dragging={dragging}
                      onChange={change}
                      onDragStart={setDragging}
                      onDragEnd={() => setDragging(null)}
                      onDrop={(parentId, before) => {
                        if (!dragging) return
                        const next = dropAt(menu, dragging, parentId, before)
                        setDragging(null)
                        if (next !== menu) change(next, "Item moved.")
                      }}
                    />
                  ))}
                </ul>
              )}
              {errors.some((e) => e.id === null) && (
                <Notice tone="danger">{errors.filter((e) => e.id === null).map((e) => e.message).join(" ")}</Notice>
              )}
              {canEdit &&
                (canAdd(menu) ? (
                  <AddItemForm pages={pages} posts={posts} disabled={disabled} onAdd={(it) => change(addItem(menu, it), "Item added at the end of the menu.")} />
                ) : (
                  <p className="text-sm text-muted-foreground">The menu is full ({NAV_LIMITS.items} top-level items). Put items in dropdowns to make room.</p>
                ))}
              <div className="flex items-start justify-between gap-4 rounded-lg border p-3">
                <div className="space-y-0.5">
                  <Label htmlFor="menu-auto-add">Add new pages automatically</Label>
                  <p className="text-xs text-muted-foreground">
                    Pages, Blog, Events and Gallery that aren't in your menu are added after your items. Hidden items stay hidden.
                  </p>
                </div>
                <Switch
                  id="menu-auto-add"
                  checked={menu.autoAdd}
                  disabled={disabled}
                  onCheckedChange={(v) => change(setAutoAdd(menu, v), v ? "New pages will be added automatically." : "Only the items listed will show.")}
                />
              </div>
              {menu.autoAdd && autoEntries.length > 0 && (
                <div className="space-y-1.5">
                  <p className="text-xs font-medium text-muted-foreground">Added automatically after your items</p>
                  <ul className="flex flex-wrap gap-1.5">
                    {autoEntries.map((e, i) => (
                      <li key={`${e.href}-${i}`} className="rounded-full border bg-muted/40 px-2.5 py-0.5 text-xs text-foreground">
                        {e.label}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </SettingsSection>
          )}
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <ExternalLink className="size-3.5" aria-hidden />
            Header layout, logo and footer are on the{" "}
            <Link className="underline underline-offset-2 hover:text-foreground pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center" to={backTo.replace(/\/edit$/, "/header-footer")}>
              Header and footer
            </Link>{" "}
            page.
          </p>
        </div>

        <ChromePreview
          cssHref={cssHref}
          css={css}
          headerHtml={preview.data?.header_html ?? ""}
          footerHtml={preview.data?.footer_html ?? ""}
          loading={preview.loading}
          error={errors.length ? "Fix the highlighted items to update the preview." : preview.error?.message}
          // JIN-194: tablet width and the header alone, so the menu reads at about 13 px at 1440. The panel
          // is as tall as the header and open menu, up to these caps; beyond them the preview scrolls.
          defaultDevice="tablet"
          crop="header"
          className={cn(
            "order-first max-h-[18rem] sm:max-h-[26rem] lg:sticky lg:top-20 lg:order-none lg:max-h-[calc(100dvh-8rem)]",
            // Phones: stick below the 56 px app header (not over it); on short screens don't stick at all,
            // or the panel would cover the middle of the screen.
            "max-lg:[@media(min-height:701px)]:sticky max-lg:top-14 max-lg:[@media(min-height:701px)]:z-10",
          )}
        />
      </div>
    </TenantPage>
  )
}

function MenuItemTree(
  props: Omit<RowProps, "depth" | "parentId" | "preview" | "serverError" | "serverPath"> & {
    byItem: Map<string, NavPreviewEntry>
    serverItem: string | null
    serverError: string | null
    serverPath?: string
  },
) {
  const { item, byItem, serverItem, serverError, serverPath, ...rest } = props
  const row = (it: MenuItem, depth: 0 | 1, parentId: string | null, index: number) => (
    <MenuRow
      key={it.id}
      {...rest}
      item={it}
      depth={depth}
      parentId={parentId}
      index={index}
      preview={byItem.get(it.id)}
      serverError={serverItem === it.id ? serverError : null}
      serverPath={serverItem === it.id ? serverPath : undefined}
    />
  )
  if (!item.children) return row(item, 0, null, props.index)
  return (
    <>
      {row(item, 0, null, props.index)}
      {item.children.length > 0 ? (
        <li className="list-none">
          <ul aria-label={`${item.label || "Dropdown"} items`} className="space-y-2">
            {item.children.map((c, j) => row(c, 1, item.id, j))}
          </ul>
        </li>
      ) : (
        <li
          className="ml-6 rounded-lg border border-dashed px-3 py-2 text-xs text-muted-foreground sm:ml-9"
          onDragOver={(e) => props.dragging && !locate(props.state, props.dragging)?.item.children && e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            props.onDrop(item.id, 0)
          }}
        >
          Empty dropdown: drag items here, or use the{" "}
          <CornerDownRight className="inline size-3" aria-label="put in a dropdown" /> button on the item below it.
        </li>
      )}
    </>
  )
}

/** Route: /:tenantSlug/sites/:siteId/menu */
export function SiteMenuPage() {
  const { siteId = "" } = useParams<{ siteId: string }>()
  const { api, basePath } = useTenantScope()
  const { canEdit } = useTenantRole()
  const { data, setSite, loadError, retry } = useSiteSettings(siteId)
  const { cssHref, css } = useSiteCss(data)
  useSiteCrumb(loadError ? null : data === undefined ? undefined : (data?.site ?? null))

  const onSave = useCallback(
    async (body: { nav: object | null }): Promise<SaveResult> => {
      const token = await getToken()
      const r = await saveSiteChrome(api, token, siteId, body)
      if (!r.ok) return { ok: false, error: r.error, path: r.path }
      setSite(r.data.site)
      return { ok: true, site: r.data.site }
    },
    [api, siteId, setSite],
  )

  if (loadError)
    return (
      <TenantPage>
        <EmptyState
          icon={TriangleAlert}
          title="Couldn't load this site"
          description={`${loadError}. Check your connection and try again.`}
          action={
            <Button variant="outline" onClick={retry}>
              <RotateCcw />
              Try again
            </Button>
          }
        />
      </TenantPage>
    )
  if (data === undefined)
    return (
      <TenantPage>
        <LoadingState label="Loading menu…" />
      </TenantPage>
    )
  if (!data)
    return (
      <TenantPage>
        <EmptyState
          icon={FileQuestion}
          title="Site not found"
          description="It may have been deleted, or the link is out of date."
          action={
            <Button asChild variant="outline">
              <Link to={`${basePath}/sites`}>Back to sites</Link>
            </Button>
          }
        />
      </TenantPage>
    )
  return (
    <SiteMenuPanel
      key={data.site.id}
      site={data.site}
      pages={data.pages}
      posts={data.posts}
      cssHref={cssHref}
      css={css}
      canEdit={canEdit}
      onSave={onSave}
      backTo={`${basePath}/sites/${siteId}/edit`}
    />
  )
}

