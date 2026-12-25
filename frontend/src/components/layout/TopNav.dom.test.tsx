// The header sits on each page's own colour and keeps everything it had.
import { render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { expect, it } from 'vitest'

import { ThemeProvider } from '@/components/layout/ThemeProvider'
import { TopNav } from '@/components/layout/TopNav'
import { TooltipProvider } from '@/components/ui/tooltip'
import { s7IncidentId } from '@/mocks/s7'

function at(path: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ThemeProvider>
        <TooltipProvider>
          <MemoryRouter initialEntries={[path]}>
            <TopNav />
          </MemoryRouter>
        </TooltipProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  )
  return screen.getByRole('banner')
}

it.each([
  ['/inbox', 'sky', 'Inbox', false],
  ['/evaluation', 'sun', 'Evaluation', false],
  ['/audit', 'layer-3', 'Audit', false],
  ['/incidents/INC-9999', 'sky', null, false],
  ['/nowhere', 'sky', null, true],
])('%s is on the %s band', (path, tone, current, ground) => {
  const header = at(path)
  expect(header.getAttribute('data-band')).toBe(tone)
  // A page that is not rebuilt has no band below the header, so the ground line ends it.
  expect(header.hasAttribute('data-ground')).toBe(ground)
  const nav = within(header).getByRole('navigation', { name: 'Main' })
  expect(within(nav).getAllByRole('link').map((l) => l.textContent)).toEqual(['Inbox', 'Evaluation', 'Audit'])
  expect(within(nav).queryByRole('link', { current: 'page' })?.textContent ?? null).toBe(current)
  expect(within(header).getByRole('link', { name: 'Skip to main content' })).toBeTruthy()
  expect(within(header).getByRole('button', { name: /switch to dark theme/i })).toBeTruthy()
})

it('shows the model on an incident page', async () => {
  at(`/incidents/${s7IncidentId}`)
  expect(await screen.findByText(/^Gemini: /, undefined, { timeout: 5000 })).toBeTruthy()
})
