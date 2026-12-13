/**
 * Placeholder images for inserted patterns (T-54, docs/PATTERNS.md).
 *
 * Blocks only render media from the site's own library (`{media_id}` resolved against the snapshot),
 * so before a pattern goes into a page its bundled sample images are uploaded to the site's media,
 * through the same upload-url + media POST path as any upload, and the pattern's placeholder ids are
 * swapped for the new media ids. Each file is uploaded once per site: an existing media row whose
 * key ends with `-pattern-<file>` is reused.
 *
 * If an upload fails (no upload permission, storage quota, offline), the reference stays as it is.
 * validate_doc accepts it and Python renders it as "no image" (a Hero without a photo, a section
 * without its background), so the page still saves; the caller tells the owner to pick images.
 */
import type { TenantApi } from "@/lib/api-client"
import { createContentMedia, fetchUploadUrl, getToken } from "@/lib/api"
import type { MediaRow } from "@/editor/block-env"
import { PLACEHOLDER_MEDIA, type PlaceholderMedia } from "@/patterns"

/** The file name a placeholder is uploaded under (the API prefixes it with a random id). */
export const placeholderFilename = (p: PlaceholderMedia) => `pattern-${p.filename}`

export type PlaceholderUpload = (p: PlaceholderMedia) => Promise<{ id: string; s3_key?: string } | null>

export interface PlaceholderResult {
  /** placeholder id -> site media id */
  map: Map<string, string>
  /** Media rows created by this call (add them to the editor's media). */
  added: MediaRow[]
  /** Placeholder ids that could not be added. */
  failed: string[]
}

export async function ensurePlaceholderMedia(
  ids: Iterable<string>,
  existing: { id: string; s3_key?: string }[],
  upload: PlaceholderUpload
): Promise<PlaceholderResult> {
  const out: PlaceholderResult = { map: new Map(), added: [], failed: [] }
  for (const id of new Set(ids)) {
    if (!id.startsWith("placeholder-")) continue
    const p = PLACEHOLDER_MEDIA.get(id)
    if (!p) {
      out.failed.push(id)
      continue
    }
    const suffix = `-${placeholderFilename(p)}`
    const have = existing.find((m) => m.s3_key?.endsWith(suffix)) ?? out.added.find((m) => m.s3_key?.endsWith(suffix))
    if (have) {
      out.map.set(id, have.id)
      continue
    }
    let made: { id: string; s3_key?: string } | null = null
    try {
      made = await upload(p)
    } catch {
      made = null
    }
    if (!made) {
      out.failed.push(id)
      continue
    }
    out.map.set(id, made.id)
    // The canvas shows the bundled file straight away (same image), no extra presign round trip.
    out.added.push({ id: made.id, s3_key: made.s3_key, caption: "", displayUrl: p.url })
  }
  return out
}

/** Upload one bundled placeholder into the site's media library (as the media picker does). */
export function uploadPlaceholder(api: TenantApi, siteId: string): PlaceholderUpload {
  return async (p) => {
    const blob = await (await fetch(p.url)).blob()
    const token = await getToken()
    const filename = placeholderFilename(p)
    const target = await fetchUploadUrl(api, token, siteId, { content_length: blob.size, filename })
    if (!target) return null
    const form = new FormData()
    Object.entries(target.fields).forEach(([k, v]) => form.append(k, v))
    form.append("file", new File([blob], filename, { type: blob.type }))
    const res = await fetch(target.url, { method: "POST", body: form })
    if (!res.ok) return null
    const created = await createContentMedia(api, token, siteId, { s3_key: target.key, caption: "" })
    return created ? { id: created.id, s3_key: target.key } : null
  }
}

/** Media rows for pattern previews: every placeholder id shows its bundled file. */
export function previewMediaRows(): MediaRow[] {
  return [...PLACEHOLDER_MEDIA.values()].map((p) => ({ id: p.id, caption: "", displayUrl: p.url }))
}
