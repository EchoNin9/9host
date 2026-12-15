#!/usr/bin/env node
// Summary table for a run directory: per screen and viewport, the counts of small targets,
// theft failures and scroll extents. `node summary.mjs <run-dir>` rewrites summary.md/.json.
import fs from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"

export function writeSummary(dir) {
  const jdir = path.join(dir, "json")
  const rows = fs.readdirSync(jdir).filter((f) => f.endsWith(".json")).map((f) => JSON.parse(fs.readFileSync(path.join(jdir, f), "utf8")))
  const meta = fs.existsSync(path.join(dir, "meta.json")) ? JSON.parse(fs.readFileSync(path.join(dir, "meta.json"), "utf8")) : {}
  const diff = fs.existsSync(path.join(dir, "scroll-diff.json")) ? JSON.parse(fs.readFileSync(path.join(dir, "scroll-diff.json"), "utf8")) : null
  const order = meta.screens || [...new Set(rows.map((r) => r.screen))]
  const vps = (meta.viewports || []).filter((v) => v.coarse).map((v) => v.id)
  const by = new Map(rows.map((r) => [`${r.screen}@${r.viewport}`, r]))
  const cell = (r) => {
    if (!r) return "–"
    if (r.failed) return "FAILED"
    if (r.unreached) return "unreached"
    if (r.notApplicable) return "n/a"
    const s = r.scroll
    const sx = s.elements.filter((e) => e.scrollableX || e.scrollableY).length
    const cx = s.elements.length - sx
    return `${r.counts.small} / ${r.counts.theft} / ${sx}+${cx}${s.document.extentX ? " docX" : ""}`
  }
  const lines = [
    `# Tap-audit summary`,
    ``,
    `- mode: ${meta.mode}, base: ${meta.base}, run at ${meta.ranAt} (browser clock pinned to ${meta.browserClock})`,
    `- cell = **small targets / theft failures / scroll extents** (scrollable + clipped); \`docX\` = the document scrolls sideways`,
    `- small = effective hit area under 44×44 outside running text; theft = an interactive element whose centre or a corner probe lands on something else`,
    `- 1440 fine is screenshots only and isn't in the table; n/a = the state doesn't exist at that width`,
    ``,
    `| screen | ${vps.join(" | ")} |`,
    `|---|${vps.map(() => "---").join("|")}|`,
  ]
  const totals = Object.fromEntries(vps.map((v) => [v, { small: 0, theft: 0 }]))
  for (const s of order) {
    lines.push(`| ${s} | ${vps.map((v) => cell(by.get(`${s}@${v}`))).join(" | ")} |`)
    for (const v of vps) { const r = by.get(`${s}@${v}`); if (r && r.counts && !r.unreached) { totals[v].small += r.counts.small; totals[v].theft += r.counts.theft } }
  }
  lines.push(`| **total small / theft** | ${vps.map((v) => `**${totals[v].small} / ${totals[v].theft}**`).join(" | ")} |`)
  const problems = rows.filter((r) => r.failed || r.unreached)
  if (problems.length) {
    lines.push("", "## Not measured", "")
    for (const r of problems) lines.push(`- ${r.screen}@${r.viewport}: ${r.failed || r.unreached}`)
  }
  if (diff) {
    lines.push("", "## Scroll-extent diff against baseline", "")
    const keys = Object.keys(diff)
    if (!keys.length) lines.push("No new or larger scroll extents.")
    for (const k of keys) {
      const d = diff[k]
      if (d.missingBaseline) { lines.push(`- ${k}: no baseline file`); continue }
      for (const n of d.new) lines.push(`- **NEW** ${k}: \`${n.key}\` ${n.axis} ${n.was} → ${n.now}`)
      for (const n of d.grew) lines.push(`- GREW ${k}: \`${n.key}\` ${n.axis} ${n.was} → ${n.now}`)
    }
  }
  if (meta.unhandledApi && meta.unhandledApi.length) lines.push("", `Unhandled mock API calls (answered 404): ${meta.unhandledApi.join(", ")}`)
  if (meta.blockedRequests && meta.blockedRequests.length) lines.push("", `Blocked requests: ${meta.blockedRequests.join(", ")}`)
  fs.writeFileSync(path.join(dir, "summary.md"), lines.join("\n") + "\n")
  const json = rows.map((r) => ({ screen: r.screen, viewport: r.viewport, failed: r.failed, unreached: r.unreached, small: r.counts && r.counts.small, theft: r.counts && r.counts.theft, scrollExtents: r.scroll && r.scroll.elements.length, docExtentX: r.scroll && r.scroll.document.extentX }))
  fs.writeFileSync(path.join(dir, "summary.json"), JSON.stringify(json, null, 1))
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  if (!process.argv[2]) { console.error("usage: node summary.mjs <run-dir>"); process.exit(2) }
  writeSummary(path.resolve(process.argv[2]))
  console.log(fs.readFileSync(path.join(path.resolve(process.argv[2]), "summary.md"), "utf8"))
}
