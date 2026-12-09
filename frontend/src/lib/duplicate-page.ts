/**
 * Duplicate a page (T-55): a draft copy titled "Copy of …" at a free path, with the same
 * block doc (or rich-text body). Not published, not added to any custom nav.
 */
import type { TenantApi } from "@/lib/api-client"
import { fetchContentPage, type ContentPage } from "@/lib/api"

const MAX_TRIES = 20
/** Paths must match the API slug pattern: lowercase alphanumerics and hyphens. */
const MAX_BASE = 60

/** First free path of `about-copy`, `about-copy-2`, `about-copy-3`, … */
export function uniqueCopyPath(path: string, taken: Iterable<string>): string {
  const used = new Set(taken)
  const base = `${path.slice(0, MAX_BASE).replace(/-+$/, "")}-copy`
  if (!used.has(base)) return base
  for (let n = 2; ; n++) if (!used.has(`${base}-${n}`)) return `${base}-${n}`
}

export const copyTitle = (title: string) => `Copy of ${title.trim() || "Untitled"}`

export async function duplicatePage(
  api: TenantApi,
  siteId: string,
  sourcePath: string,
  takenPaths: Iterable<string>
): Promise<{ ok: true; page: ContentPage } | { ok: false; error: string }> {
  const src = await fetchContentPage(api, siteId, sourcePath)
  if (!src.ok) return { ok: false, error: src.error }
  const page = src.data.page
  const title = copyTitle(page.title || page.path)
  // The editor saves the page title from the doc's root title, so the copy's doc carries it too.
  const doc = page.doc ? { ...page.doc, root: { ...page.doc.root, props: { ...page.doc.root?.props, title } } } : undefined
  const taken = new Set(takenPaths)
  for (let i = 0; i < MAX_TRIES; i++) {
    const path = uniqueCopyPath(page.path, taken)
    const r = await api.request<{ page: ContentPage }>(`/api/tenant/sites/${encodeURIComponent(siteId)}/pages`, {
      method: "POST",
      body: doc ? { path, title, status: "DRAFT", doc } : { path, title, status: "DRAFT", body: page.body ?? "" },
    })
    if (r.ok) return { ok: true, page: r.data.page }
    // Someone took the path since the list loaded: try the next one.
    if (r.status === 409) {
      taken.add(path)
      continue
    }
    return { ok: false, error: r.error }
  }
  return { ok: false, error: "Could not find a free path for the copy." }
}
