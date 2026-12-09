/**
 * T-55: autosave controller. Debounce, coalescing, in-flight queueing, retry with backoff,
 * conflict stop. Fake timers throughout; `save` is a controllable mock.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { createAutosaver, type SaveOutcome, type SaveState } from "@/editor/autosave"

type Deferred = { resolve: (o: SaveOutcome) => void; value: string }

function setup(opts: { backoffMs?: number[] } = {}) {
  const pending: Deferred[] = []
  const save = vi.fn(
    (value: string) =>
      new Promise<SaveOutcome>((resolve) => {
        pending.push({ resolve, value })
      })
  )
  const states: SaveState[] = []
  const a = createAutosaver<string>({
    save,
    debounceMs: 2000,
    backoffMs: opts.backoffMs ?? [1000, 4000],
    onState: (s) => states.push(s),
    now: () => new Date("2026-12-09T10:30:00Z"),
  })
  const last = () => states[states.length - 1]
  /** Settle the oldest in-flight save and let the promise chain run. */
  const settle = async (o: SaveOutcome) => {
    pending.shift()!.resolve(o)
    await vi.advanceTimersByTimeAsync(0)
  }
  return { a, save, last, settle, pending }
}

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

describe("autosave", () => {
  it("one save after the debounce, then Saved with the time", async () => {
    const { a, save, last, settle } = setup()
    a.change("v1")
    expect(last()).toEqual({ kind: "unsaved" })
    await vi.advanceTimersByTimeAsync(1999)
    expect(save).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(save).toHaveBeenCalledTimes(1)
    expect(save).toHaveBeenCalledWith("v1")
    expect(last()).toEqual({ kind: "saving" })
    await settle({ ok: true })
    expect(last()).toEqual({ kind: "saved", at: new Date("2026-12-09T10:30:00Z") })
    expect(a.isPending()).toBe(false)
  })

  it("rapid edits coalesce into one save of the latest value", async () => {
    const { a, save } = setup()
    a.change("v1")
    await vi.advanceTimersByTimeAsync(1500)
    a.change("v2")
    await vi.advanceTimersByTimeAsync(1500)
    a.change("v3")
    await vi.advanceTimersByTimeAsync(2000)
    expect(save).toHaveBeenCalledTimes(1)
    expect(save).toHaveBeenCalledWith("v3")
  })

  it("an edit during an in-flight save produces a follow-up save with the latest state", async () => {
    const { a, save, last, settle } = setup()
    a.change("v1")
    await vi.advanceTimersByTimeAsync(2000)
    a.change("v2")
    a.change("v3")
    expect(a.isPending()).toBe(true)
    await settle({ ok: true })
    // Not reported as Saved: v3 is still unsaved.
    expect(last()).not.toMatchObject({ kind: "saved" })
    await vi.advanceTimersByTimeAsync(2000)
    expect(save).toHaveBeenCalledTimes(2)
    expect(save).toHaveBeenLastCalledWith("v3")
    await settle({ ok: true })
    expect(last()).toMatchObject({ kind: "saved" })
  })

  it("never runs two saves at once", async () => {
    const { a, save } = setup()
    a.change("v1")
    await vi.advanceTimersByTimeAsync(2000)
    a.change("v2")
    await vi.advanceTimersByTimeAsync(5000)
    void a.flush()
    await vi.advanceTimersByTimeAsync(0)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it("failure shows the failed state and retries with backoff; success then shows Saved", async () => {
    const { a, save, last, settle } = setup({ backoffMs: [1000, 4000] })
    a.change("v1")
    await vi.advanceTimersByTimeAsync(2000)
    await settle({ ok: false, error: "Request failed (500)" })
    expect(last()).toEqual({ kind: "failed", error: "Request failed (500)", offline: false })
    expect(a.isPending()).toBe(true)
    await vi.advanceTimersByTimeAsync(999)
    expect(save).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(save).toHaveBeenCalledTimes(2)
    expect(save).toHaveBeenLastCalledWith("v1")
    await settle({ ok: false, error: "Network error", offline: true })
    expect(last()).toMatchObject({ kind: "failed", offline: true })
    // Second retry waits longer.
    await vi.advanceTimersByTimeAsync(3999)
    expect(save).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1)
    expect(save).toHaveBeenCalledTimes(3)
    await settle({ ok: true })
    expect(last()).toMatchObject({ kind: "saved" })
  })

  it("Retry saves at once and keeps the latest edit made while failed", async () => {
    const { a, save, settle } = setup({ backoffMs: [60000] })
    a.change("v1")
    await vi.advanceTimersByTimeAsync(2000)
    await settle({ ok: false, error: "x" })
    a.change("v2")
    a.retry()
    await vi.advanceTimersByTimeAsync(0)
    expect(save).toHaveBeenCalledTimes(2)
    expect(save).toHaveBeenLastCalledWith("v2")
  })

  it("flush saves now (manual Save / blur) and resolves true when everything is saved", async () => {
    const { a, save, settle } = setup()
    a.change("v1")
    const done = a.flush()
    await vi.advanceTimersByTimeAsync(0)
    expect(save).toHaveBeenCalledWith("v1")
    await settle({ ok: true })
    await expect(done).resolves.toBe(true)
    // Debounce timer was cancelled: no second save.
    await vi.advanceTimersByTimeAsync(5000)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it("flush during an in-flight save waits for the follow-up", async () => {
    const { a, save, settle } = setup()
    a.change("v1")
    await vi.advanceTimersByTimeAsync(2000)
    a.change("v2")
    const done = a.flush()
    await settle({ ok: true })
    expect(save).toHaveBeenLastCalledWith("v2")
    await settle({ ok: true })
    await expect(done).resolves.toBe(true)
  })

  it("flush resolves false on failure", async () => {
    const { a, settle } = setup()
    a.change("v1")
    const done = a.flush()
    await vi.advanceTimersByTimeAsync(0)
    await settle({ ok: false, error: "x" })
    await expect(done).resolves.toBe(false)
  })

  it("flush with nothing pending resolves true without saving", async () => {
    const { a, save } = setup()
    await expect(a.flush()).resolves.toBe(true)
    expect(save).not.toHaveBeenCalled()
  })

  it("saveNow forces a save of the given value even when nothing changed", async () => {
    const { a, save, settle } = setup()
    const done = a.saveNow("v0")
    await vi.advanceTimersByTimeAsync(0)
    expect(save).toHaveBeenCalledWith("v0")
    await settle({ ok: true })
    await expect(done).resolves.toBe(true)
  })

  it("a non-retryable failure (validation) does not back off; the next edit saves again", async () => {
    const { a, save, last, settle } = setup()
    a.change("bad")
    await vi.advanceTimersByTimeAsync(2000)
    await settle({ ok: false, error: "Invalid block", retryable: false })
    expect(last()).toMatchObject({ kind: "failed", error: "Invalid block" })
    await vi.advanceTimersByTimeAsync(120000)
    expect(save).toHaveBeenCalledTimes(1)
    a.change("fixed")
    await vi.advanceTimersByTimeAsync(2000)
    expect(save).toHaveBeenLastCalledWith("fixed")
  })

  describe("conflict", () => {
    async function inConflict() {
      const s = setup()
      s.a.change("mine")
      await vi.advanceTimersByTimeAsync(2000)
      await s.settle({ ok: false, conflict: true, error: "Page was changed elsewhere." })
      return s
    }

    it("shows the conflict and stops autosaving (no retries, edits do not save)", async () => {
      const { a, save, last } = await inConflict()
      expect(last()).toEqual({ kind: "conflict" })
      a.change("mine-2")
      expect(last()).toEqual({ kind: "conflict" })
      await vi.advanceTimersByTimeAsync(120000)
      expect(save).toHaveBeenCalledTimes(1)
      await expect(a.flush()).resolves.toBe(false)
      expect(save).toHaveBeenCalledTimes(1)
      expect(a.isPending()).toBe(true)
    })

    it("overwrite saves the latest local value and resumes autosave", async () => {
      const { a, save, last, settle } = await inConflict()
      a.change("mine-2")
      const done = a.overwrite()
      await vi.advanceTimersByTimeAsync(0)
      expect(save).toHaveBeenCalledTimes(2)
      expect(save).toHaveBeenLastCalledWith("mine-2")
      await settle({ ok: true })
      await expect(done).resolves.toBe(true)
      expect(last()).toMatchObject({ kind: "saved" })
      a.change("mine-3")
      await vi.advanceTimersByTimeAsync(2000)
      expect(save).toHaveBeenCalledTimes(3)
    })

    it("discard drops local changes, shows Saved and resumes autosave", async () => {
      const { a, save, last } = await inConflict()
      a.discard()
      expect(a.isPending()).toBe(false)
      expect(last()).toMatchObject({ kind: "saved" })
      await vi.advanceTimersByTimeAsync(120000)
      expect(save).toHaveBeenCalledTimes(1)
      a.change("after-reload")
      await vi.advanceTimersByTimeAsync(2000)
      expect(save).toHaveBeenLastCalledWith("after-reload")
    })
  })

  it("dispose cancels timers", async () => {
    const { a, save } = setup()
    a.change("v1")
    a.dispose()
    await vi.advanceTimersByTimeAsync(10000)
    expect(save).not.toHaveBeenCalled()
  })
})
