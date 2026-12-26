/**
 * Full-page block editor (ADR-0003, T-31d): /:tenantSlug/sites/:siteId/pages/:pagePath/edit.
 * Lazy-loaded (Puck stays out of the entry chunk) and routed only when
 * VITE_ENABLE_BLOCK_EDITOR === "true"; usable only when site.editor === "blocks".
 * The canvas iframe loads the site template's real CSS; each save sends the block doc.
 * Preview (T-31e, ADR-0003 §6) saves if dirty, then draft-publish + draft-token, opening a new tab.
 * The reserved `_home` path edits the home page doc (404 -> starter doc, created on save).
 * Autosave (T-55): the doc saves ~2 s after the last edit and when the tab is hidden or loses
 * focus. Autosave never changes the page status (so it never publishes). Every PUT sends the
 * `updated_at` this editor last saw, so a save from another tab or user is a conflict the
 * owner resolves ("Reload theirs" / "Overwrite with mine"), never a silent overwrite.
 * Publish model (JIN-193): there is no Save button. Publish (and Unpublish, under "More") saves
 * the page with that status through the autosaver, then publishes the whole site now, after a
 * confirm that warns other unpublished changes go live too. The live badge (editor/live-state.ts)
 * is derived from the latest page and site data. The site's publish state is Editor-local:
 * `useSites().refetch()` would remount the editor and cause a false conflict.
 * Patterns (T-54): the drawer opens with "Add a section" (and "Start from a layout" on an empty
 * page), previewed in the site's own style; a new page with nothing on it offers layouts at once.
 */
import { createUsePuck, Puck, type Data } from "@puckeditor/core"
import "@puckeditor/core/no-external.css"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { Link, useParams } from "react-router-dom"
import { ArrowLeft, Eye, FileQuestion } from "lucide-react"
import { Button } from "@/components/ui/button"
import { EmptyState, LoadingState, Notice } from "@/components/page"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { SwitchToBlocksButton } from "@/components/switch-editor-button"
import { useTenantScope } from "@/context/tenant-scope-context"
import { useMediaQuery } from "@/hooks/use-media-query"
import { useSites } from "@/hooks/use-sites"
import { useTenantRole } from "@/hooks/use-tenant-role"
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes-guard"
import { templateCssUrl } from "@/lib/api-client"
import { siteLiveUrl } from "@/lib/site-format"
import { cn } from "@/lib/utils"
import {
  fetchContentEvents,
  fetchContentMedia,
  fetchContentPage,
  fetchContentPages,
  fetchContentPosts,
  fetchDraftPublish,
  fetchDraftToken,
  fetchMediaPresignedUrl,
  fetchSite,
  getToken,
  isSaveConflict,
  publishSite,
  saveContentPageDoc,
  type Site,
} from "@/lib/api"
import { createAutosaver, type Autosaver, type SaveOutcome, type SaveState } from "@/editor/autosave"
import { SaveStatus } from "@/editor/save-status"
import { liveState, type LiveState } from "@/editor/live-state"
import { LiveBadge, PublishControls, PublishDialog, type PublishAction } from "@/editor/publish-controls"
import type { CanvasSiteColors } from "@/editor/canvas-colors"
import { CanvasCss } from "@/editor/canvas-css"
import { docSectionFonts, type SectionFonts } from "@/editor/section-fonts"
import { BlockEnvContext, buildEnv, galleryMedia, type BlockDoc, type BlockEnv, type MediaRow } from "@/editor/block-env"
import { EditorDataContext, type EditorData } from "@/editor/editor-data"
import { HOME_PAGE_PATH, siteLinkTargets } from "@/lib/link-targets"
import { describeDocPath, makeBlockConfig, PUCK_UI, PUCK_VIEWPORTS, toDoc, toPuckData, type EditorMetadata } from "@/editor/puck-config"
import { allowedList, BlockPicker, V1_BLOCKS } from "@/editor/block-picker"
import { PatternContext, PatternLauncher, type PatternSetup } from "@/editor/pattern-insert"
import { previewCss } from "@/editor/style-form"
import { uploadPlaceholder } from "@/patterns/placeholder-media"

