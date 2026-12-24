/**
 * The facts of INC-0017, the run the landing page tells. Copied from the live API on 2026-12-23, with GET
 * requests only, and stored here so the landing page works with the backend switched off:
 *
 *   GET /api/incidents/INC-0017                                   incident and its alerts
 *   GET /api/investigations/277d1cde-758a-4770-82ef-d2918505b922  the run: hypothesis, model, citations
 *   GET /api/evidence?investigation_id=277d1cde-…                 evidence items E-…
 *   GET /api/incidents/INC-0017/actions                           the rollback, its approval and verification
 *   GET /api/audit                                                the earlier rollback, verified before this one
 *   GET /api/incidents/INC-0018                                   the second round's own alerts
 *
 * Every value sits beside its source: an evidence ID, an alert ID or the record it came from, with the field.
 * Write nothing on the landing page that is not here or in the evaluation report. Times here are UTC, as
 * stored; the page shows none of them.
 *
 * This incident is a fault we injected into our own test shop (ShopLite): payment 1.5.0 was built broken on
 * purpose. The landing page says so.
 */

export type EvidenceId = `E-${'M' | 'L' | 'T' | 'K' | 'C' | 'V'}-${string}`

export type Source =
  | { kind: 'evidence'; id: EvidenceId; field: string }
  | { kind: 'alert'; id: string; field: string }
  | { kind: 'incident'; id: `INC-${string}`; field: string }
  | { kind: 'audit'; id: string; field: string }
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

const INVESTIGATION = '277d1cde-758a-4770-82ef-d2918505b922'
const HYPOTHESIS = '8b6b0f60-aa38-4b5e-84b9-d2dd2778205b'
const ACTION = '53a71415-dc4a-4990-9feb-600f4251a059'
const APPROVAL = '1568ecd9-df3d-4aec-a380-cc59227874cb'

const incident = (field: string, id: `INC-${string}` = 'INC-0017'): Source => ({ kind: 'incident', id, field })
const evidence = (id: EvidenceId, field: string): Source => ({ kind: 'evidence', id, field })
const alert = (id: string): Source => ({ kind: 'alert', id, field: 'service, name, severity, description, starts_at' })
const investigation = (field: string): Source => ({ kind: 'investigation', id: INVESTIGATION, field })
const hypothesis = (field: string): Source => ({ kind: 'hypothesis', id: HYPOTHESIS, field })
const action = (field: string): Source => ({ kind: 'action', id: ACTION, field })
const approval = (field: string): Source => ({ kind: 'approval', id: APPROVAL, field })
/** An audit log entry, by the ID of the action it records. */
const audit = (actionId: string, field: string): Source => ({ kind: 'audit', id: actionId, field })

