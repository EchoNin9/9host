/**
 * Font catalogue mirror (ADR-0004 §2.4): fontFaceCss must equal the Python font_face_css byte for
 * byte on every shared golden (api/tests/fixtures/fonts/{name}.json -> .css).
 */
import { describe, expect, it } from "vitest"
import {
  EDITOR_FONT_BASE,
  FONT_CATALOG_VERSION,
  FONTS,
  fontFaceCss,
  fontFamilyCss,
  fontFiles,
  fontsForRole,
} from "@/editor/fonts"

const jsonFiles = import.meta.glob("../../../api/tests/fixtures/fonts/*.json", { eager: true, import: "default" }) as Record<
  string,
  { keys: string[]; font_base: string }
>
const cssFiles = import.meta.glob("../../../api/tests/fixtures/fonts/*.css.txt", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>

describe("fontFaceCss parity with Python", () => {
  const names = Object.keys(jsonFiles)
  it("has fixtures", () => expect(names.length).toBeGreaterThan(0))
  for (const path of names) {
    it(path.split("/").pop()!, () => {
      const spec = jsonFiles[path]
      expect(fontFaceCss(spec.keys, spec.font_base)).toBe(cssFiles[path.replace(/\.json$/, ".css.txt")])
    })
  }
})

describe("font catalogue", () => {
  it("uses the versioned SPA path in the editor", () => {
    expect(EDITOR_FONT_BASE).toBe(`/fonts/${FONT_CATALOG_VERSION}/`)
    expect(fontFaceCss(["inter"])).toContain(`url("/fonts/${FONT_CATALOG_VERSION}/inter-latin-400-normal.woff2")`)
  })

  it("lists files in rule order and matches the exported per-font files", () => {
    const css = fontFaceCss(["lora", "inter"], "/x/")
    expect([...css.matchAll(/url\("\/x\/([^"]+)"\)/g)].map((m) => m[1])).toEqual(fontFiles(["inter", "lora"]))
    for (const f of FONTS) expect(fontFiles([f.key])).toEqual(f.files)
  })

  it("never references a third-party host", () => {
    const css = fontFaceCss(FONTS.map((f) => f.key))
    for (const needle of ["fonts.googleapis.com", "fonts.gstatic.com", "@import", 'url("http']) {
      expect(css).not.toContain(needle)
    }
  })

  it("keeps display faces heading-only and offers system stacks", () => {
    expect(fontsForRole("body").some((f) => f.category === "display")).toBe(false)
    expect(fontsForRole("heading").map((f) => f.key)).toContain("bebas-neue")
    expect(fontFamilyCss("inter")).toMatch(/^"Inter", /)
    expect(fontFamilyCss("system-serif")).toBe(FONTS.find((f) => f.key === "system-serif")!.stack)
    expect(fontFamilyCss("nope")).toBeNull()
    expect(fontFaceCss(["system-sans", "nope"])).toBe("")
  })
})
