/**
 * T-52: the 12 blocks of T-50 / T-51 (api/blocks/catalog.py `BLOCKS`), validated exactly as Python's
 * BlockSpec.validate does. render_doc validates every block and skips an invalid one, so the canvas
 * needs the same checks to render what publishes; the Puck fields read their list limits from here.
 *
 * Python is the truth: every validator below mirrors one in api/blocks/core.py or catalog.py, and the
 * new-block-defaults test posts sample docs and limit edge cases through Python's validate_doc.
 */
import featureIcons from "@/editor/feature-icons.json"
import socialIcons from "@/editor/social-icons.json"
import { externalOk, type BlockLink, type MediaRef } from "@/editor/block-env"

type P = Record<string, unknown>

export const FEATURE_ICONS: { key: string; label: string; svg: string }[] = featureIcons.icons
export const FEATURE_ICON_SVG: Record<string, string> = Object.fromEntries(FEATURE_ICONS.map((i) => [i.key, i.svg]))
export const SOCIAL_NETWORKS: { key: string; name: string; svg: string }[] = socialIcons.networks
export const SOCIAL_SVG: Record<string, string> = Object.fromEntries(SOCIAL_NETWORKS.map((n) => [n.key, n.svg]))
export const NETWORK_NAMES: Record<string, string> = Object.fromEntries(SOCIAL_NETWORKS.map((n) => [n.key, n.name]))

export class Invalid extends Error {
  readonly path: string
  readonly reason: string
  constructor(path: string, reason: string) {
    super(`${path}: ${reason}`)
    this.path = path
    this.reason = reason
  }
}

type V = (value: unknown, path: string) => unknown

const fail = (path: string, reason: string): never => {
  throw new Invalid(path, reason)
}
const none = (v: unknown) => v === undefined || v === null
/** Python len(): code points, not UTF-16 units. */
const pyLen = (s: string) => [...s].length
// core._CTRL_RE: C0 controls plus core.BIDI_C1 (C1 controls, bidi embeddings/overrides/isolates; T-59a F-6).
// Stripped, never rejected. U+200E/U+200F/U+061C, ZWJ, ZWNJ, the soft hyphen and U+FEFF are kept.
// eslint-disable-next-line no-control-regex
const CTRL_RE = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x80-\x9f\u202a-\u202e\u2066-\u2069]/g
const isMapping = (v: unknown): v is P => typeof v === "object" && v !== null && !Array.isArray(v)
/** Own keys only, as Python's `k in dict`: `constructor`, `toString`, `__proto__` are not fields. */
const has = (o: object, k: string) => Object.hasOwn(o, k)
/**
 * Python's str.strip(): the characters str.isspace() accepts. JS trim() differs on U+FEFF (JS strips
 * it, Python does not) and on U+001C-U+001F and U+0085 (Python strips them, JS does not).
 */
const PY_SPACE = "\\t\\n\\x0b\\x0c\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000"
const PY_STRIP_RE = new RegExp(`^[${PY_SPACE}]+|[${PY_SPACE}]+$`, "g")
export const pyStrip = (s: string) => s.replace(PY_STRIP_RE, "")
/** What core.text does to a string after its length check: control characters removed. */
export const stripControls = (s: string) => s.replace(CTRL_RE, "")

const text =
  (max: number): V =>
  (v, path) => {
    if (none(v)) return ""
    if (typeof v !== "string") return fail(path, "must be a string")
    if (pyLen(v) > max) fail(path, `longer than ${max} characters`)
    return stripControls(v)
  }

const boundedRichtext =
  (max: number): V =>
  (v, path) => {
    if (none(v)) return ""
    if (typeof v !== "string") return fail(path, "must be an HTML string")
    if (pyLen(v) > max) fail(path, `longer than ${max} characters`)
    return v
  }

const boolean: V = (v, path) => {
  if (none(v)) return false
  if (typeof v !== "boolean") fail(path, "must be a boolean")
  return v
}

const enumOf =
  (...choices: string[]): V =>
  (v, path) => {
    if (none(v)) return choices[0]
    if (!choices.includes(v as string)) fail(path, `must be one of ${choices.join(", ")}`)
    return v
  }

