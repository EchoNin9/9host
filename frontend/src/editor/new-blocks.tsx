/**
 * React mirrors of the T-50 / T-51 blocks (api/blocks/catalog.py `_features` … `_banner`): same
 * elements, classes and attributes, so the template CSS (one module per block, css_modules.py)
 * styles the canvas as it styles the published page. Props are validated first (checkNewBlock);
 * a block Python would skip or render as "" returns null. Golden fixtures gate drift.
 *
 * The only raw HTML here is (a) the icon SVGs, read from the JSON Python exports
 * (feature-icons.json, social-icons.json; drift-tested in api/tests), and (b) rich text, which goes
 * through the same sanitizer as the RichText block. Tenants only ever store a key or text.
 */
// Pure render helpers called as functions (no components here), so Fast Refresh boundaries do not apply.
/* eslint-disable react-refresh/only-export-components */
import type { ReactElement, ReactNode } from "react"
import { mediaSrc, resolveHref, richTextHtml, type BlockEnv, type BlockLink, type MediaRef } from "@/editor/block-env"
import { checkNewBlock, FEATURE_ICON_SVG, NETWORK_NAMES, SOCIAL_SVG } from "@/editor/new-block-spec"

type P = Record<string, unknown>
type Cta = { label: string; link: BlockLink | null } | null
type Social = { network: string; url: string }

const s = (v: unknown) => (typeof v === "string" ? v : "")

/** Block <h2> (catalog._heading_html): whitespace only counts as absent. */
function blockHeading(cls: string, value: unknown) {
  return s(value).trim() ? <h2 className={cls}>{s(value)}</h2> : null
}

/** Item titles are <h3> under a block heading, else <h2> (catalog._sub_h). */
const subH = (heading: unknown) => (s(heading).trim() ? "h3" : "h2")

function para(cls: string, value: unknown) {
  return s(value) ? <p className={cls}>{s(value)}</p> : null
}

function anchor(link: BlockLink | null | undefined, label: unknown, env: BlockEnv, cls: string, key?: number) {
  const href = resolveHref(link, env)
  if (!href || !s(label)) return null
  const extra = link?.new_tab ? { target: "_blank", rel: "noopener noreferrer" } : {}
  return (
    <a key={key} className={cls} href={href} {...extra}>
      {s(label)}
    </a>
  )
}

/** catalog._link_wrap: `inner` inside an <a> when the link resolves, else `inner` alone. */
function linkWrap(link: BlockLink | null | undefined, env: BlockEnv, cls: string, inner: ReactNode) {
  const href = resolveHref(link, env)
  if (!href) return inner
  const extra = link?.new_tab ? { target: "_blank", rel: "noopener noreferrer" } : {}
  return (
    <a className={cls} href={href} {...extra}>
      {inner}
    </a>
  )
}

/** catalog._img (no lazy loading): alt falls back to the media caption. */
function img(ref: unknown, env: BlockEnv, cls: string, alt: string) {
  const [src, row] = mediaSrc(ref as MediaRef, env)
  if (!src || !row) return null
  return <img className={cls} src={src} alt={alt || (row.caption ?? "")} />
}

/** catalog._lazy_img. */
function lazyImg(ref: unknown, env: BlockEnv, cls: string, alt: string) {
  const [src] = mediaSrc(ref as MediaRef, env)
  return src ? <img className={cls} src={src} alt={alt} loading="lazy" /> : null
}

/** catalog._has_content on sanitized rich text. */
function hasContent(html: string) {
  if (html.includes("<img")) return true
  return !!html.replace(/<[^>]*>/g, "").replace(/&nbsp;/g, "").replace(/ /g, "").trim()
}

const svg = (markup: string) => ({ dangerouslySetInnerHTML: { __html: markup } })
const escapeHtml = (t: string) =>
  t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#x27;")

