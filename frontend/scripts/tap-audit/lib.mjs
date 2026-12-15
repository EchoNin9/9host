// Shared helpers for the tap-audit scripts.
import { pathToFileURL } from "node:url"

/**
 * Playwright is not a dependency of the frontend (the harness isn't wired into CI). Resolution
 * order: $PLAYWRIGHT (path to playwright/index.mjs), an installed `playwright` package, then the
 * copy JIN-179 left in /tmp/jin179-pw.
 */
export async function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT, "playwright", "/tmp/jin179-pw/node_modules/playwright/index.mjs"].filter(Boolean)
  for (const t of tries) {
    try { return await import(t.startsWith("/") ? pathToFileURL(t).href : t) } catch { /* next */ }
  }
  throw new Error("Playwright not found. Set PLAYWRIGHT=/path/to/node_modules/playwright/index.mjs, or `npm i --no-save playwright@1.66.0 && npx playwright install chromium`.")
}