const integer =
  (lo: number, hi: number, def: number): V =>
  (v, path) => {
    if (none(v)) return def
    if (typeof v !== "number" || !Number.isInteger(v) || v < lo || v > hi) fail(path, `must be an integer ${lo}-${hi}`)
    return v
  }

const obj =
  (fields: Record<string, V>, nullable = true): V =>
  (v, path) => {
    if (none(v) && nullable) return null
    if (!isMapping(v)) return fail(path, "must be an object")
    for (const k of Object.keys(v)) if (!has(fields, k)) fail(`${path}.${k}`, "unknown prop")
    return Object.fromEntries(Object.entries(fields).map(([k, f]) => [k, f(v[k], `${path}.${k}`)]))
  }

const listOf =
  (item: V, max: number, min = 0): V =>
  (v, path) => {
    const value = none(v) ? [] : v
    if (!Array.isArray(value)) return fail(path, "must be a list")
    if (value.length > max) fail(path, `more than ${max} items`)
    if (value.length < min) fail(path, `needs at least ${min} item${min > 1 ? "s" : ""}`)
    return value.map((x, i) => item(x, `${path}[${i}]`))
  }

const required =
  (inner: V): V =>
  (v, path) => {
    const out = inner(v, path)
    if (out === null || (typeof out === "string" && !pyStrip(out))) fail(path, "required")
    return out
  }

const media: V = (v, path) => {
  const out = obj({ media_id: text(64) })(v, path) as MediaRef | null
  return out && out.media_id ? out : null
}

const LINK_KINDS = ["home", "page", "post", "blog", "events", "gallery", "external"]
const PATH_RE = /^[a-z0-9][a-z0-9_-]{0,99}$/
const linkFields = obj({ kind: enumOf(...LINK_KINDS), path: text(100), url: text(2048), new_tab: boolean })
const link: V = (v, path) => {
  const out = linkFields(v, path) as Required<BlockLink> | null
  if (out === null) return null
  if ((out.kind === "page" || out.kind === "post") && !PATH_RE.test(out.path)) fail(`${path}.path`, "invalid path")
  if (out.kind === "external" && !externalOk(out.url)) fail(`${path}.url`, "external links must be http(s):// or mailto:")
  return out
}
const cta = obj({ label: text(100), link })

// --- social links (catalog._social_link / _social_list) ----------------------------------------

const socialFields = obj({ network: text(20), url: required(text(2048)) }, false)
const socialKeys = SOCIAL_NETWORKS.map((n) => n.key)

const socialLink: V = (v, path) => {
  const out = socialFields(v, path) as { network: string; url: string }
  if (!out.network) fail(`${path}.network`, "required")
  if (!socialKeys.includes(out.network)) fail(`${path}.network`, `must be one of ${socialKeys.join(", ")}`)
  // The footer rule (catalog._social_link, site_chrome._social): mailto: for email, https:// otherwise.
  const scheme = out.network === "email" ? "mailto:" : "https://"
  if (!out.url.toLowerCase().startsWith(scheme) || !externalOk(out.url)) fail(`${path}.url`, `must be a valid ${scheme} URL`)
  return out
}

const socialList =
  (max: number, min = 0): V =>
  (v, path) => {
    const out = listOf(socialLink, max, min)(v, path) as { network: string }[]
    const seen = new Set<string>()
    out.forEach((it, i) => {
      if (seen.has(it.network)) fail(`${path}[${i}].network`, "each network at most once")
      seen.add(it.network)
    })
    return out
  }

// --- block specs -------------------------------------------------------------------------------

/** List props and their [min, max] item counts (Python list_of / _social_list). */
export const LIST_LIMITS = {
  Features: { items: [2, 12] },
  Testimonials: { items: [1, 12] },
  PricingTable: { plans: [1, 4] },
  FAQ: { items: [1, 30] },
  Stats: { items: [2, 6] },
  Team: { members: [1, 24] },
  LogoRow: { logos: [2, 16] },
  SocialLinks: { links: [1, 10] },
  ButtonGroup: { buttons: [1, 4] },
  CardGrid: { cards: [1, 12] },
} as const satisfies Record<string, Record<string, readonly [number, number]>>
/** Nested lists: pricing plan features, team member social links. */
export const NESTED_LIMITS = { planFeatures: 20, memberLinks: 4 } as const

