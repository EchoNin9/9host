/**
 * `section` prop (ADR-0004 §5.1): the TypeScript normalization mirrors Python's
 * validate_section (api/blocks/catalog.py), and the editor's doc <-> Puck round trip
 * never adds a `section` a doc did not have.
 */
import { describe, expect, it } from "vitest"
import { SECTION_FIELDS, normalizeSection, sectionClasses } from "@/editor/section"
import { toDoc, toPuckData } from "@/editor/puck-config"
import type { BlockDoc } from "@/editor/block-env"

describe("SECTION_FIELDS mirrors catalog.SECTION_FIELDS (first value = default)", () => {
  it("has the closed enums from ADR-0004 §5.1", () => {
    expect(SECTION_FIELDS).toEqual({
      bg: ["none", "tint", "brand", "image"],
      overlay: ["dark", "light", "none"],
      width: ["default", "narrow", "wide", "full"],
      padding: ["default", "sm", "md", "lg", "xl"],
      align: ["default", "left", "center", "right"],
    })
  })
})

describe("normalizeSection", () => {
  it("treats missing, null and all-default values as no section", () => {
    expect(normalizeSection(undefined)).toBeNull()
    expect(normalizeSection(null)).toBeNull()
    expect(normalizeSection({})).toBeNull()
    expect(normalizeSection({ bg: "none", width: "default", padding: "default", align: "default" })).toBeNull()
  })

  it("drops defaults and keeps non-default values", () => {
    expect(normalizeSection({ bg: "tint", width: "default", padding: "lg" })).toEqual({ bg: "tint", padding: "lg" })
  })

  it("drops bg_image and overlay unless bg is image", () => {
    expect(normalizeSection({ bg: "brand", bg_image: { media_id: "m1" }, overlay: "light" })).toEqual({ bg: "brand" })
    expect(normalizeSection({ overlay: "none" })).toBeNull()
  })

  it("keeps bg_image with an image background and drops the default overlay", () => {
    expect(normalizeSection({ bg: "image", bg_image: { media_id: "m1" }, overlay: "dark" })).toEqual({
      bg: "image",
      bg_image: { media_id: "m1" },
    })
    expect(normalizeSection({ bg: "image", bg_image: { media_id: "m1" }, overlay: "none" })).toEqual({
      bg: "image",
      bg_image: { media_id: "m1" },
      overlay: "none",
    })
  })

  it.each([
    ["an image background without an image", { bg: "image" }],
    ["an image background with an empty media id", { bg: "image", bg_image: { media_id: "" } }],
    ["an unknown enum value", { bg: "gradient" }],
    ["an unknown key", { bg: "tint", style: "color:red" }],
    ["a non-object", "tint"],
    ["an array", []],
    ["a non-string media id", { bg: "image", bg_image: { media_id: 7 } }],
    ["an unknown media key", { bg: "image", bg_image: { media_id: "m1", url: "x" } }],
  ])("rejects %s (returns undefined: invalid)", (_label, value) => {
    expect(normalizeSection(value)).toBeUndefined()
  })
})

describe("sectionClasses (ADR-0004 §5.2 class order)", () => {
  it("lists bg, overlay (always with image), width, padding, align", () => {
    expect(
      sectionClasses({ bg: "image", bg_image: { media_id: "m" }, width: "full", padding: "lg", align: "center" }, 1, true)
    ).toEqual([
      "b-section--bg-image",
      "b-section--overlay-dark",
      "b-section--w-full",
      "b-section--pad-lg",
      "b-section--align-center",
    ])
  })

  it("renders an unresolved image as bg none and skips width inside Columns", () => {
    expect(sectionClasses({ bg: "image", bg_image: { media_id: "m" }, width: "wide", padding: "sm" }, 2, false)).toEqual([
      "b-section--pad-sm",
    ])
  })
})

const LEGACY: BlockDoc = {
  schema: 1,
  root: { props: { title: "About", meta_description: "" } },
  content: [
    { type: "Hero", props: { id: "h1", heading: "Hi", subheading: "", image: null, cta: null, align: "center" } },
    {
      type: "Columns",
      props: {
        id: "c1",
        count: 2,
        col_0: [{ type: "Divider", props: { id: "d1" } }],
        col_1: [{ type: "Spacer", props: { id: "s1", size: "sm" } }],
        col_2: [],
      },
    },
  ],
}

describe("doc <-> Puck round trip", () => {
  it("saves a legacy doc (no section props) unchanged", () => {
    const out = toDoc(toPuckData(LEGACY))
    expect(JSON.stringify(out)).toBe(JSON.stringify(LEGACY))
  })

  it("keeps a normalized section and removes one that was cleared to defaults", () => {
    const data = toPuckData({
      ...LEGACY,
      content: [
        { type: "Divider", props: { id: "a", section: { bg: "tint", padding: "lg" } } },
        { type: "Divider", props: { id: "b", section: { bg: "none", padding: "default" } } },
        { type: "Divider", props: { id: "c", section: { bg: "brand", overlay: "light" } } },
      ],
    })
    expect(toDoc(data).content.map((b) => b.props.section)).toEqual([{ bg: "tint", padding: "lg" }, undefined, { bg: "brand" }])
    expect(toDoc(data).content.map((b) => "section" in b.props)).toEqual([true, false, true])
  })

  it("drops a non-default width from blocks inside Columns (it renders as default there)", () => {
    const data = toPuckData({
      ...LEGACY,
      content: [
        {
          type: "Columns",
          props: {
            id: "c1",
            count: 2,
            section: { width: "wide" },
            col_0: [{ type: "Divider", props: { id: "d1", section: { width: "full", bg: "tint" } } }],
            col_1: [{ type: "Divider", props: { id: "d2", section: { width: "narrow" } } }],
            col_2: [],
          },
        },
      ],
    })
    const cols = toDoc(data).content[0].props
    expect(cols.section).toEqual({ width: "wide" })
    expect((cols.col_0 as BlockDoc["content"])[0].props.section).toEqual({ bg: "tint" })
    expect("section" in (cols.col_1 as BlockDoc["content"])[0].props).toBe(false)
  })

  it("leaves an invalid section as stored (the save path reports it; the canvas renders unwrapped)", () => {
    const data = toPuckData({ ...LEGACY, content: [{ type: "Divider", props: { id: "a", section: { bg: "gradient" } } }] })
    expect(toDoc(data).content[0].props.section).toEqual({ bg: "gradient" })
  })
})
