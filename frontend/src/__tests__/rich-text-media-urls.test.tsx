/**
 * JIN-561: the rich-text editor writes the stable /media/{s3_key} URL into content, never a
 * presigned S3 URL (those carry AWSAccessKeyId / x-amz-security-token and end up in public HTML).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"

vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme" }) }))
vi.mock("@/context/tenant-scope-context", () => ({ useTenantScope: () => ({ api: {} }) }))

const PRESIGNED =
  "https://9host-media.s3.amazonaws.com/acme/site1/0a1b2c3d-cat.png" +
  "?AWSAccessKeyId=ASIAEXAMPLE&Signature=abc%2Bdef&x-amz-security-token=IQoJbExample&Expires=1767000000"
const PRESIGNED_V4 =
  "https://9host-media.s3.us-east-1.amazonaws.com/acme/site1/0a1b2c3d-cat.png" +
  "?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=ASIAEXAMPLE%2F20261227%2Fus-east-1%2Fs3%2Faws4_request" +
  "&X-Amz-Date=20261227T000000Z&X-Amz-Expires=3600&X-Amz-SignedHeaders=host" +
  "&X-Amz-Security-Token=IQoJbExample&X-Amz-Signature=deadbeef"

const api = vi.hoisted(() => ({
  getToken: vi.fn(async () => "tok"),
  fetchContentMedia: vi.fn(),
  fetchMediaPresignedUrl: vi.fn(),
  fetchUploadUrl: vi.fn(),
  createContentMedia: vi.fn(),
}))
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), ...api }))

import { RichTextEditor } from "@/components/ui/rich-text-editor"
import { stableMediaUrl, stripSigningParams } from "@/lib/media-url"

// jsdom has no layout; ProseMirror's scrollIntoView / posAtCoords call these.
const emptyRects = () => Object.assign([], { item: () => null }) as unknown as DOMRectList
for (const proto of [Range.prototype, Element.prototype, Text.prototype] as unknown as Record<string, unknown>[]) {
  proto.getClientRects ??= emptyRects
  proto.getBoundingClientRect ??= () => new DOMRect()
}

const SIGNING = /x-amz-signature|x-amz-credential|awsaccesskeyid|x-amz-security-token|signature=|expires=/i

function expectStable(html: string) {
  expect(html).toContain('src="/media/acme/site1/0a1b2c3d-cat.png"')
  expect(html).not.toMatch(SIGNING)
  expect(html).not.toContain("amazonaws.com")
}

beforeEach(() => {
  api.fetchContentMedia.mockResolvedValue([
    { id: "m1", s3_key: "acme/site1/0a1b2c3d-cat.png", caption: "Cat", status: "DRAFT", created_at: "", updated_at: "" },
  ])
  api.fetchMediaPresignedUrl.mockResolvedValue(PRESIGNED)
  api.fetchUploadUrl.mockResolvedValue({
    url: "https://9host-media.s3.amazonaws.com/",
    method: "POST",
    fields: { key: "acme/site1/0a1b2c3d-cat.png" },
    key: "acme/site1/0a1b2c3d-cat.png",
  })
  api.createContentMedia.mockResolvedValue({
    id: "m2", s3_key: "acme/site1/0a1b2c3d-cat.png", caption: "", status: "DRAFT", created_at: "", updated_at: "",
  })
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })))
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

const lastHtml = (onChange: ReturnType<typeof vi.fn>) => onChange.mock.calls.at(-1)![0] as string

describe("rich-text image URLs (JIN-561)", () => {
  it("picker insert writes /media/{s3_key}; the presigned URL is only the thumbnail", async () => {
    const onChange = vi.fn()
    render(<RichTextEditor value="<p>Hi</p>" onChange={onChange} siteId="site1" />)
    fireEvent.click(await screen.findByTitle("Insert image from media gallery"))
    const thumb = await screen.findByRole("button", { name: "Cat" })
    expect(thumb.querySelector("img")!.getAttribute("src")).toBe(PRESIGNED)
    fireEvent.click(thumb)
    fireEvent.click(screen.getByRole("button", { name: "Insert" }))
    await waitFor(() => expect(onChange).toHaveBeenCalled())
    expectStable(lastHtml(onChange))
  })

  it("drag-drop upload writes /media/{s3_key} and never asks for a presigned URL", async () => {
    const onChange = vi.fn()
    const { container } = render(<RichTextEditor value="<p>Hi</p>" onChange={onChange} siteId="site1" />)
    const pm = await waitFor(() => container.querySelector(".ProseMirror") as HTMLElement)
    const file = new File(["x"], "cat.png", { type: "image/png" })
    document.elementFromPoint ??= () => null
    vi.spyOn(document, "elementFromPoint").mockReturnValue(pm.querySelector("p"))
    await act(async () => {
      fireEvent.drop(pm, { dataTransfer: { files: [file], types: ["Files"], getData: () => "" }, clientX: 1, clientY: 1 })
    })
    await waitFor(() => expect(onChange).toHaveBeenCalled())
    expectStable(lastHtml(onChange))
    expect(api.fetchMediaPresignedUrl).not.toHaveBeenCalled()
  })

  it("paste upload writes /media/{s3_key}", async () => {
    const onChange = vi.fn()
    const { container } = render(<RichTextEditor value="<p>Hi</p>" onChange={onChange} siteId="site1" />)
    const pm = await waitFor(() => container.querySelector(".ProseMirror") as HTMLElement)
    const file = new File(["x"], "cat.png", { type: "image/png" })
    await act(async () => {
      fireEvent.paste(pm, {
        clipboardData: { items: [{ type: "image/png", getAsFile: () => file }], getData: () => "", types: ["Files"] },
      })
    })
    await waitFor(() => expect(onChange).toHaveBeenCalled())
    expectStable(lastHtml(onChange))
  })

  it.each([
    ["SigV2", PRESIGNED],
    ["SigV4", PRESIGNED_V4],
  ])("URL prompt strips %s signing params from a pasted presigned URL", async (_, url) => {
    vi.stubGlobal("prompt", vi.fn(() => url))
    const onChange = vi.fn()
    render(<RichTextEditor value="<p>Hi</p>" onChange={onChange} />)
    fireEvent.click(await screen.findByTitle("Insert image URL"))
    await waitFor(() => expect(onChange).toHaveBeenCalled())
    const html = lastHtml(onChange)
    expect(html).toContain("acme/site1/0a1b2c3d-cat.png")
    expect(html).not.toMatch(SIGNING)
    expect(html).not.toMatch(/x-amz-/i)
  })
})

describe("media-url helpers", () => {
  it("stableMediaUrl mirrors the Python media_url", () => {
    expect(stableMediaUrl("acme/site1/0a1b2c3d-cat.png")).toBe("/media/acme/site1/0a1b2c3d-cat.png")
    expect(stableMediaUrl("/acme/site1/x.png")).toBe("/media/acme/site1/x.png")
  })

  it("stripSigningParams keeps unsigned URLs byte-identical and unrelated params", () => {
    const plain = "https://example.com/a.png?Expires=never&w=200"
    expect(stripSigningParams(plain)).toBe(plain)
    expect(stripSigningParams("/media/acme/s/x.png")).toBe("/media/acme/s/x.png")
    expect(stripSigningParams("https://cdn.test/a.png?w=200&X-Amz-Signature=x&Signature=y&Expires=1#f")).toBe(
      "https://cdn.test/a.png?w=200#f"
    )
    expect(stripSigningParams("https://cdn.test/a.png?x-amz-security-token=t")).toBe("https://cdn.test/a.png")
  })
})
