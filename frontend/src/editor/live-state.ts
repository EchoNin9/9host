/**
 * Page editor live badge (JIN-193 plan M3): is this page on the live site, as of the latest page
 * and site data? Pure and always derived from those inputs; nothing ever forces "Live".
 *
 * Timestamps: `page.published_at` is set the first time the page is Published and never cleared;
 * `page.updated_at` moves on every save; `site.published_at` moves on every publish and rollback.
 * A missing or unparsable timestamp counts as absent; when a rule needs one that is absent, the
 * badge falls back to the plain status word with no claim about the live site.
 */

export type LiveTone = "success" | "warning" | "neutral"

export type LiveKind =
  | "rolled-back"
  | "draft-still-live"
  | "draft"
  | "not-live-yet"
  | "live"
  | "live-newer-edits"
  | "unknown"

export interface LiveState {
  kind: LiveKind
  label: string
  tone: LiveTone
}

export interface LivePageInput {
  status?: string | null
  published_at?: string | null
  updated_at?: string | null
}

export interface LiveSiteInput {
  status?: string | null
  published_at?: string | null
  rolled_back_to?: number | null
}

// ISO 8601 only: V8's lenient Date.parse accepts strings like "v-1" as real dates.
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/

const time = (v: string | null | undefined): number | null => {
  if (!v || !ISO.test(v)) return null
  const t = Date.parse(v)
  return Number.isNaN(t) ? null : t
}

export function liveState(page: LivePageInput, site: LiveSiteInput): LiveState {
  const published = (page.status ?? "").toUpperCase() === "PUBLISHED"
  if (site.rolled_back_to != null)
    return { kind: "rolled-back", label: `Site rolled back to v${site.rolled_back_to} · publish to update`, tone: "warning" }

  const pagePub = time(page.published_at)
  const pageUpd = time(page.updated_at)
  const sitePub = time(site.published_at)
  const siteLive = (site.status ?? "").toLowerCase() === "published" && sitePub !== null

  if (!published) {
    if (siteLive && pagePub !== null) {
      // Rule 1 needs the page's last change to tell "still live" from "unpublished since".
      if (pageUpd === null) return { kind: "unknown", label: "Draft", tone: "neutral" }
      if (sitePub >= pagePub && sitePub < pageUpd)
        return { kind: "draft-still-live", label: "Draft · still on the live site until you unpublish", tone: "warning" }
    }
    return { kind: "draft", label: "Draft · not on the live site", tone: "neutral" }
  }

  if (!siteLive) return { kind: "not-live-yet", label: "Published · not live yet", tone: "warning" }
  if (pageUpd === null) return { kind: "unknown", label: "Published", tone: "neutral" }
  if (sitePub >= pageUpd) return { kind: "live", label: "Live", tone: "success" }
  if (pagePub === null) return { kind: "unknown", label: "Published", tone: "neutral" }
  if (sitePub >= pagePub) return { kind: "live-newer-edits", label: "Live · newer edits not published", tone: "warning" }
  return { kind: "not-live-yet", label: "Published · not live yet", tone: "warning" }
}
