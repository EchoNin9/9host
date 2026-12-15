/**
 * Pages editor and page manager (T-56 Part 2): the site's pages in order, reorderable by drag or
 * keyboard; the home page badge and "Set as home"; draft/published status; edit, SEO, duplicate
 * and delete. Order and home are site settings (`page_order`, `home_page`); SEO is per page.
 * API: docs/API.md (site PUT, page PUT `seo`).
 */
import { useState, useCallback, useEffect, useId, useRef } from "react"
import { EmptyState, LoadingState, Notice } from "@/components/page"
import { Badge } from "@/components/ui/badge"
import {
  ArrowDown,
  ArrowUp,
  Copy,
  FileText,
  GripVertical,
  Home,
  LayoutTemplate,
  MoreHorizontal,
  Pencil,
  Plus,
  Search,
  Trash2,
} from "lucide-react"
import { Link, useNavigate } from "react-router-dom"
import { SwitchToBlocksButton } from "@/components/switch-editor-button"
import { isBlockEditorEnabled } from "@/lib/feature-flags"
import { HOME_PAGE_PATH, siteLinkTargets } from "@/lib/link-targets"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetFooter,
} from "@/components/ui/sheet"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Label } from "@/components/ui/label"
import { RichTextEditor } from "@/components/ui/rich-text-editor"
import { getToken } from "@/lib/api"
import {
  fetchContentPages,
  fetchSiteResult,
  createContentPage,
  updateContentPage,
  deleteContentPage,
  saveSitePages,
  type ContentPage,
  type Site,
} from "@/lib/api"
import {
  arrangePages,
  effectiveHome,
  hasCustomMenu,
  homePayload,
  moveItem,
  orderPayload,
  publicPath,
} from "@/lib/page-manager"
import { useTenant } from "@/hooks/use-tenant"
import { duplicatePage } from "@/lib/duplicate-page"
import { useDiscardGuard } from "@/hooks/use-unsaved-changes-guard"
import { useTenantScope } from "@/context/tenant-scope-context"
import { PageSeoSheet } from "@/components/content-editors/page-seo-sheet"
import { cn } from "@/lib/utils"

const pageName = (p: ContentPage) => p.title || (p.path === HOME_PAGE_PATH ? "Home page" : p.path)

