import fs from 'fs'
import path from 'path'
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

/**
 * Self-hosted editor fonts (ADR-0004 §2.2). Serves ../api/fonts/files under /fonts/{version}/ in
 * dev and copies them to dist/fonts/{version}/ on build, so no font binaries are duplicated in
 * the repo. The version comes from font-catalog.json (never hard-coded), and only files the
 * catalogue lists are served or copied.
 */
function selfHostedFonts(): Plugin {
  const catalog = JSON.parse(
    fs.readFileSync(path.resolve(__dirname, 'src/editor/font-catalog.json'), 'utf8'),
  ) as { version: string; fonts: { files: string[] }[] }
  const srcDir = path.resolve(__dirname, '../api/fonts/files')
  const files = new Set(catalog.fonts.flatMap((f) => f.files))
  const prefix = `/fonts/${catalog.version}/`
  let outDir = path.resolve(__dirname, 'dist')
  return {
    name: '9host-self-hosted-fonts',
    configResolved(config) {
      outDir = path.resolve(config.root, config.build.outDir)
    },
    configureServer(server) {
      server.middlewares.use(prefix, (req, res, next) => {
        const name = decodeURIComponent((req.url ?? '').split('?')[0].replace(/^\//, ''))
        if (!files.has(name)) return next()
        res.setHeader('Content-Type', 'font/woff2')
        fs.createReadStream(path.join(srcDir, name)).pipe(res)
      })
    },
    writeBundle() {
      const dest = path.join(outDir, 'fonts', catalog.version)
      fs.mkdirSync(dest, { recursive: true })
      for (const name of files) {
        const src = path.join(srcDir, name)
        if (!fs.existsSync(src)) throw new Error(`font file missing: ${src}`)
        fs.copyFileSync(src, path.join(dest, name))
      }
    },
  }
}

/**
 * JIN-561: content stores root-relative /media/{tenant}/{site}/{file} URLs, which the CloudFront
 * distributions serve. `vite dev` has no /media/, so set MEDIA_PROXY_TARGET (for example
 * https://stage.echo9.net) in .env.local to proxy it. Dev server only: not a VITE_ variable, so
 * it never reaches the bundle, and content never stores an absolute origin.
 */
function mediaProxy(mode: string) {
  const target = loadEnv(mode, __dirname, '').MEDIA_PROXY_TARGET
  return target ? { '/media': { target, changeOrigin: true } } : undefined
}

// https://vite.dev/config/
export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss(), selfHostedFonts()],
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  server: { proxy: mediaProxy(mode) },
}))
