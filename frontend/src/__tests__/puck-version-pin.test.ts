// JIN-183: index.css overrides Puck's chrome for 44 px touch targets using Puck 0.24.0's
// CSS-module class names ([class*="_IconButton_"], "_ViewportControls-actionsInner_"). Those names
// change between Puck releases, so this test fails on any upgrade: re-check the selectors in the
// "Puck 0.24.0 editor chrome" block of src/index.css, then update the version here.
import fs from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

const root = path.resolve(__dirname, "../..")

describe("Puck version pin (touch-target CSS overrides)", () => {
  it("package.json pins @puckeditor/core to exactly 0.24.0", () => {
    const pkg = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"))
    expect(pkg.dependencies["@puckeditor/core"]).toBe("0.24.0")
  })

  it("the installed @puckeditor/core is 0.24.0", () => {
    const installed = JSON.parse(
      fs.readFileSync(path.join(root, "node_modules/@puckeditor/core/package.json"), "utf8"),
    )
    expect(installed.version).toBe("0.24.0")
  })

  it("the class names index.css targets still exist in Puck's stylesheet", () => {
    const css = fs.readFileSync(path.join(root, "node_modules/@puckeditor/core/dist/no-external.css"), "utf8")
    expect(css).toMatch(/\._IconButton_[a-z0-9]+_1 \{/)
    expect(css).toMatch(/\._ViewportControls-actionsInner_[a-z0-9]+_\d+ \{/)
  })
})