interface Loaded {
  doc: BlockDoc
  isNew: boolean
  status: string
  /** The page's `updated_at` when loaded: the version the first save is conditional on. */
  updatedAt: string | null
  /** When the page was first published (never cleared): an input to the live badge. */
  publishedAt: string | null
  /** The site detail read at load (null if that read failed): seeds the editor's local publish state. */
  site: Site | null
  data: EditorData
  env: BlockEnv
  /** Site style, legacy branding and renderer for the canvas CSS (derived colours, Site style, fonts). */
  colors: CanvasSiteColors | null
  /** Blocks the picker offers: the pinned template version's allowed_blocks (T-52). */
  allowedBlocks: string[]
  /** Site style CSS for pattern previews (T-54), placed after the template stylesheet. */
  styleCss: string
  /** A page with no blocks that was never saved from the block editor: offer layouts on open. */
  offerLayout: boolean
}

interface Actions {
  backTo: string
  saveState: SaveState
  retry: () => void
  preview: () => void
  previewing: boolean
  canPreview: boolean
  live: LiveState
  canPublish: boolean
  hasTemplate: boolean
  pagePublished: boolean
  publishing: PublishAction | null
  requestPublish: (action: PublishAction) => void
  /**
   * The controls live in our compact bar, not the Puck header: below 1280 px on any pointer, and
   * below 1440 px when Publish is gated (see `useCompactEditorBar`).
   */
  narrow: boolean
}
const ActionsContext = createContext<Actions | null>(null)

/**
 * Below this width the Puck header can't hold the controls of a publisher (Publish enabled):
 * depending on state they need up to ~1280 px with a fine pointer and ~1223 px with a coarse one
 * (44 px tap targets).
 */
const COMPACT_EDITOR = "(max-width: 1279px)"
/**
 * Gated states (no permission or no template) also show the reason next to Publish. They need up
 * to 1433 px of header on a fine pointer and more on a coarse one (JIN-366), so below 1440 px they
 * keep the compact bar.
 */
const COMPACT_EDITOR_GATED = "(max-width: 1439px)"

/**
 * JIN-307: below 1280 px the controls go in the compact bar on any pointer (desktop window,
 * tablet or phone), so Publish never runs off the Puck header. JIN-366: when Publish is gated
 * (the user can't publish, or the site has no template) the bar holds up to 1439 px. Width
 * queries only, no pointer condition. Both hooks run on every render (rules of hooks).
 */
function useCompactEditorBar(gated: boolean) {
  const narrow = useMediaQuery(COMPACT_EDITOR)
  const narrowForGated = useMediaQuery(COMPACT_EDITOR_GATED)
  return narrow || (gated && narrowForGated)
}

/** Save state, live badge, Preview, Publish: in the Puck header (wide) or the compact bar (narrow), never both. */
function EditorControls({ a, compact }: { a: Actions; compact: boolean }) {
  const state = (
    <>
      {/* Compact bar: "Offline, not saved" and Retry may wrap rather than run under the buttons
          on a phone (JIN-366). The header keeps one line. */}
      <SaveStatus state={a.saveState} onRetry={a.retry} wrap={compact} />
      {/* Compact bar, every width: the badge may wrap rather than run under Preview/Publish
          (JIN-307: no-template reason with "Draft · still on the live site…" at 640 px; JIN-366:
          the same on phones). The header keeps the one-line badge. */}
      <LiveBadge state={a.live} className={cn(compact && "min-w-0 shrink whitespace-normal")} />
    </>
  )
  const actions = (
    <>
      <Button
        size="sm"
        variant="outline"
        className={cn(compact && "pointer-coarse:min-h-11 pointer-coarse:min-w-11")}
        onClick={a.preview}
        disabled={a.previewing || !a.canPreview || a.saveState.kind === "conflict" || a.publishing !== null}
        title={a.canPreview ? "Save, then open a draft preview in a new tab" : "Give the site a slug to preview drafts"}
        // Compact bar: icon only on phones, so the actions fit on one row at 320 px; the label comes
        // back from 640 px (a touch tablet, JIN-242), where the bar has room for it.
        aria-label={compact ? (a.previewing ? "Preparing preview" : "Preview") : undefined}
      >
        <Eye className="size-4" aria-hidden />
        {!compact && (a.previewing ? "Preparing…" : "Preview")}
        {compact && (
          <span className="hidden sm:inline" aria-hidden>
            {a.previewing ? "Preparing…" : "Preview"}
          </span>
        )}
      </Button>
      <PublishControls
        canPublish={a.canPublish}
        hasTemplate={a.hasTemplate}
        pagePublished={a.pagePublished}
        busy={a.publishing}
        blocked={a.previewing || a.saveState.kind === "conflict"}
        onRequest={a.requestPublish}
        compact={compact}
      />
    </>
  )
  if (!compact)
    return (
      <>
        {state}
        {actions}
      </>
    )
  return (
    <>
      <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">{state}</div>
      <div className="flex shrink-0 items-start gap-1">{actions}</div>
    </>
  )
}

