/**
 * Guided new-site flow (T-57): the API calls behind "Create site".
 *
 * Order: create the site (with its template) -> save the site style (only when a look was picked)
 * -> add the starter pages' sample images to the site's media -> create each starter page as a
 * DRAFT from its T-54 page layout. Nothing is published.
 *
 * Every step records its own outcome in `SetupProgress`. `runSetup(…, progress)` resumes from a
 * previous run and only repeats what is missing: the site is never created twice (once
 * `progress.site` is set the POST is never sent again), a page whose path already exists (409, e.g.
 * an earlier response was lost) counts as created, and sample images already added are reused.
 *
 * Writes only §1.1 style keys (colours from a T-46 palette, catalogue font keys from a pairing; no
 * preset id) and block docs built from the bundled layouts, which api/tests/test_patterns.py
 * validates with the backend's validate_doc.
 */
import type { BlockDoc } from "@/editor/block-env"
import type { FontPairing, StylePalette } from "@/editor/style-presets"
import type { ApiResult, TenantApi } from "@/lib/api-client"
import type { ContentPage, Site, SiteResponse } from "@/lib/api"
import { HOME_PAGE_PATH } from "@/lib/link-targets"
import { freshBlocks, layoutBlocks, placeholderIds, usesOnly, type PageLayout } from "@/patterns"
import { ensurePlaceholderMedia, type PlaceholderUpload } from "@/patterns/placeholder-media"

const enc = encodeURIComponent

export interface SetupPlan {
  name: string
  /** Empty: the API derives one from the name. */
  slug: string
  templateId: string
  palette: StylePalette | null
  pairing: FontPairing | null
  /** Starter pages, one per page path. */
  layouts: PageLayout[]
}

export type StepState = "pending" | "done" | "failed" | "skipped"

export interface PageOutcome {
  layoutId: string
  path: string
  title: string
  state: StepState
  error?: string
}

export interface SetupProgress {
  site: Site | null
  /** The site create's error (the API's message, unchanged); only when `site` is null. */
  siteError?: string
  style: { state: StepState; error?: string }
  pages: PageOutcome[]
  /** Sample images: placeholder id -> site media id (reused on retry). */
  media: [string, string][]
  /** Some sample images could not be added (pages are still created, without those images). */
  mediaFailed: boolean
}

/** `allowed_blocks` as a list of names (as editor/block-picker's allowedList, without loading Puck here). */
function allowedList(allowed: Record<string, unknown> | null | undefined): string[] | null {
  return allowed ? Object.keys(allowed).filter((k) => allowed[k]) : null
}

/** The address the API derives from a name when no slug is sent (sites_handler._create_site). */
export const slugFromName = (name: string) => name.trim().toLowerCase().replace(/ /g, "-").replace(/[^a-z0-9-]/g, "")

/** The page path a layout is created at: home layouts are the site's home page. */
export const layoutPath = (l: PageLayout) => (l.category === "home" ? HOME_PAGE_PATH : l.category)

/** The ADR-0004 §1.1 style a palette and a pairing write; null when neither was picked. */
export function styleFromLook(palette: StylePalette | null, pairing: FontPairing | null): Record<string, string> | null {
  if (!palette && !pairing) return null
  return {
    ...(palette ? palette.colors : {}),
    ...(pairing ? { heading_font: pairing.heading_font, body_font: pairing.body_font } : {}),
  }
}

/** A starter page's doc: the layout's sections with fresh block ids and the site's media ids. */
export function starterDoc(layout: PageLayout, media: Map<string, string>): BlockDoc {
  return {
    schema: 1,
    root: { props: { title: layout.title, meta_description: layout.meta_description } },
    content: freshBlocks(layoutBlocks(layout), { media }),
  }
}

export function initialProgress(plan: SetupPlan): SetupProgress {
  return {
    site: null,
    style: { state: styleFromLook(plan.palette, plan.pairing) ? "pending" : "skipped" },
    pages: plan.layouts.map((l) => ({ layoutId: l.id, path: layoutPath(l), title: l.title, state: "pending" })),
    media: [],
    mediaFailed: false,
  }
}

