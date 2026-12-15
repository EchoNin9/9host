// JIN-190 C2: what the landing thumbnails are shot from. Versions are the published template
// versions pinned in the C2 plan [m1]; sha256 is of the stylesheet as fetched (see README.md).
// palette/pairing: ids from frontend/src/editor/style-presets.ts (PALETTES, PAIRINGS). Each template
// is shot with its own preset, as a site owner would apply it in the Site style panel (JIN-222).
export const TEMPLATES = [
  { slug: 'personal-tech', version: 5, stem: 'personal-tech', siteName: 'Tamsin Okerby', palette: 'ink', pairing: 'technical', sha256: '963eeba2d1023ce6a1ae0042334e8ed70e79deab10e2de28329330fda7be6c70' },
  { slug: 'personal-resume', version: 6, stem: 'resume', siteName: 'Rhea Castellow', palette: 'harbour', pairing: 'literary', sha256: '2565e30abae7eddf943709b944273464daa71eb0e4b38d3bb9c84cec88586c78' },
  { slug: 'musician-band', version: 5, stem: 'musician', siteName: 'The Marram Line', palette: 'midnight', pairing: 'poster', sha256: '4ba692562483d21d0362dbbcf9bb0e25f8275036cd3bedf31d55d79e4cad5dfe' },
  { slug: 'professional-services', version: 5, stem: 'services', siteName: 'Brackwell & Pryce', palette: 'evergreen', pairing: 'steady', sha256: '0e7937aee152498f935da01dbad032c618019861270e2610fcdd640a21d38027' },
  { slug: 'business-generic', version: 5, stem: 'business', siteName: 'Crumb & Kiln', palette: 'terracotta', pairing: 'warm', sha256: 'e238458cc0517181d92e190f74a35705f5a46db678dc1140dfe1125284adcd17' },
]
// Pre-approved swaps if a pair is too alike (distinctness mean < 20); no other palettes, never sunflower.
// business=sandstone was added on JIN-223 (Capper): with only the first three swaps, the white templates
// stayed under 20, and sandstone is one of the app's own presets.
export const ALLOWED_SWAPS = { 'personal-tech': 'night-forest', resume: 'plum', services: 'coastal', business: 'sandstone' }
// Override with --palettes stem=id,stem=id (only ALLOWED_SWAPS values are accepted).
// The exports committed in landing/img (JIN-190) were shot with exactly these swaps:
export const FINAL_PALETTES = 'business=sandstone,services=coastal,personal-tech=night-forest'

// Look-alike open fonts for the capture only [D2]. Files are looked up in --fonts <dir>.
const selawik = [['selawkl.ttf', 300], ['selawksl.ttf', 350], ['selawk.ttf', 400], ['selawksb.ttf', 600], ['selawkb.ttf', 700]]
const liberation = [['LiberationSans-Regular.ttf', 400, 'normal'], ['LiberationSans-Bold.ttf', 700, 'normal'], ['LiberationSans-Italic.ttf', 400, 'italic'], ['LiberationSans-BoldItalic.ttf', 700, 'italic']]
export const FONT_FACES = [
  { family: 'Inter', file: 'Inter[opsz,wght].ttf', weight: '100 900', style: 'normal' },
  { family: 'Fira Code', file: 'FiraCode[wght].ttf', weight: '300 700', style: 'normal' },
  { family: 'Georgia', file: 'Gelasio[wght].ttf', weight: '400 700', style: 'normal' },
  { family: 'Georgia', file: 'Gelasio-Italic[wght].ttf', weight: '400 700', style: 'italic' },
  ...['Segoe UI', 'system-ui'].flatMap((family) => selawik.map(([file, weight]) => ({ family, file, weight: String(weight), style: 'normal' }))),
  ...['Arial', 'Helvetica', 'Helvetica Neue'].flatMap((family) => liberation.map(([file, weight, style]) => ({ family, file, weight: String(weight), style }))),
]

// Export sizes [m4]: widths in CSS-independent px, from the 2048x1536 master; budgets in bytes.
export const EXPORTS = [
  { width: 560, budget: 30 * 1024, stems: 'all' },
  { width: 1120, budget: 80 * 1024, stems: 'all' },
  { width: 1600, budget: 130 * 1024, stems: ['personal-tech'] },
  { width: 2048, budget: 130 * 1024, stems: ['personal-tech'] },
]
