// JIN-185 F1: computed-style contrast of every disabled Button variant, light and dark, on the
// two surfaces buttons sit on in the app (page background and card). Run from the repo root:
//   PW=<playwright index.mjs> BASE=http://127.0.0.1:4185 node jin185-deliverables/harness/contrast.mjs
// It loads the built app (for its CSS), adds one disabled <button> per variant using the real
// class strings from frontend/src/lib/button-variants.ts, and composites the label colour over
// every ancestor background (canvas-resolved, so oklab/color-mix values are exact).
import { buttonVariants } from "../../frontend/src/lib/button-variants.ts"

const PW = process.env.PW || "/tmp/jin179-pw/node_modules/playwright/index.mjs"
const { chromium } = await import(PW)
const BASE = (process.env.BASE || "http://127.0.0.1:4185").replace(/\/$/, "")
const VARIANTS = ["default", "destructive", "outline", "secondary", "ghost", "link"]
const classes = Object.fromEntries(VARIANTS.map((v) => [v, buttonVariants({ variant: v })]))

const browser = await chromium.launch({ args: ["--no-sandbox"] })
const rows = []
for (const theme of ["light", "dark"]) {
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 800 }, colorScheme: theme })
  await ctx.addInitScript((t) => { try { localStorage.setItem("9host-theme", t) } catch {} }, theme)
  const page = await ctx.newPage()
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" })
  const out = await page.evaluate(({ classes, theme }) => {
    document.documentElement.classList.toggle("dark", theme === "dark")
    const cv = document.createElement("canvas").getContext("2d", { willReadFrequently: true })
    const rgba = (c) => { cv.clearRect(0, 0, 1, 1); cv.fillStyle = "rgba(0,0,0,0)"; cv.fillStyle = c; cv.fillRect(0, 0, 1, 1); const d = cv.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255] }
    const blend = (fg, bg) => [0, 1, 2].map((i) => fg[i] * fg[3] + bg[i] * (1 - fg[3])).concat(1)
    const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) }
    const hex = (c) => "#" + c.slice(0, 3).map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")
    const res = []
    for (const surface of ["bg-background", "bg-card"]) {
      const host = document.createElement("div")
      host.className = `${surface} p-4 flex gap-2`
      document.body.prepend(host)
      for (const [variant, cls] of Object.entries(classes)) {
        const b = document.createElement("button")
        b.className = cls; b.disabled = true; b.textContent = "Save style"
        host.append(b)
        const stack = []
        for (let e = b; e; e = e.parentElement) { const c = rgba(getComputedStyle(e).backgroundColor); if (c[3] > 0) { stack.push(c); if (c[3] >= 1) break } }
        let bg = [255, 255, 255, 1]
        for (let i = stack.length - 1; i >= 0; i--) bg = blend(stack[i], bg)
        let op = 1; for (let e = b; e; e = e.parentElement) op *= +getComputedStyle(e).opacity
        const fg0 = rgba(getComputedStyle(b).color)
        const fg = blend([fg0[0], fg0[1], fg0[2], fg0[3] * op], bg)
        const L1 = lum(fg), L2 = lum(bg)
        res.push({ theme, surface, variant, label: hex(fg), background: hex(bg), opacity: +op.toFixed(2), ratio: +((Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05)).toFixed(2) })
      }
      host.remove()
    }
    return res
  }, { classes, theme })
  rows.push(...out)
  await ctx.close()
}
await browser.close()

console.log("| Theme | Surface | Variant | Label | Background | Opacity | Contrast | ≥4.5 |")
console.log("|---|---|---|---|---|---|---|---|")
for (const r of rows) console.log(`| ${r.theme} | ${r.surface} | ${r.variant} | \`${r.label}\` | \`${r.background}\` | ${r.opacity} | ${r.ratio}:1 | ${r.ratio >= 4.5 ? "yes" : "**NO**"} |`)
const fails = rows.filter((r) => r.ratio < 4.5)
console.log(fails.length ? `\nFAIL: ${fails.length} below 4.5:1` : `\nPASS: all ${rows.length} disabled labels >= 4.5:1`)
process.exitCode = fails.length ? 1 : 0
