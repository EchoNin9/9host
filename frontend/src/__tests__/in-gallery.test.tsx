/**
 * JIN-550: media `in_gallery: false` (e.g. a wide logo) is left out of the gallery. Mirrors Python
 * `gallery_media` / `resolve_href` (api/tests/test_jin550_in_gallery.py); the shared block fixtures
 * gallery_in_gallery*.json cover the rendered markup in blocks-golden.test.tsx.
 */
import { describe, expect, it } from "vitest"
import { render } from "@testing-library/react"
import { buildEnv, galleryMedia, resolveHref, type MediaRow } from "@/editor/block-env"
import { renderItems } from "@/editor/blocks"
import { siteLinkTargets } from "@/lib/link-targets"

const LOGO: MediaRow = { id: "logo", s3_key: "acme/s1/wordmark.png", caption: "Wordmark", in_gallery: false }
const PHOTO: MediaRow = { id: "m1", s3_key: "acme/s1/photo.jpg", caption: "Photo" }

describe("in_gallery", () => {
  it("galleryMedia keeps every row but in_gallery: false, in order", () => {
    const rows: MediaRow[] = [PHOTO, LOGO, { id: "m2", in_gallery: true }, { id: "m3" }]
    expect(galleryMedia(rows).map((m) => m.id)).toEqual(["m1", "m2", "m3"])
    expect(galleryMedia(new Map(rows.map((m) => [m.id, m])).values()).map((m) => m.id)).toEqual(["m1", "m2", "m3"])
    expect(galleryMedia([LOGO])).toEqual([])
  })

  it("a gallery link resolves only while some media is shown in the gallery", () => {
    expect(resolveHref({ kind: "gallery" }, buildEnv({ media: [LOGO, PHOTO] }))).toBe("/gallery/")
    expect(resolveHref({ kind: "gallery" }, buildEnv({ media: [LOGO] }))).toBe("")
    expect(resolveHref({ kind: "gallery" }, buildEnv({ media: [] }))).toBe("")
  })

  it("canvas Gallery source=all skips excluded media; selected items and LogoRow still show them", () => {
    const env = buildEnv({ media: [LOGO, PHOTO] })
    const { container } = render(
      <>
        {renderItems(
          [
            { type: "Gallery", props: { id: "a", source: "all", columns: 3, layout: "grid", aspect: "auto" } },
            {
              type: "Gallery",
              props: { id: "b", source: "selected", columns: 2, layout: "grid", aspect: "auto", items: [{ media_id: "logo" }] },
            },
            {
              type: "LogoRow",
              props: { id: "c", heading: "", greyscale: false, logos: [
                { image: { media_id: "logo" }, alt: "Acme", link: null },
                { image: { media_id: "m1" }, alt: "Photo", link: null },
              ] },
            },
          ],
          env
        )}
      </>
    )
    const [all, picked] = Array.from(container.querySelectorAll(".b-gallery"))
    expect(Array.from(all.querySelectorAll("img"), (i) => i.getAttribute("src"))).toEqual(["/media/acme/s1/photo.jpg"])
    expect(picked.querySelector("img")?.getAttribute("src")).toBe("/media/acme/s1/wordmark.png")
    expect(container.querySelector(".b-logos img")?.getAttribute("src")).toBe("/media/acme/s1/wordmark.png")
  })

  it("the rich-text Gallery link target follows the same predicate", () => {
    const targets = (media: MediaRow[]) =>
      siteLinkTargets([], { gallery: galleryMedia(media).length > 0 }).map((t) => t.href)
    expect(targets([LOGO, PHOTO])).toContain("/gallery/")
    expect(targets([LOGO])).not.toContain("/gallery/")
  })
})
