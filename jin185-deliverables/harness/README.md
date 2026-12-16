# JIN-185 F1 app harness

This is the JIN-179 app harness (`jin179-deliverables/jin179-app-evidence.zip`: `run.mjs`, `fixtures.mjs`), extended for JIN-185 F1.

## What changed from JIN-179

**`run.mjs`**
- **Environment overrides:**
  - `BASE`: the target origin. It defaults to `https://app.echo9.net`, and requests to its host are allowed through.
  - `WORK`: holds `css/` and `chrome-preview.json`, and receives the outputs. Default `/tmp/jin179-app`.
  - `OUT`: the screenshot directory.
  - `PW`: the Playwright entry point.
- Chromium still launches with `--no-sandbox`.
- **`TOKEN=superadmin`:** the id and access tokens carry `cognito:groups: ["superadmin"]`, and `GET /api/admin/tenants` answers 200 with two tenants. The default token has no groups, and the mock answers 403, as before.
- **`TENANT_NAME=<name>`:** overrides the tenant's display name, for the long-name switcher check.
- **New per-screen fields in `findings-<variant>.json`:**
  - `console403`: console errors mentioning 403 or Forbidden;
  - `adminTenantsRequests`: the number of `GET /api/admin/tenants` requests during that load;
  - `superadminEntry`: superadmin token only, dashboard at 1440. The harness opens the sidebar user menu and records whether "Platform admin" is visible;
  - `chartA11y`: Analytics only. Per chart: the `role=img` name, the `aria-describedby` text and whether it sits outside the image, the SVG `role`, and the number of tab stops.
- **New captures:**
  - dark mode for Site style and Analytics;
  - `dashboard-collapsed-1440`, with the sidebar in icon mode.

**`contrast.mjs`** (new)
- Measures the computed contrast of all six disabled `Button` variants, in light and dark, on `bg-background` and `bg-card`.
- It uses the real class strings from `frontend/src/lib/button-variants.ts`.

## Running it against a local build

Run these from the repo root.

1. Build with the harness's Cognito config and a mock API origin. The harness intercepts `execute-api` hosts.

   > **Note:** set `VITE_API_URL`. Without it the app sends no API requests at all, and a run would "pass" without testing anything.

   ```sh
   (cd frontend && VITE_API_URL=https://mock.execute-api.us-east-1.amazonaws.com \
     VITE_COGNITO_USER_POOL_ID=us-east-1_pv7tjI5Fl VITE_COGNITO_CLIENT_ID=3irqkpenutbh82giap472t876p \
     VITE_COGNITO_REGION=us-east-1 VITE_ENABLE_BLOCK_EDITOR=true \
     npx vite build --outDir /tmp/jin185-f1-dist --emptyOutDir)
   ```

2. Serve the build:

   ```sh
   (cd frontend && npx vite preview --outDir /tmp/jin185-f1-dist --port 4185 --strictPort --host 127.0.0.1)
   ```

3. Prepare the work directory. `css/` and `chrome-preview.json` come from the JIN-179 run directory (`/tmp/jin179-app`).

   ```sh
   mkdir -p /tmp/jin185-f1-work && cp -r /tmp/jin179-app/css /tmp/jin179-app/chrome-preview.json /tmp/jin185-f1-work/
   ```

4. Run the harness with each token, then the contrast check:

   ```sh
   cd jin185-deliverables/harness
   BASE=http://127.0.0.1:4185 WORK=/tmp/jin185-f1-work OUT=/tmp/jin185-f1-work/shots-default node run.mjs
   TOKEN=superadmin BASE=http://127.0.0.1:4185 WORK=/tmp/jin185-f1-work OUT=/tmp/jin185-f1-work/shots-superadmin node run.mjs
   cd ../.. && BASE=http://127.0.0.1:4185 node jin185-deliverables/harness/contrast.mjs
   ```

   If Playwright can't find its browsers, set `PLAYWRIGHT_BROWSERS_PATH`. On lin-home that's `/home/adam/.cache/ms-playwright`.

## Evidence (`evidence/`)

- **`findings-default.json`, `findings-superadmin.json`, `run-*.log`:** the full runs against the F1 branch build.
- **`control-develop/`:** the same harness against a `develop` (35b5d7b) build, for the dashboard, Sites, page editor and Analytics. It shows the old behaviour: one probe and one 403 console error per tenant load.
- **`contrast.md`:** the disabled-button contrast table.
- **`shots/`:**
  - Overview, Sites, Site style (the disabled Save and its hint) and Analytics, at 1440 and 390, light and dark;
  - the switcher with a long tenant name (light, dark, 390 with the nav open, collapsed);
  - the superadmin user menu.
