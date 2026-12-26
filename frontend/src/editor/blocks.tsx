/**
 * React mirrors of the Python blocks (api/blocks/catalog.py); the 12 T-50 / T-51 blocks live in
 * editor/new-blocks.tsx. Same markup and BEM
 * classes, so the template CSS served by GET /api/templates/{slug}/css styles the
 * editor canvas the way it styles the published page. A block that Python would
 * render as "" returns null here.
 */
// Pure render helpers called as functions (no components here), so Fast Refresh boundaries do not apply.
/* eslint-disable react-refresh/only-export-components */
import { Fragment, type ReactElement, type ReactNode } from "react"
import {
  galleryMedia,
  mediaSrc,
  pyQuote,
  resolveHref,
  richTextHtml,
  type BlockEnv,
  type BlockItem,
  type BlockLink,
  type MediaRef,
  type PostRow,
} from "@/editor/block-env"
import { normalizeSection, sectionClasses } from "@/editor/section"
import { variantProps } from "@/editor/variants"
import { NEW_BLOCK_EMPTY, isNewBlock } from "@/editor/new-block-spec"
import { renderNewBlock } from "@/editor/new-blocks"

type P = Record<string, unknown>
type Cta = { label?: string; link?: BlockLink | null } | null | undefined

export const BLOCK_DEFAULTS: Record<string, P> = {
  Hero: { heading: "", subheading: "", image: null, cta: null, align: "center" },
  RichText: { html: "", legacy: false },
  Image: { image: null, alt: "", caption: "", size: "full" },
  Gallery: { source: "selected", items: [], columns: 3 },
  Columns: { count: 2 },
  CallToAction: { heading: "", text: "", button: null, variant: "primary" },
  Divider: {},
  Spacer: { size: "md" },
  PostList: { heading: "", count: 5 },
  EventList: { heading: "", count: 5 },
  LinkList: { heading: "", items: [] },
  Embed: { provider: "youtube", embed_id: "", title: "" },
  // T-50 / T-51 (T-52): every prop key with Python's default; sample content is in puck-config.
  ...NEW_BLOCK_EMPTY,
}

const DATE_RE = /^(\d{4}-\d{2}-\d{2})/

export const SLOTS = ["col_0", "col_1", "col_2"] as const

