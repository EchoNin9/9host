/**
 * Header and footer settings (T-49, ADR-0004 §3.1). Layout pickers as thumbnails, sticky header,
 * logo / title, footer text, link columns, footer links and social links, with a live preview of
 * Python's own header and footer markup (POST .../chrome-preview) at desktop, tablet and phone width.
 *
 * `site.header` / `site.footer` are sparse: a setting the owner hasn't touched inherits the template
 * default, and "Use template default" removes the override (null when nothing is left). Only the
 * changed object is sent; opening and leaving the page writes nothing.
 *
 * Social links are the exception: they never inherit. A site shows only its own `footer.social`
 * (JIN-499); the template's social links appear only in the superadmin template preview.
 */
import { useCallback, useMemo, useState, type ReactNode } from "react"
import { Link, useParams } from "react-router-dom"
import { FileQuestion, Plus, RotateCcw, Trash2, TriangleAlert } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { EmptyState, LoadingState, Notice } from "@/components/page"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { useSiteCrumb } from "@/context/site-crumb-context"
import { useTenantScope } from "@/context/tenant-scope-context"
import { useTenantRole } from "@/hooks/use-tenant-role"
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes-guard"
import { getToken, saveSiteChrome, type Site } from "@/lib/api"
import { cn } from "@/lib/utils"
import type { PageRow, PostRow } from "@/editor/block-env"
import { EditorDataContext } from "@/editor/editor-data"
import { LinkPicker } from "@/editor/fields"
import { NETWORK_NAMES, SOCIAL_SVG } from "@/editor/new-block-spec"
import {
  CHROME_LIMITS,
  footerErrors,
  footerWarnings,
  MAX_SITE_SETTINGS_BYTES,
  settingsBytes,
  SETTINGS_TOO_LARGE,
  footerFrom,
  footerPayload,
  headerErrors,
  headerFrom,
  overridePayload,
  sameOverride,
  sparseLink,
  SOCIAL_KEYS,
  templateChromeFromHtml,
  withKey,
  type FooterColumn,
  type FooterLayout,
  type FooterLink,
  type FooterOverride,
  type HeaderLayout,
  type HeaderOverride,
  type SocialLink,
} from "@/editor/site-chrome"
import { EnumPicker, type Option } from "@/components/site-style/style-controls"
import { ChromePreview } from "@/components/site-chrome/chrome-preview"
import { useChromePreview, useSiteCss, useSiteSettings } from "@/components/site-chrome/use-site-chrome"
import { LegacyChromeNotice, OverrideMark, SettingsSection } from "@/components/site-chrome/settings-ui"
import type { SaveResult } from "@/pages/site-menu"
import { saveStatusText } from "@/lib/save-status"

// --- layout thumbnails ---------------------------------------------------------------------------

const bar = "block h-1 rounded-full bg-foreground/50"
const brand = (
  <span className="flex items-center gap-0.5">
    <span className="size-2 rounded-full bg-primary" />
    <span className={cn(bar, "w-4 bg-foreground/80")} />
  </span>
)
const links = (n: number) => (
  <span className="flex gap-0.5">
    {Array.from({ length: n }, (_, i) => (
      <span key={i} className={cn(bar, "w-2")} />
    ))}
  </span>
)
const frame = (children: ReactNode, className?: string) => (
  <span className={cn("flex h-9 w-[4.5rem] rounded-sm border border-foreground/15 bg-background px-1.5", className)}>{children}</span>
)

const HEADER_LAYOUT_LABELS: Record<HeaderLayout, string> = { classic: "Classic", centered: "Centred", minimal: "Minimal", split: "Split" }
const FOOTER_LAYOUT_LABELS: Record<FooterLayout, string> = { simple: "Simple", columns: "Link columns", social: "Social" }

