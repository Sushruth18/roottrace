import path from 'node:path'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Component tests (src/**/*.test.tsx). The older src/**/*.test.mjs files use node:test; `npm test` runs both.
export default defineConfig({
  plugins: [react()],
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['./src/test/setup.ts'],
    // Tests run on the S7 mocks whatever .env.local says, on a computer clock that is neither IST nor UTC,
    // so a time shown in the computer's own zone fails them.
    env: { VITE_USE_MOCKS: 'true', TZ: 'America/Los_Angeles' },
  },
})
