#!/usr/bin/env node
// Self-test: proves the probe is not lenient (and not trigger-happy) on known cases, in a coarse
// 390×844 context. Exit code 1 if any expectation fails. `node selftest.mjs [--json out.json]`
import fs from "node:fs"
import { loadPlaywright } from "./lib.mjs"
import { audit, scrollExtents, diffExtents } from "./probe.mjs"

const HIT = `.hit{position:relative}.hit::before{content:"";position:absolute;inset:min(0px, calc(50% - 22px))}`
const page0 = (extra = "") => `<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><style>
body{margin:0;padding:16px;font:14px/1.4 sans-serif} button{border:1px solid #888;background:#eee;padding:0;font:inherit}
.row{display:flex;gap:4px;margin:40px 0;align-items:center} ${HIT} ${extra}</style>
<div class=row><button id=nav aria-label="Toggle navigation" style="width:28px;height:28px"></button></div>
<div class=row><label for=email>Email</label><input id=email style="width:308px;height:36px;box-sizing:border-box"></div>
<div class=row><label style="font-size:12px"><input type=checkbox id=newtab> New tab</label></div>
<div class=row><button role=switch aria-checked=false aria-label="Sticky header" style="width:36px;height:20px;border-radius:10px"></button></div>
<div class=row><label id=swatch class=hit aria-label="Primary colour swatch" style="display:block;width:40px;height:40px;overflow:hidden;background:teal"><input type=color aria-label="Primary colour" style="position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer"></label></div>
<div class=row><label id=swatch2 class=hit style="display:block;width:40px;height:40px;background:teal"><input type=color aria-label="Unclipped colour" style="position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer"></label></div>
<div class=row><button id=fixed class=hit aria-label="Fixed by pseudo" style="width:28px;height:28px"></button></div>
<div class=row><button id=round aria-label="Round 44" style="width:44px;height:44px;border-radius:50%"></button></div>
<div style="margin:40px 0"><button id=thief class=hit aria-label="Pseudo over link" style="width:28px;height:28px;display:block"></button><a id=victim href="#v" style="display:inline-block;margin-top:2px;line-height:20px">link under</a></div>
<div class=row><button id=e1 class=hit aria-label="Adjacent one" style="width:32px;height:32px"></button><button id=e2 class=hit aria-label="Adjacent two" style="width:32px;height:32px"></button></div>
<p>We keep the studio small on purpose, and you can read more about how we work in <a id=prose href="#p">our process notes</a> before you get in touch.</p>
<p>Don't have an account? <a id=short href="#s">Create one</a></p>
<div id=scroller style="overflow-x:auto;width:200px;display:flex;justify-content:flex-end;margin:40px 0"><button class=${"SCROLLHIT"} aria-label="End of scroller" style="width:28px;height:28px;flex:none"></button></div>
<div style="height:600px"></div>`

const { chromium } = await loadPlaywright()
const browser = await chromium.launch({ args: ["--no-sandbox"] })
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 })
const page = await ctx.newPage()

await page.setContent(page0().replace("SCROLLHIT", ""))
const coarse = await page.evaluate(() => matchMedia("(pointer: coarse)").matches)
const baseExt = await page.evaluate(scrollExtents)
await page.setContent(page0().replace("SCROLLHIT", "hit"))
const ext = await page.evaluate(scrollExtents)
const a = await page.evaluate(audit)

const small = (label) => a.small.find((s) => s.label.startsWith(label))
const theft = (label) => a.theft.find((s) => s.label.startsWith(label))
const exempt = (label) => a.exempt.find((s) => s.label.startsWith(label))
const d = diffExtents(baseExt, ext)
const checks = [
  ["coarse context matches (pointer: coarse)", coarse === true],
  ['"Toggle navigation" 28×28 is small (effective ≈28×28)', !!small("Toggle navigation") && small("Toggle navigation").effW < 30 && small("Toggle navigation").effH < 30],
  ["a 308×36 input is small (too short, not too narrow)", !!small("Email") && small("Email").tooShort && !small("Email").tooNarrow],
  ['a 13 px checkbox is measured by its "New tab" label, and is small', !!small("New tab") && !!small("New tab").probe],
  ["a 36×20 switch is small", !!small("Sticky header") && small("Sticky header").effH < 22],
  ["clipped swatch: a ::before inside overflow:hidden does NOT count (stays ≈40×40, small)", !!small("Primary colour") && small("Primary colour").effW < 42],
  ["control: the same swatch WITHOUT overflow:hidden passes (so the clipped case fails for the clip, not the label)", !small("Unclipped colour")],
  ["an unclipped ::before 44 px hit area DOES count (28 px button passes)", !small("Fixed by pseudo")],
  ["a round 44 px button passes and its corner probes don't report theft", !small("Round 44") && !theft("Round 44")],
  ["a pseudo hit area painted over the link below it is reported as theft", !!theft("link under")],
  ["two 32 px pseudo buttons 4 px apart: the earlier one's edge is stolen", !!theft("Adjacent one")],
  ["a link inside a real sentence is exempt from size but still theft-probed", !!exempt("our process notes") && !small("our process notes")],
  ['"Don\'t have an account? Create one" is NOT exempt', !!small("Create one") && !exempt("Create one")],
  ["a pseudo at the end of a 200 px scroller is a NEW scroll extent vs baseline", d.new.some((n) => n.axis === "x" || n.axis === "y")],
]
// Open-overlay state: a link partly under the open menu is "covered" (not small) only when every
// miss lands on the overlay; a small link beside the menu whose misses land elsewhere stays small.
await page.setContent(`<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><style>
body{margin:0;padding:16px;font:14px/1.4 sans-serif} a{display:inline-flex;align-items:center}
#menu{position:absolute;left:200px;top:40px;width:150px;padding:8px;background:#fff;border:1px solid #888}
#menu a{display:block;min-height:44px}</style>
<div style="margin-top:40px"><a id=part href="#p" style="width:80px;height:44px;margin-left:134px">Partly covered</a></div>
<div style="margin-top:20px"><a id=tiny href="#t" style="height:24px">Tiny beside</a></div>
<div id=menu><a href="#m1">Menu one</a><a href="#m2">Menu two</a></div><div style="height:900px"></div>`)
const o = await page.evaluate(audit, { overlay: "#menu" })
checks.push(
  ["open overlay: a 44 px link partly under the overlay (all misses on it) is covered, not small", !o.small.some((s) => s.label.startsWith("Partly covered")) && o.covered.some((s) => s.label.startsWith("Partly covered"))],
  ["open overlay: a 24 px link beside it whose misses land elsewhere is still small", o.small.some((s) => s.label.startsWith("Tiny beside"))],
)
let bad = 0
for (const [name, ok] of checks) { console.log(`${ok ? "PASS" : "FAIL"}  ${name}`); if (!ok) bad++ }
const i = process.argv.indexOf("--json")
if (i > 0) fs.writeFileSync(process.argv[i + 1], JSON.stringify({ checks: checks.map(([n, ok]) => ({ check: n, ok })), audit: a, scrollDiff: d }, null, 1))
await browser.close()
process.exit(bad ? 1 : 0)
