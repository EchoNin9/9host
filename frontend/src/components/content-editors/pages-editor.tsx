/**
 * Pages editor — CRUD for static pages (home, about, contact, etc.).
 * Modeled after PostsEditor (Task 2.91).
 */
import { useState, useCallback, useEffect, useRef } from "react"
import { EmptyState, LoadingState, Notice } from "@/components/page"
import { Badge } from "@/components/ui/badge"
import { Plus, Pencil, Trash2, FileText, Home, LayoutTemplate, Copy } from "lucide-react"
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
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Label } from "@/components/ui/label"
import { RichTextEditor } from "@/components/ui/rich-text-editor"
import { getToken } from "@/lib/api"
import {
  fetchContentPages,
  createContentPage,
  updateContentPage,
  deleteContentPage,
  type ContentPage,
  type Site,
} from "@/lib/api"
import { useTenant } from "@/hooks/use-tenant"
import { duplicatePage } from "@/lib/duplicate-page"
import { useDiscardGuard } from "@/hooks/use-unsaved-changes-guard"
import { useTenantScope } from "@/context/tenant-scope-context"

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
  // Block editor (ADR-0003): "Edit visually" when the flag is on and the site uses blocks.
  const blockFlag = isBlockEditorEnabled()
  const visual = blockFlag && site?.editor === "blocks"
  const visualHref = (path: string) =>
    `${tenantBasePath || `/${tenantSlug}`}/sites/${siteId}/pages/${encodeURIComponent(path)}/edit`
  const { api } = useTenantScope()
  const [pages, setPages] = useState<ContentPage[]>([])
  const [loading, setLoading] = useState(true)
  const [sheetOpen, setSheetOpen] = useState(false)
  const [editing, setEditing] = useState<ContentPage | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ContentPage | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [duplicating, setDuplicating] = useState<string | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const navigate = useNavigate()

  const load = useCallback(async () => {
    if (!tenantSlug || !siteId) return
    setLoading(true)
    try {
      const token = await getToken()
      const list = await fetchContentPages(api, token, siteId)
      // `_home` (block home page doc) is edited from the pinned Home row, never as a regular page.
      setPages(list.filter((p) => p.path !== HOME_PAGE_PATH))
    } catch {
      setPages([])
    } finally {
      setLoading(false)
    }
  }, [tenantSlug, siteId])

  useEffect(() => {
    void load()
  }, [load])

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
    if (ok) {
      void load()
      setDeleteTarget(null)
    }
  }

  /** Draft copy at a free path, then open it (visual editor, or the edit sheet). */
  const handleDuplicate = async (page: ContentPage) => {
    setDuplicating(page.path)
    setListError(null)
    try {
      // `_home` is hidden from the list but its path is still taken.
      const r = await duplicatePage(api, siteId, page.path, [HOME_PAGE_PATH, ...pages.map((p) => p.path)])
      if (!r.ok) {
        setListError(`Could not duplicate "${page.title || page.path}": ${r.error}`)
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

  if (!tenantSlug) return null

  return (
    <>
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
          <div>
            <CardTitle>Pages</CardTitle>
            <CardDescription>Static pages like About, Contact, Services, etc.</CardDescription>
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
        <CardContent>
          {visual && (
            <div className="mb-2 flex items-center justify-between gap-3 rounded-md border border-dashed bg-card px-3 py-2.5">
              <div className="flex items-center gap-2">
                <Home className="size-4 text-muted-foreground" />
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
          {listError && <Notice tone="danger" className="mb-2">{listError}</Notice>}
          {loading ? (
            <LoadingState rows={2} />
          ) : pages.length === 0 ? (
            <EmptyState icon={FileText} title="No pages yet" description="Add your first page." />
          ) : (
            <ul className="space-y-2">
              {pages.map((page) => (
                <li
                  key={page.path}
                  className="flex items-center justify-between gap-3 rounded-md border bg-card px-3 py-2.5 transition-colors hover:bg-accent/40"
                >
                  <div className="min-w-0">
                    <p className="truncate font-medium">{page.title || "(Untitled)"}</p>
                    <p className="text-xs text-muted-foreground">
                      /{page.path} · {page.status}
                      {page.published_at && ` · ${new Date(page.published_at).toLocaleDateString()}`}
                    </p>
                  </div>
                  <div className="flex shrink-0 gap-2">
                    {visual && (
                      <Button asChild variant="outline" size="sm">
                        <Link to={visualHref(page.path)}>
                          <LayoutTemplate className="size-4" />
                          Edit visually
                        </Link>
                      </Button>
                    )}
                    {/* Block sites edit in the visual editor; the rich-text sheet would not update the doc. */}
                    {!visual && (
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => handleEdit(page)}
                        aria-label="Edit"
                      >
                        <Pencil className="size-4" />
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => void handleDuplicate(page)}
                      disabled={duplicating !== null}
                      aria-label={`Duplicate ${page.title || page.path}`}
                      title="Duplicate as a draft"
                    >
                      <Copy className={duplicating === page.path ? "size-4 animate-pulse" : "size-4"} />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setDeleteTarget(page)}
                      aria-label="Delete"
                    >
                      <Trash2 className="size-4 text-destructive" />
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <PageFormSheet
        open={sheetOpen}
        onOpenChange={(open) => !open && handleClose()}
        siteId={siteId}
        page={editing}
        linkTargets={siteLinkTargets(pages)}
        onSaved={() => {
          void load()
          handleClose()
        }}
        saving={saving}
        setSaving={setSaving}
        error={error}
        setError={setError}
      />

      <AlertDialog open={!!deleteTarget} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <AlertDialogContent aria-describedby={undefined}>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete page?</AlertDialogTitle>
            <AlertDialogDescription>
              This will permanently delete &quot;{deleteTarget?.title || deleteTarget?.path}&quot;.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={handleDelete} className="bg-destructive text-destructive-foreground hover:bg-destructive/90">
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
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
