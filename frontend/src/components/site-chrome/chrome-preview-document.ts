/** The chrome v2 sample page for the header and footer preview (T-49). */
const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!)

export const CHROME_STYLE_ID = "site-chrome-preview-style"
export const HEADER_SLOT = '<header class="site-header"></header>'
export const FOOTER_SLOT = '<footer class="site-footer"></footer>'
/**
 * Header crop (JIN-194): every template gives html, body or .site-wrapper `min-height: 100vh`, which
 * would make the cropped page as tall as the frame. A separate, static element, because the live css
 * patch replaces the whole text of the CHROME_STYLE_ID element.
 */
export const HEADER_CROP_CSS = "html, body, .site-wrapper { min-height: 0 !important }"

export type ChromePreviewCrop = "page" | "header"

/** Space below the lowest measured element, in frame px. */
const CROP_MARGIN = 16
/** Frame height for the header crop when it can't be measured (e.g. no access to the frame's document). */
export const CROP_FALLBACK_HEIGHT = 480
/** The header, the open Menu panel and any open dropdown list: whichever reaches lowest. */
const CROP_TARGETS = "header.site-header, .site-menu[open] > .site-menu__nav, .site-nav__group > details[open] > ul"

/**
 * The lowest bottom edge of the header crop, in frame px, rounded up and with a margin, or null when
 * nothing could be measured. The Menu panel and dropdowns are `position: absolute`, so the document
 * height alone would cut them off.
 */
export function measureHeaderCrop(doc: Document | null | undefined): number | null {
  if (!doc) return null
  const scrollY = doc.defaultView?.scrollY ?? 0
  let bottom = 0
  for (const el of doc.querySelectorAll(CROP_TARGETS)) {
    const r = el.getBoundingClientRect()
    if (r.width > 0 && r.height > 0) bottom = Math.max(bottom, r.bottom + scrollY)
  }
  return bottom > 0 ? Math.ceil(bottom + CROP_MARGIN) : null
}

/**
 * The chrome v2 page (ADR-0004 §3.2 markup contract). `page`: sample content between header and
 * footer. `header` (the Menu page): the header alone, no filler and no footer.
 */
export function chromePreviewDocument({
  cssHref,
  css,
  headerHtml,
  footerHtml,
  crop = "page",
}: {
  cssHref: string
  css: string
  headerHtml: string
  footerHtml: string
  crop?: ChromePreviewCrop
}): string {
  const head = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${esc(cssHref)}"><style id="${CHROME_STYLE_ID}">${css.replace(/<\//g, "<\\/")}</style>`
  if (crop === "header")
    return `${head}<style>${HEADER_CROP_CSS}</style></head>
<body><div class="site-wrapper">
  <a class="skip-link" href="#main">Skip to content</a>
  ${headerHtml || HEADER_SLOT}
</div></body></html>`
  return `${head}</head>
<body><div class="site-wrapper">
  <a class="skip-link" href="#main">Skip to content</a>
  ${headerHtml || HEADER_SLOT}
  <main class="main-content" id="main">
<section class="b-hero b-hero--center"><h2 class="b-hero__heading">Your page content</h2>
<p class="b-hero__subheading">Your header and footer appear on every page. Scroll to see a sticky header stay in place; at phone width, try the Menu button.</p></section>
<div class="b-richtext content"><p>Keep the menu short: five to seven items is easy to scan. Put the rest in a dropdown, or in footer link columns.</p></div>
  </main>
  ${footerHtml || FOOTER_SLOT}
</div></body></html>`
}
