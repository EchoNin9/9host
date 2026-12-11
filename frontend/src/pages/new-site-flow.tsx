/**
 * Guided new-site flow (T-57): name and address -> template -> look -> starter pages -> create.
 *
 * Opened from "New site" (Sites, `?new=1`). Each step keeps its choices when the owner goes back.
 * Previews are the real published CSS: the template's canvas stylesheet at its published version
 * plus previewCss() (the Python style mirrors), as in the Site style panel (T-46) and the pattern
 * previews (T-54). The API calls live in lib/new-site-setup.ts; nothing is published.
 *
 * "Skip setup, start blank" keeps the old quick path: create the site from its name and address,
 * then the template gallery.
 */
import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react"
import { useNavigate } from "react-router-dom"
import { Dialog } from "radix-ui"
import { ArrowLeft, ArrowRight, Check, CircleAlert, Eye, Loader2, RotateCcw, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { FormField, LoadingState, Notice } from "@/components/page"
import { TierBadge } from "@/components/status-badges"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { PairingPicker, PalettePicker } from "@/components/site-style/style-controls"
import { StylePreview } from "@/components/site-style/style-preview"
import { previewDocument } from "@/components/site-style/preview-document"
import { useTenantScope } from "@/context/tenant-scope-context"
import { buildEnv } from "@/editor/block-env"
import { PatternPreview, type PreviewStyle } from "@/editor/pattern-preview"
import { previewCss } from "@/editor/style-form"
import { PAIRINGS, PALETTES } from "@/editor/style-presets"
import { getFont } from "@/editor/fonts"
import type { SiteStyle } from "@/editor/site-style"
import { templateCssUrl } from "@/lib/api-client"
import { fetchTemplates, getToken, validateSlug, type SiteResponse, type Template } from "@/lib/api"
import {
  hasFailures,
  layoutPath,
  runSetup,
  slugFromName,
  styleFromLook,
  type SetupPlan,
  type SetupProgress,
  type StepState,
} from "@/lib/new-site-setup"
import { HOME_PAGE_PATH } from "@/lib/link-targets"
import { cn } from "@/lib/utils"
import { PAGE_LAYOUTS, PATTERNS_BY_ID, layoutBlocks, type PageLayout } from "@/patterns"
import { previewMediaRows, uploadPlaceholder } from "@/patterns/placeholder-media"

const STEPS = ["Name and address", "Template", "Look", "Starter pages", "Create"] as const
const SLUG_DEBOUNCE_MS = 400
const VALID_SLUG_RE = /^[a-z0-9-]*$/
type SlugStatus = "idle" | "checking" | "available" | "taken" | "invalid"


const HOME_LAYOUTS = PAGE_LAYOUTS.filter((l) => l.category === "home")
const OTHER_LAYOUTS = PAGE_LAYOUTS.filter((l) => l.category !== "home")
const BLANK_HOME = "blank"
/** Preselected home page: the classic layout (the most neutral), else the first home layout. */
const DEFAULT_HOME = (HOME_LAYOUTS.find((l) => l.id === "home-classic") ?? HOME_LAYOUTS[0])?.id ?? BLANK_HOME

const CARD =
  "flex w-full flex-col overflow-hidden rounded-lg border border-input bg-card text-left shadow-xs transition-[border-color,box-shadow] " +
  "hover:border-foreground/40 peer-checked:border-primary peer-checked:ring-2 peer-checked:ring-primary/30 " +
  "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-foreground"

/** A radio or checkbox drawn as a card; the native input keeps keyboard and screen-reader behaviour. */
function ChoiceCard({
  type,
  name,
  checked,
  label,
  describedBy,
  onChange,
  children,
  footer,
}: {
  type: "radio" | "checkbox"
  name: string
  checked: boolean
  label: string
  describedBy?: string
  onChange: () => void
  children: ReactNode
  footer?: ReactNode
}) {
  return (
    <li className="relative min-w-0">
      <label className="block cursor-pointer">
        <input
          type={type}
          className="peer sr-only"
          name={name}
          checked={checked}
          aria-label={label}
          aria-describedby={describedBy}
          onChange={onChange}
        />
        <span className={CARD}>{children}</span>
        {checked && (
          <span
            aria-hidden="true"
            className="absolute top-2 right-2 flex size-6 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-sm"
          >
            <Check className="size-3.5" />
          </span>
        )}
      </label>
      {footer}
    </li>
  )
}

function Stepper({ step, maxReached, locked, onGo }: { step: number; maxReached: number; locked: boolean; onGo: (i: number) => void }) {
  return (
    <nav aria-label="Setup progress">
      <p className="mb-2 text-sm text-muted-foreground sm:hidden">
        Step {step + 1} of {STEPS.length}: <span className="font-medium text-foreground">{STEPS[step]}</span>
      </p>
      <div className="mb-1 h-1 overflow-hidden rounded-full bg-muted sm:hidden" aria-hidden="true">
        <div className="h-full bg-primary transition-[width]" style={{ width: `${((step + 1) / STEPS.length) * 100}%` }} />
      </div>
      <ol className="hidden items-center gap-2 sm:flex">
        {STEPS.map((label, i) => {
          const done = i < step
          const current = i === step
          const reachable = !locked && i <= maxReached && !current
          const dot = (
            <span
              className={cn(
                "flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold",
                current && "border-primary bg-primary text-primary-foreground",
                done && "border-primary text-primary",
                !current && !done && "text-muted-foreground"
              )}
              aria-hidden="true"
            >
              {done ? <Check className="size-3.5" /> : i + 1}
            </span>
          )
          return (
            <li key={label} className="flex min-w-0 flex-1 items-center gap-2" aria-current={current ? "step" : undefined}>
              {reachable ? (
                <button
                  type="button"
                  onClick={() => onGo(i)}
                  className="flex min-w-0 items-center gap-2 rounded-md text-sm text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
                >
                  {dot}
                  <span className="truncate">{label}</span>
                </button>
              ) : (
                <span className={cn("flex min-w-0 items-center gap-2 text-sm", current ? "font-medium text-foreground" : "text-muted-foreground")}>
                  {dot}
                  <span className="truncate">{label}</span>
                </span>
              )}
              {i < STEPS.length - 1 && <span className="h-px min-w-4 flex-1 bg-border" aria-hidden="true" />}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}

function TemplateThumb({ cssHref, css, siteName }: { cssHref: string; css: string; siteName: string }) {
  return (
    <span className="relative block aspect-[4/3] overflow-hidden border-b bg-white">
      <iframe
        title=""
        sandbox="allow-same-origin"
        loading="lazy"
        tabIndex={-1}
        aria-hidden="true"
        srcDoc={previewDocument({ cssHref, siteName, logoUrl: null, css })}
        className="pointer-events-none absolute top-0 left-0 h-[250%] w-[250%] origin-top-left scale-[0.4] border-0"
      />
    </span>
  )
}

function LayoutPreviewDialog({
  layout,
  onClose,
  style,
  returnFocus,
}: {
  layout: PageLayout | null
  onClose: () => void
  style: PreviewStyle
  /** The Preview button that opened the dialog (there is no Dialog.Trigger to return focus to). */
  returnFocus: React.RefObject<HTMLElement | null>
}) {
  const env = useMemo(() => buildEnv({ media: previewMediaRows() }), [])
  return (
    <Dialog.Root open={!!layout} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/45" />
        <Dialog.Content
          onCloseAutoFocus={(e) => {
            e.preventDefault()
            returnFocus.current?.focus()
          }}
          className="fixed inset-2 z-50 flex flex-col overflow-hidden rounded-xl border bg-background shadow-2xl outline-none sm:inset-6 lg:inset-x-[max(1.5rem,calc((100vw-72rem)/2))]">
          <div className="flex items-start justify-between gap-4 border-b px-4 py-3 sm:px-6">
            <div className="min-w-0">
              <Dialog.Title className="text-lg font-semibold">{layout?.name}</Dialog.Title>
              <Dialog.Description className="text-sm text-muted-foreground">
                {layout && `${layout.description} Sections: ${layout.sections.map((id) => PATTERNS_BY_ID.get(id)?.name).filter(Boolean).join(", ")}.`}
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Close preview">
                <X className="size-4" />
              </Button>
            </Dialog.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto bg-muted/40 p-3 sm:p-6">
            {layout && (
              <PatternPreview
                blocks={layoutBlocks(layout)}
                env={env}
                style={style}
                fit="full"
                lazy={false}
                className="mx-auto max-w-5xl rounded-lg border shadow-sm"
              />
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

const STATE_ICON: Record<StepState, ReactNode> = {
  pending: <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden />,
  done: <Check className="size-4 text-success" aria-hidden />,
  failed: <CircleAlert className="size-4 text-destructive" aria-hidden />,
  skipped: <span className="block size-4 text-center text-muted-foreground" aria-hidden>–</span>,
}
const STATE_TEXT: Record<StepState, string> = { pending: "Waiting", done: "Done", failed: "Not set up", skipped: "Skipped" }

function ResultRow({ label, state, error }: { label: string; state: StepState; error?: string }) {
  return (
    <li className="flex items-start gap-3 py-2">
      <span className="mt-0.5">{STATE_ICON[state]}</span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm text-foreground">{label}</span>
        {error && <span className="block text-xs text-muted-foreground">{error}</span>}
      </span>
      <span className={cn("text-xs", state === "failed" ? "text-destructive" : "text-muted-foreground")}>{STATE_TEXT[state]}</span>
    </li>
  )
}

export function NewSiteFlow({ onCancel }: { onCancel: () => void }) {
  const { api, basePath, tenantSlug } = useTenantScope()
  const navigate = useNavigate()
  const uid = useId()

  const [step, setStep] = useState(0)
  const [maxReached, setMaxReached] = useState(0)
  // Step 1
  const [name, setName] = useState("")
  const [slug, setSlug] = useState("")
  const [slugEdited, setSlugEdited] = useState(false)
  const [slugStatus, setSlugStatus] = useState<SlugStatus>("idle")
  const [nameError, setNameError] = useState(false)
  // Step 2
  const [templates, setTemplates] = useState<Template[] | null>(null)
  const [templateId, setTemplateId] = useState<string | null>(null)
  // Step 3
  const [paletteId, setPaletteId] = useState<string | null>(null)
  const [pairingId, setPairingId] = useState<string | null>(null)
  // Step 4
  const [homeId, setHomeId] = useState<string>(DEFAULT_HOME)
  const [extraIds, setExtraIds] = useState<string[]>([])
  const [previewing, setPreviewing] = useState<PageLayout | null>(null)
  // Create
  const [busy, setBusy] = useState(false)
  const [progress, setProgress] = useState<SetupProgress | null>(null)
  const [quickError, setQuickError] = useState<string | null>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const previewButton = useRef<HTMLElement | null>(null)

  const address = (slugEdited ? slug : slugFromName(name)).trim().toLowerCase()

  useEffect(() => {
    let cancelled = false
    void getToken()
      .then((token) => fetchTemplates(api, token))
      .then((list) => {
        if (cancelled) return
        setTemplates(list)
        setTemplateId((cur) => cur ?? list[0]?.slug ?? null)
      })
    return () => {
      cancelled = true
    }
  }, [api])

  // Address availability (the existing slug validation endpoint), debounced.
  useEffect(() => {
    if (!address) {
      setSlugStatus("idle")
      return
    }
    if (!VALID_SLUG_RE.test(address)) {
      setSlugStatus("invalid")
      return
    }
    setSlugStatus("checking")
    let cancelled = false
    const t = setTimeout(async () => {
      const result = await validateSlug(api, await getToken(), address)
      if (!cancelled) setSlugStatus(result ? (result.available ? "available" : "taken") : "idle")
    }, SLUG_DEBOUNCE_MS)
    return () => {
      cancelled = true
      clearTimeout(t)
    }
  }, [address, api])

  const template = templates?.find((t) => t.slug === templateId) ?? null
  const renderer = template?.base_renderer || template?.slug || "business-generic"
  const cssHref = template ? templateCssUrl(template.slug, template.published_version) : ""
  const palette = PALETTES.find((p) => p.id === paletteId) ?? null
  const pairing = PAIRINGS.find((p) => p.id === pairingId) ?? null
  const style = useMemo(() => styleFromLook(palette, pairing), [palette, pairing])
  const css = useMemo(() => previewCss(style as SiteStyle | null, null, renderer), [style, renderer])
  const patternStyle = useMemo<PreviewStyle>(() => ({ cssHref, css }), [cssHref, css])
  const patternEnv = useMemo(() => buildEnv({ media: previewMediaRows(), tenantSlug }), [tenantSlug])
  const layouts = useMemo(
    () => [HOME_LAYOUTS.find((l) => l.id === homeId), ...OTHER_LAYOUTS.filter((l) => extraIds.includes(l.id))].filter((l): l is PageLayout => !!l),
    [homeId, extraIds]
  )
  const siteCreated = !!progress?.site

  const slugBlocks = slugStatus === "taken" || slugStatus === "invalid" || slugStatus === "checking"
  const canLeaveStep0 = name.trim() !== "" && !slugBlocks

  const go = useCallback((i: number) => {
    setStep(i)
    setMaxReached((m) => Math.max(m, i))
    requestAnimationFrame(() => headingRef.current?.focus())
  }, [])

  const next = () => {
    if (step === 0 && !name.trim()) {
      setNameError(true)
      return
    }
    if (step === 0 && !canLeaveStep0) return
    if (step === 1 && !template) return
    go(step + 1)
  }

  const plan = (): SetupPlan => ({
    name: name.trim(),
    slug: address,
    templateId: template!.slug,
    palette,
    pairing,
    layouts,
  })

  const openEditor = (p: SetupProgress) => {
    const id = p.site!.id
    const home = p.pages.find((pg) => pg.path === HOME_PAGE_PATH && pg.state === "done")
    navigate(home ? `${basePath}/sites/${id}/pages/${encodeURIComponent(HOME_PAGE_PATH)}/edit` : `${basePath}/sites/${id}/edit`)
  }

  const create = async () => {
    if (!template || busy) return
    setBusy(true)
    try {
      // Until the site exists nothing was made, so a new attempt starts from the current choices.
      const previous = progress?.site ? progress : null
      const result = await runSetup(api, plan(), previous, { upload: (siteId) => uploadPlaceholder(api, siteId), onProgress: setProgress })
      // Straight to the editor only when everything was set up; otherwise the result screen says what wasn't.
      if (result.site && !hasFailures(result) && !result.mediaFailed && !result.pages.some((pg) => pg.state === "skipped"))
        openEditor(result)
    } finally {
      setBusy(false)
    }
  }

  // The old quick path: name and address only, then the template gallery.
  const quickStart = async () => {
    if (!name.trim()) {
      setNameError(true)
      return
    }
    if (!canLeaveStep0 || busy) return
    setBusy(true)
    setQuickError(null)
    const body: Record<string, string> = { name: name.trim(), status: "draft" }
    if (address) body.slug = address
    const r = await api.request<SiteResponse>("/api/tenant/sites", { method: "POST", body })
    setBusy(false)
    if (r.ok && r.data?.site) navigate(`${basePath}/sites/${r.data.site.id}/template?new=1`)
    else setQuickError(r.ok ? "The site could not be created." : r.error)
  }

  const headingId = `${uid}-step`
  const heading = (title: string, text: ReactNode) => (
    <div className="space-y-1">
      <h2 id={headingId} ref={headingRef} tabIndex={-1} className="text-lg font-semibold tracking-tight outline-none">
        {title}
      </h2>
      <p className="text-sm text-muted-foreground">{text}</p>
    </div>
  )

  let body: ReactNode
  if (step === 0) {
    body = (
      <section aria-labelledby={headingId} className="grid max-w-xl gap-5">
        {heading("Name and address", "What is the site called, and where will people find it? You can change both later.")}
        <FormField label="Site name" htmlFor={`${uid}-name`}>
          <Input
            id={`${uid}-name`}
            value={name}
            onChange={(e) => {
              setName(e.target.value)
              setNameError(false)
            }}
            placeholder="Riverside Bakery"
            required
            autoFocus
            aria-invalid={nameError}
            aria-describedby={nameError ? `${uid}-name-error` : undefined}
          />
        </FormField>
        {nameError && (
          <p id={`${uid}-name-error`} className="-mt-3 text-xs text-destructive">
            Give the site a name.
          </p>
        )}
        <div className="space-y-1.5">
          <Label htmlFor={`${uid}-slug`}>Address</Label>
          <div className="flex items-stretch overflow-hidden rounded-md border border-input focus-within:ring-2 focus-within:ring-ring/50">
            <Input
              id={`${uid}-slug`}
              value={slugEdited ? slug : address}
              onChange={(e) => {
                setSlug(e.target.value)
                setSlugEdited(true)
              }}
              placeholder="riverside-bakery"
              aria-invalid={slugStatus === "taken" || slugStatus === "invalid"}
              aria-describedby={`${uid}-slug-hint`}
              className="min-w-0 flex-1 rounded-none border-0 font-mono shadow-none focus-visible:ring-0"
            />
            <span className="flex items-center gap-2 border-l bg-muted px-3 font-mono text-sm text-muted-foreground">
              .echo9.net
              {slugStatus === "checking" && <Loader2 className="size-4 animate-spin" aria-hidden />}
              {slugStatus === "available" && <Check className="size-4 text-success" aria-hidden />}
              {(slugStatus === "taken" || slugStatus === "invalid") && <X className="size-4 text-destructive" aria-hidden />}
            </span>
          </div>
          <p id={`${uid}-slug-hint`} aria-live="polite" className="text-xs text-muted-foreground">
            {slugStatus === "available" && <span className="text-success">Available: {address}.echo9.net</span>}
            {slugStatus === "taken" && <span className="text-destructive">This address is already taken. Try another.</span>}
            {slugStatus === "invalid" && <span className="text-destructive">Use lowercase letters, numbers and hyphens only.</span>}
            {(slugStatus === "idle" || slugStatus === "checking") && "Filled in from the name; edit it if you like. Lowercase letters, numbers, hyphens."}
          </p>
        </div>
        <div className="rounded-lg border border-dashed p-4">
          <p className="text-sm font-medium text-foreground">Prefer to set it up yourself?</p>
          <p className="mb-3 text-sm text-muted-foreground">Create an empty site now and pick a template next. No pages are added.</p>
          <Button variant="outline" onClick={() => void quickStart()} disabled={busy || slugBlocks}>
            Skip setup, start blank
          </Button>
          {quickError && (
            <Notice tone="danger" className="mt-3">
              {quickError}
            </Notice>
          )}
        </div>
      </section>
    )
  } else if (step === 1) {
    body = (
      <section aria-labelledby={headingId} className="grid gap-5">
        {heading("Choose a template", "The template sets the layout of your header, footer and pages. You can switch later; your pages are kept.")}
        {templates === null ? (
          <LoadingState label="Loading templates…" />
        ) : templates.length === 0 ? (
          <Notice tone="warning">No templates are available. Ask your platform admin to add one.</Notice>
        ) : (
          // A radiogroup can't own <li>s (T-60, axe listitem): the group wraps a plain list of cards.
          <div role="radiogroup" aria-labelledby={headingId}>
          <ul className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
            {templates.map((t) => (
              <ChoiceCard
                key={t.slug}
                type="radio"
                name={`${uid}-template`}
                checked={templateId === t.slug}
                label={`${t.name} template`}
                describedBy={`${uid}-tpl-${t.slug}`}
                onChange={() => setTemplateId(t.slug)}
              >
                <TemplateThumb
                  cssHref={templateCssUrl(t.slug, t.published_version)}
                  css={previewCss(null, null, t.base_renderer || t.slug)}
                  siteName={name || "Your site"}
                />
                <span className="flex flex-col gap-1 p-4">
                  <span className="flex flex-wrap items-center gap-2 font-medium text-foreground">
                    {t.name}
                    {t.tier_required && t.tier_required !== "FREE" && <TierBadge tier={t.tier_required} />}
                  </span>
                  <span id={`${uid}-tpl-${t.slug}`} className="line-clamp-2 text-sm text-muted-foreground">
                    {t.description}
                  </span>
                </span>
              </ChoiceCard>
            ))}
          </ul>
          </div>
        )}
      </section>
    )
  } else if (step === 2) {
    body = (
      <section aria-labelledby={headingId} className="grid gap-5">
        {heading("Pick a look", "A colour palette and a font pairing. Or keep the template's own; you can fine-tune everything in Site style later.")}
        <div className="grid gap-6 lg:grid-cols-[minmax(20rem,28rem)_minmax(0,1fr)] lg:items-start">
          <div className="grid gap-6">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card px-4 py-3">
              <p className="text-sm text-foreground">
                {palette || pairing
                  ? `${palette?.name ?? "Template colours"} · ${pairing ? `${getFont(pairing.heading_font)?.name} / ${getFont(pairing.body_font)?.name}` : "template fonts"}`
                  : "Using the template's colours and fonts"}
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setPaletteId(null)
                  setPairingId(null)
                  go(3)
                }}
              >
                Skip, use template defaults
              </Button>
            </div>
            <PalettePicker selected={paletteId} onPick={(p) => setPaletteId(p.id)} />
            <PairingPicker selected={pairingId} onPick={(p) => setPairingId(p.id)} />
          </div>
          <StylePreview
            cssHref={cssHref}
            css={css}
            siteName={name || "Your site"}
            logoUrl={null}
            className={
              // Pinned while picking on every width, so each click shows its result (as T-46's panel).
              "order-first h-[14rem] max-lg:sticky max-lg:top-0 max-lg:z-20 sm:h-[24rem] lg:sticky lg:top-6 lg:order-none lg:h-[calc(100dvh-10rem)] lg:min-h-[30rem]"
            }
          />
        </div>
      </section>
    )
  } else if (step === 3) {
    const card = (l: PageLayout, type: "radio" | "checkbox", checked: boolean, onChange: () => void, name: string) => (
      <ChoiceCard
        key={l.id}
        type={type}
        name={name}
        checked={checked}
        label={`${l.name} (${l.category === "home" ? "home page" : `/${layoutPath(l)}`})`}
        describedBy={`${uid}-layout-${l.id}`}
        onChange={onChange}
        footer={
          <Button variant="link" size="sm" className="mt-1 h-auto px-0" onClick={(e) => {
              previewButton.current = e.currentTarget
              setPreviewing(l)
            }}
          >
            <Eye className="size-3.5" />
            Preview<span className="sr-only"> {l.name}</span>
          </Button>
        }
      >
        <PatternPreview blocks={layoutBlocks(l)} env={patternEnv} style={patternStyle} className="aspect-[4/5] border-b" />
        <span className="flex flex-col gap-0.5 px-3 py-2.5">
          <span className="text-sm font-medium text-foreground">{l.name}</span>
          <span id={`${uid}-layout-${l.id}`} className="line-clamp-2 text-xs text-muted-foreground">
            {l.description}
          </span>
        </span>
      </ChoiceCard>
    )
    body = (
      <section aria-labelledby={headingId} className="grid gap-6">
        {heading("Starter pages", "Ready-made pages with sample text and images, created as drafts in your new style. Edit or delete them afterwards.")}
        <div className="grid gap-3">
          <h3 id={`${uid}-home`} className="text-sm font-medium text-foreground">
            Home page
          </h3>
          <div role="radiogroup" aria-labelledby={`${uid}-home`}>
          <ul className="grid grid-cols-2 gap-4 md:grid-cols-4">
            {HOME_LAYOUTS.map((l) => card(l, "radio", homeId === l.id, () => setHomeId(l.id), `${uid}-home-layout`))}
            <ChoiceCard
              type="radio"
              name={`${uid}-home-layout`}
              checked={homeId === BLANK_HOME}
              label="Blank home page"
              onChange={() => setHomeId(BLANK_HOME)}
            >
              <span className="flex aspect-[4/5] items-center justify-center border-b bg-muted/40 text-sm text-muted-foreground">Empty</span>
              <span className="flex flex-col gap-0.5 px-3 py-2.5">
                <span className="text-sm font-medium text-foreground">Blank</span>
                <span className="text-xs text-muted-foreground">Start the home page from scratch in the editor.</span>
              </span>
            </ChoiceCard>
          </ul>
          </div>
        </div>
        <div className="grid gap-3">
          <h3 id={`${uid}-more`} className="text-sm font-medium text-foreground">
            More pages <span className="font-normal text-muted-foreground">(optional)</span>
          </h3>
          <ul aria-labelledby={`${uid}-more`} className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            {OTHER_LAYOUTS.map((l) =>
              card(
                l,
                "checkbox",
                extraIds.includes(l.id),
                () =>
                  setExtraIds((ids) =>
                    ids.includes(l.id)
                      ? ids.filter((x) => x !== l.id)
                      : // One page per address: picking a layout replaces another one for the same page.
                        [...ids.filter((x) => layoutPath(OTHER_LAYOUTS.find((o) => o.id === x)!) !== layoutPath(l)), l.id]
                  ),
                `${uid}-more-${l.id}`
              )
            )}
          </ul>
        </div>
        <LayoutPreviewDialog layout={previewing} onClose={() => setPreviewing(null)} style={patternStyle} returnFocus={previewButton} />
      </section>
    )
  } else {
    const failed = progress && hasFailures(progress)
    const skipped = !!progress?.pages.some((pg) => pg.state === "skipped")
    body = (
      <section aria-labelledby={headingId} className="grid max-w-2xl gap-5">
        {heading(
          siteCreated
            ? busy
              ? "Setting up your site…"
              : failed
                ? "Your site is created, but some parts are missing"
                : skipped
                  ? "Your site is ready, without some starter pages"
                  : "Your site is ready"
            : "Ready to create",
          siteCreated
            ? busy
              ? "Adding your style, sample images and starter pages. Keep this page open until it finishes."
              : failed
                ? "Here is what was and wasn't set up. Retry the missing parts, or carry on and add them yourself later."
                : skipped
                  ? "The template version this site uses doesn't include every block those pages use, so they weren't added. Add pages from the editor instead."
                  : "Everything is set up as a draft. Nothing is published until you publish it."
            : "Check your choices. The site and its pages are created as drafts; nothing is published."
        )}
        {progress?.siteError && (
          <Notice
            tone="danger"
            title="The site was not created"
            action={
              <Button size="sm" variant="outline" onClick={() => go(0)}>
                Change the name or address
              </Button>
            }
          >
            {progress.siteError}
          </Notice>
        )}
        {!progress?.site && (
          <dl className="divide-y rounded-lg border bg-card">
            {[
              ["Name and address", `${name.trim()} · ${address || slugFromName(name)}.echo9.net`, 0],
              ["Template", template?.name ?? "—", 1],
              [
                "Look",
                palette || pairing
                  ? [palette?.name, pairing && `${pairing.name} fonts`].filter(Boolean).join(", ")
                  : "Template defaults",
                2,
              ],
              ["Starter pages", layouts.length ? layouts.map((l) => (l.category === "home" ? `Home (${l.name})` : l.name)).join(", ") : "None", 3],
            ].map(([label, value, i]) => (
              // dt and dd only inside each row (T-60, axe definition-list): the button sits in its own dd.
              <div key={label as string} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 px-4 py-3">
                <dt className="col-start-1 text-xs text-muted-foreground">{label}</dt>
                <dd className="col-start-1 text-sm break-words text-foreground">{value}</dd>
                <dd className="col-start-2 row-span-2 row-start-1">
                  <Button variant="ghost" size="sm" onClick={() => go(i as number)} disabled={busy} aria-label={`Change ${String(label).toLowerCase()}`}>
                    Change
                  </Button>
                </dd>
              </div>
            ))}
          </dl>
        )}
        {progress?.site && (
          <ul className="divide-y rounded-lg border bg-card px-4" aria-label="Setup steps" aria-live="polite">
            <ResultRow label={`Site “${progress.site.name}” created`} state="done" />
            <ResultRow
              label="Site style (palette and fonts)"
              state={progress.style.state === "skipped" ? "skipped" : progress.style.state}
              error={progress.style.state === "skipped" ? "Using the template defaults" : progress.style.error}
            />
            {progress.pages.map((pg) => (
              <ResultRow
                key={pg.layoutId}
                label={`${pg.path === HOME_PAGE_PATH ? "Home page" : `${pg.title} page (/${pg.path})`}, draft`}
                state={pg.state}
                error={pg.error}
              />
            ))}
          </ul>
        )}
        {progress?.mediaFailed && !busy && (
          <Notice tone="warning">
            Some sample images could not be added to your media library, so those pages show without them. Choose your own images in the editor.
          </Notice>
        )}
        {progress?.site && !busy && (
          <div className="flex flex-wrap gap-3">
            {failed && (
              <Button onClick={() => void create()}>
                <RotateCcw className="size-4" />
                Retry the missing parts
              </Button>
            )}
            <Button variant={failed ? "outline" : "default"} onClick={() => openEditor(progress)}>
              {failed ? "Continue to the editor" : "Open the editor"}
              <ArrowRight className="size-4" />
            </Button>
          </div>
        )}
      </section>
    )
  }

  return (
    <TenantPage>
      <TenantPageHeader
        back={{ to: `${basePath}/sites`, label: "Sites" }}
        title="New site"
        description="A few choices and you get a draft site with real pages to edit."
        actions={
          !siteCreated && (
            <Button variant="ghost" onClick={onCancel} disabled={busy}>
              Cancel
            </Button>
          )
        }
      />
      <Stepper step={step} maxReached={maxReached} locked={busy || siteCreated} onGo={go} />
      <div className="min-w-0">{body}</div>
      {!siteCreated && (
        <div className="sticky bottom-0 z-10 -mx-1 flex items-center justify-between gap-3 border-t bg-background/95 px-1 py-3 backdrop-blur supports-[backdrop-filter]:bg-background/80">
          <Button variant="outline" onClick={() => go(step - 1)} disabled={step === 0 || busy}>
            <ArrowLeft className="size-4" />
            Back
          </Button>
          {step < STEPS.length - 1 ? (
            <Button onClick={next} disabled={(step === 0 && slugBlocks) || (step === 1 && !template)}>
              Next: {STEPS[step + 1]}
              <ArrowRight className="size-4" />
            </Button>
          ) : (
            <Button onClick={() => void create()} disabled={busy || !template}>
              {busy ? <Loader2 className="size-4 animate-spin" /> : <Check className="size-4" />}
              {busy ? "Creating…" : "Create site"}
            </Button>
          )}
        </div>
      )}
    </TenantPage>
  )
}
