/**
 * Autosave controller (T-55). Framework-free so it can be tested with fake timers.
 *
 * - `change(v)` records the latest value and (re)starts the idle debounce.
 * - One save at a time. Edits made while a save is in flight are kept and saved next
 *   (always the latest value, never a stale one).
 * - A failed save keeps the value and retries with backoff; `retry()` saves at once.
 * - A conflict (someone else saved first) stops autosave until the caller picks
 *   `overwrite()` (save mine anyway) or `discard()` (drop mine, after reloading theirs).
 * - `flush()` / `saveNow(v)` are the manual Save and blur/hidden paths; they share `run`.
 */

export type SaveOutcome =
  | { ok: true }
  /** `retryable: false` (e.g. a validation error) waits for an edit or Retry instead of backing off. */
  | { ok: false; error: string; offline?: boolean; conflict?: boolean; retryable?: boolean }

export type SaveState =
  | { kind: "saved"; at: Date | null }
  | { kind: "unsaved" }
  | { kind: "saving" }
  | { kind: "failed"; error: string; offline: boolean }
  | { kind: "conflict" }

export interface AutosaverOptions<T> {
  save: (value: T) => Promise<SaveOutcome>
  onState: (s: SaveState) => void
  debounceMs?: number
  /** Retry delays after consecutive failures; the last one repeats. */
  backoffMs?: number[]
  now?: () => Date
}

export interface Autosaver<T> {
  change: (value: T) => void
  /** Save any pending value now. Resolves true when nothing is left unsaved. */
  flush: () => Promise<boolean>
  /** Save this value now, even if nothing changed (manual Save). */
  saveNow: (value: T) => Promise<boolean>
  retry: () => void
  /** Conflict: save the local value anyway, then resume autosave. */
  overwrite: () => Promise<boolean>
  /** Conflict: drop the local value (the caller reloads theirs), then resume autosave. */
  discard: () => void
  /** True while something is unsaved: queued, in flight, failed or in conflict. */
  isPending: () => boolean
  dispose: () => void
}

export const AUTOSAVE_DEBOUNCE_MS = 2000
export const AUTOSAVE_BACKOFF_MS = [2000, 5000, 15000, 30000]

const NONE = Symbol("none")

export function createAutosaver<T>(opts: AutosaverOptions<T>): Autosaver<T> {
  const debounceMs = opts.debounceMs ?? AUTOSAVE_DEBOUNCE_MS
  const backoff = opts.backoffMs ?? AUTOSAVE_BACKOFF_MS
  const now = opts.now ?? (() => new Date())

  let pending: T | typeof NONE = NONE
  let inFlight = false
  let runWhenIdle = false
  let failures = 0
  let conflict = false
  let failed: SaveState | null = null
  let timer: ReturnType<typeof setTimeout> | null = null
  let disposed = false
  let waiters: ((saved: boolean) => void)[] = []

  const emit = (s: SaveState) => {
    if (!disposed) opts.onState(s)
  }
  const clearTimer = () => {
    if (timer !== null) clearTimeout(timer)
    timer = null
  }
  const schedule = (ms: number) => {
    clearTimer()
    timer = setTimeout(() => {
      timer = null
      void run()
    }, ms)
  }
  const settleWaiters = (saved: boolean) => {
    const w = waiters
    waiters = []
    w.forEach((f) => f(saved))
  }
  const waitForIdle = () =>
    new Promise<boolean>((resolve) => {
      waiters.push(resolve)
    })

  async function run(): Promise<void> {
    if (disposed || conflict) return
    if (inFlight) {
      runWhenIdle = true
      return
    }
    if (pending === NONE) {
      settleWaiters(true)
      return
    }
    clearTimer()
    const value = pending
    pending = NONE
    inFlight = true
    runWhenIdle = false
    emit({ kind: "saving" })
    let out: SaveOutcome
    try {
      out = await opts.save(value)
    } catch (e) {
      out = { ok: false, error: e instanceof Error ? e.message : "Save failed" }
    }
    inFlight = false
    if (disposed) return
    if (out.ok) {
      failures = 0
      failed = null
      if (pending === NONE) {
        emit({ kind: "saved", at: now() })
        settleWaiters(true)
      } else {
        emit({ kind: "unsaved" })
        // A flush or an expired debounce asked while we were busy: go again now.
        if (runWhenIdle || waiters.length) void run()
        else if (timer === null) schedule(debounceMs)
      }
      return
    }
    // Keep the newest value: an edit made during the save wins over the one that failed.
    if (pending === NONE) pending = value
    if (out.conflict) {
      conflict = true
      clearTimer()
      emit({ kind: "conflict" })
      settleWaiters(false)
      return
    }
    failed = { kind: "failed", error: out.error, offline: !!out.offline }
    emit(failed)
    settleWaiters(false)
    if (out.retryable === false) return
    schedule(backoff[Math.min(failures, backoff.length - 1)])
    failures += 1
  }

  return {
    change(value) {
      if (disposed) return
      pending = value
      if (conflict) return
      // While failed, keep showing the failure (and its Retry) until a save succeeds.
      if (!inFlight) emit(failed ?? { kind: "unsaved" })
      schedule(debounceMs)
    },
    flush() {
      if (conflict) return Promise.resolve(false)
      if (!inFlight && pending === NONE) return Promise.resolve(true)
      const p = waitForIdle()
      void run()
      return p
    },
    saveNow(value) {
      pending = value
      return this.flush()
    },
    retry() {
      if (conflict) return
      void run()
    },
    overwrite() {
      conflict = false
      if (pending === NONE) return Promise.resolve(true)
      const p = waitForIdle()
      void run()
      return p
    },
    discard() {
      conflict = false
      failed = null
      failures = 0
      pending = NONE
      clearTimer()
      emit({ kind: "saved", at: now() })
    },
    isPending: () => inFlight || pending !== NONE || conflict,
    dispose() {
      disposed = true
      clearTimer()
      settleWaiters(false)
    },
  }
}
