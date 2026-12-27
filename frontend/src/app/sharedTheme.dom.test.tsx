// One theme for the landing page and the app: saved under one key, chosen on either, used by both. Runs the real
// routes on the mocks.
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeAll, describe, expect, it } from 'vitest'

import { Providers } from '@/app/providers'
import { loadRoutesFor, routes } from '@/app/router'

beforeAll(async () => {
  for (const url of ['/', '/inbox']) await loadRoutesFor(url)
})
afterEach(() => localStorage.clear())

function open(url: string) {
  const router = createMemoryRouter(routes, { initialEntries: [url] })
  const view = render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  )
  return { ...view, router }
}
const classes = () => ['light', 'dark'].filter((c) => document.documentElement.classList.contains(c))

describe('the saved theme', () => {
  it.each(['/', '/inbox'])('is used on a first visit to %s', async (url) => {
    localStorage.setItem('roottrace-theme', 'dark')
    open(url)
    expect(await screen.findByRole('button', { name: 'Switch to light theme' })).toBeTruthy()
    expect(classes()).toEqual(['dark'])
    expect(document.documentElement.style.colorScheme).toBe('dark')
  })

  it.each([
    ['/', '/inbox'],
    ['/inbox', '/'],
  ])('chosen on %s holds on %s, through a new visit', async (first, second) => {
    const visit = open(first)
    expect(classes()).toEqual(['light'])
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to dark theme' }))
    expect(localStorage.getItem('roottrace-theme')).toBe('dark')
    visit.unmount()
    open(second)
    expect(await screen.findByRole('button', { name: 'Switch to light theme' })).toBeTruthy()
    expect(classes()).toEqual(['dark'])
  })

  it('follows the menu link from the landing page into the app', async () => {
    const { router } = open('/')
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to dark theme' }))
    fireEvent.click(screen.getByRole('link', { name: 'Inbox' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/inbox'))
    expect(await screen.findByRole('heading', { level: 1, name: 'Inbox' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Switch to light theme' })).toBeTruthy()
    expect(classes()).toEqual(['dark'])
  })
})
