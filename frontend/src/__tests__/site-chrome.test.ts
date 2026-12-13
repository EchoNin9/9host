/** T-49: header/footer settings model (editor/site-chrome.ts). */
import { describe, expect, it } from "vitest"
import {
  footerFrom,
  footerPayload,
  headerFrom,
  overridePayload,
  sameOverride,
  templateChromeFromHtml,
  withKey,
  type HeaderOverride,
} from "@/editor/site-chrome"

describe("template defaults from the chrome-preview markup", () => {
  it("reads the layout and sticky classes Python renders", () => {
    expect(
      templateChromeFromHtml(
        '<header class="site-header site-header--split site-header--sticky">\n…',
        '<footer class="site-footer site-footer--columns">',
      ),
    ).toEqual({
      header: { layout: "split", sticky: true, show_logo: true, show_title: false },
      footer: { layout: "columns", show_copyright: false },
    })
    expect(
      templateChromeFromHtml(
        '<header class="site-header site-header--minimal">\n    <a class="site-brand" href="/"><span class="site-title">Acme</span></a>',
        '<footer class="site-footer site-footer--simple">\n    <p class="site-footer__copy">&copy; Acme</p>',
        true,
      ),
    ).toEqual({
      header: { layout: "minimal", sticky: false, show_logo: false, show_title: true },
      footer: { layout: "simple", show_copyright: true },
    })
    expect(templateChromeFromHtml("", "")).toEqual({
      header: { layout: "classic", sticky: false, show_logo: true, show_title: true },
      footer: { layout: "simple", show_copyright: true },
    })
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

  it("keeps new_tab on page links through load -> unrelated edit -> payload (footer)", () => {
    const stored = {
      text: "Hi",
      links: [{ label: "About", link: { kind: "page", path: "about", url: "", new_tab: true } }],
      columns: [{ heading: "Help", links: [{ label: "Blog", link: { kind: "blog", path: "", url: "", new_tab: true } }] }],
    }
    const edited = withKey(footerFrom(stored), "text", "Hello")
    expect(footerPayload(edited)).toEqual({
      text: "Hello",
      links: [{ label: "About", link: { kind: "page", path: "about", new_tab: true } }],
      columns: [{ heading: "Help", links: [{ label: "Blog", link: { kind: "blog", new_tab: true } }] }],
    })
  })

  it("setting a key to undefined clears it (inherits again); an empty override is sent as null", () => {
    const h = withKey(withKey<HeaderOverride, "layout">({}, "layout", "split"), "sticky", true)
    expect(h).toEqual({ layout: "split", sticky: true })
    expect(overridePayload(withKey(withKey(h, "layout", undefined), "sticky", undefined))).toBeNull()
    expect(overridePayload(h)).toEqual(h)
  })

  it("compares overrides regardless of key order", () => {
    expect(sameOverride({ a: 1, b: [{ x: 1, y: 2 }] }, { b: [{ y: 2, x: 1 }], a: 1 })).toBe(true)
    expect(sameOverride({ a: 1 }, { a: 2 })).toBe(false)
  })
})
