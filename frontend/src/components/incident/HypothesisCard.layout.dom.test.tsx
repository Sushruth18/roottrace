// The answer's order, the proof below it and what it collapses (DESIGN.md, The answer), the dashed-chip note,
// and the read-only card that keeps an earlier run's answer on the page.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { HypothesisCard, HypothesisRow } from '@/components/incident/HypothesisCard'
import { Proof } from '@/components/incident/Proof'
import { s7Investigation } from '@/mocks/s7'
import type { HypothesisView, VerifiedCitation } from '@/types/api'

const lead = s7Investigation.hypotheses.find((h) => h.rank === 1) as HypothesisView
const valid = new Set(s7Investigation.evidence_ids)
const NOTE = /cited in the text but not listed as supporting evidence/

function mount(fields: Partial<HypothesisView> = {}, props: { readOnly?: boolean } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const hypothesis = { ...lead, allowed_verdicts: undefined, ...fields }
  return render(
    <QueryClientProvider client={client}>
      <HypothesisCard
        incidentId="INC-0001"
        hypothesis={hypothesis}
        model="gemini-test"
        total={2}
        validEvidenceIds={valid}
        onSelectEvidence={() => {}}
        readOnly={props.readOnly}
      />
      <Proof hypothesis={hypothesis} validEvidenceIds={valid} onSelectEvidence={() => {}} />
    </QueryClientProvider>,
  )
}

const tile = () => screen.getByRole('article', { name: /^Hypothesis 1/ })
const proof = () => screen.getByRole('region', { name: 'The proof' })
const cards = () => within(proof()).getAllByRole('listitem')
const against = () => cards().filter((card) => within(card).queryByText('Against'))
const cite = (id: string, claim: string): VerifiedCitation => ({
  evidence_id: id as VerifiedCitation['evidence_id'],
  claim,
  verification: 'verified',
})

describe('the answer and its proof, top to bottom', () => {
  it('puts service, cause and confidence, then the explanation, then the first evidence before the breakdown', () => {
    mount()
    const order = [
      within(tile()).getByText('It most likely started in'),
      within(tile()).getByRole('heading', { level: 2, name: 'payment' }),
      within(tile()).getByText('Deployment regression'),
      within(tile()).getByText('High confidence'),
      within(tile()).getByText(/^Payment 1\.5\.0 mishandles/),
      within(proof()).getByRole('heading', { level: 2, name: 'The proof' }),
      cards()[0],
      proof().querySelector('dl[aria-label="Confidence breakdown"]') as HTMLElement,
      within(proof()).getByText('Why cause, not correlation'),
      within(proof()).getByText('Confirm by'),
    ]
    for (let i = 1; i < order.length; i++) {
      const follows = order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING
      expect(follows, `item ${i} comes after item ${i - 1}`).toBeTruthy()
    }
  })

  it.each<[HypothesisView['status'], string]>([
    ['proposed', 'It most likely started in'],
    ['evidence_verified', 'It most likely started in'],
    ['confirmed_by_remediation', 'It most likely started in'],
    ['remediation_inconclusive', 'It most likely started in'],
    ['human_confirmed', 'A person confirmed it started in'],
    ['human_corrected', 'A person corrected it to'],
    ['human_rejected', 'A person rejected this answer'],
    ['unsupported', 'Not enough proof for'],
  ])('%s: "%s"', (status, line) => {
    mount({ status })
    expect(tile().querySelector('p')?.textContent).toBe(line)
    // The trust line is under the name, with the state's own style.
    const name = within(tile()).getByRole('heading', { level: 2 })
    expect(name.nextElementSibling?.getAttribute('data-trust')).toBe(status)
  })

  it('keeps the old service struck through beside a corrected one', () => {
    mount({ status: 'human_corrected', corrected_service: 'order' })
    expect(within(tile()).getByRole('heading', { level: 2 }).textContent).toBe('order')
    expect(tile().querySelector('s')?.textContent).toBe("Model's original: payment")
  })
})

describe('the proof', () => {
  it('shows the first 3 of 5 supporting, with "Show all 5"', async () => {
    mount()
    expect(within(proof()).getByText('5 supporting, 1 against')).toBeTruthy()
    expect(cards()).toHaveLength(3 + 1)
    const more = screen.getByRole('button', { name: 'Show all 5' })
    expect(more.getAttribute('aria-expanded')).toBe('false')

    await userEvent.click(more)
    expect(cards()).toHaveLength(5 + 1)
    expect(more.getAttribute('aria-expanded')).toBe('true')
    expect(more.textContent).toBe('Show first 3')
    expect(document.activeElement).toBe(more)
  })

  it('has no button when there are 3 or fewer', () => {
    mount({ supporting_evidence: lead.supporting_evidence.slice(0, 3) })
    expect(screen.queryByRole('button', { name: /^Show all/ })).toBeNull()
    expect(cards()).toHaveLength(3 + 1)
  })

  it('never holds back a contradicting citation, and marks each one "Against"', () => {
    const many = ['E-M-001', 'E-M-002', 'E-M-003', 'E-L-001', 'E-T-001'].map((id) => cite(id, `against ${id}`))
    mount({ contradicting_evidence: many })
    expect(against()).toHaveLength(5)
    expect(screen.getAllByRole('button', { name: /^Show all/ })).toHaveLength(1)
  })

  it("puts the model's claim on the card unchanged, with the citation's verified mark", () => {
    mount({
      supporting_evidence: [
        cite('E-C-002', 'Payment went out, 1.5.0.'),
        { ...cite('E-M-004', 'Ratio rose.'), verification: 'unverified' },
      ],
    })
    const [first, second] = cards().map((card) => within(card).getByRole('button'))
    expect(within(first).getByText('Payment went out, 1.5.0.')).toBeTruthy()
    expect(within(first).getByText('Verified')).toBeTruthy()
    expect(within(second).getByText('Not verified')).toBeTruthy()
  })
})

