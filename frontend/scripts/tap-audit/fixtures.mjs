// Mock data for the tap-audit harness (ported from JIN-179's /tmp/jin179-app/fixtures.mjs).
// A fictional tenant "northwind"; no real customer data.
export const SUB = "3f9c2a10-7b6e-4d1a-9c55-2a1e8f0b7d42"
const now = "2026-12-10T15:24:00Z"
const iso = (d) => `2026-${d}T10:00:00Z`

export const sites = [
  {
    id: "site_7Hk2pQ", name: "Northwind Studio", slug: "northwind", status: "published",
    template_id: "business-generic", template_version: 3, template_update_available: true,
    base_renderer: "business-generic", editor: "blocks",
    branding: { primary_color: "#1f6f5c", font_family: "Inter" },
    style: { primary: "#1f6f5c", accent: "#e0a526", bg: "#fbfaf7", text: "#1b1f24", heading_font: "playfair-display", body_font: "source-sans-3", radius: "md", spacing: "normal", button: "solid" },
    nav: { auto_add: true, items: [ { link: { kind: "home" } }, { link: { kind: "page", path: "work" } }, { label: "Studio", children: [ { link: { kind: "page", path: "about" } }, { link: { kind: "page", path: "services" } } ] }, { link: { kind: "blog" } }, { label: "Contact", link: { kind: "page", path: "contact" } } ] },
    header: { show_logo: true, nav_style: "inline" }, footer: { text: "© 2026 Northwind Studio", links: [ { label: "Instagram", link: { kind: "external", url: "https://instagram.com/northwind" } } ] },
    page_order: ["about", "work", "services", "contact"], home_page: null,
    published_at: "2026-12-08T18:02:11Z", published_version: 14,
    created_at: iso("03-02"), updated_at: now,
  },
  {
    id: "site_Q9xR4m", name: "Northwind Journal", slug: "journal", status: "draft",
    template_id: "personal-tech", template_version: 1, template_update_available: false,
    base_renderer: "personal-tech", editor: "richtext",
    branding: {}, style: {},
    published_at: null, published_version: null,
    created_at: iso("11-20"), updated_at: "2026-12-12T09:41:00Z",
  },
]

export const templates = [
  { slug: "business-generic", name: "Business", description: "A clean multi-page site for studios, agencies and small companies.", tier_required: "free", base_renderer: "business-generic", published_version: 4, components: { pages: ["home", "about", "services", "contact"] } },
  { slug: "personal-tech", name: "Personal (Tech)", description: "Blog-first layout for developers and writers.", tier_required: "free", base_renderer: "personal-tech", published_version: 2, components: { pages: ["home", "blog", "about"] } },
  { slug: "musician-band", name: "Band", description: "Shows, releases and a media gallery for musicians.", tier_required: "pro", base_renderer: "musician-band", published_version: 5, components: { pages: ["home", "events", "gallery"] } },
  { slug: "personal-resume", name: "Résumé", description: "A one-page CV with experience and projects.", tier_required: "free", base_renderer: "personal-resume", published_version: 1, components: { pages: ["home"] } },
  { slug: "atelier", name: "Atelier", description: "Editorial portfolio with large imagery.", tier_required: "business", base_renderer: "business-generic", published_version: 2, components: { pages: ["home", "work", "about"] } },
]

const homeDoc = {
  schema: 1,
  root: { props: { title: "Home", meta_description: "Northwind Studio designs calm, useful products." } },
  content: [
    { type: "Hero", props: { id: "Hero-1", heading: "We design calm, useful products", subheading: "Northwind is a small studio in Portland working with teams on brand, web and product.", image: null, cta: { label: "See our work", link: { kind: "page", path: "work" } }, align: "center" } },
    { type: "RichText", props: { id: "RichText-1", html: "<h2>What we do</h2><p>Brand identity, websites and product design for companies that care about craft. We keep teams small and timelines honest.</p>", legacy: false } },
    { type: "CallToAction", props: { id: "CTA-1", heading: "Start a project", text: "Tell us what you're working on.", button: { label: "Contact us", link: { kind: "page", path: "contact" } }, variant: "primary" } },
    { type: "PostList", props: { id: "PostList-1", heading: "Latest notes", count: 3 } },
  ],
}

