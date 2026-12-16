/**
 * JIN-269: deferred deletes with an Undo window.
 *
 * A delete is scheduled with an absolute deadline; nothing is sent to the API until it passes.
 * The store is module-level so it survives route changes; <PendingDeletesHost /> (mounted at the
 * app root) runs the clock, renders the toasts and commits deletes one at a time.
 *
 * Fail-safe rules:
 * - Undo, sign-out, or closing the tab before the deadline means the delete never happens.
 * - If the page was asleep (background tab, laptop lid) and wakes well past the deadline, the
 *   delete is cancelled and the user is told, rather than deleting late.
 * - A failed commit puts the user back (the row reappears) and leaves an error until dismissed.
 */

export const UNDO_WINDOW_MS = 60_000
/** Past the deadline by more than this means the page was asleep: cancel instead of deleting. */
export const LATE_GRACE_MS = 15_000

export interface CommitResult {
  ok: boolean
  error?: string
}

export interface PendingDelete {
  id: string
  label: string
  deadline: number
  commit: () => Promise<CommitResult>
}

export interface DeleteNotice {
  id: string
  tone: "danger" | "info" | "success"
  message: string
}

interface State {
  pending: PendingDelete[]
  committing: string | null
  notices: DeleteNotice[]
}

let state: State = { pending: [], committing: null, notices: [] }
const listeners = new Set<() => void>()
const settledListeners = new Set<() => void>()
let noticeSeq = 0

function set(next: Partial<State>) {
  state = { ...state, ...next }
  listeners.forEach((l) => l())
}

export const pendingDeletes = {
  subscribe(l: () => void) {
    listeners.add(l)
    return () => listeners.delete(l)
  },
  getSnapshot: () => state,

  /** Called after any delete commits (or fails) so lists can reload. */
  onSettled(l: () => void) {
    settledListeners.add(l)
    return () => settledListeners.delete(l)
  },

  schedule(item: Omit<PendingDelete, "deadline">, now = Date.now()) {
    if (state.pending.some((p) => p.id === item.id) || state.committing === item.id) return
    set({
      pending: [...state.pending, { ...item, deadline: now + UNDO_WINDOW_MS }],
    })
  },

  undo(id: string) {
    set({ pending: state.pending.filter((p) => p.id !== id) })
  },

  /** Cancel everything still waiting (sign-out). The one already being sent cannot be recalled. */
  cancelAll(reason: string) {
    if (state.pending.length === 0) return
    const n = state.pending.length
    set({ pending: [] })
    notify("info", `${n} pending delete${n === 1 ? "" : "s"} cancelled: ${reason}.`)
  },

  dismiss(noticeId: string) {
    set({ notices: state.notices.filter((n) => n.id !== noticeId) })
  },

  /** True while `id` is waiting or being sent (rows hide themselves at render time). */
  isPending(id: string) {
    return state.committing === id || state.pending.some((p) => p.id === id)
  },

  /** Advance the clock: cancel late items, start the next due commit (one at a time). */
  async tick(now = Date.now()) {
    const late = state.pending.filter((p) => now - p.deadline > LATE_GRACE_MS)
    if (late.length) {
      set({ pending: state.pending.filter((p) => !late.includes(p)) })
      for (const p of late)
        notify("info", `Delete of ${p.label} was cancelled because the page was asleep. Nothing was deleted.`)
    }
    if (state.committing) return
    const due = state.pending.find((p) => p.deadline <= now)
    if (!due) return
    set({
      pending: state.pending.filter((p) => p !== due),
      committing: due.id,
    })
    let result: CommitResult
    try {
      result = await due.commit()
    } catch {
      result = { ok: false, error: "Network error" }
    }
    set({ committing: null })
    if (result.ok) notify("success", `Deleted ${due.label}.`)
    else notify("danger", `Couldn't delete ${due.label}: ${result.error ?? "unknown error"}. Nothing was deleted.`)
    settledListeners.forEach((l) => l())
  },
}

function notify(tone: DeleteNotice["tone"], message: string) {
  noticeSeq += 1
  set({ notices: [...state.notices, { id: `n${noticeSeq}`, tone, message }] })
}

/** Test helper. */
export function resetPendingDeletes() {
  state = { pending: [], committing: null, notices: [] }
  listeners.forEach((l) => l())
}
