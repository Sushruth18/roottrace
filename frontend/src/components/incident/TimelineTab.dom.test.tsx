// The Timeline tab: what it prints for the live INC-0017, chips for evidence IDs, and its four states.
// What each entry says is checked in lib/timeline.test.ts.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { TimelineTab, type TimelineSource } from '@/components/incident/TimelineTab'
import { liveAction, liveAlerts, liveChangeEvidence, liveInvestigation } from '@/test/liveTimeline'
import type { EvidenceItem } from '@/types/api'

const versionSplit = { ...liveChangeEvidence, id: 'E-V-001', type: 'version_split' } as EvidenceItem
// E-C-001 and E-V-001 exist in this investigation; the considered change's reason also cites E-L-003, which does not.
const evidence = [liveChangeEvidence, versionSplit]

const ready: TimelineSource[] = [
  { name: 'investigation', isLoading: false, isError: false, error: null, refetch: vi.fn() },
  { name: 'actions', isLoading: false, isError: false, error: null, refetch: vi.fn() },
]

function show(props: Partial<React.ComponentProps<typeof TimelineTab>> = {}) {
  const onSelectEvidence = vi.fn()
  const onClearService = vi.fn()
  render(
    <TimelineTab
      alerts={liveAlerts}
      investigation={liveInvestigation}
      actions={[liveAction]}
      evidence={evidence}
      sources={ready}
      selectedService={null}
      onClearService={onClearService}
      onSelectEvidence={onSelectEvidence}
      {...props}
    />,
  )
  return { onSelectEvidence, onClearService, user: userEvent.setup() }
}

const entries = () => screen.getAllByRole('listitem').filter((li) => li.querySelector('time'))
const entryText = (li: HTMLElement) => li.textContent ?? ''
const entryAt = (clock: string) => entries().find((li) => li.querySelector('time')?.textContent === clock)!

describe('the live INC-0017 timeline', () => {
  it('lists each moment once, oldest first, with its time in its own column', () => {
    show()
    expect(entries().map((li) => li.querySelector('time')!.textContent)).toEqual([
      '17:51:51',
      '17:51:58',
      '17:52:52',
      '17:53:02',
      '17:53:02',
      '18:34:23',
      '18:36:14',
      '18:36:15',
      '18:39:21',
      '19:14:43',
      '19:18:39',
      '19:21:15',
    ])
    expect(screen.getAllByRole('list')).toHaveLength(1)
  })

  it('says a long wait in words, once, and the day once', () => {
    show()
    expect(screen.getByText('41 min later')).toBeTruthy()
    expect(screen.getByText('35 min later')).toBeTruthy()
    expect(screen.getAllByText(/ later$/)).toHaveLength(2)
    expect(screen.getAllByText('13 Dec 2026')).toHaveLength(1)
  })

  it('has the day as a heading under the tab\'s own', () => {
    show()
    expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['13 Dec 2026'])
  })

  it('puts the human approval between "proposed" and "executed"', () => {
    show()
    const order = entries()
      .map(entryText)
      .filter((text) => /Rollback/.test(text))
      .map((text) => text.replace(/^\d\d:\d\d:\d\d/, '').replace(/^(Action|Check)\s*/, ''))
    expect(order).toEqual([
      expect.stringMatching(/^Rollback proposed for payment/),
      expect.stringMatching(/^Rollback approved by SK \(dev\)/),
      expect.stringMatching(/^Rollback executed on payment/),
      expect.stringMatching(/^Rollback verified on payment/),
    ])
  })

  it('shows the 18:39 review as a human\'s, and the remediation only on the verification', () => {
    show()
    expect(entryText(entryAt('18:39:21'))).toContain('Hypothesis 1 (payment) confirmed by SK (dev)')
    expect(entryText(entryAt('18:39:21'))).not.toMatch(/remediation/i)
    expect(entryText(entryAt('19:21:15'))).toContain('Confirmed by remediation')
    const withRemediation = entries().filter((li) => /remediation/i.test(entryText(li)))
    expect(withRemediation).toEqual([entryAt('19:21:15')])
    expect(entryText(entryAt('18:34:23'))).not.toMatch(/done|status/i)
  })

  it('has no duplicated line: the alert text is in the entry once', () => {
    show()
    const text = entryText(entryAt('17:53:02'))
    expect(text.match(/5xx ratio/g)).toHaveLength(1)
  })
})

