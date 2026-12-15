/** JIN-193 plan M3: the live badge rule table. */
import { describe, expect, it } from "vitest"
import { liveState, type LiveKind, type LivePageInput, type LiveSiteInput } from "@/editor/live-state"

const T = (h: number) => `2026-12-15T${String(h).padStart(2, "0")}:00:00.000001+00:00`
const LIVE_SITE = (h: number): LiveSiteInput => ({ status: "published", published_at: T(h) })

const cases: [string, LivePageInput, LiveSiteInput, LiveKind, string][] = [
  // 0: a rollback wins over every timestamp rule.
  ["rolled back, published page", { status: "PUBLISHED", published_at: T(1), updated_at: T(2) }, { ...LIVE_SITE(9), rolled_back_to: 3 }, "rolled-back", "Site rolled back to v3 · publish to update"],
  ["rolled back, draft page", { status: "DRAFT" }, { status: "published", rolled_back_to: 1 }, "rolled-back", "Site rolled back to v1 · publish to update"],
  // 1: draft now, but the last site publish happened while it was published.
  ["draft, live before unpublish", { status: "DRAFT", published_at: T(1), updated_at: T(5) }, LIVE_SITE(3), "draft-still-live", "Draft · still on the live site until you unpublish"],
  ["draft, site published exactly at page publish", { status: "DRAFT", published_at: T(3), updated_at: T(5) }, LIVE_SITE(3), "draft-still-live", "Draft · still on the live site until you unpublish"],
  // 2: plain drafts.
  ["draft, never published", { status: "DRAFT", updated_at: T(5) }, LIVE_SITE(9), "draft", "Draft · not on the live site"],
  ["draft, unpublish went live", { status: "DRAFT", published_at: T(1), updated_at: T(5) }, LIVE_SITE(6), "draft", "Draft · not on the live site"],
  ["draft, site publish before the page was ever published", { status: "DRAFT", published_at: T(4), updated_at: T(5) }, LIVE_SITE(3), "draft", "Draft · not on the live site"],
  ["draft, site never published", { status: "DRAFT", published_at: T(1), updated_at: T(5) }, { status: "draft" }, "draft", "Draft · not on the live site"],
  ["draft, lower-case status", { status: "draft" }, {}, "draft", "Draft · not on the live site"],
  // 3: published, but the site isn't.
  ["published, site never published", { status: "PUBLISHED", published_at: T(1), updated_at: T(2) }, { status: "draft" }, "not-live-yet", "Published · not live yet"],
  ["published, site status published but no timestamp", { status: "PUBLISHED", published_at: T(1), updated_at: T(2) }, { status: "published" }, "not-live-yet", "Published · not live yet"],
  ["published, site timestamp unparsable", { status: "PUBLISHED", published_at: T(1), updated_at: T(2) }, { status: "published", published_at: "nope" }, "not-live-yet", "Published · not live yet"],
  // 4: live.
  ["published, site published after the last save", { status: "PUBLISHED", published_at: T(1), updated_at: T(2) }, LIVE_SITE(3), "live", "Live"],
  ["published, site published at the same instant", { status: "PUBLISHED", published_at: T(1), updated_at: T(3) }, LIVE_SITE(3), "live", "Live"],
  ["published, no page published_at but site after save", { status: "PUBLISHED", updated_at: T(2) }, LIVE_SITE(3), "live", "Live"],
  // 5: live, with newer edits.
  ["published, edited after going live", { status: "PUBLISHED", published_at: T(1), updated_at: T(5) }, LIVE_SITE(3), "live-newer-edits", "Live · newer edits not published"],
  // 6: published after the last site publish.
  ["published after the last site publish", { status: "PUBLISHED", published_at: T(4), updated_at: T(5) }, LIVE_SITE(3), "not-live-yet", "Published · not live yet"],
  // Fallbacks: a rule needs a timestamp that is missing or unparsable.
  ["published, page updated_at missing", { status: "PUBLISHED", published_at: T(1) }, LIVE_SITE(3), "unknown", "Published"],
  ["published, page updated_at unparsable", { status: "PUBLISHED", published_at: T(1), updated_at: "v-1" }, LIVE_SITE(3), "unknown", "Published"],
  ["published, page published_at missing and edited after", { status: "PUBLISHED", updated_at: T(5) }, LIVE_SITE(3), "unknown", "Published"],
  ["draft, page updated_at missing after a publish", { status: "DRAFT", published_at: T(1) }, LIVE_SITE(3), "unknown", "Draft"],
]

describe("liveState", () => {
  it.each(cases)("%s", (_name, page, site, kind, label) => {
    const s = liveState(page, site)
    expect(s.kind).toBe(kind)
    expect(s.label).toBe(label)
  })

  it("tones: Live is success, plain drafts neutral, the rest warning", () => {
    expect(liveState({ status: "PUBLISHED", published_at: T(1), updated_at: T(2) }, LIVE_SITE(3)).tone).toBe("success")
    expect(liveState({ status: "DRAFT" }, {}).tone).toBe("neutral")
    expect(liveState({ status: "PUBLISHED", updated_at: T(2) }, {}).tone).toBe("warning")
    expect(liveState({ status: "DRAFT" }, { rolled_back_to: 2 }).tone).toBe("warning")
    expect(liveState({ status: "DRAFT", published_at: T(1), updated_at: T(5) }, LIVE_SITE(3)).tone).toBe("warning")
  })
})
