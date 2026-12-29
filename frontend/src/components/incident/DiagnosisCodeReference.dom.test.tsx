import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'
import { demoRun, sampleCode } from '@/mocks/codefix'
import { DiagnosisCodeReference } from './DiagnosisCodeReference'
import * as api from '@/lib/api'
import type { CodeResponse } from '@/types/codefix'

afterEach(() => {
  vi.restoreAllMocks()
})
function setup(code: CodeResponse | null, corrected = false) {
  const read = vi.spyOn(api, 'getCode')
  if (code) read.mockResolvedValue(code)
  else read.mockRejectedValue(Error('Reader offline'))
  const client = new QueryClient()
  const lead = demoRun.hypotheses[0]
  render(
    <QueryClientProvider client={client}>
      <DiagnosisCodeReference
        id={demoRun.id}
        answer={corrected ? { ...lead, status: 'human_corrected', corrected_service: 'catalog' } : lead}
        onOpen={vi.fn()}
      />
    </QueryClientProvider>,
  )
  return client
}
it.each([null, 0, false, ''] as const)('shows confirmed source and preserves %s', async (value) => {
  setup({ ...sampleCode, trigger: { ...sampleCode.trigger!, value } })
  await screen.findByRole('button', { name: 'View Code Fix' })
  expect(document.body.textContent).toContain('inventory.py:35')
  expect(document.body.textContent).toContain(
    'discount_percent is ' + (value === null ? 'empty' : value === '' ? '""' : String(value)),
  )
})
it('keeps confirmed partial information without a trigger', async () => {
  setup({ ...sampleCode, status: 'partial', reason: 'No matching field', trigger: null })
  await screen.findByText(/No matching field/)
  expect(document.body.textContent).toContain('inventory.py:35')
  expect(document.body.textContent).not.toContain('discount_percent')
})
it('does not claim an unconfirmed location', async () => {
  setup({ ...sampleCode, location: { ...sampleCode.location!, line_confirmed: false } })
  await screen.findByText(/Related code, line not confirmed/)
  expect(document.body.textContent).not.toContain(':35')
})
it.each(['missing', 'unavailable', 'error', 'corrected'])('omits a misleading source when %s', async (kind) => {
  const client = setup(
    kind === 'error'
      ? null
      : kind === 'missing'
        ? { ...sampleCode, location: null }
        : kind === 'unavailable'
          ? { ...sampleCode, status: 'unavailable', reason: 'Not mapped' }
          : sampleCode,
    kind === 'corrected',
  )
  await waitFor(() => expect(client.isFetching()).toBe(0))
  expect(screen.queryByText(/Fails at|View Code Fix/)).toBeNull()
})