export const pages = [
  { path: "_home", title: "Home", body: "", status: "PUBLISHED", published_at: "2026-12-08T18:02:11Z", created_at: iso("03-02"), updated_at: now, doc: homeDoc },
  { path: "about", title: "About", body: "<p>We are a five-person studio.</p>", status: "PUBLISHED", published_at: "2026-12-01T12:00:00Z", created_at: iso("03-04"), updated_at: "2026-12-01T12:00:00Z", doc: { schema: 1, root: { props: { title: "About" } }, content: [{ type: "RichText", props: { id: "rt-a", html: "<h2>About Northwind</h2><p>We are a five-person studio founded in 2019. We work with founders, nonprofits and in-house teams.</p><p>Our process is collaborative and transparent.</p>", legacy: false } }, { type: "Divider", props: { id: "d1" } }, { type: "Columns", props: { id: "c1", count: 2, col_0: [{ type: "RichText", props: { id: "rt-b", html: "<h3>Design</h3><p>Brand, web, product.</p>" } }], col_1: [{ type: "RichText", props: { id: "rt-c", html: "<h3>Build</h3><p>Fast static sites.</p>" } }] } }] } },
  { path: "work", title: "Work", body: "", status: "PUBLISHED", published_at: "2026-11-20T12:00:00Z", created_at: iso("03-05"), updated_at: "2026-11-20T12:00:00Z" },
  { path: "services", title: "Services", body: "<p>Brand, web, product.</p>", status: "DRAFT", published_at: null, created_at: iso("10-05"), updated_at: "2026-12-11T08:10:00Z" },
  { path: "contact", title: "Contact", body: "<p>hello@northwind.studio</p>", status: "PUBLISHED", published_at: "2026-11-02T12:00:00Z", created_at: iso("03-06"), updated_at: "2026-11-02T12:00:00Z" },
]

export const posts = [
  { id: "post_1", slug: "designing-for-calm", title: "Designing for calm", body: "<p>Notes on restraint.</p>", status: "PUBLISHED", published_at: "2026-11-28T10:00:00Z", created_at: iso("11-27"), updated_at: iso("11-28") },
  { id: "post_2", slug: "our-2027-roadmap", title: "Our 2027 roadmap", body: "<p>Draft.</p>", status: "DRAFT", published_at: null, created_at: iso("12-09"), updated_at: iso("12-12") },
  { id: "post_3", slug: "case-study-harbor", title: "Case study: Harbor Coffee", body: "<p>A rebrand.</p>", status: "PUBLISHED", published_at: "2026-10-14T10:00:00Z", created_at: iso("10-10"), updated_at: iso("10-14") },
]
export const events = [
  { id: "ev_1", title: "Portland Design Week talk", event_date: "2027-01-22", venue: "Leftbank Annex", location: "Portland, OR", status: "PUBLISHED", published_at: iso("12-01"), created_at: iso("12-01"), updated_at: iso("12-01") },
]
export const media = [
  { id: "m_1", s3_key: "northwind/site_7Hk2pQ/media/studio.jpg", caption: "The studio", sort_order: 1, status: "PUBLISHED", published_at: iso("11-01"), created_at: iso("11-01"), updated_at: iso("11-01") },
  { id: "m_2", s3_key: "northwind/site_7Hk2pQ/media/harbor.jpg", caption: "Harbor Coffee packaging", sort_order: 2, status: "PUBLISHED", published_at: iso("11-01"), created_at: iso("11-01"), updated_at: iso("11-01") },
]

export const tenantMeta = {
  tenant_slug: "northwind", name: "Northwind Studio", tier: "pro", owner_sub: SUB,
  module_overrides: {},
  resolved_features: { custom_domains: true, advanced_analytics: true, updates_blog: true, events_shows: true, media_gallery: true, branding: true },
  created_at: iso("03-01"), updated_at: now,
}

export const users = [
  { sub: SUB, email: "maya@northwind.studio", name: "Maya Chen", role: "admin", type: "cognito", created_at: iso("03-01") },
  { sub: "8b1d0e44-1111-4c2b-8f00-7d2f1a3b9c01", email: "leo@northwind.studio", name: "Leo Park", role: "manager", type: "cognito", created_at: iso("04-12") },
  { sub: "c4e8a9f2-2222-4b7d-9a11-3e5f6d7c8b02", email: "ana.ruiz@example.com", name: "Ana Ruiz", role: "member", type: "cognito", created_at: iso("09-30") },
]
export const tusers = [
  { username: "frontdesk", display_name: "Front desk", role: "editor", created_at: iso("10-02") },
]
export const roles = [
  { name: "editor", permissions: { sites: true, domains: false, analytics: true, settings: false, users: false }, created_at: iso("10-01") },
]

