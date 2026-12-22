// Action records shaped like GET /api/incidents/{id}/actions (INC-0017's rollback), for tests.
import { s7IncidentId } from '@/mocks/s7'
import type { ActionRecord, ActionVerification } from '@/types/api'

export const ACTION_ID = '53a71415-dc4a-4990-9feb-600f4251a059'
export const ACTION_HASH = 'e5bc2c693570bdbc99cbca555d8174da872458ad35975e0adc9a9cb000f8f191'

export const DRY_RUN_DIFF = {
  resource: 'Deployment/payment',
  namespace: 'shop',
  from_revision: 28,
  to_revision: 27,
  replicas: 2,
  dry_run_server_side: 'passed',
  warnings: [],
  changes: [
    '- image (payment): shoplite:payment-1.5.0',
    '+ image (payment): shoplite:payment-1.4.0',
    '  replicas: 2 (unchanged)',
  ],
  expected: {
    from_revision: 28,
    to_revision: 27,
    from_images: { payment: 'shoplite:payment-1.5.0' },
    to_images: { payment: 'shoplite:payment-1.4.0' },
  },
}

export function makeAction(over: Partial<ActionRecord> = {}): ActionRecord {
  return {
    id: ACTION_ID,
    incident_id: s7IncidentId,
    hypothesis_id: 'hyp-1',
    investigation_id: 'inv-1',
    action_id: 'rollback_deployment',
    target: 'payment',
    params: {},
    status: 'dry_run_done',
    risk: 'low',
    rationale: 'Rolling payment back to 1.4.0 removes the rounding regression.',
    expected_effect: 'Payment 5xx drops to zero.',
    dry_run_diff: DRY_RUN_DIFF,
    action_hash: ACTION_HASH,
    latest_approval: null,
    result: null,
    verification: null,
    executed_at: null,
    verified_at: null,
    created_at: '2026-12-13T13:40:00Z',
    ...over,
  }
}

export const APPROVAL = {
  id: 'apr-1',
  action_id: ACTION_ID,
  user_id: 'd3c3b75b-291e-4292-aee9-8f2b41d77793',
  decision: 'approve' as const,
  reason: 'Rounding regression confirmed in payment 1.5.0.',
  typed_target: 'payment',
  action_hash: ACTION_HASH,
  nonce: 'n',
  expires_at: '2026-12-13T13:49:43Z',
  created_at: '2026-12-13T13:44:43Z',
}

export const EXECUTED = {
  executed_at: '2026-12-13T13:48:39Z',
  result: { outcome: 'succeeded', code: null, reason: null, replayed: false, duration_s: 50.3 },
}

export function verification(over: Partial<ActionVerification> = {}): ActionVerification {
  return {
    outcome: null,
    reason: null,
    next_step: null,
    started_at: '2026-12-13T13:48:39Z',
    deadline_at: '2026-12-13T13:53:39Z',
    finished_at: null,
    next_check_at: '2026-12-13T13:48:49Z',
    healthy_since: null,
    interval_s: 10,
    stable_s: 30,
    timeout_s: 300,
    thresholds: { error_ratio: 0.01, p95_s: 0.8 },
    samples: [
      { at: '2026-12-13T13:48:39Z', service: 'payment', err_ratio: 0.617, p95_s: 0.078, alerts: ['HighErrorRate'] },
      { at: '2026-12-13T13:48:39Z', service: 'order', err_ratio: null, p95_s: null, alerts: [] },
    ],
    checks: [],
    blockers: [],
    ...over,
  }
}

/** Past the deadline on any real clock, so a countdown reads zero. */
export const LONG_PAST = '2020-01-01T00:00:00Z'