export const INC17 = {
  incident: {
    id: { value: 'INC-0017', source: incident('id') },
    alertCount: { value: 4, source: incident('alert_count') },
    services: { value: ['payment', 'gateway', 'order'], source: incident('services') },
    firstAlertAt: { value: '2026-12-13T12:21:58Z', source: incident('first_alert_at') },
    lastAlertAt: { value: '2026-12-13T12:23:02.873202Z', source: incident('last_alert_at') },
  },

  /** In the order they started. */
  alerts: [
    {
      value: {
        service: 'payment',
        name: 'ProbeFailing',
        severity: 'warning',
        description: '3 failed probes within 60 s on pod payment-b85b4687d-xbkm4',
        startsAt: '2026-12-13T12:21:58Z',
        ratioPercent: null,
      },
      source: alert('69b4f316-ff73-4df9-869c-7e8f0741f2f7'),
    },
    {
      value: {
        service: 'payment',
        name: 'HighErrorRate',
        severity: 'critical',
        description: 'payment 5xx ratio 31.28% > 5% for 1m',
        startsAt: '2026-12-13T12:22:52.873202Z',
        ratioPercent: 31.28,
      },
      source: alert('fb982c4e-1169-498c-87a6-58720e9d3c75'),
    },
    {
      value: {
        service: 'gateway',
        name: 'HighErrorRate',
        severity: 'critical',
        description: 'gateway 5xx ratio 14.84% > 5% for 1m',
        startsAt: '2026-12-13T12:23:02.873202Z',
        ratioPercent: 14.84,
      },
      source: alert('ee1c56e8-c28c-41ed-8a64-70b26b15ed66'),
    },
    {
      value: {
        service: 'order',
        name: 'HighErrorRate',
        severity: 'critical',
        description: 'order 5xx ratio 46.84% > 5% for 1m',
        startsAt: '2026-12-13T12:23:02.873202Z',
        ratioPercent: 46.84,
      },
      source: alert('37dc6af5-5ed7-4179-a258-d70ade746bf1'),
    },
  ] satisfies readonly Fact<AlertRow>[],

  /**
   * We ran the fault twice that day. The alerts, the incident and the cause on the page are the first round's;
   * the approval, rollback and recovery are the second round's, after an earlier rollback (action 36bad4e1,
   * no longer in the actions table, only in the audit log) had been verified. Payment 1.5.0 went out again as
   * revision 28, and that round's alerts opened their own incident, INC-0018.
   */
  rounds: {
    earlierRollbackVerifiedAt: {
      value: '2026-12-13T13:33:47.501997Z',
      source: audit('36bad4e1-e271-463d-8e6a-acd1642cd62b', 'entry 38: action.verified, outcome verified, at'),
    },
    secondRolloutRevision: { value: 28, source: action('dry_run_diff.expected.from_revision (image payment-1.5.0)') },
    secondIncident: { value: 'INC-0018', source: incident('id', 'INC-0018') },
    secondIncidentFirstAlertAt: { value: '2026-12-13T13:36:08Z', source: incident('first_alert_at', 'INC-0018') },
  },

  investigation: {
    /** Started by a person (trigger "manual"), like the dry run, the approval and the rollback after it. */
    trigger: { value: 'manual', source: investigation('trigger') },
    startedAt: { value: '2026-12-13T13:04:23.645049Z', source: investigation('started_at') },
    finishedAt: { value: '2026-12-13T13:06:15.056445Z', source: investigation('finished_at') },
    /** The first model call timed out (HTTP 504) and was retried; the retry answered. */
    timedOutCalls: { value: 1, source: investigation('llm_calls[0] (attempt 1, http_error 504)') },
  },

  cause: {
    service: { value: 'payment', source: hypothesis('service') },
    category: { value: 'deployment_regression', source: hypothesis('category') },
    confidenceLevel: { value: 'high', source: hypothesis('confidence.level') },
    confidenceScore: { value: 0.985, source: hypothesis('confidence.score') },
    citations: { value: 4, source: hypothesis('citations (count)') },
    citationsVerified: { value: 4, source: hypothesis('citations[].verification = verified (count)') },
    model: { value: 'gemini-3.6-flash', source: investigation('model') },
  },

  change: {
    at: { value: '2026-12-13T12:21:51.794957Z', source: evidence('E-C-001', 'ts_start') },
    fromVersion: { value: '1.4.0', source: evidence('E-C-001', 'summary.data.from (shoplite:payment-1.4.0)') },
    toVersion: { value: '1.5.0', source: evidence('E-C-001', 'summary.data.to (shoplite:payment-1.5.0)') },
  },

  log: {
    line: { value: 'Charge failed: rounding error for currency USD', source: evidence('E-L-003', 'summary.data.examples[0].line') },
    firstSeen: { value: '2026-12-13T12:22:23Z', source: evidence('E-L-003', 'summary.data.first_seen') },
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
    older: {
      version: { value: '1.4.0', source: evidence('E-V-001', 'summary.data (key)') },
      requests: { value: 12917, source: evidence('E-V-001', 'summary.data["1.4.0"].requests') },
      ratio5xx: { value: 0, source: evidence('E-V-001', 'summary.data["1.4.0"].ratio_5xx') },
    },
    newer: {
      version: { value: '1.5.0', source: evidence('E-V-001', 'summary.data (key)') },
      requests: { value: 11310, source: evidence('E-V-001', 'summary.data["1.5.0"].requests') },
      ratio5xx: { value: 0.6087, source: evidence('E-V-001', 'summary.data["1.5.0"].ratio_5xx') },
    },
  },

  review: {
    verdict: { value: 'confirm', source: hypothesis('review.verdict') },
    at: { value: '2026-12-13T13:09:21.325485Z', source: hypothesis('review.at') },
  },

  approval: {
    decision: { value: 'approve', source: approval('decision') },
    typedTarget: { value: 'payment', source: approval('typed_target') },
    at: { value: '2026-12-13T13:44:43.025744Z', source: approval('created_at') },
  },

  /** The image lines of the dry run the approver read; the two annotation lines are left out. */
  dryRun: {
    lines: {
      value: ['- image (payment): shoplite:payment-1.5.0', '+ image (payment): shoplite:payment-1.4.0', '  replicas: 2 (unchanged)'],
      source: action('dry_run_diff.changes[0, 1, 6]'),
    },
    serverSide: { value: 'passed', source: action('dry_run_diff.dry_run_server_side') },
  },

  execution: {
    at: { value: '2026-12-13T13:48:39.155548Z', source: action('executed_at') },
    outcome: { value: 'succeeded', source: action('result.outcome') },
  },

  verification: {
    services: { value: ['payment', 'order', 'gateway'], source: action('verification.request.services') },
    maxErrorRatio: { value: 0.01, source: action('verification.thresholds.error_ratio') },
    maxP95Seconds: { value: 0.8, source: action('verification.thresholds.p95_s') },
    stableSeconds: { value: 30, source: action('verification.stable_s') },
    healthySince: { value: '2026-12-13T13:50:44.572316Z', source: action('verification.healthy_since') },
    verifiedAt: { value: '2026-12-13T13:51:15.841250Z', source: action('verified_at') },
    outcome: { value: 'verified', source: action('verification.outcome') },
  },
} as const
