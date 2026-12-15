/**
 * Full-page block editor (ADR-0003, T-31d): /:tenantSlug/sites/:siteId/pages/:pagePath/edit.
 * Lazy-loaded (Puck stays out of the entry chunk) and routed only when
 * VITE_ENABLE_BLOCK_EDITOR === "true"; usable only when site.editor === "blocks".
 * The canvas iframe loads the site template's real CSS; Save sends the block doc.
 * Preview (T-31e, ADR-0003 §6) saves if dirty, then draft-publish + draft-token, opening a new tab.
 * The reserved `_home` path edits the home page doc (404 -> starter doc, created on save).
 * Autosave (T-55): the doc saves ~2 s after the last edit and when the tab is hidden or loses
 * focus. Autosave never changes the page status (so it never publishes); the manual Save
 * button writes the status too and shares the same save path. Every PUT sends the
 * `updated_at` this editor last saw, so a save from another tab or user is a conflict the
 * owner resolves ("Reload theirs" / "Overwrite with mine"), never a silent overwrite.
 * Patterns (T-54): the drawer opens with "Add a section" (and "Start from a layout" on an empty
 * page), previewed in the site's own style; a new page with nothing on it offers layouts at once.
 */
import { createUsePuck, Puck, type Data } from "@puckeditor/core"
import "@puckeditor/core/no-external.css"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { Link, useParams } from "react-router-dom"
import { ArrowLeft, Eye, FileQuestion, Save } from "lucide-react"
import { Button } from "@/components/ui/button"
import { EmptyState, LoadingState, Notice } from "@/components/page"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { SwitchToBlocksButton } from "@/components/switch-editor-button"
import { useTenantScope } from "@/context/tenant-scope-context"
import { useSites } from "@/hooks/use-sites"
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes-guard"
import { templateCssUrl } from "@/lib/api-client"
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
  saveContentPageDoc,
} from "@/lib/api"
import { createAutosaver, type Autosaver, type SaveOutcome, type SaveState } from "@/editor/autosave"
import { SaveStatus } from "@/editor/save-status"
import type { CanvasSiteColors } from "@/editor/canvas-colors"
import { CanvasCss } from "@/editor/canvas-css"
import { docSectionFonts, type SectionFonts } from "@/editor/section-fonts"
import { BlockEnvContext, buildEnv, type BlockDoc, type BlockEnv, type MediaRow } from "@/editor/block-env"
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
  status: string
  setStatus: (v: string) => void
  save: () => void
  saveState: SaveState
  statusUnsaved: boolean
  retry: () => void
  preview: () => void
  previewing: boolean
  canPreview: boolean
}
const ActionsContext = createContext<Actions | null>(null)

/** Puck header actions: back, save state, page status, Preview, Save. */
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
      <SaveStatus state={a.saveState} extraUnsaved={a.statusUnsaved} onRetry={a.retry} />
      <select
        aria-label="Page status"
        value={a.status}
        onChange={(e) => a.setStatus(e.target.value)}
        className="h-8 rounded-md border bg-card px-2 text-sm"
      >
        <option value="DRAFT">Draft</option>
        <option value="PUBLISHED">Published</option>
      </select>
      <Button
        size="sm"
        variant="outline"
        onClick={a.preview}
        disabled={a.previewing || !a.canPreview || a.saveState.kind === "conflict"}
        title={a.canPreview ? "Save, then open a draft preview in a new tab" : "Give the site a slug to preview drafts"}
      >
        <Eye className="size-4" />
        {a.previewing ? "Preparing…" : "Preview"}
      </Button>
      <Button
        size="sm"
        onClick={a.save}
        disabled={a.previewing || a.saveState.kind === "saving" || a.saveState.kind === "conflict"}
        title="Save now, including the page status. Edits also save automatically."
      >
        <Save className="size-4" />
        Save
      </Button>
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
      const linkTargets = siteLinkTargets(pages, { blog: posts.length > 0, events: events.length > 0, gallery: media.length > 0 })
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

function Editor({ siteId, pagePath, templateSlug, templateVersion, loaded, backTo, canPreview, onReload }: {
  siteId: string
  canPreview: boolean
  pagePath: string
  templateSlug: string
  /** The site's pinned template version: the canvas CSS carries its tokens (T-47). */
  templateVersion?: number | null
  loaded: Loaded
  backTo: string
  /** Throw away this editor and load the page again from the server. */
  onReload: () => void
}) {
  const { api } = useTenantScope()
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
  const statusRef = useRef(loaded.status)
  const savedStatusRef = useRef(loaded.status)
  /** Set by the manual Save: the next save also writes the page status. */
  const writeStatusRef = useRef(false)
  const [status, setStatusState] = useState(loaded.status)
  const [statusUnsaved, setStatusUnsaved] = useState(false)
  const [saveState, setSaveState] = useState<SaveState>({ kind: "saved", at: null })
  const [previewing, setPreviewing] = useState(false)
  const [resolving, setResolving] = useState(false)
  const [message, setMessage] = useState<{
    tone: "success" | "danger" | "info"
    title: string
    where?: string
    href?: string
  } | null>(null)

  const autosaverRef = useRef<Autosaver<Data> | null>(null)
  if (!autosaverRef.current) {
    autosaverRef.current = createAutosaver<Data>({
      onState: setSaveState,
      save: async (data) => {
        const doc = toDoc(data)
        const writeStatus = writeStatusRef.current || isNewRef.current
        // Autosave never changes the status: a new page is created as a draft unless the
        // owner pressed Save with another status chosen.
        const sentStatus = writeStatusRef.current ? statusRef.current : "DRAFT"
        const body = writeStatus ? { status: sentStatus, doc } : { doc }
        const r = await saveContentPageDoc(api, siteId, pagePath, body, isNewRef.current, versionRef.current)
        if (r.ok) {
          isNewRef.current = false
          versionRef.current = r.data.page?.updated_at ?? versionRef.current
          if (writeStatus) savedStatusRef.current = sentStatus
          if (writeStatus) {
            // Only the Save press writes the status; a later change waits for the next press.
            writeStatusRef.current = false
            setStatusUnsaved(statusRef.current !== sentStatus)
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

  // T-58 guard: only while something is not saved yet (queued, saving, failed or in conflict).
  const leaveGuard = useUnsavedChangesGuard(saveState.kind !== "saved" || statusUnsaved)

  /** Manual Save: same path as autosave, plus the page status. True when saved. */
  const save = useCallback(async () => {
    writeStatusRef.current = true
    return autosaver.saveNow(dataRef.current)
  }, [autosaver])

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
        setMessage({ tone: "success", title: "Draft preview opened in a new tab.", href: url })
      } else {
        setMessage({ tone: "success", title: "Draft preview is ready.", href: url })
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
    status,
    setStatus: (v) => {
      statusRef.current = v
      setStatusState(v)
      setStatusUnsaved(v !== savedStatusRef.current)
    },
    save: () => void save(),
    saveState,
    statusUnsaved,
    retry: () => autosaver.retry(),
    preview: () => void preview(),
    previewing,
    canPreview,
  }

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
                {message.href && (
                  <a href={message.href} target="_blank" rel="noopener noreferrer" className="underline">
                    Open preview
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
      templateVersion={site.template_version}
      loaded={loaded}
      backTo={backTo}
      canPreview={!!site.slug}
      onReload={reload}
    />
  )
}
