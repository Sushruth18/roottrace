// Whether an open action may go on is the server's to say (still_allowed); the page only reads it.
import { describe, expect, it } from 'vitest'

import { notAllowedReason } from '@/lib/actionReason'
import { makeAction } from '@/test/actionFixtures'

const NO = { still_allowed: false, not_allowed_reason: 'The incident is resolved, so this action can no longer run.' }

describe('notAllowedReason', () => {
  it.each(['proposed', 'dry_run_done', 'approved'] as const)("is the server's sentence while the action is %s", (status) => {
    expect(notAllowedReason(makeAction({ status, ...NO }))).toBe(NO.not_allowed_reason)
  })

  it.each(['executing', 'executed', 'verified', 'failed', 'blocked', 'cancelled'] as const)('is nothing once it is %s: the card says how it ended', (status) => {
    expect(notAllowedReason(makeAction({ status, ...NO }))).toBeNull()
  })

  it('is nothing while the server allows it, or does not say (an older backend)', () => {
    expect(notAllowedReason(makeAction({ still_allowed: true, not_allowed_reason: null }))).toBeNull()
    expect(notAllowedReason(makeAction())).toBeNull()
  })

  it('still says something when the server gives no sentence', () => {
    expect(notAllowedReason(makeAction({ still_allowed: false, not_allowed_reason: null }))).toBe('The server no longer allows this action.')
  })
})
