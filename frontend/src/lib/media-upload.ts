import { createContentMedia, fetchUploadUrl, getToken } from "@/lib/api"
import type { TenantApi } from "@/lib/api-client"
import { stableMediaUrl } from "@/lib/media-url"

/**
 * Upload a file and return its stable `/media/{s3_key}` URL (JIN-561: never a presigned URL).
 * Used by drag-and-drop and paste in the RichTextEditor (Task 4.3).
 */
export async function uploadFileAndGetUrl(
  api: TenantApi,
  siteId: string,
  file: File
): Promise<string | null> {
  try {
    const token = await getToken()
    const uploadResp = await fetchUploadUrl(api, token, siteId, {
      content_length: file.size,
      filename: file.name,
    })
    if (!uploadResp) return null

    const formData = new FormData()
    Object.entries(uploadResp.fields).forEach(([k, v]) => formData.append(k, v))
    formData.append("file", file)
    const uploadRes = await fetch(uploadResp.url, {
      method: "POST",
      body: formData,
    })
    if (!uploadRes.ok) return null

    const created = await createContentMedia(api, token, siteId, {
      s3_key: uploadResp.key,
      caption: "",
      status: "DRAFT",
    })
    if (!created) return null

    return stableMediaUrl(created.s3_key || uploadResp.key)
  } catch {
    return null
  }
}
