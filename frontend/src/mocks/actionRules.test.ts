// The mock server's copy of the backend's rules (backend/app/actions/reason.py, reviews/newer_runs.py and
// _why_not_allowed in actions/service.py). The page has none of its own: it shows what these fields say.
import { describe, expect, it } from 'vitest'

import { serverFields, type MockWorld } from '@/mocks/actionRules'
import { s7Investigation } from '@/mocks/s7'
import { APPROVAL, DRY_RUN_DIFF, makeAction } from '@/test/actionFixtures'
import type { ActionRecord, HypothesisView, Investigation } from '@/types/api'

const RANK1 = s7Investigation.hypotheses[0]
const OWN = 'inv-1'
const LATER = '2026-12-13T14:00:00Z'

function run(id: string, rank1: Partial<HypothesisView> = {}, over: Partial<Investigation> = {}): Investigation {
  const finished = id === OWN ? '2026-12-13T13:40:00Z' : LATER
  const top = { ...RANK1, id: id === OWN ? 'hyp-1' : `${id}-hyp-1`, status: 'evidence_verified' as const, ...rank1 }
  return { ...s7Investigation, id, status: 'done', finished_at: finished, created_at: finished, hypotheses: [top], ...over }
}
const verdict = (v: 'confirm' | 'correct' | 'reject', at: string): NonNullable<HypothesisView['review']> => ({
  verdict: v,
  corrected_service: null,
  corrected_category: null,
  note: null,
  user: { id: 'u', name: 'Local Responder' },
  at,
})

const read = (over: Partial<MockWorld> = {}, action: Partial<ActionRecord> = {}) =>
  serverFields(makeAction(action), { investigations: [run(OWN)], actions: [], incidentResolved: false, ...over })

const ALLOWED = { still_allowed: true, not_allowed_reason: null, newer_run_note: null }
const NOTE = 'A newer investigation ended without a supported answer.'

describe('a newer investigation', () => {
  it.each<[string, Investigation, string | null]>([
    ['the same cause', run('inv-2'), null],
    ['no support for its cause', run('inv-2', { status: 'unsupported', suspected_service: 'order' }), NOTE],
    ['no known cause', run('inv-2', { status: 'unsupported', fault_category: 'unknown' }), NOTE],
    ['only a degraded result', run('inv-2', {}, { status: 'degraded', hypotheses: [] }), NOTE],
    ['a failure', run('inv-2', {}, { status: 'failed', hypotheses: [] }), NOTE],
    ['nothing yet', run('inv-2', {}, { status: 'gemini', finished_at: null, hypotheses: [] }), null],
  ])('with %s keeps the older action', (_name, newer, note) => {
    expect(read({ investigations: [run(OWN), newer] })).toEqual({ ...ALLOWED, newer_run_note: note })
  })

  it.each<[string, Investigation, RegExp]>([
    ['another service', run('inv-2', { suspected_service: 'order' }), /found a different cause/],
    ['another category', run('inv-2', { fault_category: 'config_error' }), /found a different cause/],
    ['no clear fault', run('inv-2', { fault_category: 'no_clear_fault' }), /found no clear fault/],
    ['an answer a person rejected', run('inv-2', { status: 'human_rejected' }), /rejected or corrected the answer of a newer/],
    ['an answer a person corrected', run('inv-2', { status: 'human_corrected' }), /rejected or corrected the answer of a newer/],
  ])('with %s stops it', (_name, newer, reason) => {
    expect(read({ investigations: [run(OWN), newer] })).toEqual({
      still_allowed: false,
      not_allowed_reason: expect.stringMatching(reason),
      newer_run_note: null,
    })
  })

  it('goes by when a run finished, and an unsupported one after a different answer does not bring the action back', () => {
    const different = run('inv-2', { suspected_service: 'order' })
    const unsupported = run('inv-3', { status: 'unsupported' }, { finished_at: '2026-12-13T15:00:00Z' })
    expect(read({ investigations: [run(OWN), unsupported, different] }).still_allowed).toBe(false)
    const earlier = run('inv-0', { suspected_service: 'order' }, { finished_at: '2026-12-13T13:00:00Z' })
    expect(read({ investigations: [run(OWN), earlier] })).toEqual(ALLOWED)
  })
})