export const domains = [
  { domain: "northwind.studio", site_id: "site_7Hk2pQ", status: "ACTIVE", cname_target: "proxy.echonin9.com", cf_status: "active", ssl_status: "active", www_domain: "www.northwind.studio", www_status: "ACTIVE", validation_records: [], created_at: iso("03-10"), updated_at: iso("03-11") },
  { domain: "journal.northwind.studio", site_id: "site_Q9xR4m", status: "PENDING_VALIDATION", cname_target: "proxy.echonin9.com", cf_status: "pending", ssl_status: "pending_validation",
    validation_records: [
      { type: "TXT", name: "_cf-custom-hostname.journal.northwind.studio", value: "5c1e8f0a-6d2b-4e9a-b1c3-7f8e9d0a1b2c", purpose: "ownership" },
      { type: "TXT", name: "_acme-challenge.journal.northwind.studio", value: "q8Zt3XkYb2nR1sV0wL9mPc4dF7hJ6gA5eU-iO", purpose: "ssl" },
    ], verification_errors: [], created_at: iso("12-12"), updated_at: iso("12-12") },
]

const days = []
for (let i = 29; i >= 0; i--) {
  const d = new Date(Date.UTC(2026, 11, 13 - i))
  days.push({ date: d.toISOString().slice(0, 10), count: Math.round(180 + 60 * Math.sin(i / 3) + (i % 7 === 0 ? 90 : 0) + (30 - i) * 2) })
}
export const analytics = {
  period: "30d", page_views_over_time: days,
  total_page_views: days.reduce((a, b) => a + b.count, 0), unique_visitors: 2381,
  top_pages: [{ path: "/", views: 3120 }, { path: "/work", views: 1204 }, { path: "/about", views: 811 }, { path: "/blog/designing-for-calm", views: 640 }, { path: "/contact", views: 302 }],
}

export const tenants = [{ slug: "northwind", name: "Northwind Studio", role: "admin" }]

// --- superadmin (added for JIN-183 D0) ------------------------------------------------------
export const adminTenants = [
  { slug: "northwind", name: "Northwind Studio", tier: "pro" },
  { slug: "riverside", name: "Riverside Bakery", tier: "free" },
  { slug: "harbor", name: "Harbor Coffee", tier: "business" },
]
export const adminTenantDetail = (slug) => {
  const t = adminTenants.find((x) => x.slug === slug)
  if (!t) return null
  const mods = { custom_domains: true, advanced_analytics: true, updates_blog: true, events_shows: true, media_gallery: true, branding: true }
  return { ...t, owner_sub: SUB, owner_email: "maya@northwind.studio", module_overrides: {}, tier_defaults_by_tier: { FREE: { ...mods, custom_domains: false, advanced_analytics: false }, PRO: mods, BUSINESS: mods }, created_at: iso("03-01"), updated_at: now }
}
export const adminStats = { total_users: 14, total_tenants: 3, total_cognito_users: 11, total_tenant_users: 3 }
export const adminUsers = {
  platform_admins: [{ type: "cognito", sub: SUB, email: "maya@northwind.studio", name: "Maya Chen", role: "superadmin", is_superadmin: true }],
  users_by_tenant: {
    northwind: users.map((u) => ({ type: "cognito", sub: u.sub, email: u.email, name: u.name, role: u.role })).concat([{ type: "tenant_user", username: "frontdesk", display_name: "Front desk", role: "editor" }]),
    riverside: [{ type: "cognito", sub: "d1", email: "sam@riverside.example", name: "Sam Ortiz", role: "admin" }],
  },
  orphaned: [{ type: "cognito", sub: "e1", email: "old@example.com", name: "Old account", role: null }],
}
export const adminTemplates = templates.map((t, i) => ({ ...t, latest_version: t.published_version, deprecated: i === 3, created_at: iso("02-01"), updated_at: iso("12-01") }))
export const adminTemplateDetail = (slug) => {
  const t = adminTemplates.find((x) => x.slug === slug)
  return t ? { ...t, versions: Array.from({ length: t.latest_version }, (_, i) => ({ version: i + 1, created_at: iso("1" + (i % 2) + "-0" + (i + 1)), published: i + 1 === t.published_version })) } : null
}
export const adminTemplateVersion = (slug, version) => ({
  version, schema: 1, created_at: iso("12-01"),
  components: (templates.find((x) => x.slug === slug) || templates[0]).components,
  header: { show_logo: true, nav_style: "inline" }, footer: { text: "© 2026" },
})
export const edgeKvs = {
  entries: [
    { hostname: "northwind.echo9.net", tenant: "northwind", site_id: "site_7Hk2pQ" },
    { hostname: "northwind.studio", tenant: "northwind", site_id: "site_7Hk2pQ" },
    { hostname: "journal.northwind.studio", tenant: "northwind", site_id: "site_Q9xR4m" },
  ],
  domains: domains.map((d) => ({ domain: d.domain, tenant_slug: "northwind", site_id: d.site_id, status: d.status, cf_status: d.cf_status, ssl_status: d.ssl_status })),
}
