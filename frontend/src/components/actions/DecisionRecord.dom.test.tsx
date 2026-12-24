// Who decided, when and why. The approval row carries a user id only; a name comes from a review by the same
// person. With no name the record says when the decision was made, and never shows the id.
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { DecisionRecord } from '@/components/actions/DecisionRecord'
import { APPROVAL, makeAction } from '@/test/actionFixtures'

const AT = '2026-12-13T13:44:43Z' // 13 Dec 2026, 19:14:43 IST

function mount(decision: 'approve' | 'block' | 'cancel', people?: Map<string, string>) {
  const status = { approve: 'approved', block: 'blocked', cancel: 'cancelled' }[decision] as 'approved'
  render(
    <DecisionRecord
      action={makeAction({
        status,
        latest_approval: { ...APPROVAL, decision, created_at: AT, expires_at: '2099-01-01T00:00:00Z' },
      })}
      people={people}
    />,
  )
  return screen.getByRole('region', { name: 'Decision' })
}

describe('the decision line', () => {
  it.each([
    ['approve', 'Approved at 13 Dec 2026, 19:14:43 IST'],
    ['block', 'Blocked at 13 Dec 2026, 19:14:43 IST'],
    ['cancel', 'Cancelled at 13 Dec 2026, 19:14:43 IST'],
  ] as const)('says when, not who, for %s when the name is unknown', (decision, line) => {
    const record = mount(decision)
    expect(record.textContent).toContain(line)
    expect(record.textContent).not.toMatch(/ by /)
    expect(record.textContent).not.toContain(APPROVAL.user_id.slice(0, 8))
  })

  it('names the person when a review of theirs gives the name', () => {
    const record = mount('cancel', new Map([[APPROVAL.user_id, 'SK (dev)']]))
    expect(record.textContent).toContain('Cancelled by SK (dev) at 13 Dec 2026, 19:14:43 IST')
  })
})