describe("the action's own cause", () => {
  it.each<[string, Partial<HypothesisView>, RegExp]>([
    ['rejected', { status: 'human_rejected' }, /cause was rejected/],
    ['unsupported', { status: 'unsupported' }, /evidence does not support/],
    ['corrected to another service', { status: 'human_corrected', corrected_service: 'order' }, /corrected to something else/],
    ['corrected to another category', { status: 'human_corrected', corrected_service: 'payment' }, /corrected to something else/],
  ])('%s stops it, before and after the approval', (_name, rank1, reason) => {
    const investigations = [run(OWN, rank1)]
    const approved = { status: 'approved' as const, latest_approval: { ...APPROVAL, expires_at: '2099-01-01T00:00:00Z' } }
    for (const action of [{}, approved]) {
      expect(read({ investigations }, action)).toMatchObject({ still_allowed: false, not_allowed_reason: expect.stringMatching(reason) })
    }
  })

  it('a correction that names the service the action is for keeps it', () => {
    const investigations = [run(OWN, { status: 'human_corrected', suspected_service: 'order', corrected_service: 'payment' })]
    expect(read({ investigations })).toEqual(ALLOWED)
  })

  it('another cause a person confirmed since stops it; one confirmed before it was proposed does not', () => {
    const other = (at: string) =>
      run(OWN, {}, { hypotheses: [run(OWN).hypotheses[0], { ...RANK1, id: 'hyp-2', rank: 2, suspected_service: 'catalog', status: 'human_confirmed', review: verdict('confirm', at) }] })
    expect(read({ investigations: [other(LATER)] }).not_allowed_reason).toMatch(/A person confirmed another cause/)
    expect(read({ investigations: [other('2026-12-13T13:00:00Z')] })).toEqual(ALLOWED)
  })
})

describe('the rest', () => {
  it('a resolved incident stops it', () => {
    expect(read({ incidentResolved: true }).not_allowed_reason).toMatch(/incident is resolved/)
  })

  it('a rollback to a version that an earlier rollback removed is stopped, in whatever incident that was', () => {
    const back = { ...DRY_RUN_DIFF, expected: { ...DRY_RUN_DIFF.expected, from_images: DRY_RUN_DIFF.expected.to_images, to_images: DRY_RUN_DIFF.expected.from_images } }
    const earlier = makeAction({ id: 'old', incident_id: 'INC-0009', status: 'verified', executed_at: LATER })
    expect(read({ actions: [earlier] }, { dry_run_diff: back }).not_allowed_reason).toMatch(/already removed the version of payment/)
    // One that never ran removed nothing.
    expect(read({ actions: [{ ...earlier, executed_at: null }] }, { dry_run_diff: back })).toEqual(ALLOWED)
    // The dry-run that found it stores the sentence.
    const refused = { refused: 'version_already_removed', reason: 'Said by the dry run.' }
    expect(read({}, { status: 'proposed', dry_run_diff: refused })).toMatchObject({ still_allowed: false, not_allowed_reason: 'Said by the dry run.' })
  })

  it('an approval that ran out stops it', () => {
    const latest_approval = { ...APPROVAL, expires_at: '2020-01-01T00:00:00Z' }
    expect(read({}, { status: 'approved', latest_approval }).not_allowed_reason).toMatch(/approval is no longer valid/)
  })

  it.each([
    ['blocked', /was blocked/],
    ['executing', /already running/],
    ['verified', /already run/],
  ] as const)('an action that is %s is over', (status, reason) => {
    expect(read({}, { status })).toEqual({ still_allowed: false, not_allowed_reason: expect.stringMatching(reason), newer_run_note: null })
  })
})