const lim = <B extends keyof typeof LIST_LIMITS>(block: B, prop: keyof (typeof LIST_LIMITS)[B]) =>
  LIST_LIMITS[block][prop] as readonly [number, number]
const list = (item: V, [min, max]: readonly [number, number]) => listOf(item, max, min)

export const FEATURE_ICON_KEYS = FEATURE_ICONS.map((i) => i.key)
export const BUTTON_STYLES = ["primary", "secondary", "outline"] as const

const featureItem = obj(
  { icon: enumOf("none", ...FEATURE_ICON_KEYS), title: required(text(100)), text: text(500), link, link_label: text(60) },
  false
)
const testimonial = obj({ quote: required(text(1000)), name: required(text(100)), role: text(150), avatar: media }, false)
const plan = obj(
  {
    name: required(text(80)),
    price: required(text(40)),
    period: text(40),
    features: listOf(text(150), NESTED_LIMITS.planFeatures),
    button: cta,
    highlighted: boolean,
  },
  false
)
const faqItem = obj({ question: required(text(300)), answer: boundedRichtext(5000) }, false)
const stat = obj({ value: required(text(20)), label: required(text(100)) }, false)
const member = obj(
  {
    photo: media,
    name: required(text(100)),
    role: text(150),
    bio: text(500),
    links: socialList(NESTED_LIMITS.memberLinks),
  },
  false
)
const logo = obj({ image: required(media), alt: required(text(200)), link }, false)
const groupButton = obj({ label: required(text(100)), link: required(link), style: enumOf(...BUTTON_STYLES) }, false)
const card = obj(
  { image: media, alt: text(300), title: required(text(150)), text: text(1000), link, link_label: text(60) },
  false
)

/** Prop validators per block, in Python's spec order. */
export const NEW_BLOCK_FIELDS: Record<string, Record<string, V>> = {
  Features: { heading: text(200), intro: text(1000), items: list(featureItem, lim("Features", "items")), columns: integer(2, 4, 3) },
  Testimonials: { heading: text(200), items: list(testimonial, lim("Testimonials", "items")), layout: enumOf("grid", "single") },
  PricingTable: { heading: text(200), plans: list(plan, lim("PricingTable", "plans")) },
  FAQ: { heading: text(200), items: list(faqItem, lim("FAQ", "items")) },
  Stats: { heading: text(200), items: list(stat, lim("Stats", "items")) },
  ImageText: {
    image: required(media),
    alt: text(300),
    heading: text(200),
    html: boundedRichtext(20000),
    button: cta,
    side: enumOf("left", "right"),
    valign: enumOf("center", "top", "bottom"),
  },
  Team: { heading: text(200), members: list(member, lim("Team", "members")) },
  LogoRow: { heading: text(200), logos: list(logo, lim("LogoRow", "logos")), greyscale: boolean },
  SocialLinks: { links: socialList(LIST_LIMITS.SocialLinks.links[1], LIST_LIMITS.SocialLinks.links[0]), style: enumOf("icons", "icons_labels") },
  ButtonGroup: { buttons: list(groupButton, lim("ButtonGroup", "buttons")), align: enumOf("default", "left", "center", "right") },
  CardGrid: { heading: text(200), cards: list(card, lim("CardGrid", "cards")), columns: integer(2, 4, 3) },
  Banner: { text: required(text(300)), button: cta, tone: enumOf("info", "brand", "accent") },
}

export const NEW_BLOCKS = Object.keys(NEW_BLOCK_FIELDS)
export const isNewBlock = (type: string) => has(NEW_BLOCK_FIELDS, type)

export type Checked = { ok: true; props: P } | { ok: false; path: string; reason: string }

/**
 * Python's lenient render path for one block (_render_list): only `id` and the spec's props are
 * validated (anything else, `section` included, is ignored here); an invalid block renders nothing.
 */
