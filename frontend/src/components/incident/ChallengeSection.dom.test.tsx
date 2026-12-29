// "Challenge this answer" (DESIGN.md): two suspects, the signs each would leave, and every state in words.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ChallengeTab } from '@/components/incident/ChallengeTab'
import { DiagnosisTab } from '@/components/incident/DiagnosisTab'
import * as api from '@/lib/api'
import { createDrafts, DraftsContext } from '@/lib/drafts'
import { EMPTY_RUN } from '@/lib/investigationRun'
import { s7IncidentSummary, s7Investigation } from '@/mocks/s7'
import type { Challenge, ChallengeSign, EvidenceId, FaultCategory, Investigation, Service, SignState } from '@/types/api'

vi.mock('@/lib/api', async (original) => ({ ...(await original<typeof api>()), getChallenge: vi.fn() }))
const getChallenge = vi.mocked(api.getChallenge)

const sign = (state: SignState, text: string, ids: EvidenceId[] = []): ChallengeSign => ({
  key: `${state}-${text}`,
  text,
  why: `why ${text}`,
  state,
  detail: `detail of ${text}`,
  evidence_ids: ids,
})

function result(service: Service, category: FaultCategory, over: Partial<Challenge> = {}): Challenge {
  return {
    investigation_id: s7Investigation.id,
    answer: {
      hypothesis_id: s7Investigation.hypotheses[0].id,
      status: 'evidence_verified',
      service: 'payment',
      category: 'deployment_regression',
      signs: [sign('found', 'a rollout before the errors', ['E-C-002', 'E-V-001'])],
      found: 1,
      not_seen: 0,
      speaks_against: 0,
      no_data: 0,
    },
    challenger: {
      service,
      category,
      signs: [
        sign('not_seen', 'a restart'),
        sign('speaks_against', 'steady memory', ['E-M-004']),
        sign('no_data', 'node pressure'),
      ],
      found: 0,
      not_seen: 1,
      speaks_against: 1,
      no_data: 1,
    },
    comparison: { outcome: 'answer_better', text: `Compared with ${service}.` },
    ...over,
  }
}

const onSelectEvidence = vi.fn()

type Props = Partial<Parameters<typeof ChallengeTab>[0]>

function tree(props: Props) {
  return (
    <ChallengeTab
      investigation={s7Investigation}
      run={EMPTY_RUN}
      onRetryLoad={() => {}}
      onSelectEvidence={onSelectEvidence}
      onSelectEarlierEvidence={onSelectEvidence}
      {...props}
    />
  )
}

function providers() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const drafts = createDrafts()
  return (node: React.ReactNode) => (
    <QueryClientProvider client={client}>
      <DraftsContext value={drafts}>{node}</DraftsContext>
    </QueryClientProvider>
  )
}

function mount(props: Props = {}) {
  const wrap = providers()
  const view = render(wrap(tree(props)))
  return {
    show: (next: Props) => view.rerender(wrap(tree(next))),
    leaveTab: () => view.rerender(wrap(null)),
  }
}

/** The Diagnosis tab's button, which only asks for the tab. */
function mountDiagnosis(investigation: Investigation, onOpenChallenge = () => {}) {
  const wrap = providers()
  const node = (shown: Investigation) =>
    wrap(
      <DiagnosisTab
        incident={s7IncidentSummary}
        investigation={shown}
        selectedService={null}
        onSelectService={() => {}}
        onClearServiceFilter={() => {}}
        onSelectEvidence={onSelectEvidence}
        onOpenActions={() => {}}
        onOpenChallenge={onOpenChallenge}
      />,
    )
  const view = render(node(investigation))
  return { show: (next: Investigation) => view.rerender(node(next)) }
}

const user = userEvent.setup()
/** By keyboard only: open the list, type the option's name, take it. */
async function pick(label: string, option: string) {
  screen.getByRole('combobox', { name: label }).focus()
  await user.keyboard('{Enter}')
  await user.keyboard(option)
  await user.keyboard('{Enter}')
}
const section = () => screen.getByRole('region', { name: "Challenge the AI's answer" })
const column = (name: string) => screen.findByRole('region', { name })

beforeEach(() => {
  getChallenge.mockReset()
  onSelectEvidence.mockReset()
  getChallenge.mockImplementation(async (_id, service, category) => result(service, category))
})

