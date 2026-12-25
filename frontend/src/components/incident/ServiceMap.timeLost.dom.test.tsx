// The time lost on the way into a service, on the map: only from a stored item, never made up.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import { ServiceMap } from '@/components/incident/ServiceMap'
import * as api from '@/lib/api'
import { shortMs } from '@/lib/timeLost'
import type { EvidenceItem, IncidentTopology } from '@/types/api'

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof api>()),
  getTopology: vi.fn(),
  listEvidence: vi.fn(),
}))

const topology: IncidentTopology = {
  nodes: [
    { service: 'order', anomaly: 'none', role: 'symptom' },
    { service: 'payment', anomaly: 'none', role: 'origin' },
  ],
  edges: [{ from: 'order', to: 'payment', error_rate: null, p95: null }],
} as IncidentTopology

const item = (data: unknown, text = 'order calls payment: median time lost between caller and service per call'): EvidenceItem => ({
  id: 'E-M-009',
  investigation_id: 'run-1',
  type: 'metric',
  service: 'payment',
  ts_start: null,
  ts_end: null,
  summary: { text, data },
  query: '',
  source_url: null,
})

const good = { callers: ['order'], baseline: { median: 1.84 }, window: { median: 213.6 } }

async function draw(items: EvidenceItem[], evidenceOf: string | undefined = 'run-1') {
  vi.mocked(api.listEvidence).mockResolvedValue(items)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <ServiceMap incidentId="INC-1" selectedService={null} onSelectService={() => {}} evidenceOf={evidenceOf} />
    </QueryClientProvider>,
  )
  await screen.findByRole('group', { name: /Service map/ })
}

beforeEach(() => {
  vi.mocked(api.getTopology).mockResolvedValue(topology)
  vi.mocked(api.listEvidence).mockReset()
})

it('shows the time lost before and during, in the drawing, its name and a line of text', async () => {
  await draw([item(good)])
  expect(await screen.findByText('1.8 → 214 ms')).toBeTruthy()
  expect(screen.getByRole('group', { name: /order to payment, 1\.8 ms before and 214 ms during/ })).toBeTruthy()
  expect(screen.getByText(/median time lost per call/i)).toBeTruthy()
})

it.each([
  ['no item', []],
  ['another metric', [item(good, 'payment p95 latency (ms)')]],
  ['an item without medians', [item({ ...good, window: { mean: 9 } })]],
  ['an item without data', [item(undefined)]],
])('draws nothing for %s', async (_name, items) => {
  await draw(items)
  await vi.waitFor(() => expect(api.listEvidence).toHaveBeenCalled())
  await act(() => new Promise((done) => setTimeout(done, 20)))
  expect(document.querySelector('[data-time-lost]')).toBeNull()
  expect(screen.queryByText(/time lost/i)).toBeNull()
})

it('asks for no evidence while there is no run to show', async () => {
  await draw([item(good)], '')
  expect(api.listEvidence).not.toHaveBeenCalled()
  expect(document.querySelector('[data-time-lost]')).toBeNull()
})

it('writes milliseconds shortly', () => {
  expect([1.84, 9.96, 213.6, -3, -0.01].map(shortMs)).toEqual(['1.8', '10', '214', '−3.0', '0.0'])
})