export function checkNewBlock(type: string, raw: P | null | undefined): Checked {
  const fields = NEW_BLOCK_FIELDS[type]
  const src = isMapping(raw) ? raw : {}
  try {
    const props: P = { id: text(64)(src.id, "id") }
    for (const [k, f] of Object.entries(fields)) props[k] = f(src[k], k)
    return { ok: true, props }
  } catch (e) {
    if (e instanceof Invalid) return { ok: false, path: e.path, reason: e.reason }
    throw e
  }
}

// --- editor defaults -----------------------------------------------------------------------------

/** Every prop key with Python's default value: what toDoc keeps and an empty prop falls back to. */
export const NEW_BLOCK_EMPTY: Record<string, P> = {
  Features: { heading: "", intro: "", items: [], columns: 3 },
  Testimonials: { heading: "", items: [], layout: "grid" },
  PricingTable: { heading: "", plans: [] },
  FAQ: { heading: "", items: [] },
  Stats: { heading: "", items: [] },
  ImageText: { image: null, alt: "", heading: "", html: "", button: null, side: "left", valign: "center" },
  Team: { heading: "", members: [] },
  LogoRow: { heading: "", logos: [], greyscale: false },
  SocialLinks: { links: [], style: "icons" },
  ButtonGroup: { buttons: [], align: "default" },
  CardGrid: { heading: "", cards: [], columns: 3 },
  Banner: { text: "", button: null, tone: "info" },
}

/**
 * New list items (Puck's "Add item"): valid on their own, so adding one never breaks the block, with
 * one exception. A logo needs an image, which is per site: `newLogo` fills it from the site's media
 * library, and only with no images at all does a new logo start invalid (its image field says so).
 */
export const NEW_ITEM: Record<string, P> = {
  feature: { icon: "check", title: "New feature", text: "", link: null, link_label: "" },
  testimonial: { quote: "Add what your customer said.", name: "Customer name", role: "", avatar: null },
  plan: { name: "Plan", price: "$0", period: "", features: [], button: null, highlighted: false },
  faq: { question: "New question?", answer: "" },
  stat: { value: "100+", label: "Label" },
  member: { photo: null, name: "Name", role: "", bio: "", links: [] },
  logo: { image: null, alt: "", link: null },
  button: { label: "Button", link: { kind: "home" }, style: "primary" },
  card: { image: null, alt: "", title: "Card title", text: "", link: null, link_label: "" },
}

const home = { kind: "home" } as const

/**
 * Content a freshly inserted block starts with: realistic copy a small business would replace, never
 * placeholder Latin. ImageText and LogoRow need images, which are per site: `withSiteMedia` fills
 * them from the site's media library when a block is inserted.
 */
