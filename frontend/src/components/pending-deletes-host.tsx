import { useEffect, useState, useSyncExternalStore } from "react"
import { Loader2, Trash2, X } from "lucide-react"

import { Button } from "@/components/ui/button"
import { pendingDeletes } from "@/lib/pending-deletes"
import { cn } from "@/lib/utils"

const TICK_MS = 500

/**
 * App-root host for deferred deletes (JIN-269): runs the clock, shows a countdown toast with Undo
 * for each pending delete, warns before closing the tab, and shows results until dismissed.
 */
export function PendingDeletesHost() {
  const state = useSyncExternalStore(pendingDeletes.subscribe, pendingDeletes.getSnapshot)
  const [now, setNow] = useState(() => Date.now())
  const busy = state.pending.length > 0 || state.committing !== null

  useEffect(() => {
    if (!busy) return
    const t = window.setInterval(() => {
      const n = Date.now()
      setNow(n)
      void pendingDeletes.tick(n)
    }, TICK_MS)
    return () => window.clearInterval(t)
  }, [busy])

  useEffect(() => {
    if (!busy) return
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ""
    }
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
  }, [busy])

  if (!busy && state.notices.length === 0) return null

  return (
    <div
      className="pointer-events-none fixed right-4 bottom-4 z-[60] flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2"
      aria-live="polite"
    >
      {state.notices.map((n) => (
        <div
          key={n.id}
          role={n.tone === "danger" ? "alert" : "status"}
          className={cn(
            "pointer-events-auto flex items-start gap-3 rounded-lg border bg-card px-4 py-3 text-sm shadow-lg",
            n.tone === "danger" && "border-danger/40",
            n.tone === "success" && "border-success/30"
          )}
        >
          <p className="flex-1">{n.message}</p>
          <button
            type="button"
            aria-label="Dismiss"
            className="text-muted-foreground hover:text-foreground"
            onClick={() => pendingDeletes.dismiss(n.id)}
          >
            <X className="size-4" />
          </button>
        </div>
      ))}
      {state.committing && (
        <div
          role="status"
          className="pointer-events-auto flex items-center gap-3 rounded-lg border bg-card px-4 py-3 text-sm shadow-lg"
        >
          <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden />
          Deleting…
        </div>
      )}
      {state.pending.map((p) => {
        const secs = Math.max(0, Math.ceil((p.deadline - now) / 1000))
        return (
          <div
            key={p.id}
            role="status"
            className="pointer-events-auto flex items-center gap-3 rounded-lg border border-warning/40 bg-card px-4 py-3 text-sm shadow-lg"
          >
            <Trash2 className="size-4 shrink-0 text-danger" aria-hidden />
            <p className="min-w-0 flex-1">
              Deleting <span className="font-medium break-words">{p.label}</span> in{" "}
              <span className="tabular font-medium">{secs}s</span>
            </p>
            <Button size="sm" variant="outline" onClick={() => pendingDeletes.undo(p.id)}>
              Undo
            </Button>
          </div>
        )
      })}
    </div>
  )
}
