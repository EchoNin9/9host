/**
 * Full-page template gallery for a site (ADR-0003 UX rule: no side sheet for template
 * picking). Each card previews the template's own sample page (JIN-189: components/template-samples)
 * on its real published CSS (GET /api/templates/{slug}/css?version=), in a sandboxed srcdoc iframe
 * without scripts.
 */
import { useEffect, useState } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { Check, FileQuestion } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { EmptyState, LoadingState, Notice } from "@/components/page"
import { TierBadge } from "@/components/status-badges"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { useSiteCrumb } from "@/context/site-crumb-context"
import { useTenantScope } from "@/context/tenant-scope-context"
import { useTenantRole } from "@/hooks/use-tenant-role"
import { useSites } from "@/hooks/use-sites"
import { TemplateSamplePreview } from "@/components/template-samples/template-sample-preview"
import { previewCss } from "@/editor/style-form"
import { templateCssUrl } from "@/lib/api-client"
import { fetchTemplates, getToken, type Template } from "@/lib/api"

/** The template's own sample page (JIN-189 C1) on its published CSS plus the derived brand colours. */
function TemplatePreview({ template, siteName }: { template: Template; siteName: string }) {
  const renderer = template.base_renderer || template.slug
  return (
    <TemplateSamplePreview
      className="border-b"
      renderer={renderer}
      cssHref={templateCssUrl(template.slug, template.published_version)}
      css={previewCss(null, null, renderer)}
      siteName={siteName}
    />
  )
}

export function SiteTemplateGallery() {
  const { siteId = "" } = useParams<{ siteId: string }>()
  const [params] = useSearchParams()
  const isNewSite = params.get("new") === "1"
  const navigate = useNavigate()
  const { api, basePath } = useTenantScope()
  const { canEdit } = useTenantRole()
  const { sites, loading, update } = useSites()
  const [templates, setTemplates] = useState<Template[] | null>(null)
  const [saving, setSaving] = useState<string | null>(null)
  // JIN-187: one primary at a time. Only the hovered or focused card's button is primary (state, not
  // group-hover classes, so data-variant stays true and a disabled button is never coloured).
  const [activeSlug, setActiveSlug] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const site = sites.find((s) => s.id === siteId)
  const doneTo = `${basePath}/sites/${siteId}/edit`
  useSiteCrumb(loading ? undefined : (site ?? null))

  useEffect(() => {
    let cancelled = false
    void getToken()
      .then((token) => fetchTemplates(api, token))
      .then((list) => !cancelled && setTemplates(list))
    return () => {
      cancelled = true
    }
  }, [api])

  const choose = async (slug: string) => {
    setSaving(slug)
    setError(null)
    const updated = await update(siteId, { template_id: slug })
    setSaving(null)
    if (updated) navigate(doneTo)
    else setError("Could not change the template. Try again.")
  }

  if (loading || templates === null)
    return (
      <TenantPage>
        <LoadingState label="Loading templates…" />
      </TenantPage>
    )
  if (!site)
    return (
      <TenantPage>
        <EmptyState
          icon={FileQuestion}
          title="Site not found"
          description="It may have been deleted, or the link is out of date."
          action={
            <Button asChild variant="outline">
              <Link to={`${basePath}/sites`}>Back to sites</Link>
            </Button>
          }
        />
      </TenantPage>
    )

  return (
    <TenantPage className="max-w-[100rem]">
      <TenantPageHeader
        // The new-site step keeps its back link to Sites; otherwise the crumb and sub-nav carry it (JIN-192).
        back={isNewSite ? { to: `${basePath}/sites`, label: "Sites" } : undefined}
        title={isNewSite ? "Choose a template" : "Change template"}
        description="The template sets your site’s look: fonts, colours, header and footer. Your pages and posts are kept when you switch; publish again to apply it."
        actions={
          isNewSite && (
            <Button asChild variant="outline">
              <Link to={doneTo}>Decide later</Link>
            </Button>
          )
        }
      />
      {error && <Notice tone="danger">{error}</Notice>}
      {templates.length === 0 ? (
        <EmptyState icon={FileQuestion} title="No templates available" description="Ask your platform admin to add one." />
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {templates.map((t) => {
            const current = site.template_id === t.slug
            return (
              <article
                key={t.slug}
                onMouseEnter={() => setActiveSlug(t.slug)}
                onMouseLeave={() => setActiveSlug((s) => (s === t.slug ? null : s))}
                onFocus={() => setActiveSlug(t.slug)}
                onBlur={(e) => {
                  if (e.currentTarget.contains(e.relatedTarget as Node | null)) return
                  setActiveSlug((s) => (s === t.slug ? null : s))
                }}
                className={`flex flex-col overflow-hidden rounded-lg border bg-card shadow-card ${
                  current ? "border-primary ring-2 ring-primary/25" : ""
                }`}
              >
                <TemplatePreview template={t} siteName={site.name} />
                <div className="flex flex-1 flex-col gap-2 p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-medium">{t.name}</h2>
                    {t.tier_required !== "FREE" && <TierBadge tier={t.tier_required} />}
                    {current && (
                      <Badge tone="success">
                        <Check /> Current
                      </Badge>
                    )}
                  </div>
                  <p className="line-clamp-3 flex-1 text-sm text-muted-foreground">{t.description}</p>
                  {canEdit && (
                    <Button
                      variant={!current && saving === null && activeSlug === t.slug ? "default" : "outline"}
                      disabled={current || saving !== null}
                      onClick={() => void choose(t.slug)}
                      aria-label={`Use the ${t.name} template`}
                    >
                      {saving === t.slug ? "Applying…" : current ? "In use" : "Use this template"}
                    </Button>
                  )}
                </div>
              </article>
            )
          })}
        </div>
      )}
    </TenantPage>
  )
}
