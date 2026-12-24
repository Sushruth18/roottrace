// A link to a part of the landing page (/#results) opens at that part. The page is drawn after the browser has
// looked for the target, so the page goes there itself, once: coming Back later keeps the reader's place.
// On its own because "once" is per page load, so per test file.
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { LandingPage } from '@/pages/LandingPage'

afterEach(() => {
  window.location.hash = ''
  vi.restoreAllMocks()
})

it('opens at the part the address names, on the first open only', () => {
  const scrolledTo = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(() => {})
  window.location.hash = '#results'
  const open = () => render(<MemoryRouter><LandingPage /></MemoryRouter>)

  const first = open()
  expect(scrolledTo.mock.contexts).toEqual([document.getElementById('results')])
  first.unmount()

  open()
  expect(scrolledTo).toHaveBeenCalledTimes(1)
})