/** Puck header actions: Back, plus the editor controls at wide widths. */
function HeaderActions() {
  const a = useContext(ActionsContext)
  if (!a) return null
  return (
    <>
      <Button asChild variant="ghost" size="sm">
        <Link to={a.backTo}>
          <ArrowLeft className="size-4" />
          Back
        </Link>
      </Button>
      {!a.narrow && <EditorControls a={a} compact={false} />}
    </>
  )
}

/** Starter doc for a home page that has no doc yet (owner answer 2: reserved `_home`). */
function homeStarterDoc(siteName: string, hasPosts: boolean): BlockDoc {
  return {
    schema: 1,
    root: { props: { title: "Home" } },
    content: [
      { type: "Hero", props: { heading: siteName } },
      ...(hasPosts ? [{ type: "PostList", props: { heading: "Latest posts", count: 5 } }] : []),
    ],
  }
}

function useEditorLoad(siteId: string, pagePath: string, enabled: boolean, siteName: string) {
  const { api, tenantSlug } = useTenantScope()
  const [state, setState] = useState<{ loaded?: Loaded; error?: string }>({})
  const [generation, setGeneration] = useState(0)
  /** Load again from the server (conflict: "Reload theirs"). */
  const reload = useCallback(() => {
    setState({})
    setGeneration((g) => g + 1)
  }, [])

  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    void (async () => {
      const token = await getToken()
      const [pageRes, allPages, posts, events, media, siteDetail] = await Promise.all([
        fetchContentPage(api, siteId, pagePath),
        fetchContentPages(api, token, siteId),
        fetchContentPosts(api, token, siteId),
        fetchContentEvents(api, token, siteId),
        fetchContentMedia(api, token, siteId),
        fetchSite(api, token, siteId).catch(() => null),
      ])
      const colors = siteDetail
        ? {
            style: siteDetail.style,
            branding: siteDetail.branding as Record<string, unknown> | undefined,
            renderer: siteDetail.base_renderer,
          }
        : null
      if (!pageRes.ok && pageRes.status !== 404) {
        if (!cancelled) setState({ error: pageRes.error })
        return
      }
      const mediaRows = await Promise.all(
        media.map(async (m) => ({ ...m, displayUrl: (await fetchMediaPresignedUrl(api, token, siteId, m.id)) ?? undefined }))
      )
      // `_home` is the home page, not a linkable page.
      const pages = allPages.filter((p) => p.path !== HOME_PAGE_PATH)
      const page = pageRes.ok ? pageRes.data.page : null
      const doc: BlockDoc = page?.doc ?? (!page && pagePath === HOME_PAGE_PATH ? homeStarterDoc(siteName, posts.length > 0) : {
        schema: 1,
        root: { props: { title: page?.title ?? "" } },
        // A page saved by the rich-text editor: its body as one raw-HTML text block (ADR-0003 §4).
        content: page?.body ? [{ type: "RichText", props: { html: page.body, legacy: true } }] : [],
      })
      const linkTargets = siteLinkTargets(pages, { blog: posts.length > 0, events: events.length > 0, gallery: galleryMedia(media).length > 0 })
      const data: EditorData = { siteId, pages, posts, media: mediaRows, linkTargets }
      const env = buildEnv({ basePath: "", mediaBase: null, tenantSlug, siteId, media: mediaRows, pages, posts, events, editing: true })
      // Same renderer resolution as the Site style panel (T-46b): base_renderer, else the template slug.
      const renderer = siteDetail?.base_renderer || siteDetail?.template_id || "business-generic"
      const styleCss = siteDetail?.style
        ? previewCss(siteDetail.style as Record<string, string>, null, renderer)
        : previewCss(null, (siteDetail?.branding as Record<string, unknown> | undefined) ?? null, renderer)
      if (!cancelled)
        setState({
          loaded: {
            doc,
            isNew: !page,
            status: page?.status?.toUpperCase() || "DRAFT",
            updatedAt: page?.updated_at ?? null,
            publishedAt: page?.published_at ?? null,
            site: siteDetail,
            data,
            env,
            colors,
            allowedBlocks: allowedList(siteDetail?.allowed_blocks) ?? V1_BLOCKS,
            styleCss,
            offerLayout: doc.content.length === 0 && !page?.doc,
          },
        })
    })().catch(() => !cancelled && setState({ error: "Could not load the page" }))
    return () => {
      cancelled = true
    }
  }, [api, tenantSlug, siteId, pagePath, enabled, siteName, generation])
  return { ...state, generation, reload }
}

