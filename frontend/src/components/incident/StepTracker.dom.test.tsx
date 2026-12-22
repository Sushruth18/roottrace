// The step tracker: a stepper whose line and dots follow the real investigation status.
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { StepTracker } from '@/components/incident/StepTracker'
import type { InvestigationStatus } from '@/types/api'

const items = () => Array.from(screen.getByRole('list', { name: 'Investigation progress' }).children) as HTMLElement[]
const states = () => items().map((li) => li.getAttribute('data-state'))
/** What the line leading into each step looks like: filled, dashed or empty. The first step has none. */
const lines = () => items().map((li) => li.querySelector('[data-line]')?.getAttribute('data-line') ?? null)
const labelOf = (li: HTMLElement) => li.querySelector('[data-label]') as HTMLElement
/** The labels a phone shows: every label that does not collapse to screen-reader-only. */
const visibleOnPhone = () => items().filter((li) => !labelOf(li).className.includes('max-md:sr-only')).map((li) => labelOf(li).textContent)

function tracker(status?: InvestigationStatus, failedAt?: InvestigationStatus | null) {
  return render(<StepTracker status={status} failedAt={failedAt} />)
}

describe('a run in progress', () => {
  it('fills the line up to the current step; later steps wait', () => {
    tracker('gemini')
    expect(states()).toEqual(['done', 'done', 'done', 'current', 'waiting', 'waiting'])
    expect(lines()).toEqual([null, 'filled', 'filled', 'filled', 'empty', 'empty'])
  })

  it('marks only the current step as the current one, and keeps the six labels in order', () => {
    tracker('scoring')
    const current = items().filter((li) => li.getAttribute('aria-current') === 'step')
    expect(current).toHaveLength(1)
    expect(labelOf(current[0]).textContent).toBe('Scoring')
    expect(items().map((li) => labelOf(li).textContent)).toEqual([
      'Queued', 'Collecting', 'Scoring', 'Gemini', 'Verifying', 'Complete',
    ])
  })

  it('starts at Queued with nothing filled', () => {
    tracker('queued')
    expect(states()).toEqual(['current', 'waiting', 'waiting', 'waiting', 'waiting', 'waiting'])
    expect(lines().every((l) => l !== 'filled')).toBe(true)
  })

  it('shows no progress when the status is not known yet', () => {
    tracker(undefined)
    expect(states().every((s) => s === 'waiting')).toBe(true)
    expect(lines().every((l) => l !== 'filled')).toBe(true)
  })

  it('pulses the current dot only when motion is allowed', () => {
    tracker('scoring')
    const dot = items()[2].querySelector('[data-dot]') as HTMLElement
    expect(dot.outerHTML).toMatch(/motion-safe:animate-pulse/)
    // Every animation class in the tracker sits behind motion-safe.
    const html = screen.getByRole('list', { name: 'Investigation progress' }).outerHTML
    expect(html.match(/(?<![:\w-])animate-[\w-]+/g)).toBeNull()
    // And the fill's transition is switched off under reduced motion.
    expect(html).toMatch(/motion-reduce:transition-none|motion-safe:transition/)
  })
})

describe('a finished run', () => {
  it('is filled end to end', () => {
    tracker('done')
    expect(states()).toEqual(['done', 'done', 'done', 'done', 'done', 'done'])
    expect(lines()).toEqual([null, 'filled', 'filled', 'filled', 'filled', 'filled'])
    expect(items().some((li) => li.hasAttribute('aria-current'))).toBe(false)
  })

  it('never uses green, in any state', () => {
    for (const status of ['queued', 'gemini', 'done', 'failed', 'degraded'] as const) {
      const { container, unmount } = tracker(status)
      expect(container.innerHTML).not.toMatch(/healthy|green/)
      unmount()
    }
  })
})

describe('a failed run', () => {
  it('stops the line at the failed step and marks it with an icon', () => {
    tracker('failed', 'scoring')
    expect(states()).toEqual(['done', 'done', 'failed', 'waiting', 'waiting', 'waiting'])
    expect(lines()).toEqual([null, 'filled', 'filled', 'empty', 'empty', 'empty'])
    const failed = items()[2]
    expect(failed.querySelector('[data-dot] svg')).toBeTruthy()
    expect(failed.className + failed.innerHTML).toMatch(/critical/)
    expect(failed.textContent).toMatch(/failed/i)
    expect(items()[5].textContent).not.toMatch(/failed/i)
  })

  it('does not claim a step when the failing one is not known', () => {
    tracker('failed')
    expect(states()).toEqual(['waiting', 'waiting', 'waiting', 'waiting', 'waiting', 'failed'])
    expect(lines().every((l) => l !== 'filled')).toBe(true)
    expect(labelOf(items()[5]).textContent).toBe('Failed')
    expect(items()[5].querySelector('[data-dot] svg')).toBeTruthy()
  })
})

describe('a degraded run', () => {
  it('shows Verifying as skipped on a dashed line, not as done', () => {
    tracker('degraded')
    expect(states()).toEqual(['done', 'done', 'done', 'done', 'skipped', 'degraded'])
    expect(lines()).toEqual([null, 'filled', 'filled', 'filled', 'dashed', 'dashed'])
    const verifying = items()[4]
    expect(verifying.textContent).toMatch(/skipped/i)
    expect(verifying.textContent).not.toMatch(/\bdone\b/i)
    expect(labelOf(items()[5]).textContent).toBe('Degraded')
  })
})

describe('reading it', () => {
  it('keeps an ordered list with screen-reader text for every state', () => {
    const { container } = tracker('degraded')
    expect(container.querySelector('ol')).toBeTruthy()
    const sr = (li: HTMLElement) => li.querySelector('.sr-only')?.textContent
    expect(sr(items()[0])).toBe('done')
    expect(sr(items()[4])).toBe('skipped')
  })

  it('at phone width keeps every dot and the line, and shows only the current label', () => {
    tracker('scoring')
    expect(items().map((li) => li.querySelectorAll('[data-dot]').length)).toEqual([1, 1, 1, 1, 1, 1])
    expect(visibleOnPhone()).toEqual(['Scoring'])
    // The hidden labels are still read out.
    expect(labelOf(items()[0]).textContent).toBe('Queued')
  })

  it('shows the outcome label on a phone once the run has ended', () => {
    tracker('done')
    expect(visibleOnPhone()).toEqual(['Complete'])
    document.body.innerHTML = ''
  })

  it('shows the failed step on a phone', () => {
    tracker('failed', 'collecting')
    expect(visibleOnPhone()).toEqual(['Collecting'])
  })

  it('keeps the same line elements as the status advances, so the fill can animate', () => {
    const view = tracker('collecting')
    const before = items()[2].querySelector('[data-line]') as HTMLElement
    expect(before.getAttribute('data-line')).toBe('empty')
    view.rerender(<StepTracker status="scoring" />)
    const after = items()[2].querySelector('[data-line]') as HTMLElement
    expect(after).toBe(before)
    expect(after.getAttribute('data-line')).toBe('filled')
    // A step is a whole step: the fill is all or nothing, never a part.
    expect(after.innerHTML).toMatch(/scale-x-100/)
    expect(before.innerHTML).not.toMatch(/scale-x-(?!0|100)/)
  })

  it('opens already filled when a finished run is loaded: nothing to animate on mount', () => {
    tracker('done')
    expect(items()[5].querySelector('[data-line]')?.innerHTML).toMatch(/scale-x-100/)
  })
})
