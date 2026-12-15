/**
 * Site style panel (T-46, ADR-0004 §1). Full page: controls on the left, a live preview of the
 * site on the right using the published CSS. Replaces the old three-field branding card; the
 * logo upload lives here too.
 *
 * Every control writes a §1.1 value (closed enum, catalogue font key or #rrggbb). Python renders
 * the site; the preview uses the canvas stylesheet plus the Python mirrors (style-form.ts).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Link, useParams } from "react-router-dom"
import { FileQuestion, ImageIcon, RotateCcw, Trash2, TriangleAlert, Upload } from "lucide-react"
import { Button } from "@/components/ui/button"
import { EmptyState, LoadingState, Notice } from "@/components/page"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { useSiteCrumb } from "@/context/site-crumb-context"
import { FeatureGate } from "@/components/feature-gate"
import { ModuleLocked } from "@/components/module-locked"
import { useTenantScope } from "@/context/tenant-scope-context"
import { useTenantRole } from "@/hooks/use-tenant-role"
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes-guard"
import { fetchSite, fetchTemplates, fetchUploadUrl, getToken, updateSite, type Site } from "@/lib/api"
import { cn } from "@/lib/utils"
import { derivePalette, effectiveColors, onColor, type SiteStyle } from "@/editor/site-style"
import { matchingPairing, matchingPalette } from "@/editor/style-presets"
import {
  contrastWarnings,
  initialStyleForm,
  previewCss,
  sameStyle,
  styleCssHref,
  stylePayload,
  templateDefaults,
  type StylePayload,
} from "@/editor/style-form"
import {
  ColorField,
  EnumPicker,
  FontPicker,
  PairingPicker,
  PalettePicker,
  type Option,
} from "@/components/site-style/style-controls"
import { StylePreview } from "@/components/site-style/style-preview"

const COLOR_FIELDS = [
  { key: "primary", label: "Primary", hint: "Buttons, links, highlights" },
  { key: "secondary", label: "Secondary", hint: "Second buttons, details" },
  { key: "accent", label: "Accent", hint: "Small touches, focus rings" },
  { key: "bg", label: "Background", hint: "Page background" },
  { key: "text", label: "Text", hint: "Body text and headings" },
] as const

// Visuals for the closed enums (ADR-0004 §1.1); "default"/"solid" mean unset and are never stored.
const RADIUS_OPTIONS: Option<"default" | "none" | "sm" | "md" | "lg">[] = (
  [
    ["default", "Template", null],
    ["none", "Square", "0"],
    ["sm", "Subtle", "4px"],
    ["md", "Rounded", "8px"],
    ["lg", "Soft", "16px"],
  ] as const
).map(([value, label, r]) => ({
  value,
  label,
  visual: (
    <span
      className={cn("size-8 border-2 border-foreground/70 bg-background", r === null && "border-dashed")}
      style={{ borderRadius: r ?? "6px" }}
    />
  ),
}))

const SPACING_OPTIONS: Option<"default" | "compact" | "normal" | "relaxed">[] = (
  [
    ["default", "Template", null],
    ["compact", "Compact", 2],
    ["normal", "Normal", 4],
    ["relaxed", "Airy", 7],
  ] as const
).map(([value, label, gap]) => ({
  value,
  label,
  visual: (
    <span className="flex w-10 flex-col" style={{ gap: gap === null ? 4 : gap }}>
      {[0, 1, 2].map((i) => (
        <span key={i} className={cn("h-1.5 rounded-full bg-foreground/60", gap === null && "bg-foreground/30")} />
      ))}
    </span>
  ),
}))

function buttonOptions(primary: string, onPrimary: string, tint: string, ink: string): Option<"solid" | "outline" | "pill" | "soft">[] {
  const base = "inline-flex h-6 items-center px-2.5 text-[11px] font-semibold"
  return [
    { value: "solid", label: "Solid", visual: <span className={cn(base, "rounded")} style={{ background: primary, color: onPrimary }}>Book</span> },
    {
      value: "outline",
      label: "Outline",
      visual: <span className={cn(base, "rounded border-2")} style={{ borderColor: primary, color: ink }}>Book</span>,
    },
    { value: "pill", label: "Pill", visual: <span className={cn(base, "rounded-full")} style={{ background: primary, color: onPrimary }}>Book</span> },
    { value: "soft", label: "Soft", visual: <span className={cn(base, "rounded")} style={{ background: tint, color: ink }}>Book</span> },
  ]
}

export interface StylePanelSite {
  id: string
  name: string
  style?: unknown
  branding?: Record<string, unknown> | null
}

function Section({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <section className="space-y-4 border-b pb-7 last:border-b-0 last:pb-0">
      <div className="space-y-0.5">
        <h2 className="text-base font-semibold tracking-tight text-foreground">{title}</h2>
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
      </div>
      {children}
    </section>
  )
}

export function SiteStylePanel({
  site,
  renderer,
  cssHref,
  canEdit,
  onSave,
  onUploadLogo,
}: {
  site: StylePanelSite
  /** Python renderer behind the site's template (palette_css, default colours). */
  renderer: string
  cssHref: string
  canEdit: boolean
  onSave: (body: StylePayload) => Promise<boolean>
  onUploadLogo: (file: File) => Promise<string | null>
}) {
  const initial = useMemo(() => initialStyleForm(site), [site])
  const [baseline, setBaseline] = useState(initial)
  const [style, setStyle] = useState<SiteStyle>(initial.style)
  const [logo, setLogo] = useState(initial.logo)
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [savedAt, setSavedAt] = useState<number | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    setBaseline(initial)
    setStyle(initial.style)
    setLogo(initial.logo)
  }, [initial])

  const styleDirty = !sameStyle(baseline.style, style)
  const dirty = styleDirty || baseline.logo !== logo
  const guard = useUnsavedChangesGuard(dirty && !saving)

  const defaults = templateDefaults(renderer)
  const eff = effectiveColors(style, null, null, defaults)
  const derived = derivePalette(eff.primary, eff.bg, eff.text)
  const warnings = contrastWarnings(style, defaults)
  // A legacy site keeps its legacy look in the preview until a style value changes.
  const css = useMemo(
    () => (baseline.legacy && !styleDirty ? previewCss(null, site.branding ?? null, renderer) : previewCss(style, null, renderer)),
    [baseline.legacy, styleDirty, site.branding, renderer, style],
  )
  const palette = matchingPalette(style)
  const pairing = matchingPairing(style)

  const set = useCallback(<K extends keyof SiteStyle>(key: K, value: SiteStyle[K] | undefined) => {
    setSavedAt(null)
    setStyle((s) => {
      const next = { ...s }
      if (value === undefined || value === "") delete next[key]
      else next[key] = value
      return next
    })
  }, [])

  const save = async () => {
    const body = stylePayload(site, baseline, { style, logo })
    if (!body) return
    setSaving(true)
    setError(null)
    const ok = await onSave(body).catch(() => false)
    setSaving(false)
    if (!ok) {
      setError("Could not save the style. Check your connection and try again.")
      return
    }
    setBaseline({ style, logo, legacy: baseline.legacy && !body.style, unmatchedFont: body.style ? null : baseline.unmatchedFont })
    setSavedAt(Date.now())
  }

  const upload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ""
    if (!file) return
    setUploading(true)
    setError(null)
    const key = await onUploadLogo(file).catch(() => null)
    setUploading(false)
    if (key) {
      setLogo(key)
      setSavedAt(null)
    } else setError("Logo upload failed. Try again, or use a smaller image.")
  }

  return (
    <TenantPage className="max-w-[100rem]">
      {guard}
      <TenantPageHeader
        title="Site style"
        description="Colours, fonts and shapes for your whole site. Start from a palette and a font pairing, then make it yours."
        actions={
          canEdit && (
            <div className="flex flex-wrap items-center gap-2">
              <p aria-live="polite" className="text-sm text-muted-foreground">
                {saving ? "Saving…" : dirty ? "Unsaved changes" : savedAt ? "Saved. Publish to update the live site." : ""}
              </p>
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setStyle({})
                  setSavedAt(null)
                }}
                disabled={saving || Object.keys(style).length === 0}
              >
                <RotateCcw />
                Reset to template defaults
              </Button>
              <Button type="button" onClick={() => void save()} disabled={!dirty || saving}>
                {saving ? "Saving…" : "Save style"}
              </Button>
            </div>
          )
        }
      />
      {error && <Notice tone="danger">{error}</Notice>}

      <div className="grid gap-6 lg:grid-cols-[minmax(22rem,30rem)_minmax(0,1fr)] lg:items-start">
        <fieldset disabled={!canEdit || saving} className="min-w-0 space-y-7 rounded-xl border bg-card p-5 shadow-card sm:p-6">
          <legend className="sr-only">Style settings</legend>

          <Section title="Logo" description="Shown in your site header.">
            <div className="flex items-center gap-4">
              <div className="flex size-16 shrink-0 items-center justify-center overflow-hidden rounded-md border bg-muted">
                {logo ? (
                  <img src={`/media/${logo}`} alt="Current logo" className="size-full object-contain" />
                ) : (
                  <ImageIcon className="size-7 text-muted-foreground" aria-hidden />
                )}
              </div>
              <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={(e) => void upload(e)} tabIndex={-1} />
              <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" size="sm" disabled={uploading} onClick={() => fileRef.current?.click()}>
                  <Upload />
                  {uploading ? "Uploading…" : logo ? "Replace logo" : "Upload logo"}
                </Button>
                {logo && (
                  <Button type="button" variant="ghost" size="sm" onClick={() => setLogo("")}>
                    <Trash2 />
                    Remove
                  </Button>
                )}
              </div>
            </div>
          </Section>

          <Section title="Colours">
            <PalettePicker
              selected={palette?.id ?? null}
              onPick={(p) => {
                setSavedAt(null)
                setStyle((s) => ({ ...s, ...p.colors }))
              }}
            />
            <div className="space-y-3 pt-1">
              {COLOR_FIELDS.map((f) => (
                <ColorField
                  key={f.key}
                  label={f.label}
                  hint={f.hint}
                  value={style[f.key]}
                  fallback={f.key === "secondary" || f.key === "accent" ? defaults[f.key] ?? eff.primary : eff[f.key]}
                  onChange={(v) => set(f.key, v)}
                />
              ))}
            </div>
            <div aria-live="polite" className="space-y-2 empty:hidden">
              {warnings.map((w) => (
                <div key={w.id} className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm text-foreground">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                  <p>{w.message}</p>
                </div>
              ))}
            </div>
          </Section>

          <Section title="Fonts">
            <PairingPicker
              selected={pairing?.id ?? null}
              onPick={(p) => {
                setSavedAt(null)
                setStyle((s) => ({ ...s, heading_font: p.heading_font, body_font: p.body_font }))
              }}
            />
            <div className="grid gap-4 pt-1 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
              <FontPicker role="heading" label="Heading font" value={style.heading_font} onChange={(k) => set("heading_font", k)} />
              <FontPicker role="body" label="Body font" value={style.body_font} onChange={(k) => set("body_font", k)} />
            </div>
            {baseline.legacy && baseline.unmatchedFont && !style.body_font && (
              <Notice tone="info">
                Your current font “{baseline.unmatchedFont}” isn’t in the font list. Pick a body font to replace it.
              </Notice>
            )}
          </Section>

          <Section title="Shape and rhythm">
            <EnumPicker
              label="Corners"
              value={style.radius ?? "default"}
              options={RADIUS_OPTIONS}
              onChange={(v) => set("radius", v === "default" ? undefined : v)}
            />
            <EnumPicker
              label="Spacing"
              hint="Space between sections and blocks."
              value={style.spacing ?? "default"}
              options={SPACING_OPTIONS}
              onChange={(v) => set("spacing", v === "default" ? undefined : v)}
              cols="grid-cols-4"
            />
            <EnumPicker
              label="Buttons"
              value={style.button ?? "solid"}
              options={buttonOptions(eff.primary, onColor(eff.primary), derived.tint, derived.primary_ink)}
              onChange={(v) => set("button", v === "solid" ? undefined : v)}
              cols="grid-cols-4"
            />
          </Section>
        </fieldset>

        <StylePreview
          cssHref={cssHref}
          css={css}
          siteName={site.name}
          logoUrl={logo ? `/media/${logo}` : null}
          className={cn(
            "order-first h-[16rem] sm:h-[28rem] lg:sticky lg:top-20 lg:order-none lg:h-[calc(100dvh-8rem)] lg:min-h-[32rem]",
            // Phones: stick below the 56 px app header (not over it); on short screens don't stick at all,
            // or the panel would cover the middle of the screen.
            "max-lg:[@media(min-height:701px)]:sticky max-lg:top-14 max-lg:[@media(min-height:701px)]:z-10",
          )}
        />
      </div>
    </TenantPage>
  )
}