// Created on first use (inside <Puck>), not at import time.
let usePuckStore: ReturnType<typeof createUsePuck> | null = null

/** The canvas CSS, with the section fonts of the doc being edited (T-62): updates as the owner picks. */
function PuckCanvasCss(props: { doc?: Document; href: string; colors: CanvasSiteColors | null; children: ReactNode }) {
  usePuckStore ??= createUsePuck()
  // A string, so the canvas re-renders only when the set of section fonts changes.
  const key = usePuckStore((s) => JSON.stringify(docSectionFonts(s.appState.data.content)))
  const sections = useMemo(() => JSON.parse(key) as SectionFonts, [key])
  return <CanvasCss {...props} sections={sections} />
}

const sameDoc = (a: Data, b: Data) => JSON.stringify(toDoc(a)) === JSON.stringify(toDoc(b))

/** API outcome -> autosave outcome. Network errors (status 0) are "offline". */
function toOutcome(r: { ok: boolean; status: number; error?: string; code?: string }): SaveOutcome {
  if (r.ok) return { ok: true }
  const offline = r.status === 0 || (typeof navigator !== "undefined" && navigator.onLine === false)
  return {
    ok: false,
    error: r.error || "Save failed",
    offline,
    conflict: isSaveConflict(r),
    // A rejected doc will be rejected again: wait for an edit or Retry instead of backing off.
    retryable: offline || r.status >= 500 || r.status === 408 || r.status === 429,
  }
}

/** The site fields the live badge and the publish flow read. Editor-local: never `useSites().refetch()`. */
type SitePublishState = Pick<Site, "slug" | "status" | "published_at" | "published_version" | "rolled_back_to">
const sitePublishState = (s: Site): SitePublishState => ({
  slug: s.slug,
  status: s.status,
  published_at: s.published_at ?? null,
  published_version: s.published_version ?? null,
  rolled_back_to: s.rolled_back_to ?? null,
})

/** The page fields the live badge reads, kept from every save response. */
interface PageMeta {
  status: string
  published_at: string | null
  updated_at: string | null
}

