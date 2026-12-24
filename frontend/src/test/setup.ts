import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// Testing Library only cleans up on its own when afterEach is a global, and vitest has no globals here.
afterEach(cleanup)

// jsdom has no layout, so the header's size observer has nothing to watch.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
}

// jsdom does not lay out, so it has no scrollIntoView; tests that care replace it with a spy.
Element.prototype.scrollIntoView ??= function scrollIntoView() {}

// jsdom has no window.scrollTo and logs an error on each call; RootLayout calls it when a link opens a page.
window.scrollTo = () => {}
