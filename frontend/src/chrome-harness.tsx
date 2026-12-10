// Local screenshot harness for T-49. NOT COMMITTED. Preview HTML comes from the real Python
// chrome_preview via /tmp/t49-harness/server.py on :8766.
import { createRoot } from "react-dom/client"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import "./index.css"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import type { TenantApi } from "@/lib/api-client"
import { SiteMenuPanel } from "@/pages/site-menu"
import { HeaderFooterPanel } from "@/pages/site-header-footer"
import type { Site } from "@/lib/api"

const q = new URLSearchParams(location.search)
const j = (k: string) => (q.get(k) ? JSON.parse(q.get(k)!) : undefined)
const renderer = q.get("renderer") || "business-generic"
const saved = { header: j("header"), footer: j("footer"), nav: j("nav") }
const site = { id: "s1", name: "Northwind Studio", slug: "northwind", status: "DRAFT", created_at: "", updated_at: "", ...saved, branding: j("branding") } as Site
const api = {
  tenantSlug: "acme",
  impersonate: false,
  async request(_path: string, opts: { body?: unknown } = {}) {
    const r = await fetch("http://127.0.0.1:8766/preview", { method: "POST", body: JSON.stringify({ ...(opts.body as object), __saved: saved }) })
    const data = await r.json()
    return r.ok ? { ok: true, status: 200, data } : { ok: false, status: r.status, error: data.error, path: data.path }
  },
} as unknown as TenantApi
const pages = ["about", "services", "work", "team", "contact", "privacy"].map((p) => ({ path: p, title: p[0].toUpperCase() + p.slice(1) }))
const common = { site, pages, posts: [], cssHref: `/__harness__/${renderer}.css`, css: "", canEdit: true, backTo: "/acme/sites/s1/edit" }
const onSave = async (b: unknown) => {
  ;(window as unknown as { __saved: unknown }).__saved = b
  return { ok: true }
}
const router = createMemoryRouter([
  {
    path: "/",
    element: (
      <div className="min-h-dvh bg-background">
        {q.get("page") === "hf" ? <HeaderFooterPanel {...common} onSave={onSave} /> : <SiteMenuPanel {...common} onSave={onSave} />}
      </div>
    ),
  },
])
createRoot(document.getElementById("root")!).render(
  <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api }}>
    <RouterProvider router={router} />
  </TenantScopeContext.Provider>,
)
