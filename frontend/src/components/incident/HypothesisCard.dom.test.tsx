// The answer tile's review block: ordinary content at the end of the tile, reached by a "Review" button.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { HypothesisCard } from '@/components/incident/HypothesisCard'
import { s7Investigation } from '@/mocks/s7'
import type { HypothesisView } from '@/types/api'

const lead = s7Investigation.hypotheses.find((h) => h.rank === 1) as HypothesisView

function mount(fields: Partial<HypothesisView> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <HypothesisCard
        incidentId="INC-0001"
        hypothesis={{ ...lead, allowed_verdicts: undefined, ...fields }}
        model="gemini-test"
        total={2}
        validEvidenceIds={new Set(s7Investigation.evidence_ids)}
        onSelectEvidence={() => {}}
      />
    </QueryClientProvider>,
  )
}

const tile = () => screen.getByRole('article', { name: 'Hypothesis 1' })
const block = () => tile().querySelector('[data-review-block]') as HTMLElement
/** jsdom has no layout: say how tall the block and the window are (the header is 56px). */
function fitBlock(blockHeight: number, windowHeight: number) {
  vi.stubGlobal('innerHeight', windowHeight)
  document.documentElement.style.setProperty('--rt-header-height', '56px')
  vi.spyOn(block(), 'getBoundingClientRect').mockReturnValue({ height: blockHeight } as DOMRect)
}
const reviewButton = () => screen.queryByRole('button', { name: 'Review' })

let reduced = false
let scrollIntoView: ReturnType<typeof vi.fn>

beforeEach(() => {
  reduced = false
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('prefers-reduced-motion') && reduced,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
  scrollIntoView = vi.fn()
  Element.prototype.scrollIntoView = scrollIntoView as unknown as typeof Element.prototype.scrollIntoView
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.documentElement.style.removeProperty('--rt-header-height')
})

describe('the review block', () => {
  it('is the last part of the answer tile and is not sticky or fixed at any width', () => {
    mount()
    expect(block()).toBeTruthy()
    expect(tile().lastElementChild).toBe(block())
    const html = tile().outerHTML
    // Neither bare nor behind a breakpoint variant, and nothing pins it to an edge.
    expect(html).not.toMatch(/(^|[\s"[:])(sticky|fixed)(?=[\s"])/)
    expect(html).not.toMatch(/\bbottom-0\b/)
    expect(html).not.toMatch(/min-\[1100px\]:(sticky|bottom-0)/)
  })

  it('no longer publishes a bar height for scroll padding', () => {
    mount()
    expect(document.documentElement.style.getPropertyValue('--rt-review-bar-h')).toBe('')
  })

  it('holds the note field and the Confirm, Correct and Reject buttons', () => {
    mount()
    const inside = within(block())
    expect(inside.getByLabelText('Note (optional)')).toBeTruthy()
    for (const name of ['Confirm hypothesis 1', 'Correct hypothesis 1', 'Reject']) {
      expect(inside.getByRole('button', { name })).toBeTruthy()
    }
  })
})

describe('the Review button', () => {
  it('sits at the right end of the "Rank 1 of 2" row', () => {
    mount()
    const row = screen.getByText('Rank 1 of 2').parentElement as HTMLElement
    const button = reviewButton() as HTMLElement
    expect(row.contains(button)).toBe(true)
    expect(row.lastElementChild).toBe(button)
    expect(button.className).toMatch(/ml-auto/)
  })

  it('scrolls to the block and moves focus to its first control', async () => {
    mount()
    await userEvent.click(reviewButton() as HTMLElement)
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
    expect(scrollIntoView.mock.contexts[0]).toBe(block())
    expect(document.activeElement).toBe(screen.getByLabelText('Note (optional)'))
  })

  it('scrolls smoothly, or instantly under reduced motion', async () => {
    mount()
    await userEvent.click(reviewButton() as HTMLElement)
    expect(scrollIntoView.mock.calls[0][0]).toMatchObject({ behavior: 'smooth' })
    reduced = true
    await userEvent.click(reviewButton() as HTMLElement)
    expect(scrollIntoView.mock.calls[1][0]).toMatchObject({ behavior: 'instant' })
  })

  it('centres a block that fits in the window, so Confirm, Correct and Reject are not on the edge', async () => {
    mount()
    fitBlock(150, 640)
    await userEvent.click(reviewButton() as HTMLElement)
    expect(scrollIntoView.mock.calls[0][0]).toMatchObject({ block: 'center' })
  })

  it('aligns the top of a block taller than the window below the header', async () => {
    mount()
    fitBlock(700, 640)
    await userEvent.click(reviewButton() as HTMLElement)
    expect(scrollIntoView.mock.calls[0][0]).toMatchObject({ block: 'start' })
  })

  it('keeps the instant scroll under reduced motion for both placements', async () => {
    reduced = true
    mount()
    fitBlock(150, 640)
    await userEvent.click(reviewButton() as HTMLElement)
    fitBlock(700, 640)
    await userEvent.click(reviewButton() as HTMLElement)
    expect(scrollIntoView.mock.calls.map((c) => c[0])).toEqual([
      expect.objectContaining({ behavior: 'instant', block: 'center' }),
      expect.objectContaining({ behavior: 'instant', block: 'start' }),
    ])
  })

  it('keeps focus on the first control however it scrolls', async () => {
    mount()
    fitBlock(700, 640)
    await userEvent.click(reviewButton() as HTMLElement)
    expect(document.activeElement).toBe(screen.getByLabelText('Note (optional)'))
  })

  it('focuses the first enabled button when there is no note field', async () => {
    mount({ allowed_verdicts: ['correct', 'reject'] })
    await userEvent.click(reviewButton() as HTMLElement)
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Correct hypothesis 1' }))
  })

  it("goes to the open form's first control when Correct is open", async () => {
    mount()
    await userEvent.click(screen.getByRole('button', { name: 'Correct hypothesis 1' }))
    ;(document.activeElement as HTMLElement).blur()
    await userEvent.click(reviewButton() as HTMLElement)
    expect(document.activeElement).toBe(screen.getByLabelText('Corrected origin service'))
  })

  it('is absent when there are no review controls', () => {
    mount({ allowed_verdicts: [] })
    expect(reviewButton()).toBeNull()
    expect(block()).toBeNull()
  })
})
