/**
 * INC-0017 as the app holds it after the API's replies are read: its alerts, the investigation (one
 * considered change, rank 1 confirmed by a person at 13:09 and by remediation at 13:51) and its one
 * action (proposed 13:06, approved 13:44, executed 13:48, verified 13:51). Values are the live ones.
 */
import type { ActionRecord, Alert, EvidenceItem, Investigation } from '@/types/api'

const alert = (id: string, name: string, service: Alert['service'], severity: Alert['severity'], at: string, summary: string): Alert => ({
  id,
  incident_id: 'INC-0017',
  name,
  service,
  severity,
  status: 'resolved',
  started_at: at,
  received_at: at,
  ends_at: null,
  summary,
})

export const liveAlerts: Alert[] = [
  alert('a1', 'ProbeFailing', 'payment', 'warning', '2026-12-13T12:21:58Z', '3 failed probes within 60 s on pod payment-b85b4687d-xbkm4'),
  alert('a2', 'HighErrorRate', 'payment', 'critical', '2026-12-13T12:22:52.873202Z', 'payment 5xx ratio 31.28% > 5% for 1m'),
  alert('a3', 'HighErrorRate', 'gateway', 'critical', '2026-12-13T12:23:02.873202Z', 'gateway 5xx ratio 14.84% > 5% for 1m'),
  alert('a4', 'HighErrorRate', 'order', 'critical', '2026-12-13T12:23:02.873202Z', 'order 5xx ratio 46.84% > 5% for 1m'),
]

export const SK = { id: 'd3c3b75b-291e-4292-aee9-8f2b41d77793', name: 'SK (dev)' }

export const liveInvestigation = {
  id: '277d1cde-758a-4770-82ef-d2918505b922',
  incident_id: 'INC-0017',
  // The investigation's status is "done" now. At 13:04 it was not.
  status: 'done',
  mode: 'live',
  started_at: '2026-12-13T13:04:23.645049Z',
  finished_at: '2026-12-13T13:06:15.056445Z',
  created_at: '2026-12-13T13:04:23.645049Z',
  error: null,
  model: 'gemini-3.6-flash',
  degraded: false,
  degraded_reason: null,
  summary: 'At 12:21:51Z, payment rollout deployed version 1.5.0 which introduced a currency rounding error.',
  symptom_services: ['gateway', 'order'],
  uncertainty: null,
  data_gaps: [],
  considered_changes: [
    {
      change_event_id: 'b20b8bc0-46df-4d83-9f15-d48b75a22322',
      evidence_id: 'E-C-001',
      service: 'payment',
      kind: 'rollout',
      at: '2026-12-13T12:21:51.794957Z',
      verdict: 'likely_causal',
      reason:
        'Deployment rollout of payment 1.5.0 occurred at 12:21:51Z [E-C-001], immediately preceding error onset at 12:22:23Z [E-L-003], with errors occurring exclusively on version 1.5.0 [E-V-001].',
    },
  ],
  hypotheses: [
    {
      id: '8b6b0f60-aa38-4b5e-84b9-d2dd2778205b',
      rank: 1,
      suspected_service: 'payment',
      fault_category: 'deployment_regression',
      mechanism: 'Deployment E-C-001 updated payment to version 1.5.0 at 12:21:51Z [E-C-001].',
      causality_note: null,
      confirm_by: null,
      // Now. It became this at 13:51, after the action was verified.
      status: 'confirmed_by_remediation',
      confidence: 'high',
      confidence_score: 0.985,
      confidence_breakdown: null,
      missing_evidence: [],
      supporting_evidence: [
        { evidence_id: 'E-C-001', claim: 'Payment was updated to 1.5.0.', verification: 'verified' },
        { evidence_id: 'E-L-003', claim: 'Payment logged new errors.', verification: 'verified' },
      ],
      contradicting_evidence: [],
      allowed_verdicts: [],
      review: { verdict: 'confirm', corrected_service: null, corrected_category: null, note: null, user: SK, at: '2026-12-13T13:09:21.325485Z' },
    },
  ],
  evidence_ids: ['E-C-001', 'E-L-003', 'E-V-001'],
  coverage: {},
  llm_calls: [],
  hallucinated_dropped: 0,
} as unknown as Investigation

export const liveChangeEvidence = {
  id: 'E-C-001',
  investigation_id: liveInvestigation.id,
  type: 'change',
  service: 'payment',
  ts_start: '2026-12-13T12:21:51.794957Z',
  ts_end: '2026-12-13T12:21:51.794957Z',
  summary: {
    at: '2026-12-13T12:21:51Z',
    data: { to: 'shoplite:payment-1.5.0', from: 'shoplite:payment-1.4.0', kind: 'rollout', object: 'Deployment/payment', revision: 26 },
    text: 'Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 26',
  },
  query: '',
  source_url: null,
} as unknown as EvidenceItem

export const liveAction = {
  id: '53a71415-dc4a-4990-9feb-600f4251a059',
  incident_id: 'INC-0017',
  hypothesis_id: '8b6b0f60-aa38-4b5e-84b9-d2dd2778205b',
  investigation_id: liveInvestigation.id,
  action_id: 'rollback_deployment',
  target: 'payment',
  params: {},
  // Now. It was "proposed" until 13:44.
  status: 'verified',
  risk: 'low',
  rationale: 'Rollback payment to version 1.4.0 will revert the regression introduced in 1.5.0.',
  expected_effect: 'Payment 5xx ratio will drop to zero.',
  dry_run_diff: null,
  action_hash: 'e5bc2c693570bdbc99cbca555d8174da872458ad35975e0adc9a9cb000f8f191',
  latest_approval: {
    id: '1568ecd9-df3d-4aec-a380-cc59227874cb',
    action_id: '53a71415-dc4a-4990-9feb-600f4251a059',
    user_id: SK.id,
    decision: 'approve',
    reason: null,
    typed_target: 'payment',
    action_hash: 'e5bc2c693570bdbc99cbca555d8174da872458ad35975e0adc9a9cb000f8f191',
    nonce: 'n',
    expires_at: '2026-12-13T13:49:43Z',
    created_at: '2026-12-13T13:44:43.025744Z',
  },
  result: { outcome: 'succeeded', code: null, reason: null, replayed: false, duration_s: 50.3, from_revision: 28, to_revision: 27, new_revision: 29 },
  verification: {
    outcome: 'verified',
    reason: 'payment, order, gateway healthy for 30 s: 5xx < 1%, p95 < 0.8 s, no alert firing; payment pods 2/2 Ready on shoplite:payment-1.4.0',
    hypothesis_status: 'confirmed_by_remediation',
    started_at: '2026-12-13T13:48:39.596796Z',
    finished_at: '2026-12-13T13:51:15.841250Z',
  },
  executed_at: '2026-12-13T13:48:39.155548Z',
  verified_at: '2026-12-13T13:51:15.841250Z',
  created_at: '2026-12-13T13:06:14.999615Z',
} as unknown as ActionRecord
