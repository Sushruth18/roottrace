// The approve dialog opens with focus on its title, so a screen reader starts from "Approve rollback" and a
// keyboard user tabs on from the top, instead of landing in the diff box half-way down.
// The API module is mocked, so these tests send no request anywhere.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { listActions } from '@/lib/api'
import { s7IncidentId } from '@/mocks/s7'
import { makeAction } from '@/test/actionFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
}))

beforeEach(() => {
  vi.mocked(listActions).mockReset()
  vi.mocked(listActions).mockResolvedValue([makeAction()])
})

describe('the approve dialog', () => {
  it('puts first focus on its title, and Tab then moves on inside the dialog', async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })}>
        <ActionsTab incidentId={s7IncidentId} />
      </QueryClientProvider>,
    )
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    const dialog = await screen.findByRole('dialog')
    const title = within(dialog).getByRole('heading', { name: 'Approve rollback' })

    expect(document.activeElement).toBe(title)
    await user.tab()
    expect(dialog.contains(document.activeElement)).toBe(true)
    expect(document.activeElement).not.toBe(title)
  })
})
