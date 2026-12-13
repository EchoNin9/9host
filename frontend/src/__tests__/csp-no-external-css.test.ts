// JIN-135 (CSP plan rev 3, PR-0b): Puck's default stylesheet (`@puckeditor/core/puck.css`) starts with
// `@import "https://rsms.me/inter/inter.css"`, which the app's CSP (style-src/font-src) blocks. The editor
// must import `no-external.css` instead, and no app source may load a stylesheet from a third-party host.
import fs from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

const SRC = path.resolve(__dirname, "..")

function sources(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) return e.name === "__tests__" ? [] : sources(p)
    return /\.(tsx?|css)$/.test(e.name) ? [p] : []
  })
}

describe("CSP: no third-party stylesheet imports (PR-0b)", () => {
  const files = sources(SRC)

  it("never imports @puckeditor/core/puck.css", () => {
    const offenders = files.filter((f) => fs.readFileSync(f, "utf8").includes("@puckeditor/core/puck.css"))
    expect(offenders.map((f) => path.relative(SRC, f))).toEqual([])
  })

  it("both Puck editors import no-external.css", () => {
    for (const rel of ["pages/page-editor.tsx", "editor/template-preset-editor.tsx"]) {
      expect(fs.readFileSync(path.join(SRC, rel), "utf8")).toContain('import "@puckeditor/core/no-external.css"')
    }
  })

  it("the no-external.css Puck ships has no @import and no rsms.me", () => {
    const css = fs.readFileSync(require.resolve("@puckeditor/core/no-external.css"), "utf8")
    expect(css).not.toMatch(/@import/)
    expect(css).not.toContain("rsms.me")
    // Puck 0.24 also injects its default UI CSS at runtime (which starts with the rsms.me @import)
    // unless a static stylesheet sets this marker; no-external.css must keep setting it.
    expect(css).toMatch(/--_puck-styles-loaded:\s*"true"/)
  })

  it("no app CSS or source pulls rsms.me or Google Fonts", () => {
    const offenders = files.filter((f) => /rsms\.me|fonts\.googleapis\.com|fonts\.gstatic\.com/.test(fs.readFileSync(f, "utf8")))
    expect(offenders.map((f) => path.relative(SRC, f))).toEqual([])
  })
})