/** True when something the plan asked for is still missing (retry offered). */
export const hasFailures = (p: SetupProgress) =>
  !p.site || p.style.state === "failed" || p.pages.some((pg) => pg.state === "failed")

/**
 * Run (or resume) the setup. `onProgress` gets every intermediate state, so the UI can show each
 * step as it finishes. Never throws for an API failure: the outcome is in the returned progress.
 */
export async function runSetup(
  api: TenantApi,
  plan: SetupPlan,
  previous: SetupProgress | null,
  { upload, onProgress = () => {} }: { upload: (siteId: string) => PlaceholderUpload; onProgress?: (p: SetupProgress) => void }
): Promise<SetupProgress> {
  let p: SetupProgress = previous ? structuredClone(previous) : initialProgress(plan)
  const emit = (next: SetupProgress) => {
    p = next
    onProgress(p)
  }

  // 1. The site. Created once; a failure here (slug taken, tier limit) stops the run with nothing made.
  if (!p.site) {
    const body: Record<string, string> = { name: plan.name.trim(), status: "draft", template_id: plan.templateId }
    if (plan.slug.trim()) body.slug = plan.slug.trim().toLowerCase()
    const r = await api.request<SiteResponse>("/api/tenant/sites", { method: "POST", body })
    if (!r.ok || !r.data?.site) {
      emit({ ...p, siteError: r.ok ? "The site could not be created." : r.error })
      return p
    }
    emit({ ...p, site: r.data.site, siteError: undefined })
  }
  const site = p.site as Site
  const sitePath = `/api/tenant/sites/${enc(site.id)}`

  // 2. The site style (§1.1 keys only), when a look was picked.
  const style = styleFromLook(plan.palette, plan.pairing)
  if (style && p.style.state !== "done") {
    const r = await api.request<SiteResponse>(sitePath, { method: "PUT", body: { style } })
    emit({ ...p, style: r.ok ? { state: "done" } : { state: "failed", error: r.error } })
  }

  // 3. Starter pages. Layouts that need a block the pinned template version does not offer are skipped.
  const allowed = allowedList(site.allowed_blocks as Record<string, unknown> | null | undefined)
  const todo = plan.layouts.filter((l) => {
    const pg = p.pages.find((x) => x.layoutId === l.id)
    return pg && pg.state !== "done" && pg.state !== "skipped"
  })
  const usable = todo.filter((l) => usesOnly(layoutBlocks(l), allowed))
  for (const l of todo)
    if (!usable.includes(l))
      emit(setPage(p, l.id, { state: "skipped", error: "This template doesn't support some of the blocks on this page." }))
  if (!usable.length) return p

  // Sample images, once for all pages (reusing any added by an earlier run).
  const media = new Map(p.media)
  const wanted = placeholderIds(usable.flatMap(layoutBlocks)).filter((id) => !media.has(id))
  if (wanted.length) {
    const got = await ensurePlaceholderMedia(wanted, [], upload(site.id))
    for (const [k, v] of got.map) media.set(k, v)
    emit({ ...p, media: [...media], mediaFailed: got.failed.length > 0 })
  }

  for (const l of usable) {
    const path = layoutPath(l)
    const r: ApiResult<{ page: ContentPage }> = await api.request(`${sitePath}/pages`, {
      method: "POST",
      body: { path, title: l.title, status: "DRAFT", doc: starterDoc(l, media) },
    })
    // 409: the path exists already (an earlier attempt got through), so the page is there.
    const ok = r.ok || r.status === 409
    emit(setPage(p, l.id, ok ? { state: "done", error: undefined } : { state: "failed", error: r.error }))
  }
  return p
}

function setPage(p: SetupProgress, layoutId: string, patch: Partial<PageOutcome>): SetupProgress {
  return { ...p, pages: p.pages.map((pg) => (pg.layoutId === layoutId ? { ...pg, ...patch } : pg)) }
}
