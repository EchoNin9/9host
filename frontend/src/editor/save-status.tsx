/**
 * Editor save state (T-55): Saved (time) · Saving… · Unsaved changes · Offline / Save failed
 * with Retry · Changed elsewhere. The text sits in a polite live region so screen readers
 * hear each change without being interrupted; the icon is decorative and colour is never
 * the only signal (every state has its own words).
 */
import { AlertCircle, CheckCircle2, CircleDot, CloudOff, GitCompareArrows, Loader2, RotateCw } from "lucide-react"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import type { SaveState } from "@/editor/autosave"

const timeFmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" })

function saveStateLabel(s: SaveState, extraUnsaved = false): string {
  if (s.kind === "saved") {
    if (extraUnsaved) return "Unsaved changes"
    return s.at ? `Saved ${timeFmt.format(s.at)}` : "Saved"
  }
  if (s.kind === "saving") return "Saving…"
  if (s.kind === "unsaved") return "Unsaved changes"
  if (s.kind === "conflict") return "Changed elsewhere"
  return s.offline ? "Offline, not saved" : "Save failed"
}

export function SaveStatus({ state, extraUnsaved = false, onRetry }: {
  state: SaveState
  /** Changes autosave does not write (the page status): show "Unsaved changes" when otherwise saved. */
  extraUnsaved?: boolean
  onRetry: () => void
}) {
  const label = saveStateLabel(state, extraUnsaved)
  const kind = state.kind === "saved" && extraUnsaved ? "unsaved" : state.kind
  const failed = state.kind === "failed"
  const Icon =
    kind === "saved" ? CheckCircle2
    : kind === "saving" ? Loader2
    : kind === "unsaved" ? CircleDot
    : kind === "conflict" ? GitCompareArrows
    : failed && state.offline ? CloudOff
    : AlertCircle
  return (
    <div className="flex items-center gap-1.5 text-sm" data-save-state={kind}>
      <span
        role="status"
        aria-live="polite"
        title={failed ? state.error : undefined}
        className={cn(
          "inline-flex items-center gap-1.5 whitespace-nowrap",
          kind === "saved" && "text-muted-foreground",
          kind === "saving" && "text-muted-foreground",
          kind === "unsaved" && "text-foreground",
          (kind === "failed" || kind === "conflict") && "font-medium text-destructive"
        )}
      >
        <Icon className={cn("size-4 shrink-0", kind === "saving" && "animate-spin motion-reduce:animate-none")} aria-hidden />
        {label}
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
