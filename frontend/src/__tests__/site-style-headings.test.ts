/**
 * ADR-0004 §1.2: a site `heading_font` must beat every template's own heading faces (.page-title and
 * .hero-title at 0,1,0, `.content h1…` at 0,1,1, business-generic's hard-coded Georgia, and the
 * frozen template-token `h1-h4` rule). The pages are compiled by Python (pytest keeps them equal to
 * compile_site output) with style {heading_font: playfair-display, body_font: inter}; jsdom computes
 * the cascade, including specificity and var().
 */
import { describe, expect, it } from "vitest"
import { TEMPLATE_DEFAULT_COLORS } from "@/editor/site-style"

const pages = import.meta.glob("../../../api/tests/fixtures/site_style/headings/*.html", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>

const HEADINGS = [".site-title", ".page-title", ".hero-title", ".content h1", ".content h2", ".content h3", ".b-hero__heading", "h1", "h2", "h3"]

function load(html: string) {
  document.open()
  document.write(html)
  document.close()
}

describe("site heading font wins on every template", () => {
  it("has an index and a blocks page per template", () => {
    expect(Object.keys(pages)).toHaveLength(Object.keys(TEMPLATE_DEFAULT_COLORS).length * 2)
  })
  for (const [path, html] of Object.entries(pages)) {
    it(path.split("/").pop()!, () => {
      load(html)
      let checked = 0
      for (const selector of HEADINGS) {
        for (const el of Array.from(document.querySelectorAll(selector))) {
          expect(getComputedStyle(el).fontFamily, `${selector}`).toMatch(/^"?Playfair Display"?, Georgia/)
          checked++
        }
      }
      expect(checked).toBeGreaterThan(1)
      const body = getComputedStyle(document.body).fontFamily
      expect(body).toMatch(/^"?Inter"?, system-ui/)
      const p = document.querySelector("main p")
      if (p) expect(getComputedStyle(p).fontFamily).toMatch(/^"?Inter"?, system-ui/)
    })
  }
})
