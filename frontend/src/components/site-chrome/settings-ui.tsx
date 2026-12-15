/** Shared pieces of the Menu and Header & footer pages (T-49). */
import type { ReactNode } from "react"
import { Info } from "lucide-react"
import { cn } from "@/lib/utils"

export function SettingsSection({
  title,
  description,
  action,
  children,
  className,
}: {
  title: string
  description?: ReactNode
  action?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={cn("space-y-4 border-b pb-7 last:border-b-0 last:pb-0", className)}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 space-y-0.5">
          <h2 className="text-base font-semibold tracking-tight text-foreground">{title}</h2>
          {description && <p className="text-sm text-muted-foreground">{description}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

/**
 * A site with no header, footer or menu setting may still publish its original (legacy) header and
 * footer (ADR-0004 §3.2). The site API doesn't say which, so the first save is flagged.
 */
export function LegacyChromeNotice() {
  return (
    <p className="flex items-start gap-2 rounded-lg border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
      <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>
        The preview shows the current header and footer design. If your site was published before it existed, saving any
        menu, header or footer setting switches your site to this design the next time you publish.
      </span>
    </p>
  )
}

/** A small "template default" / "custom" marker with a reset action for one overridden setting. */
export function OverrideMark({
  custom,
  templateLabel,
  onReset,
  disabled,
  name,
}: {
  custom: boolean
  templateLabel: string
  onReset: () => void
  disabled?: boolean
  name: string
}) {
  if (!custom)
    return <span className="text-xs text-muted-foreground">Template default{templateLabel ? `: ${templateLabel}` : ""}</span>
  return (
    <span className="flex items-center gap-2 text-xs">
      <span className="rounded-full bg-primary/10 px-2 py-0.5 font-medium text-primary">Custom</span>
      <button
        type="button"
        disabled={disabled}
        onClick={onReset}
        aria-label={`Use template default${templateLabel ? ` (${templateLabel})` : ""} for ${name}`}
        className="text-muted-foreground underline underline-offset-2 hover:text-foreground disabled:opacity-50 pointer-coarse:min-h-11"
      >
        Use template default{templateLabel ? ` (${templateLabel})` : ""}
      </button>
    </span>
  )
}