const EMBED_PATTERNS: Record<string, RegExp> = {
  youtube: /^[A-Za-z0-9_-]{11}$/,
  vimeo: /^[0-9]{1,12}$/,
  // eslint-disable-next-line no-control-regex
  google_maps: /^[^\x00-\x1f\x7f<>"`\\]{1,200}$/,
}
const EMBED_URLS: Record<string, string> = {
  youtube: "https://www.youtube-nocookie.com/embed/",
  vimeo: "https://player.vimeo.com/video/",
  google_maps: "https://www.google.com/maps?q=",
}

function withDefaults(type: string, props: P): P {
  const out: P = { ...BLOCK_DEFAULTS[type] }
  for (const [k, v] of Object.entries(props ?? {})) if (v !== undefined && v !== null) out[k] = v
  return out
}

const str = (v: unknown) => (typeof v === "string" ? v : "")

function heading(cls: string, value: unknown) {
  return str(value) ? <h2 className={cls}>{str(value)}</h2> : null
}

function img(ref: unknown, env: BlockEnv, cls: string, alt?: string) {
  const [src, row] = mediaSrc(ref as MediaRef, env)
  if (!src || !row) return null
  return <img className={cls} src={src} alt={alt ? alt : (row.caption ?? "")} />
}

function anchor(link: BlockLink | null | undefined, label: unknown, env: BlockEnv, cls: string) {
  const href = resolveHref(link, env)
  if (!href || !str(label)) return null
  const extra = link?.new_tab ? { target: "_blank", rel: "noopener noreferrer" } : {}
  return (
    <a className={cls} href={href} {...extra}>
      {str(label)}
    </a>
  )
}

/** PostList / EventList `display: cards` (Python _list_mods). */
function listMods(block: string, p: P) {
  return p.display === "cards" ? ` b-${block}--cards b-${block}--cols-${p.per_row}` : ""
}

/** The post's featured image, only when it is one of this site's media rows (never a raw URL). */
function postImage(x: PostRow, env: BlockEnv) {
  const key = x.featured_image_s3_key
  if (!key) return null
  for (const row of env.media.values()) {
    if (row.s3_key !== key) continue
    const [src] = mediaSrc({ media_id: row.id }, env)
    return src ? <img className="b-postlist__image" src={src} alt="" loading="lazy" /> : null
  }
  return null
}

function postDate(x: PostRow) {
  const m = DATE_RE.exec(String(x.date || x.published_at || x.created_at || ""))
  return m ? (
    <time className="b-postlist__date" dateTime={m[1]}>
      {m[1]}
    </time>
  ) : null
}

function titleCase(s: string) {
  return s.replace(/\w+/g, (w) => w[0].toUpperCase() + w.slice(1).toLowerCase())
}

/**
 * Render one block. `slot(name)` renders a Columns child list (Puck passes its slot
 * components; renderDoc passes a recursive renderer).
 */
export function renderBlock(
  type: string,
  raw: P,
  env: BlockEnv,
  slot: (name: (typeof SLOTS)[number]) => ReactNode
): ReactElement | null {
  if (!(type in BLOCK_DEFAULTS)) return null
  if (isNewBlock(type)) return renderNewBlock(type, raw, env)
  const v = variantProps(type, raw)
  if (!v) return null // Python's validate rejects the block, so render_doc skips it
  const p = { ...withDefaults(type, raw), ...v }
  switch (type) {
    case "Hero": {
      // Split needs a resolved image (otherwise the stacked markup); the background image is `section`.
      const cta = p.cta as Cta
      const cta2 = p.cta2 as Cta
      const image = img(p.image, env, "b-hero__image")
      const split = p.layout !== "stacked" && !!image
      const body = (
        <>
          {heading("b-hero__heading", p.heading)}
          {str(p.subheading) && <p className="b-hero__subheading">{str(p.subheading)}</p>}
          {anchor(cta?.link, cta?.label, env, "b-button b-hero__cta")}
          {anchor(cta2?.link, cta2?.label, env, "b-button b-button--alt b-hero__cta")}
        </>
      )
      const mods = (split ? ` b-hero--${p.layout}` : "") + (p.height !== "auto" ? ` b-hero--h-${p.height}` : "")
      return (
        <section className={`b-hero b-hero--${str(p.align)}${mods}`}>
          {image}
          {split ? <div className="b-hero__body">{body}</div> : body}
        </section>
      )
    }
    case "RichText": {
      const legacy = p.legacy === true
      const __html = richTextHtml(str(p.html), legacy, env)
      return <div className={legacy ? "content" : "b-richtext content"} dangerouslySetInnerHTML={{ __html }} />
    }
    case "Image": {
      const image = img(p.image, env, "b-image__img", str(p.alt))
      if (!image) return null
      return (
        <figure className={`b-image b-image--${str(p.size)}`}>
          {image}
          {str(p.caption) && <figcaption>{str(p.caption)}</figcaption>}
        </figure>
      )
    }
    case "Gallery": {
      const refs: MediaRef[] =
        p.source === "all"
          ? galleryMedia(env.media.values()).map((m) => ({ media_id: m.id })) // JIN-550: skips in_gallery: false
          : ((p.items as MediaRef[]) ?? [])
      const figs = refs
        .map((r, i) => {
          const image = img(r, env, "b-gallery__img")
          const caption = p.captions === true && image ? mediaSrc(r, env)[1]?.caption : ""
          return (
            image && (
              <figure key={`${r?.media_id}-${i}`}>
                {image}
                {caption && <figcaption>{caption}</figcaption>}
              </figure>
            )
          )
        })
        .filter(Boolean)
      const mods = (p.layout !== "grid" ? " b-gallery--masonry" : "") + (p.aspect !== "auto" ? ` b-gallery--aspect-${p.aspect}` : "")
      return figs.length ? <div className={`b-gallery b-gallery--${p.columns}${mods}`}>{figs}</div> : null
    }
    case "Columns": {
      const count = p.count === 3 ? 3 : 2
      return <div className={`b-columns b-columns--${count}`}>{SLOTS.slice(0, count).map((s) => slot(s))}</div>
    }
    case "CallToAction": {
      const btn = p.button as Cta
      const head = (
        <>
          {heading("b-cta__heading", p.heading)}
          {str(p.text) && <p className="b-cta__text">{str(p.text)}</p>}
        </>
      )
      const mods = (p.layout !== "centered" ? ` b-cta--${p.layout}` : "") + (p.tone !== "default" ? ` b-cta--tone-${p.tone}` : "")
      return (
        <section className={`b-cta b-cta--${str(p.variant)}${mods}`}>
          {p.layout === "split" ? <div className="b-cta__body">{head}</div> : head}
          {anchor(btn?.link, btn?.label, env, "b-button")}
        </section>
      )
    }
    case "Divider":
      return <hr className="b-divider" />
    case "Spacer":
      return <div className={`b-spacer b-spacer--${str(p.size)}`} aria-hidden="true" />
    case "PostList": {
      const date = (x: (typeof env.posts)[number]) => String(x.published_at || x.created_at || "")
      const posts = [...env.posts]
        .sort((a, b) => (date(a) < date(b) ? 1 : date(a) > date(b) ? -1 : 0))
        .slice(0, Number(p.count))
      const base = env.basePath.replace(/\/+$/, "")
      return (
        <section className={`b-postlist${listMods("postlist", p)}`}>
          {heading("b-postlist__heading", p.heading)}
          {posts.length ? (
            <ul className="b-postlist__list">
              {posts.map((x) => (
                <li key={x.slug}>
                  {p.show_image === true && postImage(x, env)}
                  <a href={`${base}/posts/${x.slug}/`}>{x.title || x.slug}</a>
                  {p.show_date === true && postDate(x)}
                  {p.show_excerpt === true && x.excerpt && <p className="b-postlist__excerpt">{x.excerpt}</p>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="b-postlist__empty">No posts yet.</p>
          )}
        </section>
      )
    }
    case "EventList": {
      const events = [...env.events]
        .sort((a, b) => (String(a.event_date ?? "") < String(b.event_date ?? "") ? -1 : String(a.event_date ?? "") > String(b.event_date ?? "") ? 1 : 0))
        .slice(0, Number(p.count))
      return (
        <section className={`b-eventlist${listMods("eventlist", p)}`}>
          {heading("b-eventlist__heading", p.heading)}
          {events.length ? (
            <ul className="b-eventlist__list">
              {events.map((e, i) => (
                <li key={i}>
                  <strong>{e.title ?? ""}</strong>
                  {p.show_date === true && (
                    <>
                      {" "}
                      <span className="b-eventlist__date">{e.event_date ?? ""}</span>
                    </>
                  )}
                  {p.show_venue === true && e.venue && (
                    <>
                      {" "}
                      <span className="b-eventlist__venue">{e.venue}</span>
                    </>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p className="b-eventlist__empty">No events yet.</p>
          )}
        </section>
      )
    }
    case "LinkList": {
      const items = ((p.items as { label?: string; link?: BlockLink }[]) ?? [])
        .map((it, i) => {
          const a = anchor(it?.link, it?.label, env, "b-linklist__link")
          return a && <li key={i}>{a}</li>
        })
        .filter(Boolean)
      if (!items.length) return null
      return (
        <nav className="b-linklist">
          {heading("b-linklist__heading", p.heading)}
          <ul>{items}</ul>
        </nav>
      )
    }
    case "Embed": {
      const provider = str(p.provider)
      const id = str(p.embed_id)
      // Own-key lookup: a tampered provider like "constructor" must not reach Object.prototype (T-59b F-10).
      if (!Object.hasOwn(EMBED_PATTERNS, provider) || !EMBED_PATTERNS[provider].test(id)) return null
      const src = EMBED_URLS[provider] + pyQuote(id) + (provider === "google_maps" ? "&output=embed" : "")
      return (
        <div className={`b-embed b-embed--${provider}`}>
          <iframe
            className="b-embed__frame"
            src={src}
            title={str(p.title) || titleCase(provider.replace(/_/g, " "))}
            loading="lazy"
            referrerPolicy="strict-origin-when-cross-origin"
            sandbox="allow-scripts allow-same-origin allow-presentation allow-popups"
            allowFullScreen
          />
        </div>
      )
    }
  }
  return null
}

/**
 * Wrap a rendered block in the section markup (ADR-0004 §5.2; Python _section_wrap). An invalid
 * section leaves the block unwrapped; `width` is ignored inside Columns (depth > 1); an image
 * missing from the site's media renders as `bg = none`. No inline style: the background is a
 * decorative <img>, the overlay is CSS.
 */
export function wrapSection(el: ReactElement, section: unknown, env: BlockEnv, depth: number): ReactElement {
  const norm = normalizeSection(section)
  if (!norm) return el
  const [src] = norm.bg === "image" ? mediaSrc(norm.bg_image, env) : [""]
  const classes = sectionClasses(norm, depth, !!src)
  if (!classes.length) return el
  return (
    <div className={["b-section", ...classes].join(" ")}>
      {src && classes.includes("b-section--bg-image") && (
        <img className="b-section__bg" src={src} alt="" loading="lazy" />
      )}
      <div className="b-section__inner">{el}</div>
    </div>
  )
}

/** Render a block list (renderDoc / Columns slots) the way Python's _render_list does. */
export function renderItems(items: unknown, env: BlockEnv, depth = 1): ReactNode[] {
  if (!Array.isArray(items) || depth > 3) return []
  return (items as BlockItem[]).map((b, i) => {
    const props = (b?.props ?? {}) as P
    const el = renderBlock(b?.type, props, env, (s) => (
      <div className="b-columns__col" key={s}>
        {renderItems(props[s], env, depth + 1)}
      </div>
    ))
    return el && <Fragment key={String(props.id ?? i)}>{wrapSection(el, props.section, env, depth)}</Fragment>
  })
}
