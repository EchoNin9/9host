/** T-49: header/footer settings model (editor/site-chrome.ts). */
import { describe, expect, it } from "vitest"
import {
  footerFrom,
  headerFrom,
  overridePayload,
  sameOverride,
  templateChromeFromHtml,
  withKey,
} from "@/editor/site-chrome"

describe("template defaults from the chrome-preview markup", () => {
  it("reads the layout and sticky classes Python renders", () => {
    expect(
      templateChromeFromHtml(
        '<header class="site-header site-header--split site-header--sticky">\n…',
        '<footer class="site-footer site-footer--columns">',
      ),
    ).toEqual({ header: { layout: "split", sticky: true }, footer: { layout: "columns" } })
    expect(templateChromeFromHtml('<header class="site-header site-header--minimal">', "")).toEqual({
      header: { layout: "minimal", sticky: false },
      footer: { layout: "simple" },
    })
    expect(templateChromeFromHtml("", "")).toEqual({ header: { layout: "classic", sticky: false }, footer: { layout: "simple" } })
  })
})

describe("sparse overrides", () => {
  it("keeps only known keys from the stored override", () => {
    expect(headerFrom({ layout: "centered", sticky: true, bogus: 1, show_logo: "no" })).toEqual({ layout: "centered", sticky: true })
    expect(headerFrom(null)).toEqual({})
    expect(
      footerFrom({
        layout: "social",
        social: [{ network: "github", url: "https://github.com/a" }],
        links: [{ label: "Privacy", link: { kind: "page", path: "privacy", url: "", new_tab: false } }],
      }),
    ).toEqual({
      layout: "social",
      social: [{ network: "github", url: "https://github.com/a" }],
      links: [{ label: "Privacy", link: { kind: "page", path: "privacy" } }],
    })
  })

  it("setting a key to undefined clears it (inherits again); an empty override is sent as null", () => {
    const h = withKey(withKey({}, "layout", "split" as const), "sticky", true)
    expect(h).toEqual({ layout: "split", sticky: true })
    expect(overridePayload(withKey(withKey(h, "layout", undefined), "sticky", undefined))).toBeNull()
    expect(overridePayload(h)).toEqual(h)
  })

  it("compares overrides regardless of key order", () => {
    expect(sameOverride({ a: 1, b: [{ x: 1, y: 2 }] }, { b: [{ y: 2, x: 1 }], a: 1 })).toBe(true)
    expect(sameOverride({ a: 1 }, { a: 2 })).toBe(false)
  })
})
