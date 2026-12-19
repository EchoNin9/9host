// JIN-201: the dark theme re-points Puck's semantic colour tokens in a `.dark [data-puck-shell]`
// block in src/index.css. Puck declares those tokens in `@layer puck-tokens { :root {…} }` in
// @puckeditor/core/dist/no-external.css. If a Puck upgrade adds a semantic token, the dark editor
// would show Puck's light value for it, so every semantic token must be overridden here or listed
// below with a reason. The raw palette (grey/azure/rose/… steps, black, white) is never remapped.
// puck-version-pin.test.ts pins the Puck version this mapping was built against.
import fs from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

const root = path.resolve(__dirname, "../..")
const puckCss = fs.readFileSync(path.join(root, "node_modules/@puckeditor/core/dist/no-external.css"), "utf8")
const appCss = fs.readFileSync(path.join(root, "src/index.css"), "utf8")
/** index.css without comments (they mention `html.dark` to explain why it isn't used). */
const appRules = appCss.replace(/\/\*[\s\S]*?\*\//g, "")

/** Semantic tokens deliberately left at Puck's value in the dark theme. Keep a reason per entry. */
const ALLOW_LIST: Record<string, string> = {
  // (none: every semantic colour token is mapped)
}

const RAW_PALETTE = /^--puck-color-(?:(?:rose|azure|green|yellow|red|grey)-\d\d|black|white)$/

/** Every `--puck-color-*` / `--puck-opacity-*` declared in Puck's `puck-tokens` layer. */
function puckSemanticTokens(): string[] {
  const names = new Set<string>()
  for (const layer of puckCss.matchAll(/@layer puck-tokens\s*\{\s*:root\s*\{([^}]*)\}/g))
    for (const m of layer[1].matchAll(/(--puck-(?:color|opacity)-[a-z0-9-]+)\s*:/g)) names.add(m[1])
  return [...names].filter((n) => !RAW_PALETTE.test(n)).sort()
}

/** The declarations in index.css's `.dark [data-puck-shell] { … }` block. */
function darkBlock(): Map<string, string> {
  const m = appCss.match(/^\.dark \[data-puck-shell\] \{([^}]*)\}/m)
  if (!m) throw new Error("index.css has no `.dark [data-puck-shell] { … }` block")
  const body = m[1].replace(/\/\*[\s\S]*?\*\//g, "")
  return new Map([...body.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/g)].map((d) => [d[1], d[2].trim()]))
}

describe("Puck dark chrome tokens (JIN-201)", () => {
  it("finds Puck's semantic token layer", () => {
    const tokens = puckSemanticTokens()
    // 30 colour tokens + --puck-opacity-text-inverse in 0.24.0.
    expect(tokens.length).toBeGreaterThanOrEqual(31)
    expect(tokens).toContain("--puck-color-surface")
    expect(tokens).toContain("--puck-opacity-text-inverse")
  })

  it("overrides or allow-lists every semantic token", () => {
    const block = darkBlock()
    const missing = puckSemanticTokens().filter((t) => !block.has(t) && !(t in ALLOW_LIST))
    expect(missing).toEqual([])
  })

  it("does not remap the raw palette, and declares nothing that isn't a Puck token", () => {
    const tokens = new Set(puckSemanticTokens())
    for (const name of darkBlock().keys()) {
      expect(RAW_PALETTE.test(name), `${name} is a raw palette token`).toBe(false)
      expect(tokens.has(name), `${name} is not a semantic token in Puck's layer`).toBe(true)
    }
  })

  it("is scoped to the shell, never html.dark (Puck copies <html class> into the canvas iframe)", () => {
    expect(appRules).not.toMatch(/html\.dark[^{]*\{[^}]*--puck-/)
    expect(appRules).not.toMatch(/(^|[\s,]):root\.dark[^{]*\{[^}]*--puck-/)
  })

  it("every --puck-* override in index.css is under .dark (the light theme stays Puck's)", () => {
    const rules = appRules.matchAll(/([^{}]+)\{([^{}]*)\}/g)
    for (const [, selector, body] of rules)
      if (/--puck-(?:color|opacity)-[a-z0-9-]+\s*:/.test(body)) expect(selector.trim()).toBe(".dark [data-puck-shell]")
  })
})