describe('challenging the answer', () => {
  it('is opened by the Diagnosis button, which shows no panel of its own', async () => {
    const onOpenChallenge = vi.fn()
    mountDiagnosis(s7Investigation, onOpenChallenge)
    await user.click(screen.getByRole('button', { name: 'Challenge this answer' }))
    expect(onOpenChallenge).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('region', { name: "Challenge the AI's answer" })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Close' })).toBeNull()
  })

  it('says under the heading that fixed rules worked it out, not AI', () => {
    mount()
    const heading = within(section()).getByRole('heading', { level: 2 })
    expect(heading.nextElementSibling?.textContent).toBe(
      "Worked out locally by fixed rules from this incident's stored evidence. No AI is used here.",
    )
    expect(getChallenge).not.toHaveBeenCalled()
  })

  it('shows both suspects side by side, every state in words, by keyboard alone', async () => {
    mount()
    await pick('Suspected service', 'order')
    expect(getChallenge).not.toHaveBeenCalled()
    await pick('Suspected cause', 'memory')
    const ai = await column("If the AI's answer were true")
    const mine = await column('If your suspect were true')
    expect(getChallenge).toHaveBeenCalledWith('INV-0001', 'order', 'memory_exhaustion')
    expect(within(ai).getByText('payment')).toBeTruthy()
    expect(within(ai).getByText('Found')).toBeTruthy()
    for (const words of ['Not seen', 'Speaks against', 'No data', 'detail of a restart']) {
      expect(within(mine).getByText(words)).toBeTruthy()
    }
    // A matched sign is not a verified one, and never says so.
    expect(section().textContent).not.toMatch(/verified|proved|proven/i)
    expect(section().innerHTML).not.toContain('healthy')
  })

  it('groups the reasons in a fixed order and hides empty groups', async () => {
    getChallenge.mockImplementation(async (_id, service, category) => {
      const out = result(service, category)
      out.challenger.signs = [
        sign('no_data', 'd'),
        sign('not_seen', 'c'),
        sign('speaks_against', 'b'),
        sign('found', 'a'),
      ]
      return out
    })
    mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    const mine = await column('If your suspect were true')
    const headings = (el: HTMLElement) => within(el).getAllByRole('heading', { level: 4 }).map((h) => h.textContent)
    expect(headings(mine)).toEqual(['Found', 'Speaks against', 'Not seen', 'No data'])
    expect(headings(await column("If the AI's answer were true"))).toEqual(['Found'])
    expect(within(mine).getByText('Why we would expect it: why a')).toBeTruthy()
  })

  it.each([
    [2, 1, 0, 4, '2 of 3 checkable signs found (67%)'],
    [1, 0, 0, 0, '1 of 1 checkable sign found (100%)'],
    [0, 1, 1, 1, '0 of 2 checkable signs found (0%)'],
  ])('counts %i found, %i not seen, %i against, %i no data', async (found, not_seen, speaks_against, no_data, words) => {
    getChallenge.mockImplementation(async (_id, service, category) => {
      const out = result(service, category)
      Object.assign(out.challenger, { found, not_seen, speaks_against, no_data })
      return out
    })
    mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    const mine = await column('If your suspect were true')
    expect(mine.textContent).toContain(words)
    expect(within(mine).getByText('A share of signs, not a probability or a confidence score.')).toBeTruthy()
  })

  it('shows no percentage when no sign could be checked', async () => {
    getChallenge.mockImplementation(async (_id, service, category) => {
      const out = result(service, category)
      Object.assign(out.challenger, { signs: [sign('no_data', 'x')], found: 0, not_seen: 0, speaks_against: 0, no_data: 1 })
      return out
    })
    mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    const mine = await column('If your suspect were true')
    expect(within(mine).getByText('No sign could be checked')).toBeTruthy()
    expect(mine.textContent).not.toContain('%')
  })

  it('says the comparison in a live region, as the backend wrote it', async () => {
    mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    await column('If your suspect were true')
    expect(within(section()).getByRole('status').textContent).toBe('Compared with order.')
  })

  it('says so when both do equally well', async () => {
    getChallenge.mockImplementation(async (_id, service, category) =>
      result(service, category, { comparison: { outcome: 'equal', text: 'Both suspects fit the evidence equally well. Same counts.' } }),
    )
    mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    const verdict = await screen.findByText('Both suspects fit the evidence equally well.')
    expect(within(section()).getByRole('status').contains(verdict)).toBe(true)
    expect(within(section()).getByRole('status').textContent).toBe(
      'Both suspects fit the evidence equally well. Same counts.',
    )
  })

  it('opens the evidence drawer from a chip', async () => {
    mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    const ai = await column("If the AI's answer were true")
    await user.click(within(ai).getByRole('button', { name: 'E-C-002' }))
    expect(onSelectEvidence).toHaveBeenCalledWith('E-C-002', undefined, expect.any(HTMLElement))
  })
})

describe('the picker', () => {
  it('has no "unknown" and does not offer the AI\'s own answer', async () => {
    mount()
    await pick('Suspected service', 'payment')
    screen.getByRole('combobox', { name: 'Suspected cause' }).focus()
    await user.keyboard('{Enter}')
    expect(screen.queryByRole('option', { name: 'unknown' })).toBeNull()
    const own = screen.getByRole('option', { name: "deployment regression (the AI's answer)" })
    expect(own.getAttribute('aria-disabled')).toBe('true')
    expect(screen.getByRole('option', { name: 'config error' }).getAttribute('aria-disabled')).toBeNull()
  })

  it('needs no service for "no clear fault", and says why', async () => {
    mount()
    await pick('Suspected cause', 'no clear')
    expect(await column('If your suspect were true')).toBeTruthy()
    expect(getChallenge).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('combobox', { name: 'Suspected service' })).toHaveProperty('disabled', true)
    expect(screen.getByText('With no clear fault, the service does not matter.')).toBeTruthy()
    expect(within(await column('If your suspect were true')).getByText('No clear fault')).toBeTruthy()
  })
})

