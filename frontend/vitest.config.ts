import path from 'path'
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    // Shared site-style goldens (api/tests/fixtures/site_style/*.css) are compared byte-for-byte:
    // load them through the real pipeline so `?raw` returns the file instead of vitest's CSS stub.
    css: { include: [/api\/tests\/fixtures\/site_style\/.*\.css/] },
  },
})
