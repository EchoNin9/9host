/** The chrome v2 sample page for the header and footer preview (T-49). */
const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!)

export const CHROME_STYLE_ID = "site-chrome-preview-style"
export const HEADER_SLOT = '<header class="site-header"></header>'
export const FOOTER_SLOT = '<footer class="site-footer"></footer>'

/** The chrome v2 page (ADR-0004 §3.2 markup contract) with sample content between header and footer. */
export function chromePreviewDocument({ cssHref, css, headerHtml, footerHtml }: { cssHref: string; css: string; headerHtml: string; footerHtml: string }): string {
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${esc(cssHref)}"><style id="${CHROME_STYLE_ID}">${css.replace(/<\//g, "<\\/")}</style></head>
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

