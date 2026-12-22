import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// Testing Library only cleans up on its own when afterEach is a global, and vitest has no globals here.
afterEach(cleanup)

// jsdom has no layout, so the review bar's size observer has nothing to watch.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
}
