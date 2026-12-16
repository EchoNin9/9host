import type { AnalyticsDataPoint, TopPage } from "@/lib/api"

/** "2026-12-03" → "Dec 3" (UTC, so the day never shifts with the viewer's zone). */
function formatDay(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })
}

/** Text equivalent of the page-views chart: total and the peak day. */
export function viewsSummary(points: AnalyticsDataPoint[]): string {
  const total = points.reduce((n, p) => n + (p.count || 0), 0)
  if (!points.length || total === 0) return "No page views in the last 30 days."
  const peak = points.reduce((a, b) => (b.count > a.count ? b : a))
  return `${total.toLocaleString()} page views in total. Busiest day: ${formatDay(peak.date)}, with ${peak.count.toLocaleString()}.`
}

/** Text equivalent of the top-pages chart: the first five with their counts. */
export function topPagesSummary(pages: TopPage[]): string {
  if (!pages.length) return "No page views recorded yet."
  const top = [...pages].sort((a, b) => b.views - a.views).slice(0, 5)
  return `Top ${top.length === 1 ? "page" : `${top.length} pages`}: ${top
    .map((p) => `${p.path} (${p.views.toLocaleString()})`)
    .join(", ")}.`
}