const HEADER_OPTIONS: Option<HeaderLayout>[] = [
  { value: "classic", label: HEADER_LAYOUT_LABELS.classic, visual: frame(<>{brand}<span className="flex-1" />{links(3)}</>, "items-center") },
  {
    value: "centered",
    label: HEADER_LAYOUT_LABELS.centered,
    visual: frame(<span className="flex w-full flex-col items-center justify-center gap-1">{brand}{links(4)}</span>),
  },
  {
    value: "minimal",
    label: HEADER_LAYOUT_LABELS.minimal,
    visual: frame(
      <>
        {brand}
        <span className="flex-1" />
        <span className="flex w-2.5 flex-col gap-0.5">
          <span className={bar} />
          <span className={bar} />
          <span className={bar} />
        </span>
      </>,
      "items-center",
    ),
  },
  {
    value: "split",
    label: HEADER_LAYOUT_LABELS.split,
    visual: frame(
      <span className="flex w-full items-center justify-between">
        {links(2)}
        <span className="size-2.5 rounded-full bg-primary" />
        {links(2)}
      </span>,
    ),
  },
]

const FOOTER_OPTIONS: Option<FooterLayout>[] = [
  {
    value: "simple",
    label: FOOTER_LAYOUT_LABELS.simple,
    visual: frame(
      <span className="flex w-full flex-col items-center justify-center gap-1">
        {links(3)}
        <span className={cn(bar, "w-8 bg-foreground/30")} />
      </span>,
    ),
  },
  {
    value: "columns",
    label: FOOTER_LAYOUT_LABELS.columns,
    visual: frame(
      <span className="flex w-full flex-col justify-center gap-1">
        <span className="flex justify-between">
          {[0, 1, 2].map((i) => (
            <span key={i} className="flex w-4 flex-col gap-0.5">
              <span className={cn(bar, "bg-foreground/80")} />
              <span className={bar} />
              <span className={cn(bar, "w-3")} />
            </span>
          ))}
        </span>
        <span className="h-px bg-foreground/20" />
      </span>,
    ),
  },
  {
    value: "social",
    label: FOOTER_LAYOUT_LABELS.social,
    visual: frame(
      <span className="flex w-full flex-col items-center justify-center gap-1">
        <span className="flex gap-1">
          {[0, 1, 2, 3].map((i) => (
            <span key={i} className="size-2 rounded-full bg-primary" />
          ))}
        </span>
        <span className={cn(bar, "w-8 bg-foreground/30")} />
      </span>,
    ),
  },
]

// --- small pieces ----------------------------------------------------------------------------------

function FieldError({ message, id }: { message?: string; id?: string }) {
  if (!message) return null
  return (
    <p id={id} className="text-xs font-medium text-destructive">
      {message}
    </p>
  )
}

function ToggleRow({
  id,
  label,
  hint,
  checked,
  onChange,
  disabled,
  mark,
}: {
  id: string
  label: string
  hint?: string
  checked: boolean
  onChange: (v: boolean) => void
  disabled?: boolean
  mark?: ReactNode
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0 space-y-0.5">
        <Label htmlFor={id}>{label}</Label>
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
        {mark}
      </div>
      <Switch id={id} checked={checked} onCheckedChange={onChange} disabled={disabled} />
    </div>
  )
}

const friendly = (m: string) =>
  m === "external links must be http(s):// or mailto:" ? "Use a full web address starting with https:// (or mailto: for email)." : m