export function PagesEditor({
  siteId,
  site,
  onSiteChanged,
}: {
  siteId: string
  site?: Site
  onSiteChanged?: () => void
}) {
  const { tenantSlug, tenantBasePath } = useTenant()
  const base = tenantBasePath || `/${tenantSlug}`
  // Block editor (ADR-0003): "Edit visually" when the flag is on and the site uses blocks.
  const blockFlag = isBlockEditorEnabled()
  const visual = blockFlag && site?.editor === "blocks"
  const visualHref = (path: string) => `${base}/sites/${siteId}/pages/${encodeURIComponent(path)}/edit`
  const { api } = useTenantScope()
  // `site` comes from the site list, which has no page_order / home_page / nav: read the site itself.
  const [detail, setDetail] = useState<Site | null>(null)
  const [pages, setPages] = useState<ContentPage[]>([])
  const [loading, setLoading] = useState(true)
  const [sheetOpen, setSheetOpen] = useState(false)
  const [editing, setEditing] = useState<ContentPage | null>(null)
  const [seoTarget, setSeoTarget] = useState<ContentPage | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ContentPage | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [duplicating, setDuplicating] = useState<string | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [announce, setAnnounce] = useState("")
  /** Keyboard reorder: the picked-up row and the order when it was picked up (Escape restores it). */
  const [grabbed, setGrabbed] = useState<{ path: string; before: ContentPage[] } | null>(null)
  const [dragging, setDragging] = useState<{ path: string; before: ContentPage[] } | null>(null)
  const handles = useRef(new Map<string, HTMLButtonElement | null>())
  const helpId = useId()
  const navigate = useNavigate()

  const siteInfo: Site | undefined = detail ? { ...site, ...detail } : site
  const showHomeDoc = visual

  const load = useCallback(async () => {
    if (!tenantSlug || !siteId) return
    setLoading(true)
    try {
      const token = await getToken()
      const [list, siteRes] = await Promise.all([
        fetchContentPages(api, token, siteId),
        fetchSiteResult(api, token, siteId).catch(() => null),
      ])
      const s = siteRes && siteRes.ok ? siteRes.data.site : null
      setDetail(s)
      // `_home` (the block home page doc) is listed only where it can be edited: block sites.
      const shown = showHomeDoc ? list : list.filter((p) => p.path !== HOME_PAGE_PATH)
      setPages(arrangePages(shown, s?.page_order))
    } catch {
      setPages([])
    } finally {
      setLoading(false)
    }
  }, [tenantSlug, siteId, api, showHomeDoc])

  useEffect(() => {
    void load()
  }, [load])

  const homePath = siteInfo ? effectiveHome(siteInfo, pages) : null
  const homePage = pages.find((p) => p.path === homePath)

  const handleCreate = () => {
    setEditing(null)
    setSheetOpen(true)
  }

  const handleEdit = (page: ContentPage) => {
    setEditing(page)
    setSheetOpen(true)
  }

  const handleClose = () => {
    setSheetOpen(false)
    setEditing(null)
    setError(null)
  }

  const handleDelete = async () => {
    if (!deleteTarget || !tenantSlug) return
    const token = await getToken()
    const ok = await deleteContentPage(api, token, siteId, deleteTarget.path)
    if (!ok) {
      setListError(`Could not delete "${pageName(deleteTarget)}".`)
      return false
    }
    setAnnounce(`${pageName(deleteTarget)} deleted.`)
    setDeleteTarget(null)
    void load()
    return true
  }

  /** Draft copy at a free path, then open it (visual editor, or the edit sheet). */
  const handleDuplicate = async (page: ContentPage) => {
    setDuplicating(page.path)
    setListError(null)
    try {
      // `_home` may be hidden from the list but its path is still taken.
      const r = await duplicatePage(api, siteId, page.path, [HOME_PAGE_PATH, ...pages.map((p) => p.path)])
      if (!r.ok) {
        setListError(`Could not duplicate "${pageName(page)}": ${r.error}`)
        return
      }
      if (visual) {
        navigate(visualHref(r.page.path))
        return
      }
      await load()
      handleEdit(r.page)
    } finally {
      setDuplicating(null)
    }
  }

  /** PUT the order shown; on failure put the previous order back. */
  const saveOrder = async (next: ContentPage[], previous: ContentPage[]) => {
    if (next.map((p) => p.path).join("\n") === previous.map((p) => p.path).join("\n")) return
    setBusy(true)
    setListError(null)
    try {
      const r = await saveSitePages(api, siteId, orderPayload(next))
      if (r.ok) {
        setDetail(r.data.site)
        setAnnounce("Page order saved.")
      } else {
        setPages(previous)
        setListError(`Could not save the page order: ${r.error}`)
        setAnnounce("Page order not saved.")
      }
    } finally {
      setBusy(false)
    }
  }

  const moveBy = (path: string, delta: number, commit: boolean) => {
    const from = pages.findIndex((p) => p.path === path)
    const next = moveItem(pages, from, from + delta)
    if (next === pages) return
    setPages(next)
    setAnnounce(`${pageName(pages[from])}, position ${from + delta + 1} of ${pages.length}.`)
    if (commit) void saveOrder(next, pages)
    requestAnimationFrame(() => handles.current.get(path)?.focus())
  }

  const handleKey = (e: React.KeyboardEvent, page: ContentPage) => {
    if (e.key === " " || e.key === "Enter") {
      e.preventDefault()
      if (grabbed) {
        const before = grabbed.before
        setGrabbed(null)
        setAnnounce(`${pageName(page)} dropped.`)
        void saveOrder(pages, before)
      } else {
        setGrabbed({ path: page.path, before: pages })
        setAnnounce(
          `${pageName(page)} picked up, position ${pages.indexOf(page) + 1} of ${pages.length}. ` +
            "Use the arrow keys to move, Space to drop, Escape to cancel."
        )
      }
    } else if (grabbed && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault()
      moveBy(page.path, e.key === "ArrowUp" ? -1 : 1, false)
    } else if (grabbed && e.key === "Escape") {
      e.preventDefault()
      setPages(grabbed.before)
      setGrabbed(null)
      setAnnounce("Reorder cancelled.")
    }
  }

  const handleSetHome = async (page: ContentPage) => {
    setBusy(true)
    setListError(null)
    try {
      const r = await saveSitePages(api, siteId, homePayload(page.path))
      if (r.ok) {
        setAnnounce(`${pageName(page)} is now the home page.`)
        await load() // a demoted `_home` gets its own address
      } else {
        setListError(`Could not set the home page: ${r.error}`)
      }
    } finally {
      setBusy(false)
    }
  }

  const handleUseListAsHome = async () => {
    setBusy(true)
    try {
      const r = await saveSitePages(api, siteId, homePayload(null))
      if (r.ok) await load()
      else setListError(`Could not change the home page: ${r.error}`)
    } finally {
      setBusy(false)
    }
  }

  const urlLabel = (page: ContentPage) => {
    const own = publicPath(page)
    if (page.path === homePath) return own && page.path !== HOME_PAGE_PATH ? `/ · also /${own}/` : "/"
    return own ? `/${own}/` : "gets its own address when another page is home"
  }

  if (!tenantSlug) return null

  const customMenu = hasCustomMenu(siteInfo)
  const canReorder = pages.length > 1

  return (
    <>
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 space-y-0 pb-2">
          <div>
            <CardTitle>Pages</CardTitle>
            <CardDescription>
              {customMenu
                ? "Your pages, their home page and how they show in search."
                : "Drag to reorder: this order is your site’s menu."}
            </CardDescription>
          </div>
          <div className="flex flex-wrap gap-2">
            {blockFlag && site && !visual && (
              <SwitchToBlocksButton siteId={siteId} onSwitched={() => onSiteChanged?.()} size="sm" />
            )}
            <Button size="sm" variant="outline" onClick={handleCreate}>
              <Plus className="mr-2 size-4" />
              Add page
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          {customMenu && (
            <Notice
              tone="info"
              action={
                <Button asChild variant="outline" size="sm">
                  <Link to={`${base}/sites/${siteId}/menu`}>Edit menu</Link>
                </Button>
              }
            >
              Your site has a custom menu, so the order here doesn’t change it. It still sets the order of
              new menu items, the page list and the sitemap.
            </Notice>
          )}
          {homePage && homePage.path !== HOME_PAGE_PATH && homePage.status?.toUpperCase() !== "PUBLISHED" && (
            <Notice tone="warning">
              &ldquo;{pageName(homePage)}&rdquo; is set as home but is a draft. Visitors keep seeing the
              previous home page until you publish it.
            </Notice>
          )}
          {!homePath && siteInfo?.home_page == null && !showHomeDoc && pages.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Your home page lists these pages. Use <span className="font-medium">Set as home</span> to show one
              of them at / instead.
            </p>
          )}
          {listError && <Notice tone="danger">{listError}</Notice>}
          <p id={helpId} className="sr-only">
            Press Space or Enter on a drag handle to pick a page up, the arrow keys to move it, Space to drop
            it and Escape to cancel.
          </p>
          <div aria-live="polite" className="sr-only">
            {announce}
          </div>
          {showHomeDoc && !loading && !pages.some((p) => p.path === HOME_PAGE_PATH) && (
            <div className="flex items-center justify-between gap-3 rounded-md border border-dashed bg-card px-3 py-2.5">
              <div className="flex items-center gap-2">
                <Home className="size-4 text-muted-foreground" aria-hidden />
                <div>
                  <p className="font-medium">Home page</p>
                  <p className="text-xs text-muted-foreground">/ · the first page visitors see</p>
                </div>
              </div>
              <Button asChild variant="outline" size="sm">
                <Link to={visualHref(HOME_PAGE_PATH)}>
                  <LayoutTemplate className="size-4" />
                  Edit visually
                </Link>
              </Button>
            </div>
          )}
          {loading ? (
            <LoadingState rows={3} />
          ) : pages.length === 0 ? (
            <EmptyState icon={FileText} title="No pages yet" description="Add your first page." />
          ) : (
            <ul className="space-y-2" aria-label="Pages in order">
              {pages.map((page, index) => {
                const isHome = page.path === homePath
                const isHomeDoc = page.path === HOME_PAGE_PATH
                const published = page.status?.toUpperCase() === "PUBLISHED"
                const name = pageName(page)
                const lifted = grabbed?.path === page.path || dragging?.path === page.path
                return (
                  <li
                    key={page.path}
                    data-testid={`page-row-${page.path}`}
                    onDragOver={(e) => {
                      if (!dragging || dragging.path === page.path) return
                      e.preventDefault()
                      const from = pages.findIndex((p) => p.path === dragging.path)
                      setPages(moveItem(pages, from, index))
                    }}
                    onDrop={(e) => e.preventDefault()}
                    className={cn(
                      "flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md border bg-card px-2 py-2.5 transition-[background-color,box-shadow] sm:flex-nowrap",
                      lifted ? "bg-accent shadow-md ring-2 ring-ring/40" : "hover:bg-accent/40"
                    )}
                  >
                    <button
                      type="button"
                      ref={(el) => {
                        handles.current.set(page.path, el)
                      }}
                      draggable={canReorder && !busy}
                      disabled={!canReorder || busy}
                      onDragStart={(e) => {
                        e.dataTransfer.effectAllowed = "move"
                        e.dataTransfer.setData("text/plain", page.path)
                        // Drag the whole row, not just the handle.
                        const row = e.currentTarget.closest("li")
                        if (row) e.dataTransfer.setDragImage?.(row, 20, 20)
                        setDragging({ path: page.path, before: pages })
                      }}
                      onDragEnd={() => {
                        if (dragging) void saveOrder(pages, dragging.before)
                        setDragging(null)
                      }}
                      onKeyDown={(e) => handleKey(e, page)}
                      onBlur={(e) => {
                        // Re-ordering the row also blurs it (relatedTarget null); only a real move away drops.
                        if (e.relatedTarget && grabbed?.path === page.path && !busy) {
                          // Leaving the handle keeps where the page is now.
                          const before = grabbed.before
                          setGrabbed(null)
                          void saveOrder(pages, before)
                        }
                      }}
                      aria-label={`Reorder ${name}`}
                      aria-describedby={helpId}
                      aria-pressed={grabbed?.path === page.path}
                      className="flex size-8 shrink-0 cursor-grab touch-none pointer-coarse:size-11 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none active:cursor-grabbing disabled:cursor-default disabled:opacity-40"
                    >
                      <GripVertical className="size-4" aria-hidden />
                    </button>

                    <div className="min-w-0 flex-1 basis-[calc(100%-3rem)] sm:basis-auto">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <p className="truncate font-medium">{name}</p>
                        {isHome && (
                          <Badge tone="brand">
                            <Home aria-hidden />
                            Home
                          </Badge>
                        )}
                        <Badge tone={published ? "success" : "neutral"} dot>
                          {published ? "Published" : "Draft"}
                        </Badge>
                        {page.seo?.noindex && <Badge tone="neutral">Hidden from search</Badge>}
                      </div>
                      <p className="truncate text-xs text-muted-foreground">
                        {urlLabel(page)}
                        {page.published_at && ` · ${new Date(page.published_at).toLocaleDateString()}`}
                      </p>
                    </div>

                    <div className="ml-auto flex shrink-0 items-center gap-1 pointer-coarse:gap-2.5">
                      {visual ? (
                        <Button asChild variant="outline" size="sm">
                          <Link to={visualHref(page.path)} aria-label={`Edit ${name}`}>
                            <LayoutTemplate className="size-4" />
                            Edit
                          </Link>
                        </Button>
                      ) : (
                        // Block sites edit in the visual editor; the rich-text sheet would not update the doc.
                        <Button variant="outline" size="sm" onClick={() => handleEdit(page)} aria-label={`Edit ${name}`}>
                          <Pencil className="size-4" />
                          Edit
                        </Button>
                      )}
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => setSeoTarget(page)}
                        aria-label={`Search and social for ${name}`}
                        title="Search & social"
                      >
                        <Search className="size-4" />
                      </Button>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="icon" aria-label={`More actions for ${name}`} disabled={busy}>
                            <MoreHorizontal className="size-4" />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="min-w-44">
                          <DropdownMenuItem disabled={isHome} onSelect={() => void handleSetHome(page)}>
                            <Home className="size-4" />
                            Set as home
                          </DropdownMenuItem>
                          <DropdownMenuItem disabled={index === 0} onSelect={() => moveBy(page.path, -1, true)}>
                            <ArrowUp className="size-4" />
                            Move up
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            disabled={index === pages.length - 1}
                            onSelect={() => moveBy(page.path, 1, true)}
                          >
                            <ArrowDown className="size-4" />
                            Move down
                          </DropdownMenuItem>
                          {!isHomeDoc && (
                            <>
                              <DropdownMenuItem
                                disabled={duplicating !== null}
                                onSelect={() => void handleDuplicate(page)}
                              >
                                <Copy className="size-4" />
                                Duplicate as draft
                              </DropdownMenuItem>
                              <DropdownMenuSeparator />
                              <DropdownMenuItem variant="destructive" onSelect={() => setDeleteTarget(page)}>
                                <Trash2 className="size-4" />
                                Delete
                              </DropdownMenuItem>
                            </>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
          {!showHomeDoc && homePath && (
            <Button variant="link" size="sm" className="h-auto px-0" disabled={busy} onClick={() => void handleUseListAsHome()}>
              Show the page list at / instead
            </Button>
          )}
        </CardContent>
      </Card>

      <PageFormSheet
        open={sheetOpen}
        onOpenChange={(open) => !open && handleClose()}
        siteId={siteId}
        page={editing}
        linkTargets={siteLinkTargets(pages.filter((p) => p.path !== HOME_PAGE_PATH))}
        onSaved={() => {
          void load()
          handleClose()
        }}
        saving={saving}
        setSaving={setSaving}
        error={error}
        setError={setError}
      />

      <PageSeoSheet
        open={!!seoTarget}
        onOpenChange={(open) => !open && setSeoTarget(null)}
        siteId={siteId}
        site={{ name: siteInfo?.name, slug: siteInfo?.slug }}
        page={seoTarget}
        isHome={!!seoTarget && seoTarget.path === homePath}
        onSaved={(saved) => {
          setPages((list) => list.map((p) => (p.path === saved.path ? { ...p, ...saved, seo: saved.seo } : p)))
          setAnnounce("Search and social settings saved.")
        }}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
        title="Delete page?"
        description={
          <>
            This permanently deletes &ldquo;{deleteTarget ? pageName(deleteTarget) : ""}&rdquo;
            {deleteTarget?.path === homePath ? ". It is your home page, so / goes back to the default." : "."}
          </>
        }
        onConfirm={handleDelete}
      />
    </>
  )
}

function PageFormSheet({
  open,
  onOpenChange,
  siteId,
  page,
  onSaved,
  saving,
  setSaving,
  error,
  setError,
  linkTargets,
}: {
  linkTargets: ReturnType<typeof siteLinkTargets>
  open: boolean
  onOpenChange: (open: boolean) => void
  siteId: string
  page: ContentPage | null
  onSaved: () => void
  saving: boolean
  setSaving: (v: boolean) => void
  error: string | null
  setError: (v: string | null) => void
}) {
  const { tenantSlug } = useTenant()
  const { api } = useTenantScope()
  const [path, setPath] = useState("")
  const [title, setTitle] = useState("")
  const [body, setBody] = useState("")
  const [status, setStatus] = useState<"DRAFT" | "PUBLISHED">("DRAFT")
  const initialValues = useRef({ path: "", title: "", body: "", status: "DRAFT" })
  const isDirty = path !== initialValues.current.path ||
    title !== initialValues.current.title ||
    body !== initialValues.current.body ||
    status !== initialValues.current.status

  useEffect(() => {
    if (open) {
      const p = page?.path ?? ""
      const t = page?.title ?? ""
      const b = page?.body ?? ""
      const s = (page?.status?.toUpperCase() as "DRAFT" | "PUBLISHED") || "DRAFT"
      setPath(p)
      setTitle(t)
      setBody(b)
      setStatus(s)
      initialValues.current = { path: p, title: t, body: b, status: s }
      setError(null)
    }
  }, [open, page, setError])

  // Closing the sheet or leaving the page with edits asks first (T-58: ConfirmDialog, not confirm()).
  const closeSheet = useCallback(() => onOpenChange(false), [onOpenChange])
  const { requestClose, dialog: discardDialog } = useDiscardGuard(open && isDirty, closeSheet)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!tenantSlug) return
    const trimmedPath = path.trim().toLowerCase().replace(/[^a-z0-9-]/g, "")
    if (!trimmedPath) {
      setError("Path is required (e.g. about, contact)")
      return
    }
    setSaving(true)
    setError(null)
    try {
      const token = await getToken()
      if (page) {
        const updated = await updateContentPage(
          api,
          token,
          siteId,
          page.path,
          { title: title.trim(), body, status }
        )
        if (updated) onSaved()
        else setError("Failed to update page")
      } else {
        const created = await createContentPage(
          api,
          token,
          siteId,
          { path: trimmedPath, title: title.trim(), body, status }
        )
        if (created) onSaved()
        else setError("Failed to create page")
      }
    } catch {
      setError("Request failed")
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
    {discardDialog}
    <Sheet open={open} onOpenChange={(v) => (v ? onOpenChange(true) : requestClose())}>
      <SheetContent aria-describedby={undefined} className="sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            {page ? "Edit page" : "Add page"}
            {isDirty && (
              <Badge tone="warning">Unsaved</Badge>
            )}
          </SheetTitle>
        </SheetHeader>
        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <Label htmlFor="path">Path</Label>
            <Input
              id="path"
              value={path}
              onChange={(e) => setPath(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ""))}
              placeholder="about"
              disabled={!!page}
            />
            <p className="mt-1 text-xs text-muted-foreground">
              URL path for this page (e.g. &quot;about&quot; → /about/)
            </p>
          </div>
          <div>
            <Label htmlFor="title">Title</Label>
            <Input
              id="title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="About Us"
            />
          </div>
          <div>
            <Label>Body</Label>
            <RichTextEditor
              value={body}
              onChange={setBody}
              placeholder="Page content…"
              siteId={siteId}
              linkTargets={linkTargets}
            />
          </div>
          <div>
            <Label>Status</Label>
            <div className="flex gap-4 pt-2">
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  checked={status === "DRAFT"}
                  onChange={() => setStatus("DRAFT")}
                />
                Draft
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  checked={status === "PUBLISHED"}
                  onChange={() => setStatus("PUBLISHED")}
                />
                Published
              </label>
            </div>
          </div>
          {error && <Notice tone="danger">{error}</Notice>}
          <SheetFooter>
            <Button type="button" variant="outline" onClick={requestClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={saving}>
              {saving ? "Saving…" : page ? "Save" : "Create"}
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
    </>
  )
}
