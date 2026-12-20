/**
 * Per-template sample pages for the template pickers (JIN-189 C1): the Change template gallery and
 * the new-site "Choose a template" step.
 *
 * Each `{renderer}.html` is a byte-for-byte copy of the Python render of
 * api/tests/fixtures/blocks/template_sample_{renderer}.live.json (the shared golden, so the React
 * blocks are parity-tested against it too). Shipping the rendered HTML keeps react-dom/server out
 * of the bundle. To change a sample: edit the fixture JSON, regenerate the goldens
 * (UPDATE_BLOCK_GOLDENS=1), then copy the new .live.html here; a Vitest drift test fails until you do.
 */
import businessGeneric from "./business-generic.html?raw"
import musicianBand from "./musician-band.html?raw"
import personalResume from "./personal-resume.html?raw"
import personalTech from "./personal-tech.html?raw"
import professionalServices from "./professional-services.html?raw"
import writerJournal from "./writer-journal.html?raw"
import boutiqueStudio from "./boutique-studio.html?raw"
import cafeRestaurant from "./cafe-restaurant.html?raw"
import creativePortfolio from "./creative-portfolio.html?raw"
import saasProduct from "./saas-product.html?raw"

export interface TemplateSample {
  /** Block markup for <main>, as the published site renders it. */
  html: string
  /** Header navigation labels (the chrome is not part of the block fixture). */
  nav: string[]
}

const SAMPLES: Record<string, TemplateSample> = {
  "business-generic": { html: businessGeneric, nav: ["Menu", "About", "Visit", "Contact"] },
  "personal-tech": { html: personalTech, nav: ["Projects", "Writing", "About", "Contact"] },
  "personal-resume": { html: personalResume, nav: ["Experience", "Skills", "Contact"] },
  "musician-band": { html: musicianBand, nav: ["Tour", "Music", "News", "Contact"] },
  "professional-services": { html: professionalServices, nav: ["Services", "Team", "Fees", "Insights", "Contact"] },
  "writer-journal": { html: writerJournal, nav: ["Essays", "Books", "About", "Contact"] },
  "boutique-studio": { html: boutiqueStudio, nav: ["Projects", "Practice", "Team", "Contact"] },
  "cafe-restaurant": { html: cafeRestaurant, nav: ["Menu", "Catering", "Visit", "Contact"] },
  "creative-portfolio": { html: creativePortfolio, nav: ["Work", "Exhibitions", "About", "Contact"] },
  "saas-product": { html: saasProduct, nav: ["Features", "Pricing", "Customers", "Contact"] },
}

const FALLBACK = "business-generic"

/** Renderers with their own sample page (api/templates TEMPLATE_RENDERERS). */
export const SAMPLE_RENDERERS: readonly string[] = Object.keys(SAMPLES)

/** The sample for a template's base renderer; unknown renderers get the business-generic page. */
export function sampleFor(renderer: string): TemplateSample {
  return SAMPLES[renderer] ?? SAMPLES[FALLBACK]
}

const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!)

/**
 * The whole sample page: base_layout's legacy chrome (header with the site's real name, nav,
 * main, footer) around the renderer's sample blocks. The template stylesheet comes first, then
 * `css` (previewCss: derived --brand-* colours), as in the published head.
 */
export function templateSampleDocument({
  renderer,
  cssHref,
  css,
  siteName,
}: {
  renderer: string
  cssHref: string
  css: string
  siteName: string
}): string {
  const sample = sampleFor(renderer)
  const name = esc(siteName || "Your site")
  const nav = sample.nav.map((label) => `<li><a href="#">${esc(label)}</a></li>`).join("")
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=1024">
<link rel="stylesheet" href="${esc(cssHref)}"><style>${css.replace(/<\//g, "<\\/")}</style></head>
<body><div class="site-wrapper"><header class="site-header"><h1 class="site-title">${name}</h1>
<nav class="site-nav"><ul>${nav}</ul></nav></header>
<main class="main-content">
${sample.html}</main><footer class="site-footer">&copy; ${name}</footer></div></body></html>`
}
