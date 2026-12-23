// The run's scroll story: the drawing's model is worked out from the facts file alone, and the step a reader
// is on is tested through the page, in RealRun.story.dom.test.tsx.
import { describe, expect, it } from 'vitest'

import { INC17 } from '@/landing/inc0017'
import { STEP_PARTS, STORY_QUERY, storyModel } from '@/landing/story'
import { otherRun } from '@/test/otherRun'

describe('the drawing model', () => {
  const model = storyModel(INC17)

  it('spikes at each service with a 5xx alert, left to right down the traced call', () => {
    expect(model.spikes.map((s) => s.service)).toEqual(['gateway', 'order', 'payment'])
  })

  it('makes each spike as tall as its alert ratio, so order is the tallest', () => {
    const height = Object.fromEntries(model.spikes.map((s) => [s.service, s.height]))
    expect(height.order).toBeGreaterThan(height.payment)
    expect(height.payment).toBeGreaterThan(height.gateway)
    expect(height.payment / height.order).toBeCloseTo(31.28 / 46.84, 5)
    expect(height.gateway / height.order).toBeCloseTo(14.84 / 46.84, 5)
  })

  it('labels the bracket with the incident ID, and the point below with the cause and its versions', () => {
    expect(model.incident).toBe('INC-0017')
    expect(model.origin).toMatchObject({ service: 'payment', deployed: '1.5.0', restored: '1.4.0', approved: true })
  })

  it('runs the cause line from the loudest spike to the cause, then down to its point', () => {
    const order = model.spikes.find((s) => s.service === 'order')!
    const payment = model.spikes.find((s) => s.service === 'payment')!
    expect(model.cause.from).toBe('order')
    expect(model.cause.d.startsWith(`M${order.x} `)).toBe(true)
    expect(model.cause.d).toContain(`H${payment.x}`)
    expect(model.origin.x).toBe(payment.x)
    expect(model.origin.y).toBeGreaterThan(model.surface)
  })

  it('joins every spike under one bracket', () => {
    const xs = model.spikes.map((s) => s.x)
    expect(model.bracket.from).toBe(Math.min(...xs))
    expect(model.bracket.to).toBe(Math.max(...xs))
    for (const x of xs) expect(model.bracket.d).toContain(`M${x} `)
  })

  it('draws a different picture from different facts', () => {
    const other = storyModel(otherRun())
    expect(other.incident).toBe('INC-0042')
    expect(other.origin).toMatchObject({ deployed: '2.4.0', restored: '2.3.1' })
    const tallest = other.spikes.reduce((a, b) => (b.height > a.height ? b : a))
    expect(tallest.service).toBe('gateway')
    expect(other.cause.from).toBe('gateway')
    expect(other.spikes.map((s) => s.d)).not.toEqual(model.spikes.map((s) => s.d))
    expect(other.cause.d).not.toBe(model.cause.d)
  })

  it('labels the recovery with how long the services held healthy before the check passed', () => {
    expect(storyModel(INC17).recovery).toBe('Healthy for 30 s, then verified')
    expect(storyModel(otherRun()).recovery).toBe('Healthy for 45 s, then verified')
  })

  it('has no recovery label when the check did not pass', () => {
    const facts = otherRun()
    const failed = { ...facts, verification: { ...facts.verification, outcome: { value: 'failed' } } }
    expect(storyModel(failed).recovery).toBeNull()
  })

  it('marks no approval when the record has none', () => {
    expect(storyModel({ ...otherRun(), approval: { decision: { value: 'reject' } } }).origin.approved).toBe(false)
  })
})

describe('the parts each step shows', () => {
  it('builds the picture up one step at a time, then settles it: the spikes go flat and the fault line goes', () => {
    expect(STEP_PARTS).toEqual([
      { spikes: false, bracket: false, cause: false, line: false, deployed: false, restored: false, recovered: false },
      { spikes: true, bracket: false, cause: false, line: false, deployed: false, restored: false, recovered: false },
      { spikes: true, bracket: true, cause: false, line: false, deployed: false, restored: false, recovered: false },
      { spikes: true, bracket: true, cause: true, line: true, deployed: true, restored: false, recovered: false },
      { spikes: true, bracket: true, cause: true, line: true, deployed: false, restored: true, recovered: false },
      { spikes: false, bracket: false, cause: true, line: false, deployed: false, restored: true, recovered: true },
    ])
  })
})

describe('where the story runs', () => {
  it('pins only on wide screens that allow motion', () => {
    expect(STORY_QUERY).toBe('(min-width: 1100px) and (prefers-reduced-motion: no-preference)')
  })
})