export function renderNewBlock(type: string, raw: P, env: BlockEnv): ReactElement | null {
  const checked = checkNewBlock(type, raw)
  if (!checked.ok) return null
  const p = checked.props
  switch (type) {
    case "Features": {
      const H = subH(p.heading)
      const items = p.items as { icon: string; title: string; text: string; link: BlockLink | null; link_label: string }[]
      return (
        <section className={`b-features b-features--cols-${p.columns}`}>
          {blockHeading("b-features__heading", p.heading)}
          {para("b-features__intro", p.intro)}
          <ul className="b-features__list">
            {items.map((it, i) => (
              <li key={i} className="b-features__item">
                {it.icon !== "none" && <span className="b-features__icon" {...svg(FEATURE_ICON_SVG[it.icon])} />}
                <H className="b-features__title">{it.title}</H>
                {para("b-features__text", it.text)}
                {anchor(it.link, it.link_label, env, "b-features__link")}
              </li>
            ))}
          </ul>
        </section>
      )
    }
    case "Testimonials": {
      const items = p.items as { quote: string; name: string; role: string; avatar: MediaRef | null }[]
      return (
        <section className={`b-testimonials b-testimonials--${p.layout}`}>
          {blockHeading("b-testimonials__heading", p.heading)}
          <ul className="b-testimonials__list">
            {items.map((it, i) => (
              <li key={i} className="b-testimonials__item">
                <figure className="b-testimonials__figure">
                  <blockquote className="b-testimonials__quote">
                    <p>{it.quote}</p>
                  </blockquote>
                  <figcaption className="b-testimonials__cite">
                    {lazyImg(it.avatar, env, "b-testimonials__avatar", "")}
                    <span className="b-testimonials__name">{it.name}</span>
                    {it.role && <span className="b-testimonials__role">{it.role}</span>}
                  </figcaption>
                </figure>
              </li>
            ))}
          </ul>
        </section>
      )
    }
    case "PricingTable": {
      const H = subH(p.heading)
      const plans = p.plans as { name: string; price: string; period: string; features: string[]; button: Cta; highlighted: boolean }[]
      return (
        <section className={`b-pricing b-pricing--n-${plans.length}`}>
          {blockHeading("b-pricing__heading", p.heading)}
          <ul className="b-pricing__plans">
            {plans.map((it, i) => {
              const feats = it.features.filter((f) => f.trim())
              return (
                <li key={i} className={`b-pricing__plan${it.highlighted ? " b-pricing__plan--highlighted" : ""}`}>
                  <H className="b-pricing__name">{it.name}</H>
                  <p className="b-pricing__price">
                    <span className="b-pricing__amount">{it.price}</span>
                    {it.period && (
                      <>
                        {" "}
                        <span className="b-pricing__period">{it.period}</span>
                      </>
                    )}
                  </p>
                  {feats.length > 0 && (
                    <ul className="b-pricing__features">
                      {feats.map((f, j) => (
                        <li key={j}>{f}</li>
                      ))}
                    </ul>
                  )}
                  {anchor(it.button?.link, it.button?.label, env, "b-button b-pricing__cta")}
                </li>
              )
            })}
          </ul>
        </section>
      )
    }
    case "FAQ": {
      // <details>/<summary>: native disclosure, keyboard operable, no JavaScript.
      const items = p.items as { question: string; answer: string }[]
      return (
        <section className="b-faq">
          {blockHeading("b-faq__heading", p.heading)}
          <div className="b-faq__list">
            {items.map((it, i) => {
              const answer = richTextHtml(it.answer, false, env)
              return (
                <details key={i} className="b-faq__item">
                  <summary className="b-faq__question">{it.question}</summary>
                  {hasContent(answer) && <div className="b-faq__answer content" dangerouslySetInnerHTML={{ __html: answer }} />}
                </details>
              )
            })}
          </div>
        </section>
      )
    }
    case "Stats": {
      const items = p.items as { value: string; label: string }[]
      return (
        <section className="b-stats">
          {blockHeading("b-stats__heading", p.heading)}
          <dl className="b-stats__list">
            {items.map((it, i) => (
              <div key={i} className="b-stats__item">
                <dt className="b-stats__label">{it.label}</dt>
                <dd className="b-stats__value">{it.value}</dd>
              </div>
            ))}
          </dl>
        </section>
      )
    }
    case "ImageText": {
      const image = img(p.image, env, "b-imagetext__img", s(p.alt))
      const html = richTextHtml(s(p.html), false, env)
      const btn = p.button as Cta
      return (
        <section className={`b-imagetext b-imagetext--${p.side} b-imagetext--valign-${p.valign}`}>
          {image && <div className="b-imagetext__media">{image}</div>}
          <div className="b-imagetext__body">
            {blockHeading("b-imagetext__heading", p.heading)}
            {hasContent(html) && <div className="b-imagetext__text content" dangerouslySetInnerHTML={{ __html: html }} />}
            {anchor(btn?.link, btn?.label, env, "b-button b-imagetext__cta")}
          </div>
        </section>
      )
    }
    case "Team": {
      const H = subH(p.heading)
      const members = p.members as { photo: MediaRef | null; name: string; role: string; bio: string; links: Social[] }[]
      return (
        <section className="b-team">
          {blockHeading("b-team__heading", p.heading)}
          <ul className="b-team__list">
            {members.map((m, i) => (
              <li key={i} className="b-team__member">
                {lazyImg(m.photo, env, "b-team__photo", "")}
                <H className="b-team__name">{m.name}</H>
                {para("b-team__role", m.role)}
                {para("b-team__bio", m.bio)}
                {m.links.length > 0 && (
                  <ul className="b-team__social">
                    {m.links.map((l) => (
                      <li key={l.network}>
                        <a
                          className="b-team__social-link"
                          href={l.url}
                          aria-label={`${NETWORK_NAMES[l.network]}: ${m.name}`}
                          {...svg(SOCIAL_SVG[l.network])}
                        />
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        </section>
      )
    }
    case "LogoRow": {
      // Logos whose media does not resolve are dropped; nothing left renders nothing.
      const logos = (p.logos as { image: MediaRef; alt: string; link: BlockLink | null }[])
        .map((it, i) => {
          const image = lazyImg(it.image, env, "b-logos__img", it.alt)
          return (
            image && (
              <li key={i} className="b-logos__item">
                {linkWrap(it.link, env, "b-logos__link", image)}
              </li>
            )
          )
        })
        .filter(Boolean)
      if (!logos.length) return null
      return (
        <section className={`b-logos${p.greyscale ? " b-logos--greyscale" : ""}`}>
          {blockHeading("b-logos__heading", p.heading)}
          <ul className="b-logos__list">{logos}</ul>
        </section>
      )
    }
    case "SocialLinks": {
      const labels = p.style === "icons_labels"
      return (
        <div className={`b-social b-social--${p.style}`}>
          <ul className="b-social__list">
            {(p.links as Social[]).map((l) => (
              <li key={l.network}>
                {labels ? (
                  // The icon and its label are siblings inside the link, as in Python; both come from
                  // the shipped network table (escaped), never from tenant input.
                  <a
                    className="b-social__link"
                    href={l.url}
                    {...svg(`${SOCIAL_SVG[l.network]}<span class="b-social__label">${escapeHtml(NETWORK_NAMES[l.network])}</span>`)}
                  />
                ) : (
                  <a className="b-social__link" href={l.url} aria-label={NETWORK_NAMES[l.network]} {...svg(SOCIAL_SVG[l.network])} />
                )}
              </li>
            ))}
          </ul>
        </div>
      )
    }
    case "ButtonGroup": {
      const buttons = (p.buttons as { label: string; link: BlockLink; style: string }[])
        .map((b, i) =>
          anchor(b.link, b.label, env, `b-button b-buttons__button${b.style !== "primary" ? ` b-buttons__button--${b.style}` : ""}`, i)
        )
        .filter(Boolean)
      if (!buttons.length) return null
      return <div className={`b-buttons${p.align !== "default" ? ` b-buttons--${p.align}` : ""}`}>{buttons}</div>
    }
    case "CardGrid": {
      const H = subH(p.heading)
      const cards = p.cards as { image: MediaRef | null; alt: string; title: string; text: string; link: BlockLink | null; link_label: string }[]
      return (
        <section className={`b-cards b-cards--cols-${p.columns}`}>
          {blockHeading("b-cards__heading", p.heading)}
          <ul className="b-cards__list">
            {cards.map((c, i) => {
              const caption = mediaSrc(c.image, env)[1]?.caption ?? ""
              const labelled = !!c.link_label.trim()
              return (
                <li key={i} className="b-cards__card">
                  {lazyImg(c.image, env, "b-cards__img", c.alt || caption)}
                  <div className="b-cards__body">
                    <H className="b-cards__title">{labelled ? c.title : linkWrap(c.link, env, "b-cards__title-link", c.title)}</H>
                    {para("b-cards__text", c.text)}
                    {labelled && anchor(c.link, c.link_label, env, "b-cards__link")}
                  </div>
                </li>
              )
            })}
          </ul>
        </section>
      )
    }
    case "Banner": {
      const btn = p.button as Cta
      return (
        <div className={`b-banner b-banner--${p.tone}`}>
          <p className="b-banner__text">{s(p.text)}</p>
          {anchor(btn?.link, btn?.label, env, "b-button b-banner__button")}
        </div>
      )
    }
  }
  return null
}