describe('results that are late, wrong or old', () => {
  it('never shows one pick\'s result under another', async () => {
    const waiting: Record<string, (value: Challenge) => void> = {}
    getChallenge.mockImplementation((_id, service) => new Promise((resolve) => (waiting[service] = resolve)))
    mount()
    await pick('Suspected cause', 'memory')
    await pick('Suspected service', 'order')
    await pick('Suspected service', 'catalog')
    await act(async () => waiting.order(result('order', 'memory_exhaustion')))
    expect(screen.queryByRole('region', { name: 'If your suspect were true' })).toBeNull()
    expect(screen.getByText('Checking the stored evidence…')).toBeTruthy()
    await act(async () => waiting.catalog(result('catalog', 'memory_exhaustion')))
    expect(within(await column('If your suspect were true')).getByText('catalog')).toBeTruthy()
  })

  it('says what went wrong and tries again', async () => {
    getChallenge.mockRejectedValueOnce(new api.ApiError(500, 'The database is away'))
    mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    expect((await screen.findByRole('alert')).textContent).toBe('The database is away')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await column('If your suspect were true')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('starts empty for a new investigation', async () => {
    const { show } = mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    await column('If your suspect were true')
    const next: Investigation = {
      ...s7Investigation,
      id: 'INV-0002',
      hypotheses: s7Investigation.hypotheses.map((h) => ({ ...h, id: `${h.id}-b` })),
    }
    show({ investigation: next })
    expect(screen.queryByRole('region', { name: 'If your suspect were true' })).toBeNull()
    expect(screen.getByRole('combobox', { name: 'Suspected service' }).textContent).toBe('Select service')
  })

  it('keeps the pick while another tab is open', async () => {
    const { show, leaveTab } = mount()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    await column('If your suspect were true')
    leaveTab()
    show({})
    expect(await column('If your suspect were true')).toBeTruthy()
    expect(getChallenge).toHaveBeenCalledTimes(1)
  })
})

describe('runs without an answer, running ones and earlier ones', () => {
  const answerless: Investigation = { ...s7Investigation, status: 'degraded', degraded: true, hypotheses: [], model: null }

  it('checks one suspect alone when the AI gave no answer', async () => {
    getChallenge.mockImplementation(async (_id, service, category) =>
      result(service, category, {
        answer: null,
        comparison: { outcome: 'cannot_compare', text: 'There is no AI answer to compare with.' },
      }),
    )
    mount({ investigation: answerless })
    await pick('Suspected service', 'payment')
    await pick('Suspected cause', 'deployment')
    expect(await column('If your suspect were true')).toBeTruthy()
    expect(screen.queryByRole('region', { name: "If the AI's answer were true" })).toBeNull()
    expect(screen.getByText('There is no AI answer to compare with.')).toBeTruthy()
  })

  it('has no button while the investigation runs, or with nothing to check', () => {
    const { show } = mountDiagnosis({ ...answerless, status: 'gemini' })
    expect(screen.queryByRole('button', { name: /Challenge this answer|Check a suspect/ })).toBeNull()
    show({ ...answerless, status: 'failed', evidence_ids: [] })
    expect(screen.queryByRole('button', { name: /Challenge this answer|Check a suspect/ })).toBeNull()
  })

  it.each([
    ['is still running', { investigation: { ...answerless, status: 'gemini' as const } }],
    ['left no answer and no stored evidence', { investigation: { ...answerless, status: 'failed' as const, evidence_ids: [] } }],
    ['has no investigation yet', { investigation: null }],
    ['could not be loaded', { investigation: null, loadFailed: true }],
  ])('says in one sentence why: the run %s', (words, props) => {
    mount(props)
    expect(section().textContent).toContain(words)
    expect(screen.queryByRole('combobox')).toBeNull()
  })

  it('challenges the earlier answer when that is the one shown, with its own evidence', async () => {
    const onSelectEarlierEvidence = vi.fn()
    mount({ investigation: { ...answerless, id: 'INV-0002' }, earlier: s7Investigation, onSelectEarlierEvidence })
    expect(within(section()).getByText(/^From the earlier run/)).toBeTruthy()
    await pick('Suspected service', 'order')
    await pick('Suspected cause', 'memory')
    const ai = await column("If the AI's answer were true")
    expect(getChallenge).toHaveBeenCalledWith('INV-0001', 'order', 'memory_exhaustion')
    await user.click(within(ai).getByRole('button', { name: 'E-C-002' }))
    await waitFor(() => expect(onSelectEarlierEvidence).toHaveBeenCalled())
    expect(onSelectEvidence).not.toHaveBeenCalled()
  })
})
