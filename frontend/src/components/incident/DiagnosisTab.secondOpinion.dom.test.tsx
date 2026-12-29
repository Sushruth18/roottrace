// The second opinion (DESIGN.md): one line under the AI's answer, from the backend's rules, advice only.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ChallengeTab } from '@/components/incident/ChallengeTab'
import { DiagnosisTab } from '@/components/incident/DiagnosisTab'
import * as api from '@/lib/api'
import { createDrafts, DraftsContext } from '@/lib/drafts'
import { EMPTY_RUN } from '@/lib/investigationRun'
import { s7IncidentSummary, s7Investigation } from '@/mocks/s7'
import type { Investigation, SecondOpinion, SecondOpinionRival } from '@/types/api'

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof api>()),
  getSecondOpinion: vi.fn(),
  getChallenge: vi.fn(() => new Promise<never>(() => {})),
}))
const getSecondOpinion = vi.mocked(api.getSecondOpinion)

// The AI's answer in the mock is payment, deployment regression.
const rival = (over: Partial<SecondOpinionRival> = {}): SecondOpinionRival => ({
  service: 'order',
  category: 'network_latency',
  found: 3,
  total_signs: 4,
  text: 'Your suspect fits the evidence better.',
  ...over,
})
const opinion = (over: Partial<SecondOpinion>): SecondOpinion => ({
  investigation_id: s7Investigation.id,
  status: 'agrees',
  compared: 12,
  equal: 0,
  rivals: [rival()],
  ...over,
})

const noAnswer: Investigation = { ...s7Investigation, status: 'degraded', degraded: true, hypotheses: [] }

/** The Diagnosis tab, and the Challenge tab in its place once it is asked for. */
function Page({ investigation }: { investigation: Investigation }) {
  const [asked, setAsked] = useState(false)
  return asked ? (
    <ChallengeTab
      investigation={investigation}
      run={EMPTY_RUN}
      onRetryLoad={() => {}}
      onSelectEvidence={() => {}}
      onSelectEarlierEvidence={() => {}}
    />
  ) : (
    <DiagnosisTab
      incident={s7IncidentSummary}
      investigation={investigation}
      selectedService={null}
      onSelectService={() => {}}
      onClearServiceFilter={() => {}}
      onSelectEvidence={() => {}}
      onOpenActions={() => {}}
      onOpenChallenge={() => setAsked(true)}
    />
  )
}

function mount(investigation: Investigation = s7Investigation) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <DraftsContext value={createDrafts()}>
        <Page investigation={investigation} />
      </DraftsContext>
    </QueryClientProvider>,
  )
}

const line = () => screen.findByTestId('second-opinion')
const said = async () => (await line()).querySelector('p')?.textContent
const compareButtons = () => screen.queryAllByRole('button', { name: /^(Compare the two|See the signs)$/ })

beforeEach(() => {
  getSecondOpinion.mockReset()
})

