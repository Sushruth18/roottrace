/**
 * The facts of INC-0030, the run the landing page tells. Copied from the live API on 2026-12-25, with GET
 * requests only, and stored here so the landing page works with the backend switched off:
 *
 *   GET /api/incidents/INC-0030                                   incident and its alerts
 *   GET /api/investigations/875d0422-a17f-49ea-9e09-debfd7b530a5  the run: hypothesis, model, citations
 *   GET /api/evidence?investigation_id=875d0422-…                 evidence items E-…
 *   GET /api/incidents/INC-0030/actions                           the rollback, its approval and verification
 *
 * Every value sits beside its source: an evidence ID, an alert ID or the record it came from, with the field.
 * Write nothing on the landing page that is not here or in the evaluation report. Times here are UTC, as
 * stored; the record cards show them in IST.
 *
 * One clean round: one release, one investigation that started by itself, one Gemini call, one approval, one
 * rollback, verified. Nobody reviewed the cause (`review` is null): a person approved the fix, and that is all
 * the page may say a person did.
 *
 * This incident is a fault we injected into our own test shop (ShopLite): payment 1.5.0 was built broken on
 * purpose. The landing page says so.
 */

export type EvidenceId = `E-${'M' | 'L' | 'T' | 'K' | 'C' | 'V'}-${string}`

export type Source =
  | { kind: 'evidence'; id: EvidenceId; field: string }
  | { kind: 'alert'; id: string; field: string }
  | { kind: 'incident'; id: `INC-${string}`; field: string }
  | { kind: 'investigation'; id: string; field: string }
  | { kind: 'hypothesis'; id: string; field: string }
  | { kind: 'action'; id: string; field: string }
  | { kind: 'approval'; id: string; field: string }

export interface Fact<T> {
  readonly value: T
  readonly source: Source
}

export interface AlertRow {
  service: string
  name: string
  severity: 'critical' | 'warning'
  /** The alert's own description, as it arrived. */
  description: string
  startsAt: string
  /** The 5xx ratio the description gives, in percent; null for an alert that gives none. */
  ratioPercent: number | null
}

export interface Span {
  service: string
  operation: string
  status: number
}

const INVESTIGATION = '875d0422-a17f-49ea-9e09-debfd7b530a5'
const HYPOTHESIS = 'd6f54849-a51a-4b76-a2fa-1617d007cf14'
const ACTION = '9afbbc08-0eee-447a-8782-8e5d5cfadcb0'
const APPROVAL = '691870f9-7b3d-46f5-80bf-cfa1fe3a0c3c'

const incident = (field: string): Source => ({ kind: 'incident', id: 'INC-0030', field })
const evidence = (id: EvidenceId, field: string): Source => ({ kind: 'evidence', id, field })
const alert = (id: string): Source => ({ kind: 'alert', id, field: 'service, name, severity, description, starts_at' })
const investigation = (field: string): Source => ({ kind: 'investigation', id: INVESTIGATION, field })
const hypothesis = (field: string): Source => ({ kind: 'hypothesis', id: HYPOTHESIS, field })
const action = (field: string): Source => ({ kind: 'action', id: ACTION, field })
const approval = (field: string): Source => ({ kind: 'approval', id: APPROVAL, field })