function LinksEditor({
  links,
  max,
  path,
  errors,
  disabled,
  onChange,
  noun = "link",
  warnings = new Map(),
}: {
  links: FooterLink[]
  max: number
  path: string
  errors: Map<string, string>
  warnings?: Map<string, string>
  disabled: boolean
  onChange: (links: FooterLink[]) => void
  noun?: string
}) {
  const set = (i: number, v: FooterLink) => onChange(links.map((l, j) => (j === i ? v : l)))
  return (
    <div className="space-y-2">
      {links.length > 0 && (
        <ul className="space-y-2">
          {links.map((l, i) => {
            const p = `${path}[${i}]`
            const mine = ([k]: [string, string]) => k === p || k.startsWith(`${p}.`)
            const err = [...errors].filter(mine).map(([, v]) => friendly(v))
            const notes = err.length ? [] : [...warnings].filter(mine).map(([, v]) => `This link ${v}.`)
            return (
              <li key={i} className={cn("grid gap-2 rounded-lg border bg-background p-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]", err.length && "border-destructive/60")}>
                <Input
                  value={l.label}
                  aria-label={`${noun} ${i + 1} label`}
                  placeholder="Label"
                  maxLength={CHROME_LIMITS.linkLabel + 20}
                  disabled={disabled}
                  aria-invalid={err.length > 0 || undefined}
                  onChange={(e) => set(i, { ...l, label: e.target.value })}
                  className="h-9"
                />
                <LinkPicker
                  value={l.link}
                  onChange={(link) => {
                    // The picker only offers "new tab" on web links: keep a page link's stored new_tab.
                    const next = sparseLink(link)
                    if (next && l.link?.new_tab && next.kind !== "external" && link?.new_tab === undefined) next.new_tab = true
                    set(i, { ...l, link: next })
                  }}
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  disabled={disabled}
                  aria-label={`Remove ${noun} ${i + 1}${l.label ? ` (${l.label})` : ""}`}
                  onClick={() => onChange(links.filter((_, j) => j !== i))}
                  className="text-muted-foreground hover:text-destructive"
                >
                  <Trash2 />
                </Button>
                {l.link && l.link.kind !== "external" && (
                  // The link picker shows "new tab" only for web links; Python honours it on every kind.
                  <label className="flex items-center gap-1.5 text-xs text-muted-foreground sm:col-span-3 pointer-coarse:min-h-11">
                    <input
                      type="checkbox"
                      aria-label={`Open ${noun} ${i + 1} in a new tab`}
                      checked={!!l.link.new_tab}
                      disabled={disabled}
                      onChange={(e) => set(i, { ...l, link: { ...l.link!, new_tab: e.target.checked || undefined } })}
                    />
                    Open in a new tab
                  </label>
                )}
                {err.length > 0 && <p className="text-xs font-medium text-destructive sm:col-span-3">{err.join(" ")}</p>}
                {notes.length > 0 && <p className="text-xs text-muted-foreground sm:col-span-3">{notes.join(" ")}</p>}
              </li>
            )
          })}
        </ul>
      )}
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={disabled || links.length >= max}
        onClick={() => onChange([...links, { label: "", link: { kind: "home" } }])}
      >
        <Plus />
        Add {noun}
      </Button>
      {links.length >= max && <p className="text-xs text-muted-foreground">That's the most allowed here ({max}).</p>}
    </div>
  )
}

function SocialEditor({
  social,
  errors,
  disabled,
  onChange,
}: {
  social: SocialLink[]
  errors: Map<string, string>
  disabled: boolean
  onChange: (s: SocialLink[]) => void
}) {
  const used = new Set(social.map((s) => s.network))
  const free = SOCIAL_KEYS.filter((k) => !used.has(k))
  const set = (i: number, v: SocialLink) => onChange(social.map((s, j) => (j === i ? v : s)))
  return (
    <div className="space-y-2">
      {social.length > 0 && (
        <ul className="space-y-2">
          {social.map((s, i) => {
            const urlErr = errors.get(`footer.social[${i}].url`)
            const netErr = errors.get(`footer.social[${i}].network`)
            const errId = `social-err-${i}`
            const name = NETWORK_NAMES[s.network] ?? s.network
            return (
              <li key={i} className={cn("grid items-center gap-2 rounded-lg border bg-background p-2 sm:grid-cols-[auto_minmax(0,11rem)_minmax(0,1fr)_auto]", (urlErr || netErr) && "border-destructive/60")}>
                <span
                  aria-hidden
                  className="hidden size-8 items-center justify-center rounded-md bg-muted text-foreground sm:flex [&_svg]:size-4"
                  // Trusted constant: the exported Simple Icons SVGs (social-icons.json, ADR-0004 §3.3).
                  dangerouslySetInnerHTML={{ __html: SOCIAL_SVG[s.network] ?? "" }}
                />
                <NativeSelect
                  aria-label={`Network for social link ${i + 1}`}
                  value={s.network}
                  disabled={disabled}
                  onChange={(e) => set(i, { ...s, network: e.target.value })}
                >
                  {[s.network, ...free].map((k) => (
                    <option key={k} value={k}>
                      {NETWORK_NAMES[k] ?? k}
                    </option>
                  ))}
                </NativeSelect>
                <Input
                  value={s.url}
                  aria-label={`${name} address`}
                  aria-invalid={!!urlErr || undefined}
                  aria-describedby={urlErr ? errId : undefined}
                  placeholder={s.network === "email" ? "mailto:you@example.com" : `https://…`}
                  disabled={disabled}
                  onChange={(e) => set(i, { ...s, url: e.target.value })}
                  className="h-9 font-mono text-xs"
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  disabled={disabled}
                  aria-label={`Remove ${name}`}
                  onClick={() => onChange(social.filter((_, j) => j !== i))}
                  className="text-muted-foreground hover:text-destructive"
                >
                  <Trash2 />
                </Button>
                {(urlErr || netErr) && (
                  <p id={errId} className="text-xs font-medium text-destructive sm:col-span-4">
                    {urlErr?.startsWith("must be a valid")
                      ? s.network === "email"
                        ? "Use an email link that starts with mailto:, for example mailto:hello@example.com."
                        : "Use a full https:// address, for example https://instagram.com/yourname."
                      : urlErr ?? netErr}
                  </p>
                )}
              </li>
            )
          })}
        </ul>
      )}
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={disabled || social.length >= CHROME_LIMITS.social || free.length === 0}
        onClick={() => onChange([...social, { network: free[0], url: free[0] === "email" ? "mailto:" : "https://" }])}
      >
        <Plus />
        Add social link
      </Button>
    </div>
  )
}

/** A list setting that inherits from the template until the owner starts their own. */
function InheritableList({
  present,
  name,
  disabled,
  onReset,
  children,
}: {
  present: boolean
  name: string
  disabled: boolean
  onReset: () => void
  children: ReactNode
}) {
  return (
    <div className="space-y-2">
      {present ? (
        <OverrideMark custom templateLabel="" name={name} onReset={onReset} disabled={disabled} />
      ) : (
        <p className="text-xs text-muted-foreground">Your template's {name} are used until you add your own.</p>
      )}
      {children}
    </div>
  )
}

// --- panel ---------------------------------------------------------------------------------------

export function HeaderFooterPanel({
  site,
  pages,
  posts,
  cssHref,
  css,
  canEdit,
  onSave,
  backTo,
}: {
  site: Site
  pages: PageRow[]
  posts: PostRow[]
  cssHref: string
  css: string
  canEdit: boolean
  onSave: (body: { header?: object | null; footer?: object | null }) => Promise<SaveResult>
  backTo: string
}) {
  const [base, setBase] = useState(() => ({ header: headerFrom(site.header), footer: footerFrom(site.footer) }))
  const [header, setHeader] = useState<HeaderOverride>(base.header)
  const [footer, setFooter] = useState<FooterOverride>(base.footer)
  const [saving, setSaving] = useState(false)
  const [savedAt, setSavedAt] = useState<number | null>(null)
  const [serverError, setServerError] = useState<{ message: string; path: string } | null>(null)

  const headerDirty = !sameOverride(base.header, header)
  const footerDirty = !sameOverride(base.footer, footer)
  const dirty = headerDirty || footerDirty
  const guard = useUnsavedChangesGuard(dirty && !saving)

  const hErrors = useMemo(() => headerErrors(header), [header])
  const fErrors = useMemo(() => footerErrors(footer), [footer])
  const clientErrors = [...hErrors, ...fErrors]
  const errors = useMemo(() => {
    const m = new Map([...hErrors, ...fErrors].map((e) => [e.path, e.message]))
    if (serverError?.path && !m.has(serverError.path)) m.set(serverError.path, serverError.message)
    return m
  }, [hErrors, fErrors, serverError])
  // Links Python stores but leaves out of the footer: shown as notes, never blocking.
  const warnings = useMemo(() => new Map(footerWarnings(footer).map((e) => [e.path, e.message])), [footer])
  // The §7 combined limit, measured as the API will after this save (style and menu as stored).
  const tooLarge =
    settingsBytes({
      style: site.style,
      nav: site.nav,
      header: overridePayload(header) ?? undefined,
      footer: overridePayload(footerPayload(footer)) ?? undefined,
    }) > MAX_SITE_SETTINGS_BYTES
  // Only what is being saved can block the save: a header change never waits on the footer.
  const blocking = (headerDirty ? hErrors.length : 0) + (footerDirty ? fErrors.length : 0) + (tooLarge ? 1 : 0)

  // Template defaults: Python's render with both overrides cleared (nav as saved).
  const INHERIT = { header: null, footer: null }
  const inherited = useChromePreview(site.id, INHERIT, 0)
  const tpl = useMemo(
    () => templateChromeFromHtml(inherited.data?.header_html ?? "", inherited.data?.footer_html ?? "", !!site.branding?.logo_s3_key),
    [inherited.data, site.branding?.logo_s3_key],
  )
  // With no overrides the current preview is the inherited one: no second request.
  const body = { header: overridePayload(header), footer: overridePayload(footerPayload(footer)) }
  const same = JSON.stringify(body) === JSON.stringify(INHERIT)
  const edited = useChromePreview(site.id, clientErrors.length || same ? null : body)
  const preview = same ? inherited : edited

  const touch = () => {
    setSavedAt(null)
    setServerError(null)
  }
  const setH = <K extends keyof HeaderOverride>(k: K, v: HeaderOverride[K] | undefined) => {
    touch()
    setHeader((h) => withKey(h, k, v))
  }
  const setF = <K extends keyof FooterOverride>(k: K, v: FooterOverride[K] | undefined) => {
    touch()
    setFooter((f) => withKey(f, k, v))
  }

  const save = async () => {
    if (!dirty || blocking) return
    const body: { header?: object | null; footer?: object | null } = {}
    if (headerDirty) body.header = overridePayload(header)
    if (footerDirty) body.footer = overridePayload(footerPayload(footer))
    setSaving(true)
    setServerError(null)
    const r = await onSave(body).catch(() => ({ ok: false, error: "Network error" }) as SaveResult)
    setSaving(false)
    if (!r.ok) {
      setServerError({ message: r.error ?? "Could not save.", path: r.path ?? "" })
      return
    }
    setBase({ header, footer })
    setSavedAt(Date.now())
  }

  const disabled = !canEdit || saving
  const eff = {
    layout: header.layout ?? tpl.header.layout,
    sticky: header.sticky ?? tpl.header.sticky,
    show_logo: header.show_logo ?? tpl.header.show_logo,
    show_title: header.show_title ?? tpl.header.show_title,
    footerLayout: footer.layout ?? tpl.footer.layout,
    show_copyright: footer.show_copyright ?? tpl.footer.show_copyright,
  }
  const onOff = (b: boolean) => (b ? "on" : "off")
  const textLen = [...(footer.text ?? "")].length
  const hasLogo = !!site.branding?.logo_s3_key

  return (
    <TenantPage className="max-w-[100rem]">
      {guard}
      <TenantPageHeader
        title="Header & footer"
        description="Pick how the top and bottom of every page look. Anything you don't change follows your template."
        actions={
          canEdit && (
            <div className="flex flex-wrap items-center gap-2">
              <p aria-live="polite" className="text-sm text-muted-foreground">
                {saveStatusText({ saving, dirty, savedAt })}
              </p>
              <Button type="button" onClick={() => void save()} disabled={!dirty || saving || blocking > 0}>
                {saving ? "Saving…" : "Save"}
              </Button>
            </div>
          )
        }
      />
      {tooLarge && (
        <Notice tone="danger">
          {`${SETTINGS_TOO_LARGE}: your style, menu, header and footer together are over the limit. Remove some footer links, columns or text to save.`}
        </Notice>
      )}
      {serverError && (
        <Notice tone="danger">{`Could not save: ${friendly(serverError.message)}${serverError.path ? ` (${serverError.path})` : ""}`}</Notice>
      )}
      {!site.header && !site.footer && !site.nav && <LegacyChromeNotice />}

      <div className="grid gap-6 lg:grid-cols-[minmax(24rem,34rem)_minmax(0,1fr)] lg:items-start">
        <fieldset disabled={disabled} className="min-w-0 space-y-7 rounded-xl border bg-card p-4 shadow-card sm:p-6">
          <legend className="sr-only">Header and footer settings</legend>
          <EditorDataContext.Provider value={{ siteId: site.id, pages, posts, media: [] }}>
            <SettingsSection
              title="Header"
              action={
                <Button type="button" variant="ghost" size="sm" disabled={disabled || Object.keys(header).length === 0} onClick={() => { touch(); setHeader({}) }}>
                  <RotateCcw />
                  Use template default
                </Button>
              }
            >
              <div className="space-y-1.5">
                <EnumPicker label="Layout" value={eff.layout} options={HEADER_OPTIONS} onChange={(v) => setH("layout", v)} cols="grid-cols-2 sm:grid-cols-4" />
                <OverrideMark
                  custom={header.layout !== undefined}
                  templateLabel={HEADER_LAYOUT_LABELS[tpl.header.layout]}
                  name="header layout"
                  onReset={() => setH("layout", undefined)}
                  disabled={disabled}
                />
                {eff.layout === "split" && (
                  <p className="text-xs text-muted-foreground">Split needs at least two menu items; with fewer it shows as Centred.</p>
                )}
              </div>
              <ToggleRow
                id="header-sticky"
                label="Sticky header"
                hint="Stays at the top of the screen while visitors scroll."
                checked={eff.sticky}
                onChange={(v) => setH("sticky", v)}
                disabled={disabled}
                mark={<OverrideMark custom={header.sticky !== undefined} templateLabel={onOff(tpl.header.sticky)} name="sticky header" onReset={() => setH("sticky", undefined)} disabled={disabled} />}
              />
              <ToggleRow
                id="header-logo"
                label="Show logo"
                hint={hasLogo ? undefined : "Upload a logo on the Site style page."}
                checked={eff.show_logo}
                onChange={(v) => setH("show_logo", v)}
                disabled={disabled || (eff.show_logo && !eff.show_title)}
                mark={<OverrideMark custom={header.show_logo !== undefined} templateLabel={onOff(tpl.header.show_logo)} name="show logo" onReset={() => setH("show_logo", undefined)} disabled={disabled} />}
              />
              <ToggleRow
                id="header-title"
                label="Show site name"
                hint={hasLogo ? "Turn off when your logo already includes the name." : "Always shown while there's no logo."}
                checked={eff.show_title}
                onChange={(v) => setH("show_title", v)}
                disabled={disabled || (eff.show_title && !eff.show_logo)}
                mark={<OverrideMark custom={header.show_title !== undefined} templateLabel={onOff(tpl.header.show_title)} name="show site name" onReset={() => setH("show_title", undefined)} disabled={disabled} />}
              />
              <FieldError message={errors.get("header.show_title") && "Show the logo or the site name (or both)."} />
              <p className="text-xs text-muted-foreground">
                Menu items are set on the{" "}
                <Link className="underline underline-offset-2 hover:text-foreground pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:min-w-12 pointer-coarse:items-center pointer-coarse:justify-center" to={backTo.replace(/\/edit$/, "/menu")}>
                  Menu
                </Link>{" "}
                page.
              </p>
            </SettingsSection>

            <SettingsSection
              title="Footer"
              action={
                <Button type="button" variant="ghost" size="sm" disabled={disabled || Object.keys(footer).length === 0} onClick={() => { touch(); setFooter({}) }}>
                  <RotateCcw />
                  Use template default
                </Button>
              }
            >
              <div className="space-y-1.5">
                <EnumPicker label="Layout" value={eff.footerLayout} options={FOOTER_OPTIONS} onChange={(v) => setF("layout", v)} cols="grid-cols-3" />
                <OverrideMark
                  custom={footer.layout !== undefined}
                  templateLabel={FOOTER_LAYOUT_LABELS[tpl.footer.layout]}
                  name="footer layout"
                  onReset={() => setF("layout", undefined)}
                  disabled={disabled}
                />
                <p className="text-xs text-muted-foreground">Every layout shows whatever you add below; the layout decides the arrangement.</p>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-baseline justify-between gap-2">
                  <Label htmlFor="footer-text">Footer text</Label>
                  <span className={cn("text-xs tabular-nums text-muted-foreground", textLen > CHROME_LIMITS.footerText && "text-destructive")}>
                    {textLen}/{CHROME_LIMITS.footerText}
                  </span>
                </div>
                <Textarea
                  id="footer-text"
                  rows={2}
                  value={footer.text ?? ""}
                  placeholder={footer.text === undefined ? "Your template's text" : ""}
                  aria-invalid={errors.has("footer.text") || undefined}
                  onChange={(e) => setF("text", e.target.value)}
                />
                <OverrideMark custom={footer.text !== undefined} templateLabel="" name="footer text" onReset={() => setF("text", undefined)} disabled={disabled} />
                <FieldError message={errors.get("footer.text")} />
              </div>

              <ToggleRow
                id="footer-copyright"
                label="Copyright line"
                hint={`© ${new Date().getFullYear()} ${site.name}`}
                checked={eff.show_copyright}
                onChange={(v) => setF("show_copyright", v)}
                disabled={disabled}
                mark={<OverrideMark custom={footer.show_copyright !== undefined} templateLabel={onOff(tpl.footer.show_copyright)} name="copyright line" onReset={() => setF("show_copyright", undefined)} disabled={disabled} />}
              />

              <div className="space-y-2">
                <h3 className="text-sm font-medium text-foreground">Social links</h3>
                {/* JIN-499: never inherited from the template, so no "Use template default" here */}
                <p className="text-xs text-muted-foreground">Only the social links you add here appear on your site.</p>
                {eff.footerLayout === "social" && !footer.social?.length && (
                  <p className="text-xs text-muted-foreground">Your footer uses the Social layout. Add social links to show icons.</p>
                )}
                <SocialEditor social={footer.social ?? []} errors={errors} disabled={disabled} onChange={(s) => setF("social", s)} />
              </div>

              <div className="space-y-2">
                <h3 className="text-sm font-medium text-foreground">Link columns</h3>
                <p className="text-xs text-muted-foreground">Up to {CHROME_LIMITS.columns} columns, each with a heading and up to {CHROME_LIMITS.columnLinks} links.</p>
                <InheritableList present={footer.columns !== undefined} name="link columns" disabled={disabled} onReset={() => setF("columns", undefined)}>
                  <ColumnsEditor columns={footer.columns ?? []} errors={errors} warnings={warnings} disabled={disabled} onChange={(c) => setF("columns", c)} />
                </InheritableList>
              </div>

              <div className="space-y-2">
                <h3 className="text-sm font-medium text-foreground">Footer links</h3>
                <InheritableList present={footer.links !== undefined} name="footer links" disabled={disabled} onReset={() => setF("links", undefined)}>
                  <LinksEditor links={footer.links ?? []} max={CHROME_LIMITS.footerLinks} path="footer.links" errors={errors} warnings={warnings} disabled={disabled} onChange={(l) => setF("links", l)} />
                </InheritableList>
              </div>
            </SettingsSection>
          </EditorDataContext.Provider>
        </fieldset>

        <ChromePreview
          cssHref={cssHref}
          css={css}
          headerHtml={preview.data?.header_html ?? ""}
          footerHtml={preview.data?.footer_html ?? ""}
          loading={preview.loading}
          error={clientErrors.length ? "Fix the highlighted settings to update the preview." : preview.error?.message}
          // JIN-194: stays on desktop. At 768 and below the four header layouts collapse to two looks.
          defaultDevice="desktop"
          className={cn(
            "order-first h-[18rem] sm:h-[26rem] lg:sticky lg:top-20 lg:order-none lg:h-[calc(100dvh-8rem)] lg:min-h-[32rem]",
            // Phones: stick below the 56 px app header (not over it); on short screens don't stick at all,
            // or the panel would cover the middle of the screen.
            "max-lg:[@media(min-height:701px)]:sticky max-lg:top-14 max-lg:[@media(min-height:701px)]:z-10",
          )}
        />
      </div>
    </TenantPage>
  )
}

function ColumnsEditor({
  columns,
  errors,
  warnings,
  disabled,
  onChange,
}: {
  columns: FooterColumn[]
  errors: Map<string, string>
  warnings: Map<string, string>
  disabled: boolean
  onChange: (c: FooterColumn[]) => void
}) {
  const set = (i: number, v: FooterColumn) => onChange(columns.map((c, j) => (j === i ? v : c)))
  return (
    <div className="space-y-3">
      {columns.map((c, i) => (
        <div key={i} className="space-y-2 rounded-lg border bg-muted/30 p-3">
          <div className="flex items-center gap-2">
            <Input
              value={c.heading}
              aria-label={`Column ${i + 1} heading`}
              placeholder="Column heading"
              maxLength={CHROME_LIMITS.columnHeading + 20}
              aria-invalid={errors.has(`footer.columns[${i}].heading`) || undefined}
              onChange={(e) => set(i, { ...c, heading: e.target.value })}
              className="h-9"
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              disabled={disabled}
              aria-label={`Remove column ${i + 1}${c.heading ? ` (${c.heading})` : ""}`}
              onClick={() => onChange(columns.filter((_, j) => j !== i))}
              className="text-muted-foreground hover:text-destructive"
            >
              <Trash2 />
            </Button>
          </div>
          <FieldError message={errors.get(`footer.columns[${i}].heading`)} />
          <LinksEditor
            links={c.links}
            max={CHROME_LIMITS.columnLinks}
            path={`footer.columns[${i}].links`}
            errors={errors}
            warnings={warnings}
            disabled={disabled}
            onChange={(links) => set(i, { ...c, links })}
            noun={`column ${i + 1} link`}
          />
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={disabled || columns.length >= CHROME_LIMITS.columns}
        onClick={() => onChange([...columns, { heading: "", links: [] }])}
      >
        <Plus />
        Add column
      </Button>
    </div>
  )
}

/** Route: /:tenantSlug/sites/:siteId/header-footer */
export function SiteHeaderFooterPage() {
  const { siteId = "" } = useParams<{ siteId: string }>()
  const { api, basePath } = useTenantScope()
  const { canEdit } = useTenantRole()
  const { data, setSite, loadError, retry } = useSiteSettings(siteId)
  const { cssHref, css } = useSiteCss(data)
  useSiteCrumb(loadError ? null : data === undefined ? undefined : (data?.site ?? null))

  const onSave = useCallback(
    async (body: { header?: object | null; footer?: object | null }): Promise<SaveResult> => {
      const token = await getToken()
      const r = await saveSiteChrome(api, token, siteId, body)
      if (!r.ok) return { ok: false, error: r.error, path: r.path }
      setSite(r.data.site)
      return { ok: true, site: r.data.site }
    },
    [api, siteId, setSite],
  )

  if (loadError)
    return (
      <TenantPage>
        <EmptyState
          icon={TriangleAlert}
          title="Couldn't load this site"
          description={`${loadError}. Check your connection and try again.`}
          action={
            <Button variant="outline" onClick={retry}>
              <RotateCcw />
              Try again
            </Button>
          }
        />
      </TenantPage>
    )
  if (data === undefined)
    return (
      <TenantPage>
        <LoadingState label="Loading header and footer…" />
      </TenantPage>
    )
  if (!data)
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
    <HeaderFooterPanel
      key={data.site.id}
      site={data.site}
      pages={data.pages}
      posts={data.posts}
      cssHref={cssHref}
      css={css}
      canEdit={canEdit}
      onSave={onSave}
      backTo={`${basePath}/sites/${siteId}/edit`}
    />
  )
}
