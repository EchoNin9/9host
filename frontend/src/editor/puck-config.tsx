/**
 * Puck config for the block catalog v1 (ADR-0003 §1; api/blocks/catalog.py).
 * Rendering is shared with the golden-tested React blocks (editor/blocks.tsx); fields
 * use our pickers (editor/fields.tsx) and the TipTap RichTextEditor.
 */
import type { Config, Data, Field, UiState, Viewport } from "@puckeditor/core"
import type { BlockDoc, BlockItem } from "@/editor/block-env"
import { BLOCK_DEFAULTS, SLOTS } from "@/editor/blocks"
import { sectionForSave } from "@/editor/section"
import { BlockCanvas, CtaPicker, LinkPicker, MediaListPicker, MediaPicker, RichTextField } from "@/editor/fields"
import { SectionField } from "@/editor/section-field"
import { VariantPicker, VariantToggle } from "@/editor/variant-fields"
import { VARIANT_KEYS } from "@/editor/variants"

type P = Record<string, unknown>

const text = (label: string): Field => ({ type: "text", label })
const textarea = (label: string): Field => ({ type: "textarea", label })
const select = (label: string, options: [string | number, string][]): Field => ({
  type: "select",
  label,
  options: options.map(([value, l]) => ({ value, label: l })),
})
const custom = (label: string, render: (p: { value: never; onChange: (v: unknown) => void; id: string }) => React.ReactElement): Field => ({
  type: "custom",
  label,
  render: ({ value, onChange, id }) => render({ value: value as never, onChange, id }),
})

const mediaField = (label: string) => custom(label, ({ value, onChange }) => <MediaPicker value={value} onChange={onChange} />)
const ctaField = (label: string) => custom(label, ({ value, onChange }) => <CtaPicker value={value} onChange={onChange} />)
const count = (label: string): Field => ({ type: "number", label, min: 1, max: 20 })
// T-53 variants (ADR-0004 §6): visual pickers for the choices, switches for show/hide toggles.
// The picker draws its own legend, so Puck's label is left empty to avoid naming it twice.
const picker = (type: string, prop: string): Field =>
  custom("", ({ value, onChange }) => <VariantPicker type={type} prop={prop} value={value} onChange={onChange} />)
const toggle = (type: string, prop: string, label: string): Field =>
  custom("", ({ value, onChange }) => <VariantToggle type={type} prop={prop} label={label} value={value} onChange={onChange} />)
const note = (message: string): Field => custom("", () => <p className="text-xs text-muted-foreground">{message}</p>)

const FIELDS: Record<string, Record<string, Field>> = {
  Hero: {
    heading: text("Heading"),
    subheading: textarea("Subheading"),
    image: mediaField("Image"),
    cta: ctaField("Button"),
    cta2: ctaField("Second button"),
    layout: picker("Hero", "layout"),
    align: picker("Hero", "align"),
    height: picker("Hero", "height"),
  },
  RichText: {
    html: custom("Text", ({ value, onChange }) => <RichTextField value={value} onChange={onChange} />),
  },
  Image: {
    image: mediaField("Image"),
    alt: text("Alt text (describe the image)"),
    caption: text("Caption"),
    size: select("Size", [["full", "Full width"], ["medium", "Medium"], ["small", "Small"]]),
  },
  Gallery: {
    source: select("Images", [["selected", "Chosen images"], ["all", "All site media"]]),
    items: custom("Chosen images", ({ value, onChange }) => <MediaListPicker value={value} onChange={onChange} />),
    columns: picker("Gallery", "columns"),
    layout: picker("Gallery", "layout"),
    aspect: picker("Gallery", "aspect"),
    captions: toggle("Gallery", "captions", "Show captions"),
  },
  Columns: {
    count: select("Columns", [[2, "2 columns"], [3, "3 columns"]]),
    col_0: { type: "slot", label: "Column 1" },
    col_1: { type: "slot", label: "Column 2" },
    col_2: { type: "slot", label: "Column 3" },
  },
  CallToAction: {
    heading: text("Heading"),
    text: textarea("Text"),
    button: ctaField("Button"),
    variant: select("Style", [["primary", "Primary"], ["secondary", "Secondary"]]),
    layout: picker("CallToAction", "layout"),
    tone: picker("CallToAction", "tone"),
  },
  Divider: {},
  Spacer: { size: select("Size", [["sm", "Small"], ["md", "Medium"], ["lg", "Large"]]) },
  PostList: {
    heading: text("Heading"),
    count: count("Number of posts"),
    display: picker("PostList", "display"),
    per_row: picker("PostList", "per_row"),
    show_image: toggle("PostList", "show_image", "Show featured image"),
    show_date: toggle("PostList", "show_date", "Show date"),
    show_excerpt: toggle("PostList", "show_excerpt", "Show excerpt"),
  },
  EventList: {
    heading: text("Heading"),
    count: count("Number of events"),
    display: picker("EventList", "display"),
    per_row: picker("EventList", "per_row"),
    show_date: toggle("EventList", "show_date", "Show date"),
    show_venue: toggle("EventList", "show_venue", "Show venue"),
  },
  LinkList: {
    heading: text("Heading"),
    items: {
      type: "array",
      label: "Links",
      max: 50,
      arrayFields: {
        label: text("Label"),
        link: custom("Link to", ({ value, onChange, id }) => <LinkPicker id={id} value={value} onChange={onChange} />),
      },
      defaultItemProps: { label: "Link", link: { kind: "home" } },
      getItemSummary: (item: { label?: string }) => item?.label || "Link",
    },
  },
  Embed: {
    provider: select("Provider", [["youtube", "YouTube"], ["vimeo", "Vimeo"], ["google_maps", "Google Maps"]]),
    embed_id: text("Video id or map search (e.g. dQw4w9WgXcQ)"),
    title: text("Title (for screen readers)"),
  },
}

