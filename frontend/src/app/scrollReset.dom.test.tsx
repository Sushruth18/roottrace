// A link to another page opens it at the top: the router keeps the window's scroll otherwise, so "See the full
// evaluation", near the end of the landing page, opened the Evaluation page part-way down.
import { act, render } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { RootLayout } from '@/app/RootLayout'
import { routes } from '@/app/router'

const scrollTo = vi.fn()
beforeEach(() => vi.stubGlobal('scrollTo', scrollTo))
afterEach(() => {
  vi.unstubAllGlobals()
  scrollTo.mockClear()
})

function open(url: string) {
  const router = createMemoryRouter([{ Component: RootLayout, children: [{ path: '*', element: <p>Page</p> }] }], {
    initialEntries: [url],
  })
  render(<RouterProvider router={router} />)
  return (to: string | number) => act(() => (typeof to === 'number' ? router.navigate(to) : router.navigate(to)))
}

it('every page is inside it', () => {
  expect(routes.map((r) => r.Component)).toEqual([RootLayout])
})

it('goes to the top when a link opens another page', async () => {
  const go = open('/')
  expect(scrollTo).not.toHaveBeenCalled() // the first page opens where the browser puts it
  await go('/evaluation')
  expect(scrollTo.mock.calls).toEqual([[0, 0]])
})

it('keeps the place on the same page: a tab, an evidence drawer or a part of the page', async () => {
  const go = open('/incidents/INC-0017')
  for (const to of ['?tab=signals', '?tab=signals&ev=E-C-001', '#down']) await go(to)
  expect(scrollTo).not.toHaveBeenCalled()
})

it('leaves Back and Forward to the browser, which restores the place, also when the page then changes', async () => {
  const go = open('/')
  await go('/evaluation')
  scrollTo.mockClear()
  await go(-1)
  await go(1)
  await go('?view=all') // a push again, on the page that Forward opened
  expect(scrollTo).not.toHaveBeenCalled()
})

it('a link to a part of another page is left to that page', async () => {
  const go = open('/inbox')
  await go('/#results')
  expect(scrollTo).not.toHaveBeenCalled()
})
