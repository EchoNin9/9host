// JIN-226 evidence: geometry, keyboard and screenshots, before (8261) vs after (8262).
import { chromium, webkit } from 'playwright';
import fs from 'node:fs';
const OUT = process.argv[2]; fs.mkdirSync(OUT + '/shots', { recursive: true });
const SITES = { before: 'http://localhost:8261/', after: 'http://localhost:8262/' };
const PAUSE = '*,*::before,*::after{animation-play-state:paused!important;animation-delay:0s!important}';
const GEO = [[390,844],[768,1024],[820,1180],[1024,1366],[1440,900],[1920,1200],[1024,768]];
const KEY = [[390,664],[1024,768],[1440,900]];
const SHOTS = [[390,844],[768,1024],[820,1180],[1024,1366],[1440,900]];
const r = (e) => e && (({ top, bottom, left, right, width, height }) => ({ top: Math.round(top*10)/10, bottom: Math.round(bottom*10)/10, left: Math.round(left*10)/10, right: Math.round(right*10)/10, width: Math.round(width*10)/10, height: Math.round(height*10)/10 }))(e.getBoundingClientRect());
async function geo(page) {
  return page.evaluate(() => {
    const R = (e) => { if (!e) return null; const b = e.getBoundingClientRect(); const f = (v) => Math.round((v + scrollY) * 10) / 10; return { top: f(b.top), bottom: f(b.bottom), left: Math.round(b.left*10)/10, width: Math.round(b.width*10)/10, height: Math.round(b.height*10)/10 }; };
    const q = (s) => document.querySelector(s);
    const label = q('label[for=showcase-pause]'); const lv = label && getComputedStyle(label).display !== 'none';
    const cards = [...document.querySelectorAll('.showcase-card')].map((c) => c.getBoundingClientRect().bottom + scrollY);
    return {
      innerH: innerHeight, innerW: innerWidth, scrollW: document.documentElement.scrollWidth,
      header: R(q('.site-header')), hero: R(q('.hero')), copy: R(q('.hero-copy')), h1: R(q('.hero h1')),
      actions: R(q('.hero .hero-actions')), showcase: R(q('.showcase')), label: lv ? R(label) : 'hidden',
      checkbox: lv ? R(q('#showcase-pause')) : 'hidden', cardsBottom: cards.length ? Math.round(Math.max(...cards)*10)/10 : null,
      next: R(q('.hero').nextElementSibling), templates: R(q('#templates')), footer: R(q('footer')), docH: document.documentElement.scrollHeight,
    };
  });
}
async function open(browser, url, w, h, reduced) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: reduced ? 'reduce' : 'no-preference' });
  const page = await ctx.newPage(); await page.goto(url, { waitUntil: 'networkidle' });
  await page.addStyleTag({ content: PAUSE }); await page.evaluate(() => document.fonts.ready); await page.waitForTimeout(150);
  return { ctx, page };
}
const res = { geometry: {}, keyboard: {} };
const br = await chromium.launch();
for (const [site, url] of Object.entries(SITES)) {
  for (const [w, h] of GEO) for (const reduced of [false, true]) {
    const { ctx, page } = await open(br, url, w, h, reduced);
    res.geometry[`${site} ${w}x${h}${reduced ? ' reduced' : ''}`] = await geo(page); await ctx.close();
  }
  for (const [w, h] of SHOTS) { const { ctx, page } = await open(br, url, w, h, false); await page.screenshot({ path: `${OUT}/shots/${site}-${w}x${h}.png` }); await ctx.close(); }
  for (const [w, h] of KEY) {
    const { ctx, page } = await open(br, url, w, h, false);
    const view = () => page.evaluate(() => { const l = document.querySelector('label[for=showcase-pause]').getBoundingClientRect(); const hd = document.querySelector('.site-header').getBoundingClientRect(); const sticky = getComputedStyle(document.querySelector('.site-header')).position === 'sticky'; const cover = sticky ? Math.max(0, hd.bottom) : 0; return { active: document.activeElement.id || document.activeElement.tagName, scrollY: Math.round(scrollY), labelTop: Math.round(l.top), labelBottom: Math.round(l.bottom), headerCovers: Math.round(cover), innerH: innerHeight, fullyVisible: l.top >= cover && l.bottom <= innerHeight }; });
    let fwd = null; for (let i = 0; i < 40; i++) { await page.keyboard.press('Tab'); if (await page.evaluate(() => document.activeElement.id) === 'showcase-pause') { fwd = { tabs: i + 1, ...(await view()) }; break; } }
    // Shift+Tab back from the templates section: focus its first focusable, then walk back.
    await page.evaluate(() => { const t = document.querySelector('#templates'); const f = t.querySelector('a,button,input,[tabindex]'); f.focus(); f.scrollIntoView({ block: 'center' }); });
    let back = null; for (let i = 0; i < 60; i++) { await page.keyboard.press('Shift+Tab'); if (await page.evaluate(() => document.activeElement.id) === 'showcase-pause') { back = { shiftTabs: i + 1, ...(await view()) }; break; } }
    res.keyboard[`${site} ${w}x${h}`] = { forward: fwd, shiftTabBack: back };
    if (back) await page.screenshot({ path: `${OUT}/shots/kbd-${site}-${w}x${h}-shifttab.png` });
    await ctx.close();
  }
}
await br.close();
try { const wk = await webkit.launch();
{ const { ctx, page } = await open(wk, SITES.after, 820, 1180, false); await page.screenshot({ path: `${OUT}/shots/after-820x1180-webkit.png` }); res.geometry['after 820x1180 webkit'] = await geo(page); await ctx.close(); }
await wk.close(); } catch (e) { res.webkit = 'not run: ' + String(e.message).split('\n')[0]; }
fs.writeFileSync(`${OUT}/measure.json`, JSON.stringify(res, null, 1));
console.log('ok');
