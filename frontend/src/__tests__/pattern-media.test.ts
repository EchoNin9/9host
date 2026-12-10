/**
 * T-54 placeholder media: a pattern's sample images go into the site's own media library once
 * (later inserts reuse them), never hotlinked; a failed upload leaves the reference as is (it
 * renders as "no image", which validate_doc accepts) and is reported.
 */
import { describe, expect, it, vi } from "vitest"
import { PLACEHOLDER_MEDIA } from "@/patterns"
import { ensurePlaceholderMedia, placeholderFilename, previewMediaRows } from "@/patterns/placeholder-media"

const ph = (name: string) => PLACEHOLDER_MEDIA.get(`placeholder-${name}`)!

describe("ensurePlaceholderMedia", () => {
  it("uploads each missing placeholder once and maps it to the new media id", async () => {
    const upload = vi.fn(async (p: { filename: string }) => ({ id: `m-${p.filename}`, s3_key: `acme/s1/abcd1234-${placeholderFilename(p as never)}` }))
    const r = await ensurePlaceholderMedia(["placeholder-scene-1", "placeholder-person-2", "placeholder-scene-1"], [], upload)
    expect(upload).toHaveBeenCalledTimes(2)
    expect(r.map.get("placeholder-scene-1")).toBe("m-scene-1.jpg")
    expect(r.map.get("placeholder-person-2")).toBe("m-person-2.jpg")
    expect(r.added.map((m) => m.id)).toEqual(["m-scene-1.jpg", "m-person-2.jpg"])
    expect(r.failed).toEqual([])
  })

  it("reuses a placeholder the site already has (matched by its file name)", async () => {
    const upload = vi.fn()
    const existing = [{ id: "own", s3_key: "acme/s1/1a2b3c4d-pattern-scene-1.jpg" }, { id: "x", s3_key: "acme/s1/zz-photo.jpg" }]
    const r = await ensurePlaceholderMedia(["placeholder-scene-1"], existing, upload)
    expect(upload).not.toHaveBeenCalled()
    expect(r.map.get("placeholder-scene-1")).toBe("own")
    expect(r.added).toEqual([])
  })

  it("reports failures and leaves them out of the map", async () => {
    const upload = vi.fn(async (p: { filename: string }) => (p.filename.startsWith("scene") ? null : { id: "ok", s3_key: "acme/s1/q-pattern-logo-1.png" }))
    const r = await ensurePlaceholderMedia(["placeholder-scene-2", "placeholder-logo-1"], [], upload)
    expect(r.failed).toEqual(["placeholder-scene-2"])
    expect([...r.map]).toEqual([["placeholder-logo-1", "ok"]])
  })

  it("treats a thrown upload as a failure", async () => {
    const r = await ensurePlaceholderMedia(["placeholder-scene-3"], [], async () => {
      throw new Error("network")
    })
    expect(r.failed).toEqual(["placeholder-scene-3"])
  })

  it("ignores ids that are not bundled placeholders", async () => {
    const upload = vi.fn()
    const r = await ensurePlaceholderMedia(["site-media-1", "placeholder-nope"], [], upload)
    expect(upload).not.toHaveBeenCalled()
    expect(r.map.size).toBe(0)
    expect(r.failed).toEqual(["placeholder-nope"])
  })
})

describe("placeholder helpers", () => {
  it("names uploads pattern-<file>", () => {
    expect(placeholderFilename(ph("scene-1"))).toBe("pattern-scene-1.jpg")
    expect(placeholderFilename(ph("logo-3"))).toBe("pattern-logo-3.png")
  })

  it("gives previews a media row per placeholder that shows the bundled file", () => {
    const rows = previewMediaRows()
    expect(rows.length).toBe(PLACEHOLDER_MEDIA.size)
    const row = rows.find((r) => r.id === "placeholder-scene-1")!
    expect(row.displayUrl).toBe(ph("scene-1").url)
  })
})