function Editor({ siteId, pagePath, templateSlug, hasTemplate, templateVersion, site, loaded, backTo, canPreview, onReload }: {
  siteId: string
  canPreview: boolean
  pagePath: string
  templateSlug: string
  /** The site has a template: publishing needs one. */
  hasTemplate: boolean
  /** The site's pinned template version: the canvas CSS carries its tokens (T-47). */
  templateVersion?: number | null
  /** The site from the sites list: the publish-state fallback when the detail read failed. */
  site: Site
  loaded: Loaded
  backTo: string
  /** Throw away this editor and load the page again from the server. */
  onReload: () => void
}) {
  const { api } = useTenantScope()
  const { canPublish } = useTenantRole()
  // Same inputs as PublishControls' gate reason: a gated Publish carries a visible reason, so the
  // header needs more room and the compact bar holds to 1439 px (JIN-366).
  const gated = !canPublish || !hasTemplate
  const narrow = useCompactEditorBar(gated)
  const config = useMemo(() => makeBlockConfig(), [])
  // Sample images a pattern insert added to the site's media (T-54): shown on the canvas and in pickers.
  const [addedMedia, setAddedMedia] = useState<MediaRow[]>([])
  const env = useMemo<BlockEnv>(() => {
    if (!addedMedia.length) return loaded.env
    const media = new Map(loaded.env.media)
    for (const m of addedMedia) media.set(m.id, m)
    return { ...loaded.env, media }
  }, [loaded.env, addedMedia])
  const editorData = useMemo<EditorData>(
    () => (addedMedia.length ? { ...loaded.data, media: [...loaded.data.media, ...addedMedia] } : loaded.data),
    [loaded.data, addedMedia]
  )
  const initial = useMemo(() => toPuckData(loaded.doc), [loaded.doc])
  const dataRef = useRef<Data>(initial)
  // Refs, not state: the autosaver's save callback is created once and must see the latest.
  const isNewRef = useRef(loaded.isNew)
  const versionRef = useRef<string | null>(loaded.updatedAt)
  /**
   * JIN-193 (plan B2): the status the running Publish / Unpublish attempt writes. Only that
   * handler sets it, and it clears it in `finally`; the save callback reads it and never clears
   * it. So background retries, Preview and "Overwrite with mine" never write a status.
   */
  const publishIntentRef = useRef<"PUBLISHED" | "DRAFT" | null>(null)
  /** Status and version from the last successful save response (any save, with or without intent). */
  const lastSavedRef = useRef<{ status: string; updated_at: string | null } | null>(null)
  const [pageMeta, setPageMeta] = useState<PageMeta>({
    status: loaded.status,
    published_at: loaded.publishedAt,
    updated_at: loaded.updatedAt,
  })
  const [siteState, setSiteState] = useState<SitePublishState>(() => sitePublishState(loaded.site ?? site))
  const [saveState, setSaveState] = useState<SaveState>({ kind: "saved", at: null })
  const [previewing, setPreviewing] = useState(false)
  const [publishing, setPublishing] = useState<PublishAction | null>(null)
  const [confirming, setConfirming] = useState<PublishAction | null>(null)
  const [resolving, setResolving] = useState(false)
  const [message, setMessage] = useState<{
    tone: "success" | "danger" | "info"
    title: string
    where?: string
    link?: { href: string; label: string }
  } | null>(null)

  const saveStateRef = useRef<SaveState>(saveState)
  const autosaverRef = useRef<Autosaver<Data> | null>(null)
  if (!autosaverRef.current) {
    autosaverRef.current = createAutosaver<Data>({
      onState: (st) => {
        saveStateRef.current = st
        setSaveState(st)
      },
      save: async (data) => {
        const doc = toDoc(data)
        // Autosave never changes the status: a new page is created as a draft. Only a running
        // Publish / Unpublish writes one.
        const intent = publishIntentRef.current
        const status = intent ?? (isNewRef.current ? "DRAFT" : null)
        const body = status ? { status, doc } : { doc }
        const r = await saveContentPageDoc(api, siteId, pagePath, body, isNewRef.current, versionRef.current)
        if (r.ok) {
          isNewRef.current = false
          const page = r.data.page
          versionRef.current = page?.updated_at ?? versionRef.current
          if (page) {
            const saved = { status: (page.status || "DRAFT").toUpperCase(), updated_at: page.updated_at ?? null }
            lastSavedRef.current = saved
            setPageMeta((m) => ({ ...saved, published_at: page.published_at ?? m.published_at }))
          }
          setMessage((m) => (m?.tone === "danger" ? null : m))
        } else if (r.path) {
          setMessage({ tone: "danger", title: r.error, where: describeDocPath(doc, r.path) })
        } else if (r.status === 404 && !isNewRef.current) {
          // Deleted elsewhere since we loaded it. Say so, and don't quietly re-create it.
          const error = "This page was deleted in another tab or by someone else. Your changes here are not saved."
          setMessage({ tone: "danger", title: error })
          return toOutcome({ ...r, error })
        }
        return toOutcome(r)
      },
    })
  }
  const autosaver = autosaverRef.current
  useEffect(() => () => autosaver.dispose(), [autosaver])

  // Save when the owner leaves the tab or the window (not when focus moves into the canvas iframe).
  useEffect(() => {
    const onHidden = () => {
      if (document.visibilityState === "hidden") void autosaver.flush()
    }
    const onBlur = () => {
      setTimeout(() => {
        if (!document.hasFocus() && document.activeElement?.tagName !== "IFRAME") void autosaver.flush()
      }, 0)
    }
    const onOnline = () => autosaver.retry()
    document.addEventListener("visibilitychange", onHidden)
    window.addEventListener("blur", onBlur)
    window.addEventListener("pagehide", onHidden)
    window.addEventListener("online", onOnline)
    return () => {
      document.removeEventListener("visibilitychange", onHidden)
      window.removeEventListener("blur", onBlur)
      window.removeEventListener("pagehide", onHidden)
      window.removeEventListener("online", onOnline)
    }
  }, [autosaver])

  // T-58 guard: while something is not saved yet (queued, saving, failed or in conflict), or a
  // publish is running (JIN-193).
  const leaveGuard = useUnsavedChangesGuard(saveState.kind !== "saved" || publishing !== null)

  /**
   * Publish / Unpublish (JIN-193): save the doc with the page status through the autosaver, check
   * the server kept that status, then publish the whole site. A failed or conflicted save stops
   * before the site publish (the save status and the conflict choice show why).
   */
  const runPublish = useCallback(async (action: PublishAction) => {
    const intent = action === "publish" ? "PUBLISHED" : "DRAFT"
    setPublishing(action)
    setMessage(null)
    try {
      publishIntentRef.current = intent
      let saved = false
      try {
        saved = await autosaver.saveNow(dataRef.current)
        // A save already in flight (a new page's create) carried no intent: save once more.
        if (saved && lastSavedRef.current?.status !== intent) saved = await autosaver.saveNow(dataRef.current)
      } finally {
        publishIntentRef.current = null
      }
      if (!saved) {
        // A conflict shows its own choice; any other failure keeps its message (or gets this one).
        if (saveStateRef.current.kind !== "conflict")
          setMessage((m) => m ?? { tone: "danger", title: "The page could not be saved, so nothing was published." })
        return
      }
      if (lastSavedRef.current?.status !== intent) {
        setMessage({ tone: "danger", title: `Could not mark the page as ${intent === "PUBLISHED" ? "published" : "a draft"}. The site was not published.` })
        return
      }
      const token = await getToken()
      try {
        const result = await publishSite(api, token, siteId)
        if (!result) throw new Error("Publish failed")
        setSiteState((s) => ({
          ...s,
          status: "published",
          published_at: result.published_at,
          published_version: result.version,
          rolled_back_to: null,
        }))
        const url = siteLiveUrl(siteState)
        setMessage({
          tone: "success",
          title: action === "publish" ? "Published. The site is live with this page." : "Unpublished. The page is off the live site.",
          link: url ? { href: url, label: "View the live site" } : undefined,
        })
      } catch (e) {
        const detail = e instanceof Error && e.message ? e.message : "Publish failed"
        setMessage({
          tone: "danger",
          title:
            action === "publish"
              ? `The page is marked published, but the site was not published: ${detail}`
              : `The page is marked as a draft, but the site was not published, so it is still live: ${detail}`,
        })
        // The badge reads what the server has now, not what we hoped.
        const fresh = await fetchSite(api, token, siteId).catch(() => null)
        if (fresh) setSiteState(sitePublishState(fresh))
      }
    } finally {
      setPublishing(null)
    }
  }, [api, siteId, autosaver, siteState])

  /** Conflict: keep mine. Re-base on the version now on the server, then save over it. */
  const overwrite = useCallback(async () => {
    setResolving(true)
    try {
      const r = await fetchContentPage(api, siteId, pagePath)
      if (r.ok) versionRef.current = r.data.page.updated_at ?? null
      else if (r.status === 404) isNewRef.current = true
      else {
        setMessage({ tone: "danger", title: "Could not check the saved version. Try again." })
        return
      }
      await autosaver.overwrite()
    } finally {
      setResolving(false)
    }
  }, [api, siteId, pagePath, autosaver])

  /** Conflict: take theirs. Drop local changes and load the saved page. */
  const reloadTheirs = useCallback(() => {
    autosaver.discard()
    onReload()
  }, [autosaver, onReload])

  const preview = useCallback(async () => {
    // Open the tab inside the click: window.open after an await is often popup-blocked.
    const tab = window.open("", "_blank")
    if (tab) tab.opener = null
    const fail = (title: string) => {
      tab?.close()
      setMessage({ tone: "danger", title })
    }
    setPreviewing(true)
    try {
      const saved = isNewRef.current ? await autosaver.saveNow(dataRef.current) : await autosaver.flush()
      if (!saved) {
        tab?.close()
        return
      }
      setMessage({ tone: "info", title: "Building the draft preview…" })
      const token = await getToken()
      if (!(await fetchDraftPublish(api, token, siteId))) return fail("Could not build the draft preview")
      const url = (await fetchDraftToken(api, token, siteId))?.preview_url
      if (!url) return fail("Could not get the preview link")
      if (tab) {
        tab.location.href = url
        setMessage({ tone: "success", title: "Draft preview opened in a new tab.", link: { href: url, label: "Open preview" } })
      } else {
        setMessage({ tone: "success", title: "Draft preview is ready.", link: { href: url, label: "Open preview" } })
      }
    } catch {
      fail("Preview failed")
    } finally {
      setPreviewing(false)
    }
  }, [api, siteId, autosaver])

  const cssHref = templateCssUrl(templateSlug, templateVersion)
  const colors = loaded.colors
  const allowedBlocks = loaded.allowedBlocks
  // Stable overrides: a new iframe renderer would remount the whole canvas.
  const overrides = useMemo(
    () => ({
      iframe: ({ children, document }: { children: ReactNode; document?: Document }) => (
        <PuckCanvasCss doc={document} href={cssHref} colors={colors}>
          {children}
        </PuckCanvasCss>
      ),
      headerActions: () => <HeaderActions />,
      drawer: () => (
        <>
          <PatternLauncher />
          <BlockPicker allowed={allowedBlocks} />
        </>
      ),
    }),
    [cssHref, colors, allowedBlocks]
  )
  const metadata = useMemo<EditorMetadata>(() => ({ media: editorData.media }), [editorData.media])
  const patternSetup = useMemo<PatternSetup>(
    () => ({
      allowed: allowedBlocks,
      env,
      style: { cssHref, css: loaded.styleCss },
      media: editorData.media as { id: string; s3_key?: string }[],
      upload: uploadPlaceholder(api, siteId),
      onMediaAdded: (rows) => setAddedMedia((m) => [...m, ...rows]),
      offerLayoutOnOpen: loaded.offerLayout,
    }),
    [allowedBlocks, env, cssHref, loaded.styleCss, editorData.media, api, siteId, loaded.offerLayout]
  )
  const actions: Actions = {
    backTo,
    saveState,
    retry: () => autosaver.retry(),
    preview: () => void preview(),
    previewing,
    canPreview,
    live: liveState(pageMeta, siteState),
    canPublish,
    hasTemplate,
    pagePublished: pageMeta.status === "PUBLISHED",
    publishing,
    requestPublish: setConfirming,
    narrow,
  }
  const firstPublish = !siteState.published_at || siteState.status?.toLowerCase() !== "published"

  return (
    <ActionsContext.Provider value={actions}>
      <PatternContext.Provider value={patternSetup}>
      <EditorDataContext.Provider value={editorData}>
        <BlockEnvContext.Provider value={env}>
          <div className="flex h-svh flex-col">
            {message && (
              <Notice
                tone={message.tone}
                title={message.title}
                className="m-2"
                action={
                  <Button variant="ghost" size="sm" onClick={() => setMessage(null)}>
                    Dismiss
                  </Button>
                }
              >
                {message.where && <>Where: {message.where}</>}
                {message.link && (
                  <a href={message.link.href} target="_blank" rel="noopener noreferrer" className="underline">
                    {message.link.label}
                  </a>
                )}
              </Notice>
            )}
            {saveState.kind === "conflict" && (
              <Notice
                tone="danger"
                title="This page was changed in another tab or by someone else"
                className="m-2"
                action={
                  <div className="flex flex-wrap gap-2">
                    <Button variant="outline" size="sm" onClick={reloadTheirs} disabled={resolving}>
                      Reload theirs
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => void overwrite()} disabled={resolving}>
                      {resolving ? "Saving…" : "Overwrite with mine"}
                    </Button>
                  </div>
                }
              >
                Autosave is paused so nothing is overwritten. Reload theirs to drop your changes since
                the last save, or overwrite to replace their version with yours.
              </Notice>
            )}
            {leaveGuard}
            {narrow && (
              <div
                className="flex items-start justify-between gap-3 border-b bg-card px-3 py-2"
                data-editor-compact-bar
                aria-label="Save and publish"
                role="group"
              >
                <EditorControls a={actions} compact />
              </div>
            )}
            <PublishDialog
              action={confirming}
              firstPublish={firstPublish}
              onOpenChange={(open) => !open && setConfirming(null)}
              onConfirm={(action) => {
                setConfirming(null)
                void runPublish(action)
              }}
            />
            <div className="min-h-0 flex-1" data-puck-shell>
              <Puck
                config={config}
                data={initial}
                onChange={(d) => {
                  // Puck also calls onChange without a content change (on mount, on selection):
                  // only a different doc is an edit worth saving.
                  if (d === dataRef.current || sameDoc(d, dataRef.current)) return
                  dataRef.current = d
                  autosaver.change(d)
                }}
                overrides={overrides}
                metadata={metadata}
                iframe={{ enabled: true }}
                viewports={PUCK_VIEWPORTS}
                ui={PUCK_UI}
                headerTitle={(loaded.doc.root?.props?.title as string) || pagePath}
                headerPath={pagePath === "_home" ? "/" : `/${pagePath}/`}
                height="100%"
              />
            </div>
          </div>
        </BlockEnvContext.Provider>
      </EditorDataContext.Provider>
      </PatternContext.Provider>
    </ActionsContext.Provider>
  )
}

