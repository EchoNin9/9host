/**
 * The sample page for the Site style preview (T-46): published markup (base_layout chrome classes
 * and api/blocks block markup), header, hero, text, buttons, cards and footer.
 */
const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!)

export const PREVIEW_STYLE_ID = "site-style-preview"

const LINKS = ["About", "Services", "Blog", "Contact"].map((l) => `<li><a href="#">${l}</a></li>`).join("")
/** api/templates/social_icons.py MENU_ICON (constant; pinned in the security corpus). */
export const MENU_ICON =
  '<svg aria-hidden="true" focusable="false" fill="currentColor" viewBox="0 0 24 24" width="24" height="24"><path d="M3 5h18v2H3zm0 6h18v2H3zm0 6h18v2H3z"/></svg>'
/**
 * The no-JS mobile menu, as api/templates/chrome.py _mobile_menu renders it (JIN-194). The chrome
 * module hides nav.site-nav at 768 px and below and shows this instead, so the tablet and phone
 * frames show the real Menu button. Left closed; static text only.
 */
const MOBILE_MENU = `<details class="site-menu"><summary class="site-menu__toggle">${MENU_ICON}<span>Menu</span></summary><nav class="site-menu__nav" aria-label="Main"><ul>${LINKS}</ul></nav></details>`

/** The sample page. `css` is placed after the template stylesheet, as in the published head. */
export function previewDocument({ cssHref, siteName, logoUrl, css }: { cssHref: string; siteName: string; logoUrl: string | null; css: string }): string {
  const name = esc(siteName || "Your site")
  const logo = logoUrl ? `<img src="${esc(logoUrl)}" alt="" class="site-logo"> ` : ""
  const card = (title: string, date: string, text: string) =>
    `<li><a href="#">${title}</a><time class="b-postlist__date" datetime="${date}">${date}</time><p class="b-postlist__excerpt">${text}</p></li>`
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${esc(cssHref)}"><style id="${PREVIEW_STYLE_ID}">${css.replace(/<\//g, "<\\/")}</style></head>
<body><div class="site-wrapper"><header class="site-header">${logo}<h1 class="site-title">${name}</h1>
<nav class="site-nav"><ul>${LINKS}</ul></nav>${MOBILE_MENU}</header>
<main class="main-content">
<section class="b-hero b-hero--center"><h2 class="b-hero__heading">Repairs and renovations in Springfield</h2>
<p class="b-hero__subheading">This is sample text. Pick a colour or a font and this page changes to match.</p>
<a class="b-button b-hero__cta" href="#">Get in touch</a><a class="b-button b-button--alt b-hero__cta" href="#">See our work</a></section>
<div class="b-richtext content"><h2>About us</h2><p>We started in 2014 with one van. This paragraph is <strong>body text</strong> with a <a href="#">link</a>, so you can check it is easy to read.</p>
<blockquote>“The bill matched the quote to the penny.”</blockquote><h3>What we do</h3><ul><li>Kitchens and bathrooms</li><li>Doors, windows and floors</li><li>Small repairs</li></ul></div>
<section class="b-postlist b-postlist--cards b-postlist--cols-3"><h2 class="b-postlist__heading">Latest news</h2><ul class="b-postlist__list">
${card("Thursday late opening", "2026-04-02", "From April the workshop is open until 7pm on Thursdays.")}
${card("Welcome, Ana", "2026-03-18", "Ana joined us this month to plan kitchen fits.")}
${card("What we built in 2025", "2026-01-09", "Forty-one kitchens, and a treehouse we still talk about.")}
</ul></section>
<section class="b-cta b-cta--primary"><h2 class="b-cta__heading">Need something fixed?</h2><p class="b-cta__text">We reply within one working day.</p><a class="b-button" href="#">Contact us</a></section>
</main><footer class="site-footer">&copy; ${name} · <a href="#">Privacy</a></footer></div></body></html>`
}