export const NEW_BLOCK_SAMPLES: Record<string, P> = {
  Features: {
    heading: "Why people choose us",
    intro: "Small team, careful work, and a straight answer whenever you ask.",
    items: [
      { icon: "clock", title: "On time, every time", text: "We agree a date up front and keep to it.", link: null, link_label: "" },
      { icon: "shield", title: "Fully insured", text: "Every job is covered, start to finish.", link: null, link_label: "" },
      { icon: "chat", title: "Real people", text: "Call or message and you reach the person doing the work.", link: null, link_label: "" },
    ],
    columns: 3,
  },
  Testimonials: {
    heading: "What our customers say",
    items: [
      { quote: "They turned up when they said they would and left the place spotless.", name: "Priya Shah", role: "Homeowner", avatar: null },
      { quote: "Clear pricing, no surprises, and lovely to deal with. We have already booked them again.", name: "Tom Becker", role: "Café owner", avatar: null },
    ],
    layout: "grid",
  },
  PricingTable: {
    heading: "Simple pricing",
    plans: [
      { name: "Starter", price: "$29", period: "per month", features: ["One location", "Email support"], button: { label: "Get started", link: home }, highlighted: false },
      { name: "Standard", price: "$59", period: "per month", features: ["Up to three locations", "Phone and email support", "Monthly report"], button: { label: "Get started", link: home }, highlighted: true },
      { name: "Premium", price: "$99", period: "per month", features: ["Unlimited locations", "Priority support", "Weekly report"], button: { label: "Talk to us", link: home }, highlighted: false },
    ],
  },
  FAQ: {
    heading: "Frequently asked questions",
    items: [
      { question: "How soon can you start?", answer: "<p>Most jobs start within two weeks of your go-ahead.</p>" },
      { question: "Do you give free quotes?", answer: "<p>Yes. Tell us what you need and we will send a fixed price within two working days.</p>" },
      { question: "Which areas do you cover?", answer: "<p>The city and anywhere within about 30 km.</p>" },
    ],
  },
  Stats: {
    heading: "",
    items: [
      { value: "12", label: "Years in business" },
      { value: "4,800+", label: "Happy customers" },
      { value: "98%", label: "Would recommend us" },
    ],
  },
  ImageText: {
    image: null,
    alt: "",
    heading: "Made by hand, close to home",
    html: "<p>Everything we sell is made in our own workshop, in small batches, by people who care how it turns out.</p>",
    button: { label: "Our story", link: home },
    side: "left",
    valign: "center",
  },
  Team: {
    heading: "Meet the team",
    members: [
      { photo: null, name: "Alex Morgan", role: "Founder", bio: "Started the business in a spare room and still answers the phone.", links: [] },
      { photo: null, name: "Sam Lee", role: "Operations", bio: "Keeps every job on schedule.", links: [] },
      { photo: null, name: "Jordan Diaz", role: "Customer care", bio: "Your first call for anything at all.", links: [] },
    ],
  },
  LogoRow: { heading: "Trusted by", logos: [], greyscale: true },
  SocialLinks: {
    links: [
      { network: "instagram", url: "https://instagram.com/" },
      { network: "facebook", url: "https://facebook.com/" },
      { network: "email", url: "mailto:hello@example.com" },
    ],
    style: "icons",
  },
  ButtonGroup: {
    buttons: [
      { label: "Book a visit", link: home, style: "primary" },
      { label: "See prices", link: home, style: "outline" },
    ],
    align: "default",
  },
  CardGrid: {
    heading: "What we do",
    cards: [
      { image: null, alt: "", title: "Consultations", text: "An hour to talk through what you need and what it will cost.", link: null, link_label: "" },
      { image: null, alt: "", title: "Installations", text: "Fitted by our own team, tested before we leave.", link: null, link_label: "" },
      { image: null, alt: "", title: "Repairs", text: "Fast fixes for anything we have fitted, and most things we have not.", link: null, link_label: "" },
    ],
    columns: 3,
  },
  Banner: { text: "Now booking for spring. Get in touch to reserve your date.", button: { label: "Get in touch", link: home }, tone: "brand" },
}

/**
 * The sample props with images from the site's media library (first images first). Logos get their
 * caption as alt text, or a prompt to replace it, since alt text is required.
 */
/** A new LogoRow item: the first site image not already in the row (else the first), with its caption as alt. */
export function newLogo(media: { id: string; caption?: string }[], logos: unknown = []): P {
  const used = new Set((Array.isArray(logos) ? logos : []).map((l) => (l as { image?: MediaRef | null })?.image?.media_id))
  const m = media.find((x) => !used.has(x.id)) ?? media[0]
  return m ? { image: { media_id: m.id }, alt: pyStrip(m.caption ?? "") || "Partner name", link: null } : structuredClone(NEW_ITEM.logo)
}

export function withSiteMedia(type: string, props: P, media: { id: string; caption?: string }[]): P {
  if (!media.length) return props
  if (type === "ImageText" && !props.image) return { ...props, image: { media_id: media[0].id } }
  if (type === "LogoRow" && !(props.logos as unknown[])?.length) {
    const picks = media.slice(0, Math.max(LIST_LIMITS.LogoRow.logos[0], Math.min(media.length, 4)))
    if (picks.length < LIST_LIMITS.LogoRow.logos[0]) return props
    return { ...props, logos: picks.map((m) => ({ image: { media_id: m.id }, alt: pyStrip(m.caption ?? "") || "Partner name", link: null })) }
  }
  return props
}