export default function PageEditorPage() {
  const { siteId = "", pagePath = "" } = useParams<{ siteId: string; pagePath: string }>()
  const { basePath } = useTenantScope()
  const { sites, loading, refetch } = useSites()
  const site = sites.find((s) => s.id === siteId)
  const blocks = site?.editor === "blocks"
  const { loaded, error, generation, reload } = useEditorLoad(siteId, pagePath, blocks, site?.name ?? "")
  const backTo = `${basePath}/sites/${siteId}/edit`

  if (loading) return <TenantPage><LoadingState label="Loading site…" /></TenantPage>
  if (!site)
    return (
      <TenantPage>
        <EmptyState
          icon={FileQuestion}
          title="Site not found"
          description="It may have been deleted, or the link is out of date."
          action={<Button asChild variant="outline"><Link to={`${basePath}/sites`}>Back to sites</Link></Button>}
        />
      </TenantPage>
    )
  if (!blocks)
    return (
      <TenantPage>
        <TenantPageHeader back={{ to: backTo, label: site.name }} eyebrow="Page editor" title={`/${pagePath}/`} />
        <Notice
          tone="info"
          title="This site uses the rich-text editor"
          action={<SwitchToBlocksButton siteId={siteId} onSwitched={() => void refetch()} size="sm" />}
        >
          Switch the site to the block editor to edit this page visually.
        </Notice>
      </TenantPage>
    )
  if (error)
    return (
      <TenantPage>
        <Notice tone="danger" title="Could not open the page">{error}</Notice>
      </TenantPage>
    )
  if (!loaded) return <TenantPage><LoadingState label="Loading page…" /></TenantPage>
  return (
    <Editor
      key={`${siteId}/${pagePath}/${generation}`}
      siteId={siteId}
      pagePath={pagePath}
      templateSlug={site.template_id || "business-generic"}
      hasTemplate={!!site.template_id}
      templateVersion={site.template_version}
      site={site}
      loaded={loaded}
      backTo={backTo}
      canPreview={!!site.slug}
      onReload={reload}
    />
  )
}