describe('the dashed-chip note', () => {
  it('explains a dashed chip in visible text next to it', () => {
    // E-M-001 is in the evidence list but is not one of the answer's listed citations.
    mount({ mechanism: 'Payment errors rose (E-M-001) after the rollout.' })
    const chip = screen.getByRole('button', { name: /^E-M-001: cited, not listed as supporting/ })
    const note = screen.getByText(NOTE)
    expect(note.textContent).toBe('A dashed chip is cited in the text but not listed as supporting evidence.')
    // It sits right after the paragraph with the chip.
    expect(chip.closest('p')?.nextElementSibling).toBe(note.closest('p'))
  })

  it('also appears for a dashed chip in the causality note', () => {
    mount({ causality_note: 'The gateway only relays it (E-M-001).' })
    const chip = screen.getByRole('button', { name: /^E-M-001: cited/ })
    expect(chip.closest('p')?.nextElementSibling).toBe(screen.getByText(NOTE).closest('p'))
  })

  it('appears once in a paragraph, however many dashed chips it has', () => {
    mount({ mechanism: 'Rose (E-M-001), then (E-M-002).', causality_note: 'See E-M-001.' })
    expect(within(tile()).getAllByText(NOTE)).toHaveLength(1)
  })

  it('is absent when every chip in the text is a listed citation, or there are none', () => {
    mount({ mechanism: 'The rollout (E-C-002) broke payment.' })
    expect(screen.queryByText(NOTE)).toBeNull()
  })

  it('is absent with no IDs at all', () => {
    mount()
    expect(screen.queryByText(NOTE)).toBeNull()
  })

  it('shows inside a rank 2 row too', () => {
    const client = new QueryClient()
    render(
      <QueryClientProvider client={client}>
        <ul>
          <HypothesisRow
            incidentId="INC-0001"
            hypothesis={{ ...lead, rank: 2, mechanism: 'Rose (E-M-001).' }}
            model="m"
            validEvidenceIds={valid}
            onSelectEvidence={() => {}}
          />
        </ul>
      </QueryClientProvider>,
    )
    expect(screen.getByText(NOTE)).toBeTruthy()
  })
})

describe('a read-only card (an earlier run)', () => {
  it('has no Review button and no review controls', () => {
    mount({}, { readOnly: true })
    expect(screen.queryByRole('button', { name: 'Review' })).toBeNull()
    expect(tile().querySelector('[data-review-block]')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Confirm/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Correct/ })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Reject' })).toBeNull()
  })

  it('still opens evidence from its proof', () => {
    mount({}, { readOnly: true })
    expect(within(proof()).getByRole('button', { name: /^E-C-002 ?Change/ })).toBeTruthy()
  })
})

describe('the explanation', () => {
  const lede = (el: HTMLElement) => /text-\[20px\]/.test(el.className)

  it('shows the first sentence as the 20px lede and the rest in full below it at body size', () => {
    mount({ mechanism: 'Payment 1.5.0 fails at 12:21:51Z (E-C-002). Order then returns 5xx to gateway.' })
    const first = screen.getByText(/^Payment 1\.5\.0 fails at 17:51:51 IST/).closest('p') as HTMLElement
    const rest = screen.getByText('Order then returns 5xx to gateway.').closest('p') as HTMLElement
    expect(lede(first)).toBe(true)
    expect(lede(rest)).toBe(false)
    expect(rest.className).toMatch(/\btext-base\b/)
    expect(first.nextElementSibling).toBe(rest)
    expect(first.textContent).toBe('Payment 1.5.0 fails at 17:51:51 IST E-C-002.')
    // The chip stays in its sentence.
    expect(within(first).getByRole('button', { name: 'E-C-002, verified' })).toBeTruthy()
  })

  it('keeps a single sentence as one 20px lede, unchanged', () => {
    mount()
    const p = screen.getByText(/^Payment 1\.5\.0 mishandles/).closest('p') as HTMLElement
    expect(lede(p)).toBe(true)
    expect(p.textContent).toBe(lead.mechanism)
  })

  it('puts the dashed-chip note under the whole explanation when it is split', () => {
    mount({ mechanism: 'Errors rose (E-M-001). Order then failed.' })
    const rest = screen.getByText('Order then failed.').closest('p') as HTMLElement
    expect(rest.parentElement?.nextElementSibling).toBe(screen.getByText(NOTE).closest('p'))
  })
})

describe('UTC times the model wrote', () => {
  it('are shown in IST in the explanation, the causality note and the citation claims; the stored text is not changed', () => {
    const fields = {
      mechanism: 'Payment rolled out at 2026-12-13T12:21:51Z (E-C-002).',
      causality_note: 'Errors began at 12:22:23Z.',
      supporting_evidence: [cite('E-C-002', 'Rollout at 12:21:51Z')],
    }
    const stored = JSON.stringify(fields)
    mount(fields)
    const text = document.body.textContent ?? ''
    expect(text).toContain('Payment rolled out at 13 Dec 2026, 17:51:51 IST')
    expect(text).toContain('Errors began at 17:52:23 IST.')
    expect(text).toContain('Rollout at 17:51:51 IST')
    expect(text).not.toMatch(/\d\d:\d\dZ|UTC/)
    expect(JSON.stringify(fields)).toBe(stored)
  })
})
