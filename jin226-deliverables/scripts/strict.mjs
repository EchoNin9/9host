// Stricter Shift+Tab: the pause button starts hidden under the sticky header / above the viewport.
import { chromium } from 'playwright';
const br = await chromium.launch(); const out = {};
for (const [site, url] of [['before','http://localhost:8261/'],['after','http://localhost:8262/']]) for (const [w,h] of [[390,664],[1024,768],[1440,900]]) {
  const ctx = await br.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage(); await p.goto(url, { waitUntil: 'networkidle' });
  await p.addStyleTag({ content: '*{animation-play-state:paused!important}' });
  await p.evaluate(() => { const l = document.querySelector('label[for=showcase-pause]'); scrollTo(0, l.getBoundingClientRect().top + scrollY - 20); const f = document.querySelector('#templates').querySelector('a,button,input,[tabindex]'); f.focus({ preventScroll: true }); });
  let n = 0; while (n++ < 60) { await p.keyboard.press('Shift+Tab'); if (await p.evaluate(() => document.activeElement.id) === 'showcase-pause') break; }
  out[`${site} ${w}x${h}`] = await p.evaluate(() => { const l = document.querySelector('label[for=showcase-pause]').getBoundingClientRect(); const hd = document.querySelector('.site-header'); const cover = getComputedStyle(hd).position === 'sticky' ? Math.max(0, hd.getBoundingClientRect().bottom) : 0; return { active: document.activeElement.id, labelTop: Math.round(l.top), labelBottom: Math.round(l.bottom), headerCovers: Math.round(cover), innerH: innerHeight, fullyVisible: l.top >= cover && l.bottom <= innerHeight }; });
  await ctx.close();
}
await br.close(); console.log(JSON.stringify(out, null, 1));
