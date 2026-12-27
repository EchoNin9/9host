/**
 * Per-page SEO panel (T-56 Part 2). Edits `page.seo` ({title, description, image: {media_id}, noindex})
 * with live character counts, a social image from the media picker, and previews of the search
 * result and social card. Only a change is sent: an untouched (or empty) panel sends nothing, and
 * clearing every field removes the stored SEO (docs/API.md, page PUT `seo`).
 */
import { useCallback, useEffect, useId, useMemo, useState } from "react"
import { EyeOff, ImageIcon, Search, Share2, X } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Notice } from "@/components/page"
import { MediaPicker } from "@/components/content-editors/media-picker"
import { fetchMediaPresignedUrl, getToken, savePageSeo, type ContentPage } from "@/lib/api"
import {
  SEO_DESCRIPTION_MAX,
  SEO_TITLE_MAX,
  seoCount,
  seoFormFrom,
  seoPayload,
  seoTitle,
  serpPreview,
  socialPreview,
  type SeoForm,
} from "@/lib/page-manager"
import { useDiscardGuard } from "@/hooks/use-unsaved-changes-guard"
import { useTenantScope } from "@/context/tenant-scope-context"
import { cn } from "@/lib/utils"

export function PageSeoSheet({
  open,
  onOpenChange,
  siteId,
  site,
  page,
  isHome,
  onSaved,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  siteId: string
  site: { name?: string; slug?: string }
  page: ContentPage | null
  isHome: boolean
  onSaved: (page: ContentPage) => void
}) {
  const { api } = useTenantScope()
  const [form, setForm] = useState<SeoForm>(() => seoFormFrom(page?.seo))
  const [imageUrl, setImageUrl] = useState<string | null>(null)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ids = { title: useId(), description: useId(), noindex: useId() }

  useEffect(() => {
    if (!open) return
    setForm(seoFormFrom(page?.seo))
    setImageUrl(null)
    setError(null)
  }, [open, page])

  // Thumbnail for a stored image (the picker hands back the URL for a new one).
  const storedImage = open ? page?.seo?.image?.media_id : undefined
  useEffect(() => {
    if (!storedImage) return
    let live = true
    void (async () => {
      const url = await fetchMediaPresignedUrl(api, await getToken(), siteId, storedImage)
      if (live && url) setImageUrl((cur) => cur ?? url)
    })()
    return () => {
      live = false
    }
  }, [api, siteId, storedImage])

  const payload = useMemo(() => seoPayload(form, page?.seo), [form, page])
  const dirty = payload !== undefined
  const titleCount = seoCount(form.title, SEO_TITLE_MAX)
  const descCount = seoCount(form.description, SEO_DESCRIPTION_MAX)
  const invalid = titleCount.over || descCount.over

  const close = useCallback(() => onOpenChange(false), [onOpenChange])
  const { requestClose, dialog } = useDiscardGuard(open && dirty, close)

  if (!page) return null
  const pageLike = { path: page.path, title: page.title, public_path: page.public_path }
  const serp = serpPreview(form, pageLike, site, isHome)
  const card = socialPreview(form, pageLike, site)
  const set = (patch: Partial<SeoForm>) => setForm((f) => ({ ...f, ...patch }))

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (invalid || payload === undefined) return
    setSaving(true)
    setError(null)
    try {
      const r = await savePageSeo(api, siteId, page.path, payload)
      if (r.ok) {
        onSaved(r.data.page)
        close()
      } else {
        setError(r.path ? `${r.error} (${r.path})` : r.error)
      }
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      {dialog}
      <Sheet open={open} onOpenChange={(v) => (v ? onOpenChange(true) : requestClose())}>
        <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
          <SheetHeader>
            <SheetTitle className="flex items-center gap-2">
              Search &amp; social
              {dirty && <Badge tone="warning">Unsaved</Badge>}
            </SheetTitle>
            <SheetDescription>
              How &ldquo;{page.title || page.path}&rdquo; looks in search results and when it is shared.
            </SheetDescription>
          </SheetHeader>

          <form onSubmit={handleSave} className="mt-6 space-y-6 pb-4">
            <div className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-3">
                <Label htmlFor={ids.title}>Search title</Label>
                <Counter id={`${ids.title}-count`} {...titleCount} />
              </div>
              <Input
                id={ids.title}
                value={form.title}
                onChange={(e) => set({ title: e.target.value })}
                placeholder={seoTitle("", pageLike, site)}
                aria-describedby={`${ids.title}-count ${ids.title}-help`}
                aria-invalid={titleCount.over || undefined}
              />
              <p id={`${ids.title}-help`} className="text-xs text-muted-foreground">
                Leave empty to use the page title and site name.
              </p>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-3">
                <Label htmlFor={ids.description}>Description</Label>
                <Counter id={`${ids.description}-count`} {...descCount} />
              </div>
              <Textarea
                id={ids.description}
                value={form.description}
                onChange={(e) => set({ description: e.target.value })}
                rows={3}
                placeholder="One or two sentences about this page."
                aria-describedby={`${ids.description}-count`}
                aria-invalid={descCount.over || undefined}
              />
            </div>

            <div className="space-y-1.5">
              <Label id={`${ids.title}-image`}>Social image</Label>
              <div className="flex items-center gap-3" role="group" aria-labelledby={`${ids.title}-image`}>
                <div className="flex aspect-[1.91/1] w-32 shrink-0 items-center justify-center overflow-hidden rounded-md border bg-muted">
                  {form.imageId && imageUrl ? (
                    <img src={imageUrl} alt="" className="size-full object-cover" />
                  ) : (
                    <ImageIcon className="size-5 text-muted-foreground" aria-hidden />
                  )}
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button type="button" variant="outline" size="sm" onClick={() => setPickerOpen(true)}>
                    {form.imageId ? "Change image" : "Choose image"}
                  </Button>
                  {form.imageId && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        set({ imageId: null })
                        setImageUrl(null)
                      }}
                    >
                      <X className="size-4" aria-hidden />
                      Remove
                    </Button>
                  )}
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                Shown when the page is shared. Without one, the site logo is used if there is one.
              </p>
            </div>

            <div className="flex items-start justify-between gap-4 rounded-lg border p-3">
              <div className="space-y-0.5">
                <Label htmlFor={ids.noindex} className="flex items-center gap-1.5">
                  <EyeOff className="size-4 text-muted-foreground" aria-hidden />
                  Hide from search engines
                </Label>
                <p id={`${ids.noindex}-help`} className="text-xs text-muted-foreground">
                  Adds a no-index tag and leaves the page out of the sitemap. Visitors with the link can still
                  open it.
                </p>
              </div>
              <Switch
                id={ids.noindex}
                checked={form.noindex}
                onCheckedChange={(v) => set({ noindex: v })}
                aria-describedby={`${ids.noindex}-help`}
              />
            </div>

            <section aria-labelledby={`${ids.title}-serp`} className="space-y-2">
              <h3 id={`${ids.title}-serp`} className="flex items-center gap-1.5 text-sm font-medium">
                <Search className="size-4 text-muted-foreground" aria-hidden />
                Search result preview
              </h3>
              <div data-testid="serp-preview" className="rounded-lg border bg-card p-4">
                {form.noindex ? (
                  <p className="text-sm text-muted-foreground">This page is hidden from search results.</p>
                ) : (
                  <>
                    <p className="truncate text-xs text-muted-foreground">{serp.url}</p>
                    <p className="mt-0.5 text-lg leading-snug [overflow-wrap:anywhere] text-info">{serp.title}</p>
                    <p className={cn("mt-1 text-sm leading-relaxed [overflow-wrap:anywhere]", serp.description ? "text-foreground/80" : "italic text-muted-foreground")}>
                      {serp.description || "No description: search engines pick some text from the page."}
                    </p>
                  </>
                )}
              </div>
            </section>

            <section aria-labelledby={`${ids.title}-card`} className="space-y-2">
              <h3 id={`${ids.title}-card`} className="flex items-center gap-1.5 text-sm font-medium">
                <Share2 className="size-4 text-muted-foreground" aria-hidden />
                Social card preview
              </h3>
              <div data-testid="social-preview" className="max-w-sm overflow-hidden rounded-lg border bg-card">
                <div className="flex aspect-[1.91/1] items-center justify-center bg-muted">
                  {form.imageId && imageUrl ? (
                    <img src={imageUrl} alt="" className="size-full object-cover" />
                  ) : (
                    <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <ImageIcon className="size-4" aria-hidden />
                      Site logo or no image
                    </span>
                  )}
                </div>
                <div className="space-y-0.5 border-t bg-muted/40 px-3 py-2.5 [overflow-wrap:anywhere]">
                  <p className="text-xs tracking-wide text-muted-foreground uppercase">{card.host}</p>
                  <p className="font-medium leading-snug">{card.title}</p>
                  {card.description && <p className="text-sm text-muted-foreground">{card.description}</p>}
                </div>
              </div>
            </section>

            {error && <Notice tone="danger">{error}</Notice>}

            <SheetFooter>
              <Button type="button" variant="outline" onClick={requestClose}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving || !dirty || invalid}>
                {saving ? "Saving…" : "Save"}
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>
      <MediaPicker
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        siteId={siteId}
        title="Choose social image"
        confirmLabel="Use image"
        onSelect={() => {}}
        onSelectMedia={(m) => {
          set({ imageId: m.id })
          setImageUrl(m.previewUrl ?? m.url)
        }}
      />
    </>
  )
}

function Counter({ id, length, max, over }: { id: string; length: number; max: number; over: boolean }) {
  return (
    <span
      id={id}
      aria-live="polite"
      className={cn("text-xs tabular-nums", over ? "font-medium text-danger" : "text-muted-foreground")}
    >
      {length} / {max}
      <span className="sr-only"> characters</span>
      {over && <span>, {length - max} too many</span>}
    </span>
  )
}