export const INC30 = {
  incident: {
    id: { value: 'INC-0030', source: incident('id') },
    alertCount: { value: 4, source: incident('alert_count') },
    services: { value: ['payment', 'order', 'gateway'], source: incident('services') },
    firstAlertAt: { value: '2026-12-24T12:35:41Z', source: incident('first_alert_at') },
    lastAlertAt: { value: '2026-12-24T12:36:52.873202Z', source: incident('last_alert_at') },
  },

  /** In the order they started, as the API lists them. */
  alerts: [
    {
      value: {
        service: 'payment',
        name: 'ProbeFailing',
        severity: 'warning',
        description: '3 failed probes within 60 s on pod payment-5644989cf4-xrlrz',
        startsAt: '2026-12-24T12:35:41Z',
        ratioPercent: null,
      },
      source: alert('0f59ae55-558c-49a4-8f90-b94d421eee0a'),
    },
    {
      value: {
        service: 'order',
        name: 'HighErrorRate',
        severity: 'critical',
        description: 'order 5xx ratio 40.38% > 5% for 1m',
        startsAt: '2026-12-24T12:36:42.873202Z',
        ratioPercent: 40.38,
      },
      source: alert('91ea2275-001b-4a69-892e-54a77f83c018'),
    },
    {
      value: {
        service: 'payment',
        name: 'HighErrorRate',
        severity: 'critical',
        description: 'payment 5xx ratio 36.69% > 5% for 1m',
        startsAt: '2026-12-24T12:36:42.873202Z',
        ratioPercent: 36.69,
      },
      source: alert('27120296-496f-416a-8815-0a13db03a4ab'),
    },
    {
      value: {
        service: 'gateway',
        name: 'HighErrorRate',
        severity: 'critical',
        description: 'gateway 5xx ratio 16.49% > 5% for 1m',
        startsAt: '2026-12-24T12:36:52.873202Z',
        ratioPercent: 16.49,
      },
      source: alert('9e7d8b9a-ac12-43ff-a56e-77c4a94f4fa8'),
    },
  ] satisfies readonly Fact<AlertRow>[],

  investigation: {
    trigger: { value: 'auto', source: investigation('trigger') },
    startedAt: { value: '2026-12-24T12:37:20.130677Z', source: investigation('started_at') },
    finishedAt: { value: '2026-12-24T12:38:04.499831Z', source: investigation('finished_at') },
    modelCalls: { value: 1, source: investigation('llm_calls (count; attempt 1, status ok)') },
  },

  cause: {
    service: { value: 'payment', source: hypothesis('service') },
    category: { value: 'deployment_regression', source: hypothesis('category') },
    confidenceLevel: { value: 'high', source: hypothesis('confidence.level') },
    confidenceScore: { value: 0.985, source: hypothesis('confidence.score') },
    citations: { value: 7, source: hypothesis('citations (count)') },
    citationsVerified: { value: 7, source: hypothesis('citations[].verification = verified (count)') },
    model: { value: 'gemini-3.6-flash', source: investigation('model') },
    /** Nobody confirmed or rejected the cause. */
    review: { value: null, source: hypothesis('review') },
  },

  change: {
    at: { value: '2026-12-24T12:35:34.132472Z', source: evidence('E-C-001', 'ts_start, ts_end') },
    service: { value: 'payment', source: evidence('E-C-001', 'service') },
    text: {
      value: 'Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 36',
      source: evidence('E-C-001', 'summary.text'),
    },
    fromVersion: { value: '1.4.0', source: evidence('E-C-001', 'summary.data.from (shoplite:payment-1.4.0)') },
    toVersion: { value: '1.5.0', source: evidence('E-C-001', 'summary.data.to (shoplite:payment-1.5.0)') },
  },

  log: {
    from: { value: '2026-12-24T12:36:07.354436Z', source: evidence('E-L-003', 'ts_start') },
    to: { value: '2026-12-24T12:37:18.946418Z', source: evidence('E-L-003', 'ts_end') },
    service: { value: 'payment', source: evidence('E-L-003', 'service') },
    text: {
      value: "New template 'Charge failed: rounding error for currency USD'",
      source: evidence('E-L-003', 'summary.text'),
    },
    line: { value: 'Charge failed: rounding error for currency USD', source: evidence('E-L-003', 'summary.data.examples[0].line') },
    windowCount: { value: 177, source: evidence('E-L-003', 'summary.data.count_window') },
    priorWindowCount: { value: 0, source: evidence('E-L-003', 'summary.data.count_prior_window') },
  },

  trace: {
    spans: {
      value: [
        { service: 'gateway', operation: 'POST /api/orders', status: 502 },
        { service: 'order', operation: 'POST /orders', status: 502 },
        { service: 'payment', operation: 'POST /charge', status: 500 },
      ],
      source: evidence('E-T-002', 'summary.data.spans[][0..2]'),
    } satisfies Fact<readonly Span[]>,
  },

  versionSplit: {
    from: { value: '2026-12-24T11:50:00Z', source: evidence('E-V-001', 'ts_start') },
    to: { value: '2026-12-24T12:37:20Z', source: evidence('E-V-001', 'ts_end') },
    service: { value: 'payment', source: evidence('E-V-001', 'service') },
    text: { value: 'payment requests, 5xx ratio and p95 by pod version', source: evidence('E-V-001', 'summary.text') },
    older: {
      version: { value: '1.4.0', source: evidence('E-V-001', 'summary.data (key)') },
      requests: { value: 9958, source: evidence('E-V-001', 'summary.data["1.4.0"].requests') },
      ratio5xx: { value: 0, source: evidence('E-V-001', 'summary.data["1.4.0"].ratio_5xx') },
    },
    newer: {
      version: { value: '1.5.0', source: evidence('E-V-001', 'summary.data (key)') },
      requests: { value: 262, source: evidence('E-V-001', 'summary.data["1.5.0"].requests') },
      ratio5xx: { value: 0.6533, source: evidence('E-V-001', 'summary.data["1.5.0"].ratio_5xx') },
    },
  },

  approval: {
    decision: { value: 'approve', source: approval('decision') },
    typedTarget: { value: 'payment', source: approval('typed_target') },
    at: { value: '2026-12-24T12:45:17.229828Z', source: approval('created_at') },
  },

  /** The image lines of the dry run the approver read; the annotation lines are left out. */
  dryRun: {
    lines: {
      value: ['- image (payment): shoplite:payment-1.5.0', '+ image (payment): shoplite:payment-1.4.0', '  replicas: 2 (unchanged)'],
      source: action('dry_run_diff.changes[0, 1, 6]'),
    },
    serverSide: { value: 'passed', source: action('dry_run_diff.dry_run_server_side') },
  },

  execution: {
    at: { value: '2026-12-24T12:46:07.296934Z', source: action('executed_at') },
    outcome: { value: 'succeeded', source: action('result.outcome') },
  },

  verification: {
    services: { value: ['payment', 'order', 'gateway'], source: action('verification.request.services') },
    maxErrorRatio: { value: 0.01, source: action('verification.thresholds.error_ratio') },
    maxP95Seconds: { value: 0.8, source: action('verification.thresholds.p95_s') },
    stableSeconds: { value: 30, source: action('verification.stable_s') },
    healthySince: { value: '2026-12-24T12:48:12.805051Z', source: action('verification.healthy_since') },
    verifiedAt: { value: '2026-12-24T12:48:43.766538Z', source: action('verified_at') },
    outcome: { value: 'verified', source: action('verification.outcome') },
  },
} as const