/**
 * The common `section` prop (ADR-0004 §5), attached last to every block so block fields stay on
 * top. Blocks inside Columns get the variant without a width picker (resolveFields).
 */
const sectionField = (inColumns: boolean): Field => ({
  type: "custom",
  label: "Section",
  render: ({ value, onChange }) => <SectionField value={value} onChange={onChange} inColumns={inColumns} />,
})
export const sectionFields = { page: sectionField(false), inColumns: sectionField(true) } as const

const MASONRY_NOTE = note("Masonry keeps each image’s own shape.")

/**
 * Fields that only apply to some variants: Gallery's image shape is fixed by masonry, and cards
 * per row only applies to cards (Python normalizes both away). Blocks inside Columns get the
 * section field without a width picker.
 */
export function resolveBlockFields(
  type: string,
  props: P,
  fields: Record<string, Field>,
  inColumns: boolean
): Record<string, Field> {
  const out: Record<string, Field> = { ...fields }
  if (type === "Gallery" && props.layout === "masonry") out.aspect = MASONRY_NOTE
  if ((type === "PostList" || type === "EventList") && props.display !== "cards") delete out.per_row
  if (inColumns) out.section = sectionFields.inColumns
  return out
}

const LABELS: Record<string, string> = {
  RichText: "Text",
  CallToAction: "Call to action",
  PostList: "Latest posts",
  EventList: "Upcoming events",
  LinkList: "Links",
}

// Puck lists zoom levels only up to the fit-to-pane zoom, so a fixed 1280px viewport in a narrow
// pane tops out near 58%. Open in Full-width (fits the pane at 100%); fixed widths stay selectable.
export const PUCK_VIEWPORTS: Viewport[] = [
  { width: "100%", height: "auto", icon: "FullWidth", label: "Full-width" },
  { width: 360, height: "auto", icon: "Smartphone", label: "Small" },
  { width: 768, height: "auto", icon: "Tablet", label: "Medium" },
  { width: 1280, height: "auto", icon: "Monitor", label: "Large" },
]
/**
 * Puck sizes its sidebars from the viewport (up to 290px each) even when it sits in a narrower
 * container, which starved the canvas below ~1600px (T-58). Fixed widths fit the block list and
 * our pickers; editors can still drag them wider. Below 1024px Puck's own responsive layout applies.
 */
const PUCK_SIDEBAR_WIDTHS = { left: 208, right: 288 } as const
export const PUCK_UI: Partial<UiState> = {
  viewports: { current: { width: "100%", height: "auto" }, controlsVisible: true, options: PUCK_VIEWPORTS },
  leftSideBarWidth: PUCK_SIDEBAR_WIDTHS.left,
  rightSideBarWidth: PUCK_SIDEBAR_WIDTHS.right,
}

export const blockLabel = (type: string) => LABELS[type] ?? type

/** "content[1].props.col_0[0].props.heading" -> "Block 2 (Columns) › Column 1, block 1 (Hero) › heading". */
export function describeDocPath(doc: BlockDoc, path: string): string {
  const parts: string[] = []
  let block: BlockItem | undefined
  for (const [, name, idx] of path.matchAll(/([A-Za-z_]\w*)(?:\[(\d+)\])?/g)) {
    if (name === "props") continue
    if (name === "root") {
      parts.push("Page settings")
    } else if (idx !== undefined && (name === "content" || /^col_\d$/.test(name))) {
      const list = (name === "content" ? doc.content : (block?.props?.[name] as BlockItem[])) ?? []
      block = list[Number(idx)]
      const where = name === "content" ? "Block" : `Column ${Number(name.slice(4)) + 1}, block`
      parts.push(`${where} ${Number(idx) + 1}${block ? ` (${blockLabel(block.type)})` : ""}`)
    } else {
      parts.push(name.replace(/_/g, " ") + (idx !== undefined ? ` ${Number(idx) + 1}` : ""))
    }
  }
  return parts.join(" › ")
}

