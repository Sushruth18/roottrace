// Times in the raw data (DESIGN.md, Times): timestamp fields in IST with the recorded UTC value as the hover
// text; everything else as recorded.
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { EvidenceRaw } from '@/components/evidence/EvidenceRaw'
import type { EvidenceType } from '@/types/api'

const show = (type: EvidenceType, data: Record<string, unknown>, times: { start?: string | null; end?: string | null } = {}, at?: string) =>
  render(<EvidenceRaw type={type} summary={{ text: 'x', ...(at ? { at } : {}), data }} {...times} />).container

/** The value shown for a field. */
const field = (box: HTMLElement, label: string) =>
  [...box.querySelectorAll('dt')].find((dt) => dt.textContent === label)?.nextElementSibling as HTMLElement
/** The title of the element that shows exactly this text. */
const hover = (text: string) => screen.getAllByText(text)[0].getAttribute('title')

describe('one timestamp per type, in IST, with the UTC value on hover', () => {
  it('metric: the start of the change, and each point on its own day', () => {
    const box = show(
      'metric',
      { onset: '2026-11-30T10:08:00Z', points: [['10:07', 0], ['10:08', 0.097]] },
      { start: '2026-11-30T10:07:00Z', end: '2026-11-30T10:08:00Z' },
    )
    expect(field(box, 'Onset').textContent).toBe('30 Nov 2026, 15:38:00 IST')
    expect(hover('30 Nov 2026, 15:38:00 IST')).toMatch(/^2026-11-30T10:08:00Z$/)
    const cells = [...box.querySelectorAll('tbody tr')].map((row) => row.querySelector('td')!)
    expect(cells.map((cell) => cell.textContent)).toEqual(['30 Nov 2026, 15:37:00 IST', '30 Nov 2026, 15:38:00 IST'])
    expect(cells[0].querySelector('[title]')!.getAttribute('title')).toBe('10:07 UTC')
  })
  it('log: first seen', () => {
    expect(field(show('log_cluster', { first_seen: '2026-11-30T10:07:41Z' }), 'First seen').textContent).toBe('30 Nov 2026, 15:37:41 IST')
    expect(hover('30 Nov 2026, 15:37:41 IST')).toBe('2026-11-30T10:07:41Z')
  })
  it('trace: at', () => {
    expect(field(show('trace', { kind: 'slow' }, {}, '2026-11-30T10:10:52Z'), 'At').textContent).toBe('30 Nov 2026, 15:40:52 IST')
    expect(hover('30 Nov 2026, 15:40:52 IST')).toBe('2026-11-30T10:10:52Z')
  })
  it('Kubernetes event: first and last', () => {
    const box = show('k8s_event', { first_at: '2026-11-30T10:07:12Z', last_at: '2026-11-30T10:07:58Z' })
    expect(field(box, 'First at').textContent).toBe('30 Nov 2026, 15:37:12 IST')
    expect(field(box, 'Last at').textContent).toBe('30 Nov 2026, 15:37:58 IST')
    expect(hover('30 Nov 2026, 15:37:58 IST')).toBe('2026-11-30T10:07:58Z')
  })
  it('change: at, with the versions and the commit as recorded', () => {
    const commit = 'a1b2c3d fix times since 2026-11-30T10:00:00Z'
    const box = show('change', { from: 'r:a-1', to: 'r:a-2', commit }, {}, '2026-11-30T10:07:12Z')
    expect(field(box, 'At').textContent).toBe('30 Nov 2026, 15:37:12 IST')
    expect(hover('30 Nov 2026, 15:37:12 IST')).toBe('2026-11-30T10:07:12Z')
    expect(field(box, 'Commit').textContent).toBe(commit)
  })
  it('version split: start and end', () => {
    const box = show('version_split', { '1.4.0': { requests: 3 } }, { start: '2026-11-30T09:25:00Z', end: '2026-11-30T10:10:40Z' })
    expect(field(box, 'Start time').textContent).toBe('30 Nov 2026, 14:55:00 IST')
    expect(field(box, 'End time').textContent).toBe('30 Nov 2026, 15:40:40 IST')
    expect(hover('30 Nov 2026, 15:40:40 IST')).toBe('2026-11-30T10:10:40Z')
    expect([...box.querySelectorAll('th')].map((th) => th.textContent)).toEqual(['Version', 'Requests'])
  })
})

describe('midnight', () => {
  it('a time after 18:30 UTC is on the next day in IST', () => {
    expect(field(show('log_cluster', { first_seen: '2026-12-31T18:30:05Z' }), 'First seen').textContent).toBe('1 Jan 2027, 00:00:05 IST')
  })
  it('points roll over at midnight in IST, and in UTC', () => {
    const first = (box: HTMLElement) => [...box.querySelectorAll('tbody tr')].map((row) => row.querySelector('td')!.textContent)
    expect(first(show('metric', { points: [['18:29', 1], ['18:30', 1]] }, { start: '2026-11-30T18:29:00Z' }))).toEqual([
      '30 Nov 2026, 23:59:00 IST', '1 Dec 2026, 00:00:00 IST',
    ])
    expect(first(show('metric', { points: [['23:59', 1], ['00:00', 1]] }, { start: '2026-11-30T23:59:00Z' }))).toEqual([
      '1 Dec 2026, 05:29:00 IST', '1 Dec 2026, 05:30:00 IST',
    ])
  })
})

describe('missing and invalid times', () => {
  it.each([null, '', 'soon', '5', '2026-13-45T99:00:00Z', 17, {}])('%j is "not recorded"', (value) => {
    const box = show('k8s_event', { first_at: value, count: 2 }, { start: null, end: null })
    for (const label of ['First at', 'Start time', 'End time']) expect(field(box, label).textContent).toBe('not recorded')
    expect(box.textContent).not.toMatch(/Invalid|NaN|undefined/)
  })
  it('a point with an unreadable time is "not recorded"; without a day only the clock is shown', () => {
    const box = show('metric', { points: [[null, 1], ['25:99', 2], ['10:08', 3]] })
    expect([...box.querySelectorAll('tbody tr')].map((row) => row.querySelector('td')!.textContent)).toEqual([
      'not recorded', 'not recorded', '15:38 IST',
    ])
  })
  it('a hidden setting value is not a time, and stays as recorded', () => {
    const box = show('change', { kind: 'restart', keys: { restartedAt: { to: '[REDACTED:config_value:1a2b3c4d]' } } })
    expect(field(box, 'Keys').textContent).toContain('[REDACTED:config_value:1a2b3c4d]')
  })
})

it('log lines, messages and trace IDs keep what was recorded', () => {
  const line = '2026-11-30T10:07:41Z ERROR charge failed at 10:07:41Z'
  const message = 'Back-off since 2026-11-30T10:07:12Z'
  const box = show('log_cluster', { examples: [{ line, trace_id: '0ace836d' }], last_message: message })
  expect(box.textContent).toContain(line)
  expect(box.textContent).toContain('trace_id: 0ace836d')
  expect(field(box, 'Last message').textContent).toBe(message)
})
