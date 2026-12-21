/**
 * Editor save state (T-55, JIN-193): Saved · 12s ago · Saving… · Unsaved changes · Offline / Save
 * failed with Retry · Changed elsewhere. The text sits in a polite live region so screen readers
 * hear each change of state without being interrupted. The "· 12s ago" part ticks, so it is
 * aria-hidden: the region announces "Saved" once, not on every tick. The absolute time is in the
 * tooltip. The icon is decorative and colour is never the only signal (every state has its own words).
 */
import { useEffect, useState } from "react"
import { AlertCircle, CheckCircle2, CircleDot, CloudOff, GitCompareArrows, Loader2, RotateCw } from "lucide-react"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import type { SaveState } from "@/editor/autosave"

const timeFmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", second: "2-digit" })

/** "just now", "12s ago", "3m ago", "2h ago". */
function savedAgo(at: Date, now: Date): string {
  const s = Math.max(0, Math.floor((now.getTime() - at.getTime()) / 1000))
  if (s < 5) return "just now"
  if (s < 60) return `${s}s ago`
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  return `${Math.floor(s / 3600)}h ago`
}

/** The current time, re-read every second for the first minute after `at`, then every 15 s. */
function useNow(at: Date | null): Date {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    // No reset here: a `now` older than a new `at` reads as "just now" until the first tick.
    if (!at) return
    let timer: ReturnType<typeof setTimeout>
    const tick = () => {
      const n = new Date()
      setNow(n)
      timer = setTimeout(tick, n.getTime() - at.getTime() < 60_000 ? 1000 : 15_000)
    }
    timer = setTimeout(tick, 1000)
    return () => clearTimeout(timer)
  }, [at])
  return now
}

function saveStateLabel(s: SaveState): string {
  if (s.kind === "saved") return "Saved"
  if (s.kind === "saving") return "Saving…"
  if (s.kind === "unsaved") return "Unsaved changes"
  if (s.kind === "conflict") return "Changed elsewhere"
  return s.offline ? "Offline, not saved" : "Save failed"
}

export function SaveStatus({ state, onRetry, className, wrap = false }: {
  state: SaveState
  onRetry: () => void
  className?: string
  /** The label and Retry may wrap (the page editor's compact bar, JIN-366). Otherwise one line. */
  wrap?: boolean
}) {
  const at = state.kind === "saved" ? state.at : null
  const now = useNow(at)
  const label = saveStateLabel(state)
  const kind = state.kind
  const failed = state.kind === "failed"
  const Icon =
    kind === "saved" ? CheckCircle2
    : kind === "saving" ? Loader2
    : kind === "unsaved" ? CircleDot
    : kind === "conflict" ? GitCompareArrows
    : failed && state.offline ? CloudOff
    : AlertCircle
  return (
    <div className={cn("flex items-center gap-1.5 text-sm", wrap && "min-w-0 flex-wrap", className)} data-save-state={kind}>
      <span
        role="status"
        aria-live="polite"
        title={failed ? state.error : at ? `Saved at ${timeFmt.format(at)}` : undefined}
        className={cn(
          "inline-flex items-center gap-1.5",
          wrap ? "min-w-0 whitespace-normal" : "whitespace-nowrap",
          kind === "saved" && "text-muted-foreground",
          kind === "saving" && "text-muted-foreground",
          kind === "unsaved" && "text-foreground",
          (kind === "failed" || kind === "conflict") && "font-medium text-destructive"
        )}
      >
        <Icon className={cn("size-4 shrink-0", kind === "saving" && "animate-spin motion-reduce:animate-none")} aria-hidden />
        {label}
        {at && <span aria-hidden="true" data-saved-ago> · {savedAgo(at, now)}</span>}
      </span>
      {failed && (
        <Button size="sm" variant="ghost" className="h-7 px-2" onClick={onRetry}>
          <RotateCw className="size-3.5" aria-hidden />
          Retry
        </Button>
      )}
    </div>
  )
}
