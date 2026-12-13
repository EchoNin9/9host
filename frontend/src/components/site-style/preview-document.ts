/**
 * The sample page for the Site style preview (T-46): published markup (base_layout chrome classes
 * and api/blocks block markup), header, hero, text, buttons, cards and footer.
 */
const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!)

export const PREVIEW_STYLE_ID = "site-style-preview"

/** The sample page. `css` is placed after the template stylesheet, as in the published head. */
export function previewDocument({ cssHref, siteName, logoUrl, css }: { cssHref: string; siteName: string; logoUrl: string | null; css: string }): string {
  const name = esc(siteName || "Your site")
  const logo = logoUrl ? `<img src="${esc(logoUrl)}" alt="" class="site-logo"> ` : ""
  const card = (title: string, date: string, text: string) =>
    `<li><a href="#">${title}</a><time class="b-postlist__date" datetime="${date}">${date}</time><p class="b-postlist__excerpt">${text}</p></li>`
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${esc(cssHref)}"><style id="${PREVIEW_STYLE_ID}">${css.replace(/<\//g, "<\\/")}</style></head>
<body><div class="site-wrapper"><header class="site-header">${logo}<h1 class="site-title">${name}</h1>
<nav class="site-nav"><ul><li><a href="#">About</a></li><li><a href="#">Services</a></li><li><a href="#">Blog</a></li><li><a href="#">Contact</a></li></ul></nav></header>
<main class="main-content">
<section class="b-hero b-hero--center"><h2 class="b-hero__heading">Good work, made with care</h2>
<p class="b-hero__subheading">A short line about what you do and who it is for. Change a colour or a font and watch this page follow.</p>
<a class="b-button b-hero__cta" href="#">Get in touch</a><a class="b-button b-button--alt b-hero__cta" href="#">See our work</a></section>
<div class="b-richtext content"><h2>About us</h2><p>Tell visitors your story in a few sentences. This is <strong>body text</strong> with a <a href="#">link</a>, so you can judge how easy it is to read.</p>
<blockquote>“They listened, then delivered exactly what we needed.”</blockquote><h3>What we do</h3><ul><li>Design and planning</li><li>Workshops and events</li><li>Ongoing support</li></ul></div>
<section class="b-postlist b-postlist--cards b-postlist--cols-3"><h2 class="b-postlist__heading">Latest news</h2><ul class="b-postlist__list">
${card("Spring opening hours", "2026-04-02", "We are open later on Thursdays from April.")}
${card("Meet the new team", "2026-03-18", "Two new faces joined us this month.")}
${card("A look back at 2025", "2026-01-09", "Our favourite projects from last year.")}
</ul></section>
<section class="b-cta b-cta--primary"><h2 class="b-cta__heading">Ready to start?</h2><p class="b-cta__text">We reply within one working day.</p><a class="b-button" href="#">Contact us</a></section>
</main><footer class="site-footer">&copy; ${name} · <a href="#">Privacy</a></footer></div></body></html>`
}
