// JIN-181 touch evidence. Usage: node touch.mjs <outdir>
// Runs against a local `vite preview` (port 4181) built with a mock API URL and a fake Cognito pool.
// Every non-localhost request is aborted and logged, so nothing reaches AWS or Cognito.
import { chromium } from '/tmp/jin179-pw/node_modules/playwright/index.mjs'
import fs from 'node:fs'

const outDir = process.argv[2]
fs.mkdirSync(outDir, { recursive: true })
const BASE = 'http://localhost:4181'
const blocked = []
const report = []

const CONFIGS = [
  { name: 'mobile-390-touch', opts: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true } },
  { name: 'desktop-1440', opts: { viewport: { width: 1440, height: 900 } } },
]

async function measure(page, label) {
  const rows = await page.evaluate(() => {
    const vis = (el) => {
      const r = el.getBoundingClientRect()
      const cs = getComputedStyle(el)
      return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'
    }
    return [...document.querySelectorAll('input, button, a')].filter(vis).map((el) => {
      const r = el.getBoundingClientRect()
      const name =
        el.tagName === 'INPUT'
          ? `input#${el.id}`
          : `${el.tagName.toLowerCase()} "${(el.getAttribute('aria-label') || el.textContent || '').trim()}"`
      return { name, height: Math.round(r.height * 100) / 100, width: Math.round(r.width * 100) / 100 }
    })
  })
  for (const r of rows) report.push({ page: label, ...r, ok: r.height >= 44 })
}

async function tabOrder(page, label, n = 14) {
  await page.evaluate(() => document.activeElement?.blur())
  const seq = []
  for (let i = 0; i < n; i++) {
    await page.keyboard.press('Tab')
    seq.push(
      await page.evaluate(() => {
        const el = document.activeElement
        if (!el || el === document.body) return '(body)'
        return el.tagName === 'INPUT' ? `input#${el.id}` : `${el.tagName.toLowerCase()} "${(el.getAttribute('aria-label') || el.textContent || '').trim()}"`
      })
    )
  }
  report.push({ page: label, tabOrder: seq })
}

const browser = await chromium.launch()
for (const cfg of CONFIGS) {
  const ctx = await browser.newContext({ ...cfg.opts, colorScheme: 'light' })
  await ctx.route('**/*', (route) => {
    const url = route.request().url()
    if (url.startsWith(BASE)) return route.continue()
    blocked.push(url)
    return route.abort()
  })
  const page = await ctx.newPage()
  const shot = (n) => page.screenshot({ path: `${outDir}/${cfg.name}-${n}.png`, fullPage: true })

  // 1. Login with the "Forgot password?" link.
  await page.goto(`${BASE}/login`)
  await page.getByRole('link', { name: 'Forgot password?' }).waitFor()
  await page.getByLabel('Email').fill('adam@example.com')
  await measure(page, `${cfg.name} login`)
  await shot('1-login-with-link')
  if (cfg.name === 'desktop-1440') await tabOrder(page, `${cfg.name} login`, 8)

  // 2. Step 1 via the link (carries the email).
  await page.getByRole('link', { name: 'Forgot password?' }).click()
  await page.getByRole('heading', { name: 'Reset your password' }).waitFor()
  await measure(page, `${cfg.name} reset step 1`)
  await shot('2-reset-step1')
  if (cfg.name === 'desktop-1440') await tabOrder(page, `${cfg.name} reset step 1`, 6)

  // 3. Step 2 via "Already have a code?" (no resetPassword call), then client-side field errors.
  await page.getByRole('button', { name: 'Already have a code?' }).click()
  await page.getByRole('heading', { name: 'Check your email' }).waitFor()
  await measure(page, `${cfg.name} reset step 2`)
  await shot('3a-reset-step2')
  if (cfg.name === 'desktop-1440') await tabOrder(page, `${cfg.name} reset step 2`, 10)
  await page.getByLabel('New password', { exact: true }).fill('abcdefg1')
  await page.getByLabel('Confirm new password').fill('abcdefg1')
  await page.getByRole('button', { name: 'Reset password' }).click()
  await page.locator('#reset-code-error').waitFor()
  await measure(page, `${cfg.name} reset step 2 (errors)`)
  await shot('3b-reset-step2-field-errors')
  // and a mismatch with an otherwise valid password
  await page.getByLabel('Code').fill('12 34 56')
  await page.getByLabel('New password', { exact: true }).fill('Abcdefg1')
  await page.getByLabel('Confirm new password').fill('Abcdefg2')
  await page.getByRole('button', { name: 'Reset password' }).click()
  await page.locator('#reset-confirm-error').waitFor()
  await shot('3c-reset-step2-mismatch')

  // Reload keeps step 2; Back returns to step 1.
  await page.reload()
  await page.getByRole('heading', { name: 'Check your email' }).waitFor()
  report.push({ page: `${cfg.name} reload on step 2`, stillStep2: true })
  await page.goBack()
  await page.getByRole('heading', { name: 'Reset your password' }).waitFor()
  report.push({ page: `${cfg.name} back from step 2`, backToStep1: true })

  // 4. Login with the success notice (the state the reset page sets on success).
  await page.goto(`${BASE}/login`)
  await page.evaluate(() =>
    window.history.replaceState({ usr: { reset: true, email: 'adam@example.com' }, key: 'jin181', idx: 0 }, '', '/login')
  )
  await page.reload()
  await page.getByText('Password updated.').waitFor()
  const focused = await page.evaluate(() => document.activeElement?.id)
  const stateAfter = await page.evaluate(() => window.history.state?.usr ?? null)
  report.push({ page: `${cfg.name} login after reset`, focused, historyStateAfter: stateAfter })
  await measure(page, `${cfg.name} login (success notice)`)
  await shot('4-login-success-notice')

  // 5. Signup (regression).
  await page.goto(`${BASE}/signup`)
  await page.getByRole('heading', { name: 'Create your account' }).waitFor()
  await measure(page, `${cfg.name} signup`)
  await shot('5-signup')

  await ctx.close()
}
await browser.close()

fs.writeFileSync(`${outDir}/touch-report.json`, JSON.stringify({ blocked, report }, null, 2))
const lines = ['| Page | Element | Height (px) | Width (px) | ≥ 44 |', '|---|---|---|---|---|']
for (const r of report) if (r.height !== undefined) lines.push(`| ${r.page} | ${r.name.replace(/\|/g, '\\|')} | ${r.height} | ${r.width} | ${r.ok ? 'yes' : '**NO**'} |`)
lines.push('', '### Behaviour checks', '')
for (const r of report) if (r.height === undefined) lines.push(`- ${r.page}: \`${JSON.stringify(Object.fromEntries(Object.entries(r).filter(([k]) => k !== 'page')))}\``)
lines.push('', `Blocked external requests: ${blocked.length ? blocked.join(', ') : 'none'}`)
fs.writeFileSync(`${outDir}/touch-report.md`, lines.join('\n') + '\n')
const bad = report.filter((r) => r.height !== undefined && !r.ok)
console.log(`measured ${report.filter((r) => r.height !== undefined).length}, under 44: ${bad.length}`)
for (const b of bad) console.log('  UNDER', b.page, b.name, b.height)
console.log('blocked', blocked.length, blocked.slice(0, 5))
