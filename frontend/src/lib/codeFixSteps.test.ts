import { it, expect } from 'vitest'
import { demoRun, demoIncident, sampleCode, sampleFix, sampleLog } from '@/mocks/codefix'
import { codeFixSteps } from './codeFixSteps'
import type { HypothesisView } from '@/types/api'

const id = demoRun.id
const context = { id, incident: demoIncident.incident, investigation: demoRun, code: sampleCode }
const lead = () => demoRun.hypotheses[0]
const time = '2026-12-28T12:30:00Z'
it('leaves all seven stages waiting without records', () => {
  expect(codeFixSteps({ id }).map((s) => s.state)).toEqual(Array(7).fill('waiting'))
})
it('identifies the original commit and cause, without using the mock opening clock', () => {
  const steps = codeFixSteps(context)
  expect(steps[0].detail).toBe(sampleCode.change!.new_commit)
  expect(steps[1].state).toBe('waiting')
  expect(steps[2].state).toBe('done')
  expect(steps[2].at).toBeFalsy()
  expect(codeFixSteps({ ...context, evidence: [sampleLog(id)] })[1].state).toBe('done')
  expect(codeFixSteps({ ...context, evidence: [sampleLog('other')] })[1].state).toBe('waiting')
})
it('uses the first incident alert, independently of a diagnosis', () => {
  const steps = codeFixSteps({ id, incident: { ...demoIncident.incident, first_alert_at: time } })
  expect(steps[1]).toMatchObject({ state: 'done', at: time })
  expect(steps[2].state).toBe('waiting')
})
it.each(['unsupported', 'human_rejected', 'proposed', 'remediation_inconclusive'] as const)(
  'rejects %s as cause',
  (status) => {
    expect(
      codeFixSteps({ ...context, investigation: { ...demoRun, hypotheses: [{ ...lead(), status }] } })[2].state,
    ).toBe('waiting')
  },
)
it('does not claim a cause for another run, service, unknown category or unconfirmed line', () => {
  for (const patch of [
    { fault_category: 'no_clear_fault' },
    { fault_category: 'unknown' },
    { status: 'human_corrected', corrected_service: 'catalog' },
  ] as Partial<HypothesisView>[]) {
    expect(
      codeFixSteps({ ...context, investigation: { ...demoRun, hypotheses: [{ ...lead(), ...patch }] } })[2].state,
    ).toBe('waiting')
  }
  expect(codeFixSteps({ ...context, id: 'other' })[2].state).toBe('waiting')
  expect(
    codeFixSteps({
      ...context,
      code: { ...sampleCode, location: { ...sampleCode.location!, line_confirmed: false } },
    })[2].state,
  ).toBe('waiting')
})
it('separates stored content, refusal, rejection and authorization', () => {
  const stages = codeFixSteps({ id, fix: sampleFix })
  expect(stages[3].state).toBe('done')
  expect(stages[4].state).toBe('waiting')
  expect(codeFixSteps({ id, fix: { ...sampleFix, status: 'refused' } })[3].state).toBe('failed')
  const rejected = codeFixSteps({ id, fix: { ...sampleFix, status: 'rejected' } })
  expect(rejected[3].state).toBe('done')
  expect(rejected[4].state).toBe('failed')
  expect(codeFixSteps({ id, fix: { ...sampleFix, approved_by: 'reviewer' } })[4].state).toBe('done')
})
it.each([
  ['testing', 'current'],
  ['proven', 'done'],
  ['not_proven', 'failed'],
] as const)('reports %s independently', (status, state) => {
  const steps = codeFixSteps({
    id,
    fix: {
      ...sampleFix,
      status,
      draft_hash: null,
      pull_request: { url: 'https://example.org', merged: true, checks: 'passed' },
    },
  })
  expect(steps[5].state).toBe(state)
  expect(steps[5].detail).toMatch(/missing|running/i)
  expect(steps[3].state).toBe('waiting')
  expect(steps[4].state).toBe('waiting')
  expect(steps[6].state).toBe('waiting')
})
it('does not treat a failed run as reproduction or successful proof', () => {
  const run = { ok: false, summary: 'Setup failed', output: '' }
  expect(
    codeFixSteps({ id, fix: { ...sampleFix, runs: { ...sampleFix.runs, new_test_before: run } } })[5].state,
  ).toBe('waiting')
})
it.each([
  ['restart', 'inventory', time],
  ['rollback', 'inventory', time],
  ['rollout', 'inventory', '2020-01-01T00:00:00Z'],
  ['rollout', 'catalog', time],
  ['rollout', 'inventory', time],
])('leaves deployment waiting for %s on %s', (kind, service, at) => {
  const investigation = {
    ...demoRun,
    considered_changes: [
      { kind, service, at, evidence_id: null, reason: 'change', verdict: 'coincidental' as const },
    ],
  }
  expect(codeFixSteps({ ...context, investigation })[6].state).toBe('waiting')
})

it('uses only matching alerts, ignoring a window boundary or invalid date', async () => {
  const { s7PackAlerts } = await import('@/mocks/s7')
  const alert = { ...s7PackAlerts[0], incident_id: demoRun.incident_id, started_at: time }
  const incident = { ...context.incident, window_start: '2020-01-01T00:00:00Z' }
  const alerts = [...s7PackAlerts, { ...alert, started_at: 'invalid' }]
  expect(codeFixSteps({ ...context, incident, alerts })[1].state).toBe('waiting')
  expect(codeFixSteps({ ...context, incident, alerts: [...alerts, alert] })[1].at).toBe(time)
})
it('uses human review time only for the reviewed answer', () => {
  const review = {
    at: time,
    user: { id: 'u', name: 'Reviewer' },
    verdict: 'confirm' as const,
    note: null,
    corrected_service: null,
    corrected_category: null,
  }
  const investigation = { ...demoRun, hypotheses: [{ ...lead(), status: 'human_confirmed' as const, review }] }
  expect(codeFixSteps({ ...context, investigation })[2]).toMatchObject({ state: 'done', at: time })
  expect(codeFixSteps({ ...context, investigation: { ...investigation, status: 'failed' } })[2].state).toBe(
    'waiting',
  )
})
it('does not reuse another incident’s generated comparison in the dedicated diagnosis', async () => {
  const { mockGetSecondOpinion } = await import('@/mocks/challenge')
  expect(await mockGetSecondOpinion(id)).toMatchObject({ status: 'cannot_compare', rivals: [], compared: 0 })
})
