import { describe, expect, it } from 'vitest'

import { approverName, peopleById } from '@/lib/people'
import { SK, liveInvestigation } from '@/test/liveTimeline'
import type { Investigation } from '@/types/api'

const reviewed = liveInvestigation as unknown as Investigation

describe('approverName', () => {
  it('finds a person by the user id their review carries', () => {
    const people = peopleById([reviewed])
    expect(approverName(people, SK.id)).toBe('SK (dev)')
  })

  it('reads every run it is given, and skips runs that are not there', () => {
    const people = peopleById([null, undefined, reviewed])
    expect(approverName(people, SK.id)).toBe('SK (dev)')
  })

  it('says "an approver", never an ID, when there is no name', () => {
    expect(approverName(peopleById([reviewed]), '0f0f0f0f-aaaa-bbbb-cccc-111122223333')).toBe('an approver')
    expect(approverName(peopleById([]), SK.id)).toBe('an approver')
    expect(approverName(peopleById([]), null)).toBe('an approver')
  })
})
