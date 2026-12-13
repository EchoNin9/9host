/// <reference types="node" />
/**
 * T-52: the editor's new-block content against the backend's own validator. Each doc below goes
 * through api/blocks/catalog.validate_doc (Python, spawned once) and through the React mirror's
 * checkNewBlock, and the two must agree on accept / reject and on the failing path. Covers:
 *  - the sample content a freshly inserted block starts with (must be accepted),
 *  - every list's min / max (the limits the list editors enforce) and each new-item default (a new
 *    logo is the one exception: it takes its image from site media via newLogo, see below),
 *  - edge cases the canvas must skip exactly as render_doc does.
 */
import { spawnSync } from "node:child_process"
import { existsSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"
import {
  checkNewBlock,
  LIST_LIMITS,
  NESTED_LIMITS,
  NEW_BLOCK_SAMPLES,
  NEW_BLOCKS,
  NEW_ITEM,
  newLogo,
  SOCIAL_NETWORKS,
  withSiteMedia,
} from "@/editor/new-block-spec"

type P = Record<string, unknown>
interface Case {
  name: string
  type: string
  props: P
}
interface PyResult {
  ok: boolean
  path?: string
  message?: string
}

const API_DIR = path.resolve(import.meta.dirname, "../../../api")
const PY_SCRIPT = `
import json, sys
from blocks.catalog import validate_doc
from blocks.core import DocValidationError
out = []
for block in json.load(sys.stdin):
    try:
        validate_doc({"schema": 1, "root": {"props": {}}, "content": [block]})
        out.append({"ok": True})
    except DocValidationError as e:
        out.append({"ok": False, "path": e.path, "message": e.message})
print(json.dumps(out))
`

function python(): string {
  const candidates = [process.env.PYTHON, path.resolve(API_DIR, "../.venv/bin/python"), "python3", "python"]
  for (const c of candidates) {
    if (!c || (c.includes("/") && !existsSync(c))) continue
    if (spawnSync(c, ["-c", "import blocks.catalog"], { cwd: API_DIR }).status === 0) return c
  }
  throw new Error("No Python with the api/ requirements found (set PYTHON=...)")
}

function pyValidate(cases: Case[]): PyResult[] {
  const r = spawnSync(python(), ["-c", PY_SCRIPT], {
    cwd: API_DIR,
    input: JSON.stringify(cases.map((c) => ({ type: c.type, props: c.props }))),
    encoding: "utf8",
  })
  if (r.status !== 0) throw new Error(r.stderr)
  return JSON.parse(r.stdout)
}

const SITE_MEDIA = [
  { id: "m1", caption: "Northwind Traders" },
  { id: "m2", caption: "" },
  { id: "m3", caption: "Contoso" },
]

const sample = (type: string): P => withSiteMedia(type, structuredClone(NEW_BLOCK_SAMPLES[type]), SITE_MEDIA)

/** A valid item for each list prop (social links need a distinct network each). */
function item(type: string, prop: string, i: number): unknown {
  switch (`${type}.${prop}`) {
    case "Features.items":
      return NEW_ITEM.feature
    case "Testimonials.items":
      return NEW_ITEM.testimonial
    case "PricingTable.plans":
      return NEW_ITEM.plan
    case "FAQ.items":
      return NEW_ITEM.faq
    case "Stats.items":
      return NEW_ITEM.stat
    case "Team.members":
      return NEW_ITEM.member
    case "LogoRow.logos":
      return newLogo(SITE_MEDIA, [])
    case "SocialLinks.links": {
      const n = SOCIAL_NETWORKS[i].key
      return { network: n, url: n === "email" ? "mailto:a@example.com" : `https://example.com/${n}` }
    }
    case "ButtonGroup.buttons":
      return NEW_ITEM.button
    case "CardGrid.cards":
      return NEW_ITEM.card
  }
  throw new Error(`no item for ${type}.${prop}`)
}

const items = (type: string, prop: string, n: number) => Array.from({ length: n }, (_, i) => item(type, prop, i))

const sampleCases: Case[] = NEW_BLOCKS.map((type) => ({ name: `${type} sample`, type, props: sample(type) }))

const limitCases: Case[] = Object.entries(LIST_LIMITS).flatMap(([type, props]) =>
  Object.entries(props as Record<string, readonly [number, number]>).flatMap(([prop, [min, max]]) =>
    [min - 1, min, max, max + 1]
      .filter((n) => n >= 0)
      .map((n) => ({ name: `${type}.${prop} × ${n}`, type, props: { ...sample(type), [prop]: items(type, prop, n) } }))
  )
)

const plan = (features: number) => ({ ...NEW_ITEM.plan, features: Array.from({ length: features }, (_, i) => `Feature ${i}`) })
const member = (links: number) => ({ ...NEW_ITEM.member, links: items("SocialLinks", "links", links) })
const nestedCases: Case[] = [
  { name: "plan features at max", type: "PricingTable", props: { plans: [plan(NESTED_LIMITS.planFeatures)] } },
  { name: "plan features over max", type: "PricingTable", props: { plans: [plan(NESTED_LIMITS.planFeatures + 1)] } },
  { name: "member links at max", type: "Team", props: { members: [member(NESTED_LIMITS.memberLinks)] } },
  { name: "member links over max", type: "Team", props: { members: [member(NESTED_LIMITS.memberLinks + 1)] } },
]

/** JSON with an own `__proto__` key (an object literal would set the prototype instead). */
const ownKey = (base: P, key: string): P => ({ ...base, ...JSON.parse(`{${JSON.stringify(key)}: "x"}`) })

const edgeCases: Case[] = [
  { name: "feature with key constructor", type: "Features", props: { items: [NEW_ITEM.feature, ownKey(NEW_ITEM.feature, "constructor")] } },
  { name: "feature with key toString", type: "Features", props: { items: [NEW_ITEM.feature, ownKey(NEW_ITEM.feature, "toString")] } },
  { name: "feature with key __proto__", type: "Features", props: { items: [NEW_ITEM.feature, ownKey(NEW_ITEM.feature, "__proto__")] } },
  { name: "banner text U+FEFF only (Python keeps it)", type: "Banner", props: { text: "\ufeff" } },
  { name: "banner text U+0085 only (Python strips it)", type: "Banner", props: { text: "\x85" } },
  // T-59a F-6: core.text strips C1 and bidi controls (never rejects), and keeps RTL marks and joiners
  { name: "banner text U+202E only (Python strips it)", type: "Banner", props: { text: "\u202e" } },
  { name: "banner text U+009B and U+2066-2069 only (Python strips them)", type: "Banner", props: { text: "\u009b\u2066\u2069\u202a" } },
  { name: "banner text U+200F only (Python keeps it)", type: "Banner", props: { text: "\u200f" } },
  { name: "banner text ZWJ only (Python keeps it)", type: "Banner", props: { text: "\u200d" } },
  { name: "stat label U+202E and spaces (Python strips it)", type: "Stats", props: { items: [NEW_ITEM.stat, { value: "1", label: " \u202e " }] } },
  { name: "button external url with U+202E (stripped)", type: "ButtonGroup", props: { buttons: [{ label: "Go", link: { kind: "external", url: "https://x.example/\u202ea" } }] } },
  { name: "social url with U+202E", type: "SocialLinks", props: { links: [{ network: "x", url: "https://x.com/\u202ea" }] } },
  { name: "social url with U+0085", type: "SocialLinks", props: { links: [{ network: "x", url: "https://x.com/\u0085a" }] } },
  { name: "stat label U+001F and spaces (Python strips it)", type: "Stats", props: { items: [NEW_ITEM.stat, { value: "1", label: " \x1f " }] } },
  { name: "new logo item, unpatched (no site media)", type: "LogoRow", props: { logos: [newLogo(SITE_MEDIA, []), NEW_ITEM.logo] } },
  { name: "new logo item from site media", type: "LogoRow", props: { logos: [newLogo(SITE_MEDIA, []), newLogo(SITE_MEDIA, [newLogo(SITE_MEDIA, [])])] } },
  { name: "social https upper case", type: "SocialLinks", props: { links: [{ network: "github", url: "HTTPS://github.com/x" }] } },
  { name: "social mailto upper case", type: "SocialLinks", props: { links: [{ network: "email", url: "MAILTO:a@b.co" }] } },
  { name: "social email http", type: "SocialLinks", props: { links: [{ network: "email", url: "http://example.com" }] } },
  { name: "social empty url", type: "SocialLinks", props: { links: [{ network: "github", url: "" }] } },
  { name: "member with empty profile url", type: "Team", props: { members: [{ ...NEW_ITEM.member, links: [{ network: "x", url: "" }] }] } },
  { name: "feature with blank title", type: "Features", props: { items: [NEW_ITEM.feature, { ...NEW_ITEM.feature, title: "  " }] } },
  { name: "feature with unknown icon", type: "Features", props: { items: [NEW_ITEM.feature, { ...NEW_ITEM.feature, icon: "skull" }] } },
  { name: "feature with unknown key", type: "Features", props: { items: [NEW_ITEM.feature, { ...NEW_ITEM.feature, colour: "red" }] } },
  { name: "features columns 5", type: "Features", props: { items: items("Features", "items", 2), columns: 5 } },
  { name: "stat value too long", type: "Stats", props: { items: [NEW_ITEM.stat, { value: "x".repeat(21), label: "L" }] } },
  { name: "stat value 20 emoji", type: "Stats", props: { items: [NEW_ITEM.stat, { value: "🎉".repeat(20), label: "L" }] } },
  { name: "image text without image", type: "ImageText", props: { heading: "Hi" } },
  { name: "image text, unknown media id", type: "ImageText", props: { image: { media_id: "nope" } } },
  { name: "logo without alt", type: "LogoRow", props: { logos: [item("LogoRow", "logos", 0), { image: { media_id: "m2" }, alt: "" }] } },
  { name: "logo without image", type: "LogoRow", props: { logos: [item("LogoRow", "logos", 0), { alt: "Acme" }] } },
  { name: "social http url", type: "SocialLinks", props: { links: [{ network: "github", url: "http://github.com/x" }] } },
  { name: "social javascript url", type: "SocialLinks", props: { links: [{ network: "github", url: "javascript:alert(1)" }] } },
  { name: "social email not mailto", type: "SocialLinks", props: { links: [{ network: "email", url: "https://example.com" }] } },
  { name: "social mailto for non-email", type: "SocialLinks", props: { links: [{ network: "x", url: "mailto:a@b.c" }] } },
  { name: "social unknown network", type: "SocialLinks", props: { links: [{ network: "myspace", url: "https://myspace.com" }] } },
  { name: "social duplicate network", type: "SocialLinks", props: { links: [item("SocialLinks", "links", 0), item("SocialLinks", "links", 0)] } },
  { name: "social url with space", type: "SocialLinks", props: { links: [{ network: "x", url: "https://x.com/a b" }] } },
  { name: "button without link", type: "ButtonGroup", props: { buttons: [{ label: "Go", link: null }] } },
  { name: "button external bad scheme", type: "ButtonGroup", props: { buttons: [{ label: "Go", link: { kind: "external", url: "ftp://x" } }] } },
  { name: "button style ghost", type: "ButtonGroup", props: { buttons: [{ ...NEW_ITEM.button, style: "ghost" }] } },
  { name: "card page link bad path", type: "CardGrid", props: { cards: [{ ...NEW_ITEM.card, link: { kind: "page", path: "Bad Path" } }] } },
  { name: "banner blank text", type: "Banner", props: { text: " " } },
  { name: "banner tone default", type: "Banner", props: { text: "Hi", tone: "default" } },
  { name: "testimonial without name", type: "Testimonials", props: { items: [{ quote: "Great" }] } },
  { name: "faq answer too long", type: "FAQ", props: { items: [{ question: "Q?", answer: "x".repeat(5001) }] } },
  { name: "pricing highlighted not bool", type: "PricingTable", props: { plans: [{ ...NEW_ITEM.plan, highlighted: "yes" }] } },
]

const ALL = [...sampleCases, ...limitCases, ...nestedCases, ...edgeCases]
const RESULTS = pyValidate(ALL)
const result = new Map(ALL.map((c, i) => [c, RESULTS[i]]))
const pyPath = (r: PyResult) => (r.path ?? "").replace(/^content\[0\]\.props\./, "")

describe("new blocks: sample content passes the backend validator", () => {
  it.each(sampleCases.map((c) => [c.type, c] as const))("%s", (_t, c) => {
    expect(result.get(c), JSON.stringify(result.get(c))).toEqual({ ok: true })
    expect(checkNewBlock(c.type, c.props).ok).toBe(true)
  })
})

describe("new blocks: list limits match the backend", () => {
  it.each(limitCases.map((c) => [c.name, c] as const))("%s", (name, c) => {
    const [, prop, n] = /\.(\w+) × (\d+)$/.exec(name)!
    const [min, max] = (LIST_LIMITS as Record<string, Record<string, readonly [number, number]>>)[c.type][prop]
    const inRange = Number(n) >= min && Number(n) <= max
    expect(result.get(c)!.ok).toBe(inRange)
    expect(checkNewBlock(c.type, c.props).ok).toBe(inRange)
  })
})

describe("new blocks: the canvas accepts and rejects exactly what Python does", () => {
  it.each([...nestedCases, ...edgeCases].map((c) => [c.name, c] as const))("%s", (_n, c) => {
    const py = result.get(c)!
    const ts = checkNewBlock(c.type, c.props)
    expect(ts.ok).toBe(py.ok)
    if (!ts.ok) expect({ path: ts.path, reason: ts.reason }).toEqual({ path: pyPath(py), reason: py.message })
  })
})

describe("new blocks: deliberate exceptions and expectations", () => {
  const caseNamed = (name: string) => [...nestedCases, ...edgeCases].find((c) => c.name === name)!
  it("a new logo item without site media is invalid (its image field says so); from site media it is valid", () => {
    expect(result.get(caseNamed("new logo item, unpatched (no site media)"))).toMatchObject({ ok: false, path: "content[0].props.logos[1].image", message: "required" })
    expect(newLogo([], [])).toEqual(NEW_ITEM.logo)
    expect(result.get(caseNamed("new logo item from site media"))!.ok).toBe(true)
  })
  it("newLogo takes the next unused image, with its caption (or a prompt) as alt text", () => {
    expect(newLogo(SITE_MEDIA, [])).toEqual({ image: { media_id: "m1" }, alt: "Northwind Traders", link: null })
    expect(newLogo(SITE_MEDIA, [{ image: { media_id: "m1" } }])).toEqual({ image: { media_id: "m2" }, alt: "Partner name", link: null })
    expect(newLogo([{ id: "m9", caption: "\x85" }], [])).toMatchObject({ alt: "Partner name" })
  })
  it("http social URLs are rejected by both, with Python's message", () => {
    expect(result.get(caseNamed("social http url"))).toMatchObject({ ok: false, message: "must be a valid https:// URL" })
    expect(result.get(caseNamed("social email not mailto"))).toMatchObject({ ok: false, message: "must be a valid mailto: URL" })
  })
})