/** Route: /:tenantSlug/sites/:siteId/style */
export function SiteStylePage() {
  const { siteId = "" } = useParams<{ siteId: string }>()
  const { api, basePath } = useTenantScope()
  const { canEdit } = useTenantRole()
  const [site, setSite] = useState<Site | null | undefined>(undefined)
  const [renderer, setRenderer] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const token = await getToken()
      const s = await fetchSite(api, token, siteId).catch(() => null)
      // Renderer: the site's read-only base_renderer (T-46b; resolved like publish, so forks and
      // data-only / deprecated / above-tier templates resolve), else the templates list (API
      // without base_renderer), else the template slug. No template -> the default renderer.
      let r = s?.base_renderer || ""
      if (!r && s?.template_id) {
        const slug = s.template_id
        const templates = await fetchTemplates(api, token).catch(() => [])
        r = templates.find((t) => t.slug === slug)?.base_renderer || slug
      }
      if (cancelled) return
      setRenderer(r || "business-generic")
      setSite(s)
    })()
    return () => {
      cancelled = true
    }
  }, [api, siteId])

  const onSave = useCallback(
    async (body: StylePayload) => {
      const token = await getToken()
      const updated = await updateSite(api, token, siteId, body)
      if (updated) setSite(updated)
      return !!updated
    },
    [api, siteId],
  )

  const onUploadLogo = useCallback(
    async (file: File) => {
      const token = await getToken()
      const resp = await fetchUploadUrl(api, token, siteId, { content_length: file.size, filename: file.name })
      if (!resp) return null
      const form = new FormData()
      Object.entries(resp.fields).forEach(([k, v]) => form.append(k, v))
      form.append("file", file)
      const res = await fetch(resp.url, { method: "POST", body: form })
      return res.ok ? resp.key : null
    },
    [api, siteId],
  )

  // The breadcrumb's site name; the sub-nav and crumb replace the old eyebrow and back link (JIN-192).
  useSiteCrumb(site === undefined || renderer === null ? undefined : site)
  if (site === undefined || renderer === null)
    return (
      <TenantPage>
        <LoadingState label="Loading site style…" />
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
    <FeatureGate feature="branding" fallback={<TenantPage><ModuleLocked feature="branding" /></TenantPage>}>
      <SiteStylePanel
        site={site as StylePanelSite}
        renderer={renderer}
        cssHref={styleCssHref(site)}
        canEdit={canEdit}
        onSave={onSave}
        onUploadLogo={onUploadLogo}
      />
    </FeatureGate>
  )
}
