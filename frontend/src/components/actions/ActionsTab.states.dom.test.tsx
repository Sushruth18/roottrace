// Where each action stands, as the Actions tab draws it: the one row of steps, and the band an ended action opens
// with. The mended shop is for a fix the backend verified, and for nothing else.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId, s7IncidentSummary, s7Investigation, s7InvestigationSummary, s7PackAlerts } from '@/mocks/s7'
import { APPROVAL, EXECUTED, makeAction, verification } from '@/test/actionFixtures'
import type { ActionRecord, IncidentDetail, Investigation } from '@/types/api'

const incidentDetail = (status: IncidentDetail['incident']['status']): IncidentDetail => ({
  incident: { ...s7IncidentSummary, status },
  alerts: s7PackAlerts.map((alert) => ({ ...alert, started_at: '2026-12-13T13:41:15Z' })),
  latest_investigation: s7InvestigationSummary,
})

const ended = (outcome: 'verified' | 'not_verified' | 'unknown'): Partial<ActionRecord> => ({
  ...EXECUTED,
  status: outcome === 'verified' ? 'verified' : 'verification_failed',
  verified_at: outcome === 'verified' ? '2026-12-13T13:51:15Z' : null,
  latest_approval: APPROVAL,
  verification: verification({
    outcome,
    finished_at: '2026-12-13T13:51:15Z',
    ...(outcome === 'not_verified' ? { reason: 'payment 5xx ratio 7.0% (needs < 1%)', next_step: 'Check the other hypotheses.' } : {}),
    ...(outcome === 'unknown' ? { reason: 'no series for gateway', next_step: 'Start the load generator.' } : {}),
  }),
})
const FAILED: Partial<ActionRecord> = {
  status: 'failed',
  latest_approval: APPROVAL,
  result: { outcome: 'refused', code: 'stale_approval', reason: 'payment is no longer at revision 28', replayed: false, duration_s: null },
}
const CHECKING: Partial<ActionRecord> = { ...EXECUTED, status: 'executed', latest_approval: APPROVAL, verification: verification() }

function setup(over: Partial<ActionRecord>, seed?: (client: QueryClient) => void) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const put = (next: Partial<ActionRecord>) => client.setQueryData(queryKeys.actions(s7IncidentId), [makeAction(next)])
  put(over)
  seed?.(client)
  const view = render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
  return { put, ...view }
}
const shops = (root: HTMLElement) => ({
  open: root.querySelectorAll('[data-shop="open"]').length,
  broken: root.querySelectorAll('[data-shop="broken"]').length,
})

function reduceMotion(reduce: boolean) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: reduce && query.includes('reduce'),
    addEventListener() {},
    removeEventListener() {},
  }))
}
afterEach(() => vi.unstubAllGlobals())

describe('the row of steps', () => {
  it.each<[string, Partial<ActionRecord>, string]>([
    ['proposed', { status: 'proposed', dry_run_diff: null }, 'Dry-run'],
    ['dry-run done', { status: 'dry_run_done' }, 'Approval'],
    ['approved', { status: 'approved', latest_approval: APPROVAL }, 'Approval'],
    ['running', { status: 'executing', latest_approval: APPROVAL }, 'Running'],
    ['checking', CHECKING, 'Checking'],
    ['verified', ended('verified'), 'Result'],
    ['not verified', ended('not_verified'), 'Result'],
    ['unknown', ended('unknown'), 'Result'],
    ['failed', FAILED, 'Running'],
    ['blocked', { status: 'blocked' }, 'Approval'],
    ['cancelled before a dry-run', { status: 'cancelled', dry_run_diff: null }, 'Dry-run'],
  ])('%s: marks one step, and shows its panel', (_name, over, label) => {
    const { container } = setup(over)
    const row = within(container.querySelector<HTMLElement>('.step-tracker')!)
    expect(row.getAllByRole('listitem')).toHaveLength(5)
    const here = container.querySelectorAll('[aria-current="step"]')
    expect(here).toHaveLength(1)
    expect(here[0].textContent).toMatch(new RegExp(`^${label}`))
    expect(screen.getByRole('heading', { level: 3, name: label })).toBeTruthy()
  })
})