const SAMPLE_PROPS: Record<string, P> = {
  Hero: { heading: "Welcome" },
  RichText: { html: "<p>Write something…</p>" },
  CallToAction: { heading: "Ready to talk?", button: { label: "Contact us", link: { kind: "home" } } },
  PostList: { heading: "Latest posts" },
  EventList: { heading: "Upcoming events" },
  LinkList: { heading: "Links", items: [{ label: "Home", link: { kind: "home" } }] },
}

export function makeBlockConfig(): Config {
  const components: Config["components"] = {}
  for (const type of Object.keys(BLOCK_DEFAULTS)) {
    const defaults = { ...BLOCK_DEFAULTS[type], ...SAMPLE_PROPS[type] }
    if (type === "Columns") for (const s of SLOTS) defaults[s] = []
    components[type] = {
      label: LABELS[type] ?? type,
      fields: { ...FIELDS[type], section: sectionFields.page },
      resolveFields: (data: { props?: P }, { parent }: { parent: { type?: string } | null }) =>
        resolveBlockFields(type, data.props ?? {}, { ...FIELDS[type], section: sectionFields.page }, parent?.type === "Columns"),
      defaultProps: defaults,
      render: (props: P) => <BlockCanvas type={type} props={props} />,
      ...(type === "RichText" && {
        // Editing a legacy (raw-HTML) block turns it into a normal, sanitized-on-save block.
        resolveData: (data: { props: P }, { changed, trigger }: { changed: Partial<Record<string, boolean>>; trigger: string }) =>
          data.props.legacy && changed.html && trigger !== "load"
            ? { ...data, props: { ...data.props, legacy: false } }
            : data,
      }),
    }
  }
  return {
    components,
    root: {
      fields: { title: text("Page title"), meta_description: textarea("Search description") },
      // .site-wrapper is the full-width ancestor that full/wide sections break out to (ADR-0004 §5.2).
      render: ({ children }: { children: React.ReactNode }) => (
        <div className="site-wrapper">
          <main className="main-content">{children}</main>
        </div>
      ),
    },
  } as Config
}

// --- doc <-> Puck data ------------------------------------------------------------------

/** Puck data -> our schema-1 doc: only known types and props (Puck UI state is dropped). */
export function toDoc(data: Data): BlockDoc {
  const clean = (items: unknown, depth: number): BlockItem[] =>
    (Array.isArray(items) ? items : [])
      .filter((b) => b && typeof b.type === "string" && b.type in BLOCK_DEFAULTS)
      .map((b) => {
        const props: P = { id: b.props?.id }
        for (const k of Object.keys(BLOCK_DEFAULTS[b.type])) if (b.props?.[k] !== undefined) props[k] = b.props[k]
        // T-53 variants are not in defaultProps: stored only once a picker sets a non-default value.
        for (const k of VARIANT_KEYS[b.type] ?? []) if (b.props?.[k] !== undefined) props[k] = b.props[k]
        // Section (ADR-0004 §5.1): stored normalized, and only when something non-default is set.
        const section = sectionForSave(b.props?.section, depth)
        if (section !== undefined) props.section = section
        if (b.type === "Columns") for (const s of SLOTS) props[s] = clean(b.props?.[s], depth + 1)
        return { type: b.type, props }
      })
  const root = (data.root?.props ?? {}) as P
  return {
    schema: 1,
    root: { props: { title: String(root.title ?? ""), meta_description: String(root.meta_description ?? "") } },
    content: clean(data.content, 1),
  }
}

/** Our doc -> Puck data (Puck needs an id on every block; legacy wraps have none). */
export function toPuckData(doc: BlockDoc): Data {
  let n = 0
  const withIds = (items: unknown): BlockItem[] =>
    (Array.isArray(items) ? (items as BlockItem[]) : []).map((b) => {
      const props: P = { ...b.props, id: b.props?.id || `${b.type}-${++n}-${Date.now().toString(36)}` }
      if (b.type === "Columns") for (const s of SLOTS) props[s] = withIds(b.props?.[s])
      return { type: b.type, props }
    })
  return { root: { props: { ...(doc.root?.props ?? {}) } }, content: withIds(doc.content) as Data["content"] }
}