describe('evidence IDs in the text', () => {
  it('become the existing chips, which open the item', async () => {
    const { onSelectEvidence, user } = show()
    const chips = screen.getAllByRole('button', { name: 'E-C-001' })
    // In the change's own line and in the investigation's verdict on it.
    expect(chips).toHaveLength(2)
    await user.click(chips[0])
    expect(onSelectEvidence).toHaveBeenCalledWith('E-C-001', undefined, chips[0])
    expect(screen.getAllByRole('button', { name: 'E-V-001' })).toHaveLength(1)
  })

  it('drop their brackets once they are chips', () => {
    show()
    const verdict = entryAt('18:36:15')
    expect(verdict.textContent).not.toContain('[E-C-001]')
    expect(verdict.textContent).not.toContain('[E-V-001]')
  })

  it('leave an ID that is not in the investigation as plain text, as written', () => {
    show()
    expect(screen.queryByRole('button', { name: 'E-L-003' })).toBeNull()
    expect(entryAt('18:36:15').textContent).toContain('[E-L-003]')
  })

  it('leave every ID as text while the evidence list is not there', () => {
    show({ evidence: undefined })
    expect(screen.queryAllByRole('button', { name: /^E-/ })).toHaveLength(0)
    expect(entryAt('18:36:15').textContent).toContain('[E-C-001]')
  })
})

describe('colour', () => {
  it('is not used for the Change label; it marks a warning, and says so in words', () => {
    show()
    const change = within(entryAt('17:51:51')).getByText('Change')
    expect(change.className).not.toMatch(/warning|critical/)
    const warning = within(entryAt('17:51:58')).getByText('Warning alert')
    expect(warning.className).toContain('text-warning-text')
    expect(within(entryAt('17:52:52')).getByText('Critical alert').className).toContain('text-critical-text')
    expect(document.body.innerHTML).not.toMatch(/bg-warning-tint|border-warning/)
  })
})

describe('states', () => {
  it('loading', () => {
    show({ sources: [{ ...ready[0], isLoading: true }, ready[1]] })
    expect(screen.getByText('Loading timeline…')).toBeTruthy()
    expect(screen.queryByRole('list')).toBeNull()
  })

  it('empty', () => {
    show({ alerts: [], investigation: null, actions: [], sources: [ready[1]] })
    expect(screen.getByText('No events have been recorded for this incident yet.')).toBeTruthy()
  })

  it('no match: names the service and offers the way out', async () => {
    // The investigation's own start and finish name no service, so they stay in every view: use alerts only.
    const { onClearService, user } = show({ selectedService: 'inventory', investigation: null, actions: [], sources: [ready[1]] })
    expect(screen.getByText(/No events involve/).textContent).toContain('inventory')
    await user.click(screen.getByRole('button', { name: 'Show all services' }))
    expect(onClearService).toHaveBeenCalled()
  })

  it('error: says the timeline is incomplete, keeps what loaded, and tries again', async () => {
    const refetch = vi.fn()
    const { user } = show({
      actions: undefined,
      sources: [ready[0], { name: 'actions', isLoading: false, isError: true, error: new Error('GET /incidents/INC-0017/actions failed: 500'), refetch }],
    })
    const note = screen.getByRole('alert')
    expect(note.textContent).toContain('The actions could not be loaded, so this timeline is incomplete')
    expect(note.textContent).toContain('500')
    expect(entries().length).toBeGreaterThan(0)
    expect(screen.queryByText(/Rollback/)).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(refetch).toHaveBeenCalled()
  })

  it('error with nothing else to show is not called empty', () => {
    show({
      alerts: [],
      investigation: null,
      actions: undefined,
      sources: [{ name: 'actions', isLoading: false, isError: true, error: new Error('down'), refetch: vi.fn() }],
    })
    expect(screen.getByRole('alert')).toBeTruthy()
    expect(screen.queryByText('No events have been recorded for this incident yet.')).toBeNull()
  })
})
