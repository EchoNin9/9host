/**
 * JIN-189 C1: each template has its own sample page in both template pickers (Change template
 * gallery, new-site "Choose a template"). The sample HTML is the Python render of the shared
 * template_sample_{renderer} golden, copied byte-for-byte; these tests catch drift.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import type { Template } from "@/lib/api"
import type { TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import { previewCss } from "@/editor/style-form"
import { SAMPLE_RENDERERS, sampleFor, templateSampleDocument } from "@/components/template-samples"
import { BASE_RENDERERS } from "@/lib/template-tokens"

const fixtureHtml = import.meta.glob("../../../api/tests/fixtures/blocks/template_sample_*.live.html", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>
const fixtureJson = import.meta.glob("../../../api/tests/fixtures/blocks/template_sample_*.json", { eager: true })
const sampleHtml = import.meta.glob("../components/template-samples/*.html", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>

const rendererOf = (path: string) => path.split("/").pop()!.replace(/^template_sample_/, "").replace(/\..*$/, "")

const HERO: Record<string, string> = Object.fromEntries(
  SAMPLE_RENDERERS.map((r) => [r, /<h2 class="b-hero__heading">([^<]+)<\/h2>/.exec(sampleFor(r).html)![1]])
)

const state = vi.hoisted(() => ({ templates: [] as Template[] }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getToken: async () => "t",
  fetchTemplates: async () => state.templates,
  validateSlug: async () => ({ available: true }),
}))
vi.mock("@/hooks/use-sites", () => ({
  useSites: () => ({
    sites: [{ id: "s1", name: "Riverside <Bakery>", template_id: "personal-tech" }],
    loading: false,
    update: vi.fn(),
  }),
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ role: "owner", canEdit: true }) }))

const { SiteTemplateGallery } = await import("@/pages/site-template-gallery")
const { NewSiteFlow } = await import("@/pages/new-site-flow")

const tpl = (slug: string, base_renderer = slug): Template =>
  ({ slug, name: slug, description: "", tier_required: "FREE", base_renderer, published_version: 5 }) as unknown as Template

afterEach(cleanup)

describe("template sample HTML", () => {
  it("each sample equals the Python render of its golden fixture, byte for byte", () => {
    const samples = Object.fromEntries(Object.entries(sampleHtml).map(([p, html]) => [rendererOf(p), html]))
    const goldens = Object.fromEntries(Object.entries(fixtureHtml).map(([p, html]) => [rendererOf(p), html]))
    expect(Object.keys(goldens).sort()).toEqual(Object.keys(samples).sort())
    for (const r of Object.keys(goldens)) {
      expect(samples[r], r).toBe(goldens[r])
      expect(sampleFor(r).html, r).toBe(goldens[r])
    }
  })

  it("SAMPLE_RENDERERS is the set of template_sample_* fixtures (live and draft)", () => {
    const fromFixtures = new Set(Object.keys(fixtureJson).map(rendererOf))
    expect([...SAMPLE_RENDERERS].sort()).toEqual([...fromFixtures].sort())
    expect(SAMPLE_RENDERERS.length).toBe(BASE_RENDERERS.length)
    for (const r of SAMPLE_RENDERERS) {
      expect(Object.keys(fixtureJson).some((p) => p.endsWith(`template_sample_${r}.draft.json`)), r).toBe(true)
    }
  })

  it("every sample has its own hero heading", () => {
    expect(new Set(Object.values(HERO)).size).toBe(SAMPLE_RENDERERS.length)
  })

  it("an unknown renderer falls back to business-generic", () => {
    expect(sampleFor("unknown")).toBe(sampleFor("business-generic"))
    expect(sampleFor("")).toBe(sampleFor("business-generic"))
  })
})

describe("templateSampleDocument", () => {
  const css = previewCss(null, null, "musician-band")
  const doc = templateSampleDocument({
    renderer: "musician-band",
    cssHref: "https://api.example/api/templates/musician-band/css?version=5",
    css,
    siteName: `Tom & "The <Tides>"`,
  })

  it("escapes the site name in the header and footer", () => {
    expect(doc).toContain('<h1 class="site-title">Tom &amp; &quot;The &lt;Tides&gt;&quot;</h1>')
    expect(doc).toContain("&copy; Tom &amp; &quot;The &lt;Tides&gt;&quot;</footer>")
    expect(doc).not.toContain("<Tides>")
  })

  it("links the template CSS, then the previewCss style block (derived brand colours)", () => {
    expect(css).toContain("--brand-")
    const link = doc.indexOf('<link rel="stylesheet" href="https://api.example/api/templates/musician-band/css?version=5">')
    const style = doc.indexOf(`<style>${css}</style>`)
    expect(link).toBeGreaterThan(-1)
    expect(style).toBeGreaterThan(link)
  })

  it("wraps the sample in the base_layout chrome with the sample's nav labels", () => {
    expect(doc).toContain('<html lang="en">')
    expect(doc).toContain('<div class="site-wrapper"><header class="site-header">')
    for (const label of sampleFor("musician-band").nav) expect(doc).toContain(`<li><a href="#">${label}</a></li>`)
    expect(doc).toContain(`<main class="main-content">\n${sampleFor("musician-band").html}</main>`)
  })
})

function frames(): HTMLIFrameElement[] {
  return Array.from(document.querySelectorAll("iframe"))
}

function expectDistinctSamples(list: HTMLIFrameElement[]) {
  expect(list).toHaveLength(SAMPLE_RENDERERS.length)
  SAMPLE_RENDERERS.forEach((r, i) => {
    const srcdoc = list[i].getAttribute("srcdoc") ?? ""
    expect(srcdoc, r).toContain(HERO[r])
    for (const other of SAMPLE_RENDERERS) if (other !== r) expect(srcdoc, `${r} vs ${other}`).not.toContain(HERO[other])
    expect(srcdoc).toContain(`/api/templates/${r}/css?version=5`)
    expect(srcdoc).toContain(previewCss(null, null, r))
    expect(list[i].getAttribute("sandbox")).toBe("")
    expect(list[i].getAttribute("tabindex")).toBe("-1")
    expect(list[i].closest("[inert]")).not.toBeNull()
  })
}

describe("both template pickers show each template's own sample", () => {
  it("Change template gallery", async () => {
    state.templates = SAMPLE_RENDERERS.map((r) => tpl(r))
    const router = createMemoryRouter([{ path: "/acme/sites/:siteId/template", element: <SiteTemplateGallery /> }], {
      initialEntries: ["/acme/sites/s1/template"],
    })
    render(
      <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}>
        <RouterProvider router={router} />
      </TenantScopeContext.Provider>
    )
    await screen.findByRole("heading", { name: "Change template" })
    expectDistinctSamples(frames())
    expect(frames()[0].getAttribute("srcdoc")).toContain("Riverside &lt;Bakery&gt;")
  })

  it("Change template gallery picks the sample by base_renderer", async () => {
    state.templates = [tpl("my-band-copy", "musician-band")]
    const router = createMemoryRouter([{ path: "/acme/sites/:siteId/template", element: <SiteTemplateGallery /> }], {
      initialEntries: ["/acme/sites/s1/template"],
    })
    render(
      <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}>
        <RouterProvider router={router} />
      </TenantScopeContext.Provider>
    )
    await screen.findByRole("heading", { name: "Change template" })
    const srcdoc = frames()[0].getAttribute("srcdoc") ?? ""
    expect(srcdoc).toContain(HERO["musician-band"])
    expect(srcdoc).toContain("/api/templates/my-band-copy/css?version=5")
  })

  it("new-site flow, Choose a template step", async () => {
    state.templates = SAMPLE_RENDERERS.map((r) => tpl(r))
    const router = createMemoryRouter([{ path: "/acme/sites", element: <NewSiteFlow onCancel={vi.fn()} /> }], {
      initialEntries: ["/acme/sites"],
    })
    render(
      <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}>
        <RouterProvider router={router} />
      </TenantScopeContext.Provider>
    )
    fireEvent.change(screen.getByRole("textbox", { name: "Site name" }), { target: { value: "Low Tide" } })
    await screen.findByText(/^Available:/, {}, { timeout: 2000 })
    fireEvent.click(screen.getByRole("button", { name: /^Next:/ }))
    await screen.findByRole("radio", { name: "musician-band template" })
    await waitFor(() => expect(frames()).toHaveLength(SAMPLE_RENDERERS.length))
    expectDistinctSamples(frames())
    expect(frames()[0].getAttribute("srcdoc")).toContain('<h1 class="site-title">Low Tide</h1>')
  })

  it("Change template gallery renders Business TierBadge for saas-product", async () => {
    state.templates = [{ ...tpl("saas-product"), tier_required: "BUSINESS" } as Template]
    const router = createMemoryRouter([{ path: "/acme/sites/:siteId/template", element: <SiteTemplateGallery /> }], {
      initialEntries: ["/acme/sites/s1/template"],
    })
    render(
      <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}>
        <RouterProvider router={router} />
      </TenantScopeContext.Provider>
    )
    await screen.findByRole("heading", { name: "Change template" })
    expect(screen.getByText("Business")).toBeTruthy()
  })
})