describe('the finished band', () => {
  it('is the mended, open shop with what was done, when it was approved, and the caveat', () => {
    const { container } = setup(ended('verified'))
    const band = screen.getByRole('region', { name: 'Finished' })
    expect(band.getAttribute('data-mended')).toBe('true')
    expect(shops(container).open).toBe(1)
    expect(within(band).getByRole('heading', { level: 2 }).textContent).toMatch(/^The services recovered/)
    expect(band.textContent).toMatch(/Rolled back payment/)
    expect(band.textContent).toMatch(/Approved at 13 Dec 2026, 19:14:43 IST/)
    expect(band.textContent).toMatch(/shows recovery, not that the action is why/)
    expect(band.textContent).toMatch(/closes by itself/)
  })

  it('gives the time from the first alert on a live run, and leaves it out on a replay', () => {
    const seed = (mode: 'live' | 'bundle') => (client: QueryClient) => {
      client.setQueryData(queryKeys.incident(s7IncidentId), incidentDetail('diagnosed'))
      client.setQueryData(queryKeys.investigation(s7InvestigationSummary.id), { ...s7Investigation, mode } as Investigation)
    }
    const live = setup(ended('verified'), seed('live'))
    expect(live.container.textContent).toMatch(/10 min from the first alert to verified/)
    live.unmount()
    expect(setup(ended('verified'), seed('bundle')).container.textContent).not.toMatch(/from the first alert to verified/)
  })

  it('says the incident is closed once it is', () => {
    const { container } = setup(ended('verified'), (client) =>
      client.setQueryData(queryKeys.incident(s7IncidentId), incidentDetail('resolved')),
    )
    expect(container.textContent).toMatch(/The incident is closed\./)
    expect(container.textContent).not.toMatch(/closes by itself/)
  })

  it('mends the shop once when the result arrives while the page is open', async () => {
    reduceMotion(false)
    const { put } = setup(CHECKING)
    expect(screen.queryByRole('region', { name: 'Finished' })).toBeNull()
    act(() => put(ended('verified')))
    const band = await screen.findByRole('region', { name: 'Finished' })
    expect(band.getAttribute('data-mended')).toBe('false')
    await waitFor(() => expect(band.getAttribute('data-mended')).toBe('true'))
  })

  it('shows the end state at once with reduced motion', async () => {
    reduceMotion(true)
    const { put } = setup(CHECKING)
    act(() => put(ended('verified')))
    expect((await screen.findByRole('region', { name: 'Finished' })).getAttribute('data-mended')).toBe('true')
  })
})

describe('not verified, unknown and failed', () => {
  it.each<[string, Partial<ActionRecord>, string, RegExp, RegExp, number]>([
    ['not verified', ended('not_verified'), 'Not verified', /5xx ratio 7\.0%/, /Next step: Check the other hypotheses\./, 1],
    ['unknown', ended('unknown'), 'Unknown', /no series for gateway/, /Next step: Start the load generator\./, 0],
    ['failed', FAILED, 'Execution failed', /no longer at revision 28/, /Nothing was changed in the cluster\.Next step: choose Re-run investigation to get a new suggestion\./, 1],
    // The status alone is not enough: the check behind it has to say so too.
    ['verified without a check that says so', { ...ended('unknown'), status: 'verified' }, 'Unknown', /no series/, /Next step/, 0],
  ])('%s: the reason and next step, never the mended shop', (_name, over, title, reason, next, broken) => {
    const { container } = setup(over)
    const band = screen.getByRole('region', { name: 'Outcome' })
    expect(within(band).getByRole('heading', { level: 2, name: title })).toBeTruthy()
    expect(band.textContent).toMatch(reason)
    expect(band.textContent).toMatch(next)
    expect(shops(container)).toEqual({ open: 0, broken: broken * 2 })
    expect(container.querySelector('[data-mended]')).toBeNull()
    expect(container.querySelector('[class*="healthy"]')).toBeNull()
  })

  it('stays that way when the result arrives while the page is open', async () => {
    reduceMotion(false)
    for (const over of [ended('not_verified'), ended('unknown'), FAILED]) {
      const { put, container, unmount } = setup(CHECKING)
      act(() => put(over))
      await screen.findByRole('region', { name: 'Outcome' })
      expect(shops(container).open).toBe(0)
      unmount()
    }
  })
})