describe('the second opinion', () => {
  it.each([
    [
      'disagrees about the service',
      opinion({ status: 'disagrees' }),
      'Our checklist disagrees: order, network latency fits the stored evidence better.',
    ],
    [
      'disagrees about the cause only',
      opinion({ status: 'disagrees', rivals: [rival({ service: 'payment', category: 'memory_exhaustion' })] }),
      'Our checklist agrees on payment, but memory exhaustion fits the stored evidence better.',
    ],
    [
      'disagrees with no clear fault',
      opinion({ status: 'disagrees', rivals: [rival({ service: null, category: 'no_clear_fault' })] }),
      'Our checklist disagrees: no clear fault fits the stored evidence better.',
    ],
    [
      'names another service first when rivals tie',
      opinion({
        status: 'disagrees',
        rivals: [rival({ service: 'payment', category: 'memory_exhaustion' }), rival()],
      }),
      'Our checklist disagrees: order, network latency fits the stored evidence better. 1 other suspect fits just as well as it.',
    ],
    ['agrees', opinion({}), 'Second opinion: none of the 12 suspects we could compare fits better.'],
    [
      'agrees with ties',
      opinion({ equal: 2 }),
      'Second opinion: none of the 12 suspects we could compare fits better. 2 fit equally well.',
    ],
    [
      'agrees with one rival',
      opinion({ compared: 1, equal: 1 }),
      'Second opinion: the 1 suspect we could compare does not fit better. 1 fits equally well.',
    ],
    [
      'cannot compare',
      opinion({ status: 'cannot_compare', compared: 0, rivals: [] }),
      'Second opinion: not enough evidence to compare.',
    ],
  ])('says so when it %s', async (_, given, text) => {
    getSecondOpinion.mockResolvedValue(given)
    mount()
    expect(await said()).toBe(text)
    expect(compareButtons()).toHaveLength(given.status === 'disagrees' ? 1 : 0)
    expect(screen.queryByText(/Your suspect fits/)).toBeNull()
  })

  it('does not say it agrees on a service when the AI blamed none', async () => {
    const [answer] = s7Investigation.hypotheses
    getSecondOpinion.mockResolvedValue(
      opinion({ status: 'disagrees', rivals: [rival({ service: 'payment', category: 'config_error' })] }),
    )
    // "No clear fault" still carries a service in the answer: it means nothing.
    mount({ ...s7Investigation, hypotheses: [{ ...answer, fault_category: 'no_clear_fault' }] })
    expect(await said()).toBe('Our checklist disagrees: payment, config error fits the stored evidence better.')
  })

  it('points to a suspect when Gemini gave no answer', async () => {
    getSecondOpinion.mockResolvedValue(opinion({ status: 'no_ai_answer', compared: 0 }))
    mount(noAnswer)
    expect(await said()).toBe(
      'Gemini gave no answer. Our checklist points to order, network latency. Check it before you act.',
    )
    expect(screen.getByRole('button', { name: 'See the signs' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Compare the two' })).toBeNull()
  })

  it('says when it could not single one out', async () => {
    getSecondOpinion.mockResolvedValue(opinion({ status: 'no_ai_answer', compared: 0, rivals: [] }))
    mount(noAnswer)
    expect(await said()).toBe('Gemini gave no answer, and our checklist could not single out a suspect.')
    expect(compareButtons()).toHaveLength(0)
  })

  it('shows the answer before the reply, and keeps it when the request fails', async () => {
    let fail: (error: Error) => void = () => {}
    getSecondOpinion.mockReturnValue(new Promise((_, reject) => (fail = reject)))
    mount()
    const answer = screen.getByRole('article', { name: 'Hypothesis 1' })
    expect(screen.queryByText(/Second opinion/)).toBeNull()
    fail(new Error('no reply'))
    await waitFor(async () => expect(await said()).toBe('Second opinion unavailable.'))
    expect(answer.isConnected).toBe(true)
  })

  it('stands under the answer and above the challenge button', async () => {
    getSecondOpinion.mockResolvedValue(opinion({}))
    mount()
    const el = await line()
    const after = Node.DOCUMENT_POSITION_FOLLOWING
    expect(screen.getByRole('article', { name: 'Hypothesis 1' }).compareDocumentPosition(el) & after).toBeTruthy()
    expect(el.compareDocumentPosition(screen.getByRole('button', { name: 'Challenge this answer' })) & after).toBeTruthy()
  })

  it('opens the Challenge tab with the rival filled in', async () => {
    getSecondOpinion.mockResolvedValue(opinion({ status: 'disagrees' }))
    mount()
    await userEvent.click(await screen.findByRole('button', { name: 'Compare the two' }))
    expect(screen.getByRole('heading', { name: "Challenge the AI's answer" })).toBeTruthy()
    const form = within(screen.getByRole('group', { name: 'Your suspect' }))
    expect(form.getByRole('combobox', { name: 'Suspected service' }).textContent).toContain('order')
    expect(form.getByRole('combobox', { name: 'Suspected cause' }).textContent).toContain('network latency')
    expect(vi.mocked(api.getChallenge)).toHaveBeenCalledWith(s7Investigation.id, 'order', 'network_latency')
  })

  it('is not asked for while the run is in progress', () => {
    mount({ ...s7Investigation, status: 'verifying', hypotheses: [] })
    expect(getSecondOpinion).not.toHaveBeenCalled()
    expect(screen.queryByTestId('second-opinion')).toBeNull()
  })
})
