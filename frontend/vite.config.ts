import fs from 'node:fs'
import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

/** Fills %PRODUCT_NAME% in index.html from src/lib/brand.ts, so the name lives in one place. */
function productName(): Plugin {
  return {
    name: 'product-name',
    transformIndexHtml(html) {
      const source = fs.readFileSync(path.resolve(__dirname, 'src/lib/brand.ts'), 'utf8')
      const name = /export const PRODUCT_NAME = '([^']+)'/.exec(source)?.[1]
      if (!name) throw new Error('src/lib/brand.ts must export PRODUCT_NAME as a plain string literal')
      return html.replaceAll('%PRODUCT_NAME%', name)
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss(), productName()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    fs: {
      allow: [path.resolve(__dirname, '..')],
    },
    proxy: {
      // FastAPI backend (MS) during development; same-origin /api in production.
      '/api': 'http://localhost:8000',
    },
  },
})
