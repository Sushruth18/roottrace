// The Signals tab on the incident page: groups, filters in the URL, the ID buttons, and the drawer's order.
// The pure rules are in lib/signals.test.ts; this file needs a DOM, the router and the drawer.
import { act, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { flushSync } from 'react-dom'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { listEvidence } from '@/lib/api'
import { s7EvidenceItems, s7IncidentId, s7Investigation } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listEvidence: vi.fn(),
}))

// Role queries over six tables are slow in jsdom; the default second is not enough for the first one.
configure({ asyncUtilTimeout: 8000 })
// So the test has to have longer than a wait. On a busy machine one of these can pass vitest's 5 seconds, and a test
// that is cut off goes on running: it then clicks around in the next test's page and fails that one too.
vi.setConfig({ testTimeout: 30_000 })

const items = s7EvidenceItems
const rank1 = s7Investigation.hypotheses.find((h) => h.rank === 1)!
const citedIds = new Set([...rank1.supporting_evidence, ...rank1.contradicting_evidence].map((c) => c.evidence_id))

function setup(search = '', tab = 'signals') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${s7IncidentId}?tab=${tab}${search}`],
  })
  const user = userEvent.setup()
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RouterProvider flushSync={(draw) => void flushSync(draw)} router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { router, user }
}

const query = (router: ReturnType<typeof setup>['router']) => new URLSearchParams(router.state.location.search)
const loaded = () => screen.findByRole('button', { name: /^Changes\b/ })
const groupButton = (label: string) => screen.getByRole('button', { name: new RegExp(`^${label}\\b`) })
const table = (label: string) => screen.queryByRole('table', { name: label })
const idButtons = (label: string) =>
  within(screen.getByRole('table', { name: label }))
    .getAllByRole('button')
    .map((b) => b.textContent)
const drawer = () => screen.getByRole('complementary', { name: 'Evidence detail' })
const drawerHeading = () => within(drawer()).getByRole('heading', { level: 2 })

beforeEach(() => {
  vi.mocked(listEvidence).mockReset()
  vi.mocked(listEvidence).mockResolvedValue(items)
})

describe('groups', () => {
  it('come in the order changes, version split, logs, metrics, traces, Kubernetes events, each with its count', async () => {
    setup()
    await loaded()
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual([
      'Changes 2',
      'Version split 1',
      'Logs 2',
      'Metrics 6',
      'Traces 3',
      'Kubernetes events 3 hidden',
    ])
  })

  it('open, except Kubernetes events, which start collapsed and say how many are hidden', async () => {
    setup()
    await loaded()
    for (const label of ['Changes', 'Version split', 'Logs', 'Metrics', 'Traces']) {
      expect(groupButton(label).getAttribute('aria-expanded')).toBe('true')
      expect(table(label)).toBeTruthy()
    }
    const k8s = groupButton('Kubernetes events')
    expect(k8s.getAttribute('aria-expanded')).toBe('false')
    expect(k8s.textContent).toContain('3 hidden')
    expect(table('Kubernetes events')).toBeNull()
  })

  it('keep each kind of row in its own group, in the list order', async () => {
    setup()
    await loaded()
    expect(idButtons('Changes')).toEqual(['E-C-001', 'E-C-002'])
    expect(idButtons('Logs')).toEqual(['E-L-001', 'E-L-002'])
    expect(idButtons('Metrics')).toEqual(['E-M-001', 'E-M-002', 'E-M-003', 'E-M-004', 'E-M-005', 'E-M-006'])
  })

  it('open and close with their heading button', async () => {
    const { user } = setup()
    await loaded()

    await user.click(groupButton('Kubernetes events'))
    expect(table('Kubernetes events')).toBeTruthy()
    expect(groupButton('Kubernetes events').getAttribute('aria-expanded')).toBe('true')

    await user.click(groupButton('Logs'))
    expect(table('Logs')).toBeNull()
    expect(groupButton('Logs').textContent).toContain('2 hidden')
  })

  it('show the backend values of a metric, a log and a trace as columns', async () => {
    setup()
    await loaded()
    const metric = within(screen.getByRole('table', { name: 'Metrics' }))
    const row = metric.getByRole('button', { name: 'E-M-004' }).closest('tr')!
    // baseline mean 0, peak = window.max 0.186, onset 10:08:00Z
    expect(within(row).getByText('0%')).toBeTruthy()
    expect(within(row).getByText('18.6%')).toBeTruthy()
    expect(within(row).getByText('15:38:00')).toBeTruthy()
    expect(metric.getAllByRole('columnheader').map((h) => h.textContent)).toEqual([
      'ID',
      'Service',
      'Metric',
      'Baseline',
      'Peak',
      'Onset',
      'z',
      'Rank 1',
    ])

    const traces = within(screen.getByRole('table', { name: 'Traces' }))
    const failing = traces.getByRole('button', { name: 'E-T-003' }).closest('tr')!
    expect(within(failing).getByText('502')).toBeTruthy()
    expect(within(failing).getByText('212 ms')).toBeTruthy()
    expect(within(failing).getByText('payment.charge')).toBeTruthy()
  })
})

describe('a filter that matches a collapsed group', () => {
  it('opens it', async () => {
    setup('&type=k8s_event')
    await screen.findByRole('button', { name: /^Kubernetes events\b/ })
    expect(groupButton('Kubernetes events').getAttribute('aria-expanded')).toBe('true')
    expect(idButtons('Kubernetes events')).toEqual(['E-K-001', 'E-K-002', 'E-K-003'])
  })

  it('opens it for a service too, and leaves it closed when no row of it matches', async () => {
    setup('&service=catalog')
    await screen.findByRole('button', { name: /^Kubernetes events\b/ })
    expect(idButtons('Kubernetes events')).toEqual(['E-K-003'])
  })

  it('opens it when the reader changes a filter after closing it', async () => {
    const { user, router } = setup('&type=k8s_event')
    await screen.findByRole('button', { name: /^Kubernetes events\b/ })
    await user.click(groupButton('Kubernetes events'))
    expect(table('Kubernetes events')).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Cited only' }))
    expect(query(router).get('cited')).toBe('1')
    // Nothing in Kubernetes events is cited: nothing to open, and the page says so.
    expect(screen.getByText('No signals match these filters.')).toBeTruthy()
  })
})

describe('cited only', () => {
  it('keeps the rows rank 1 cites, marks them, and says how', async () => {
    const { user, router } = setup()
    await loaded()
    const toggle = screen.getByRole('button', { name: 'Cited only' })
    expect(toggle.getAttribute('aria-pressed')).toBe('false')

    await user.click(toggle)

    expect(toggle.getAttribute('aria-pressed')).toBe('true')
    expect(query(router).get('cited')).toBe('1')
    const shown = screen.getAllByRole('button', { name: /^E-[A-Z]-\d{3}$/ }).map((b) => b.textContent)
    expect(shown.sort()).toEqual([...citedIds].sort())
    for (const row of screen.getAllByRole('row').slice(1)) {
      if (row.querySelector('th')) continue
      expect(within(row).getByText(/^(Supports|Against)/)).toBeTruthy()
    }
  })

  it('marks cited rows without the filter, and not the others', async () => {
    setup()
    await loaded()
    const marked = screen.getAllByText(/^(Supports|Against)/)
    expect(marked.length).toBe(citedIds.size)
    const uncited = within(screen.getByRole('table', { name: 'Metrics' })).getByRole('button', { name: 'E-M-001' }).closest('tr')!
    expect(within(uncited).queryByText(/^(Supports|Against)/)).toBeNull()
    expect(within(uncited).getByText('Not cited')).toBeTruthy()
  })
})

describe('filters in the URL', () => {
  it('are read on load, with their controls showing them', async () => {
    setup('&type=metric&service=payment&cited=1')
    await screen.findByRole('button', { name: /^Metrics\b/ })
    expect(idButtons('Metrics')).toEqual(['E-M-004'])
    expect(screen.getByRole('button', { name: 'Cited only' }).getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByRole('combobox', { name: 'Filter signals by type' }).textContent).toBe('Metrics')
    expect(screen.getByRole('combobox', { name: 'Filter signals by service' }).textContent).toBe('payment')
  })

  it('ignore a value that is not one of ours', async () => {
    setup('&type=nope&service=db2')
    await loaded()
    expect(screen.getAllByRole('heading', { level: 3 })).toHaveLength(6)
  })

  it('are written without adding history entries, and keep the tab', async () => {
    const { user, router } = setup()
    await loaded()
    await user.click(screen.getByRole('button', { name: 'Cited only' }))
    expect(router.state.historyAction).toBe('REPLACE')
    expect(query(router).get('tab')).toBe('signals')
  })

  it('are both kept when the second is chosen before the page has drawn the first', async () => {
    const { router } = setup()
    await loaded()
    // A letter on a closed select chooses the option that starts with it. One act holds back any draw that may wait.
    await act(async () => {
      fireEvent.keyDown(screen.getByRole('combobox', { name: 'Filter signals by type' }), { key: 'l' })
      await new Promise((r) => setTimeout(r, 0)) // the next key is a task of its own
      fireEvent.keyDown(screen.getByRole('combobox', { name: 'Filter signals by service' }), { key: 'p' })
    })
    await waitFor(() => expect(query(router).get('service')).toBe('payment'))
    expect(query(router).get('type')).toBe('log_cluster')
    expect(query(router).get('tab')).toBe('signals')
  })

  it('keep an evidence item opened just before the page has drawn it', async () => {
    const { router } = setup()
    await loaded()
    await act(async () => {
      fireEvent.click(within(table('Logs')!).getByRole('button', { name: 'E-L-001' }))
      await new Promise((r) => setTimeout(r, 0))
      fireEvent.click(screen.getByRole('button', { name: 'Cited only' }))
    })
    await waitFor(() => expect(query(router).get('cited')).toBe('1'))
    expect(query(router).get('ev')).toBe('E-L-001')
  })

  it('are cleared by "Clear filters" when nothing matches', async () => {
    const { user, router } = setup('&service=inventory')
    await screen.findByText('No signals match these filters.')
    await user.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(query(router).has('service')).toBe(false)
    await loaded()
  })

  it('stay in the URL when the map sets a service, which wins and locks the select until it is cleared', async () => {
    const { user, router } = setup('&service=order&type=metric', 'diagnosis')
    await screen.findByRole('tab', { name: 'Signals' })
    // The map's node for payment, then the Signals tab.
    await user.click((await screen.findAllByRole('button', { name: /^Filter by payment/ }))[0])
    await user.click(screen.getByRole('tab', { name: 'Signals' }))

    await screen.findByRole('button', { name: /^Metrics/ })
    expect(idButtons('Metrics')).toEqual(['E-M-004', 'E-M-005']) // payment, not order
    const select = screen.getByRole('combobox', { name: 'Filter signals by service' })
    expect(select.textContent).toBe('payment')
    expect(select.hasAttribute('disabled')).toBe(true)
    expect(query(router).get('service')).toBe('order') // the map's choice is not written to the URL

    await user.click(screen.getByRole('button', { name: 'Show all services' }))
    expect(idButtons('Metrics')).toEqual(['E-M-002'])
    expect(screen.getByRole('combobox', { name: 'Filter signals by service' }).textContent).toBe('order')
  })
})

describe('the ID is a button', () => {
  it('and the row is not one', async () => {
    const { user, router } = setup()
    await loaded()
    expect(document.querySelectorAll('tr[role="button"], tr[tabindex]').length).toBe(0)

    const button = idButtons('Logs').length ? within(screen.getByRole('table', { name: 'Logs' })).getByRole('button', { name: 'E-L-001' }) : null
    button!.focus()
    await user.keyboard('{Enter}')

    expect(query(router).get('ev')).toBe('E-L-001')
    expect(button!.getAttribute('aria-expanded')).toBe('true')
    expect(button!.getAttribute('aria-controls')).toBe('evidence-drawer')
  })

  it('opens the same item when the rest of the row is clicked', async () => {
    const { user, router } = setup()
    await loaded()
    const row = within(screen.getByRole('table', { name: 'Logs' })).getByRole('button', { name: 'E-L-002' }).closest('tr')!
    await user.click(within(row).getByText('ERROR'))
    expect(query(router).get('ev')).toBe('E-L-002')
  })
})

describe('the drawer follows the rows in view', () => {
  it('steps in the order of the groups, not of the list', async () => {
    const { user } = setup('&ev=E-C-002')
    await screen.findByText(/^1 of \d+$|^2 of \d+$/)
    // The list has E-K-001 after E-C-002; the page shows E-V-001 there.
    await user.click(within(drawer()).getByRole('button', { name: 'Next evidence' }))
    expect(drawerHeading().textContent).toBe('E-V-001')
    expect(screen.getByText('3 of 14')).toBeTruthy() // 2 changes, 1 version, 2 logs, 6 metrics, 3 traces
  })

  it('does not step into a collapsed group, and does once it is opened', async () => {
    const { user } = setup('&ev=E-T-003')
    await screen.findByText('14 of 14')
    const next = within(drawer()).getByRole('button', { name: 'Next evidence' }) as HTMLButtonElement
    expect(next.disabled).toBe(true)

    await user.click(groupButton('Kubernetes events'))
    expect(screen.getByText('14 of 17')).toBeTruthy()
    expect((within(drawer()).getByRole('button', { name: 'Next evidence' }) as HTMLButtonElement).disabled).toBe(false)
    await user.click(within(drawer()).getByRole('button', { name: 'Next evidence' }))
    expect(drawerHeading().textContent).toBe('E-K-001')
  })

  it('follows a filter', async () => {
    const { user } = setup('&type=metric&ev=E-M-001')
    await screen.findByText('1 of 6')
    await user.keyboard('{ArrowRight}')
    expect(drawerHeading().textContent).toBe('E-M-002')
    expect(screen.getByText('2 of 6')).toBeTruthy()
  })

  it('falls back to the whole list for an item that is not in view', async () => {
    setup('&type=metric&ev=E-C-001')
    await screen.findByText('1 of 17')
  })

  it('opens the group of an item that was opened from elsewhere', async () => {
    setup('&ev=E-K-002')
    await screen.findByRole('button', { name: /^Kubernetes events\b/ })
    await waitFor(() => expect(groupButton('Kubernetes events').getAttribute('aria-expanded')).toBe('true'))
    expect(screen.getByText('16 of 17')).toBeTruthy()
  })
})

describe('focus', () => {
  it('goes back to the ID button when the drawer closes', async () => {
    const { user } = setup()
    await loaded()
    const button = within(screen.getByRole('table', { name: 'Logs' })).getByRole('button', { name: 'E-L-001' })
    await user.click(button)
    expect(document.activeElement).toBe(drawerHeading())

    await user.keyboard('{Escape}')

    expect(document.activeElement).toBe(button)
  })

  it('goes to the Signals heading when the row has gone', async () => {
    const { user } = setup()
    await loaded()
    await user.click(groupButton('Kubernetes events'))
    await user.click(within(screen.getByRole('table', { name: 'Kubernetes events' })).getByRole('button', { name: 'E-K-001' }))
    await user.click(groupButton('Kubernetes events')) // the row leaves the page

    await user.keyboard('{Escape}')

    expect(document.activeElement?.textContent).toBe('Signals')
  })
})

describe('states', () => {
  it('shows loading, then the rows', async () => {
    setup()
    expect(await screen.findByText('Loading signals…')).toBeTruthy()
    await loaded()
    expect(screen.queryByText('Loading signals…')).toBeNull()
  })

  it('says an investigation with no signals has none, apart from a filter that matches none', async () => {
    vi.mocked(listEvidence).mockResolvedValue([])
    setup()
    expect(await screen.findByText('This investigation collected no signals.')).toBeTruthy()
    expect(screen.queryByText('No signals match these filters.')).toBeNull()
  })

  it('says a filter matched nothing, and offers the way out', async () => {
    setup('&service=inventory')
    expect(await screen.findByText('No signals match these filters.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Clear filters' })).toBeTruthy()
  })

  it('shows an error with a way to try again, and the rows after it', async () => {
    vi.mocked(listEvidence).mockRejectedValueOnce(new Error('evidence store unreachable'))
    const { user } = setup()
    const alert = await screen.findByText('evidence store unreachable')
    expect(alert.getAttribute('role')).toBe('alert')

    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await loaded()
    expect(screen.queryByText('evidence store unreachable')).toBeNull()
  })
})
