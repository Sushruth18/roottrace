import type {
  ActionRecord,
  Alert,
  AuditActor,
  AuditLogEntry,
  CandidatePrior,
  CoverageMatrix,
  EvidenceId,
  EvidenceItem,
  EvidenceType,
  HypothesisView,
  IncidentSummary,
  IncidentTopology,
  Investigation,
  InvestigationResult,
  InvestigationSummary,
  LlmCall,
  Service,
} from '@/types/api'

/**
 * Self-contained S7 mock data derived directly from:
 * - backend/app/ai/fixtures/s7_minimal_pack.json
 * - backend/app/ai/fixtures/s7_example_answer.json
 */

interface RawPackEvidence {
  id: EvidenceId
  type: EvidenceType
  service: Service
  /** The moment an event happened (the summary's "at"). */
  at?: string
  /** The span of a series or a repeated event. */
  from?: string
  to?: string
  /** The one-line text, as the backend writes it. */
  summary: string
  /** Everything else, under summary.data, with the keys the live API uses. */
  data: Record<string, unknown>
}

export const s7InvestigationId = 'INV-0001'
export const s7IncidentId = 'INC-0001'

export const s7PackAlerts: Alert[] = [
  {
    id: 'ALT-0001',
    incident_id: s7IncidentId,
    name: 'HighErrorRate',
    service: 'gateway',
    severity: 'critical',
    status: 'firing',
    started_at: '2026-11-30T10:09:20Z',
    received_at: '2026-11-30T10:09:30Z',
    ends_at: null,
    summary: 'gateway 5xx ratio 7.9% > 2% for 1m',
  },
  {
    id: 'ALT-0002',
    incident_id: s7IncidentId,
    name: 'HighErrorRate',
    service: 'order',
    severity: 'critical',
    status: 'firing',
    started_at: '2026-11-30T10:09:25Z',
    received_at: '2026-11-30T10:09:35Z',
    ends_at: null,
    summary: 'order 5xx ratio 15.8% > 2% for 1m',
  },
  {
    id: 'ALT-0003',
    incident_id: s7IncidentId,
    name: 'HighErrorRate',
    service: 'payment',
    severity: 'critical',
    status: 'firing',
    started_at: '2026-11-30T10:09:30Z',
    received_at: '2026-11-30T10:09:40Z',
    ends_at: null,
    summary: 'payment 5xx ratio 18.4% > 2% for 1m',
  },
  {
    id: 'ALT-0004',
    incident_id: s7IncidentId,
    name: 'LatencyP95High',
    service: 'gateway',
    severity: 'warning',
    status: 'firing',
    started_at: '2026-11-30T10:10:05Z',
    received_at: '2026-11-30T10:10:15Z',
    ends_at: null,
    summary: 'gateway p95 latency 910ms > 800ms for 2m',
  },
]

const rawPackEvidence: RawPackEvidence[] = [
  {
    id: 'E-C-001',
    type: 'change',
    service: 'catalog',
    at: '2026-11-30T10:05:10Z',
    summary: 'Deployment/catalog rollout: image catalog-2.3.0 -> catalog-2.3.1, revision 4',
    data: {
      kind: 'rollout',
      object: 'Deployment/catalog',
      from: 'shoplite:catalog-2.3.0',
      to: 'shoplite:catalog-2.3.1',
      commit: '4e9d1f0 catalog: cache product list',
      revision: 4,
    },
  },
  {
    id: 'E-C-002',
    type: 'change',
    service: 'payment',
    at: '2026-11-30T10:07:12Z',
    summary: 'Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 7',
    data: {
      kind: 'rollout',
      object: 'Deployment/payment',
      from: 'shoplite:payment-1.4.0',
      to: 'shoplite:payment-1.5.0',
      commit: 'a1b2c3d payment: refactor currency rounding',
      revision: 7,
    },
  },
  {
    id: 'E-K-001',
    type: 'k8s_event',
    service: 'payment',
    at: '2026-11-30T10:07:58Z',
    from: '2026-11-30T10:07:12Z',
    to: '2026-11-30T10:07:58Z',
    summary: 'ScalingReplicaSet on Deployment/payment, 4 times',
    data: {
      count: 4,
      object: 'Deployment/payment',
      first_at: '2026-11-30T10:07:12Z',
      last_at: '2026-11-30T10:07:58Z',
      first_message: 'Scaled up replica set payment-7c9f5d to 1',
      last_message: 'Scaled down replica set payment-5b8d4c to 0',
    },
  },
  {
    id: 'E-K-002',
    type: 'k8s_event',
    service: 'payment',
    at: '2026-11-30T10:07:30Z',
    from: '2026-11-30T10:07:30Z',
    to: '2026-11-30T10:07:44Z',
    summary: 'Started on Pod/payment-7c9f5d-x2k8m, 2 times',
    data: {
      count: 2,
      object: 'Pod/payment-7c9f5d-x2k8m',
      first_at: '2026-11-30T10:07:30Z',
      last_at: '2026-11-30T10:07:44Z',
      first_message: 'Started container payment',
      last_message: 'Started container payment',
    },
  },
  {
    id: 'E-K-003',
    type: 'k8s_event',
    service: 'catalog',
    at: '2026-11-30T10:05:52Z',
    from: '2026-11-30T10:05:10Z',
    to: '2026-11-30T10:05:52Z',
    summary: 'ScalingReplicaSet on Deployment/catalog, 4 times',
    data: {
      count: 4,
      object: 'Deployment/catalog',
      first_at: '2026-11-30T10:05:10Z',
      last_at: '2026-11-30T10:05:52Z',
      first_message: 'Scaled up replica set catalog-6d4b7c to 1',
      last_message: 'Scaled down replica set catalog-58c9d4 to 0',
    },
  },
  {
    id: 'E-M-001',
    type: 'metric',
    service: 'gateway',
    from: '2026-11-30T10:00:00Z',
    to: '2026-11-30T10:12:00Z',
    summary: 'gateway 5xx ratio (1m rate)',
    data: {
      z: 18.4,
      unit: 'ratio',
      onset: '2026-11-30T10:08:00Z',
      points: [['10:00', 0.002], ['10:04', 0.002], ['10:06', 0.002], ['10:08', 0.041], ['10:10', 0.079], ['10:12', 0.081]],
      window: { max: 0.081, mean: 0.047 },
      baseline: { max: 0.002, mean: 0.002 },
    },
  },
  {
    id: 'E-M-002',
    type: 'metric',
    service: 'order',
    from: '2026-11-30T10:00:00Z',
    to: '2026-11-30T10:12:00Z',
    summary: 'order 5xx ratio (1m rate)',
    data: {
      z: 61.2,
      unit: 'ratio',
      onset: '2026-11-30T10:08:00Z',
      points: [['10:00', 0.001], ['10:04', 0.001], ['10:06', 0.001], ['10:08', 0.083], ['10:10', 0.158], ['10:12', 0.161]],
      window: { max: 0.161, mean: 0.134 },
      baseline: { max: 0.001, mean: 0.001 },
    },
  },
  {
    id: 'E-M-003',
    type: 'metric',
    service: 'catalog',
    from: '2026-11-30T10:00:00Z',
    to: '2026-11-30T10:12:00Z',
    summary: 'catalog 5xx ratio (1m rate)',
    data: {
      z: 0.0,
      unit: 'ratio',
      points: [['10:00', 0.001], ['10:04', 0.001], ['10:06', 0.001], ['10:08', 0.001], ['10:10', 0.001], ['10:12', 0.001]],
      window: { max: 0.001, mean: 0.001 },
      baseline: { max: 0.001, mean: 0.001 },
    },
  },
  {
    id: 'E-M-004',
    type: 'metric',
    service: 'payment',
    from: '2026-11-30T10:00:00Z',
    to: '2026-11-30T10:12:00Z',
    summary: 'payment 5xx ratio (1m rate)',
    data: {
      z: 74.8,
      unit: 'ratio',
      onset: '2026-11-30T10:08:00Z',
      points: [['10:00', 0.0], ['10:04', 0.0], ['10:06', 0.0], ['10:08', 0.097], ['10:10', 0.184], ['10:12', 0.186]],
      window: { max: 0.186, mean: 0.15 },
      baseline: { max: 0.0, mean: 0.0 },
    },
  },
  {
    id: 'E-M-005',
    type: 'metric',
    service: 'payment',
    from: '2026-11-30T10:00:00Z',
    to: '2026-11-30T10:12:00Z',
    summary: 'payment CPU (cores), max per pod',
    data: {
      z: 0.9,
      unit: 'cores',
      points: [['10:00', 0.08], ['10:06', 0.09], ['10:08', 0.09], ['10:12', 0.1]],
      window: { max: 0.1, mean: 0.09 },
      baseline: { max: 0.09, mean: 0.085 },
    },
  },
  {
    id: 'E-M-006',
    type: 'metric',
    service: 'catalog',
    from: '2026-11-30T10:00:00Z',
    to: '2026-11-30T10:12:00Z',
    summary: 'catalog p95 latency (ms)',
    data: {
      z: 0.4,
      unit: 'ms',
      points: [['10:00', 41], ['10:04', 42], ['10:06', 44], ['10:08', 43], ['10:10', 42], ['10:12', 43]],
      window: { max: 44, mean: 42.8 },
      baseline: { max: 44, mean: 42.3 },
    },
  },
  {
    id: 'E-L-001',
    type: 'log_cluster',
    service: 'order',
    from: '2026-11-30T10:07:43Z',
    to: '2026-11-30T10:13:50Z',
    summary: "New template 'Payment call returned status <*> for order <*>'",
    data: {
      level: 'ERROR',
      is_new: true,
      first_seen: '2026-11-30T10:07:43Z',
      count_window: 398,
      count_prior_window: 0,
      examples: [
        { line: 'Payment call returned status 500 for order 88213', trace_id: '0ace836d19bb0148a21b5a878df58b3d' },
      ],
    },
  },
  {
    id: 'E-L-002',
    type: 'log_cluster',
    service: 'payment',
    from: '2026-11-30T10:07:41Z',
    to: '2026-11-30T10:13:52Z',
    summary: "New template 'Charge failed: rounding error for currency <*>'",
    data: {
      level: 'ERROR',
      is_new: true,
      first_seen: '2026-11-30T10:07:41Z',
      count_window: 412,
      count_prior_window: 0,
      examples: [
        { line: 'Charge failed: rounding error for currency JPY', trace_id: '7bcc82b9a5a99a579f11640d9feb3105' },
      ],
    },
  },
  {
    id: 'E-T-001',
    type: 'trace',
    service: 'gateway',
    at: '2026-11-30T10:03:12Z',
    summary: 'POST /checkout 200 in 184ms (before any change)',
    data: {
      kind: 'slow',
      trace_id: '3a51a9fe897d064a9445da0a1cb5f46d',
      spans: [
        ['gateway', 'POST /checkout', 200, { self_ms: 6.1, version: '3.1.0', duration_ms: 184 }],
        ['order', 'create_order', 200, { self_ms: 12.4, version: '4.0.0', duration_ms: 176 }],
        ['payment', 'charge', 200, { self_ms: 120.2, version: '1.4.0', duration_ms: 121 }],
        ['postgres', 'INSERT payments', 'ok', { self_ms: 0.8, duration_ms: 0.8 }],
      ],
    },
  },
  {
    id: 'E-T-002',
    type: 'trace',
    service: 'gateway',
    at: '2026-11-30T10:10:40Z',
    summary: 'POST /checkout 200 in 191ms',
    data: {
      kind: 'slow',
      trace_id: 'c2a4564f0846f1e549fef0d59024e853',
      spans: [
        ['gateway', 'POST /checkout', 200, { self_ms: 5.9, version: '3.1.0', duration_ms: 191 }],
        ['order', 'create_order', 200, { self_ms: 13.0, version: '4.0.0', duration_ms: 185 }],
        ['payment', 'charge', 200, { self_ms: 126.7, version: '1.5.0', duration_ms: 127 }],
        ['postgres', 'INSERT payments', 'ok', { self_ms: 0.9, duration_ms: 0.9 }],
      ],
    },
  },
  {
    id: 'E-T-003',
    type: 'trace',
    service: 'gateway',
    at: '2026-11-30T10:10:52Z',
    summary: 'POST /checkout 502 in 212ms; deepest error span is payment.charge',
    data: {
      kind: 'error',
      trace_id: '8e56adc2fa7c0b3ebe17eb7190d16f0d',
      spans: [
        ['gateway', 'POST /checkout', 502, { self_ms: 6.4, version: '3.1.0', duration_ms: 212 }],
        ['catalog', 'get_product', 200, { self_ms: 4.1, version: '2.3.1', duration_ms: 4.1 }],
        ['order', 'create_order', 500, { self_ms: 14.2, version: '4.0.0', duration_ms: 198 }],
        ['payment', 'charge', 500, { self_ms: 183.9, version: '1.5.0', duration_ms: 184 }],
      ],
    },
  },
  {
    id: 'E-V-001',
    type: 'version_split',
    service: 'payment',
    from: '2026-11-30T10:07:12Z',
    to: '2026-11-30T10:07:58Z',
    summary: 'payment requests, 5xx ratio and p95 by pod version',
    data: {
      '1.4.0': { requests: 1204, ratio_5xx: 0.0 },
      '1.5.0': { requests: 1187, ratio_5xx: 0.176 },
    },
  },
]

function mapPackEvidence(item: RawPackEvidence, investigationId: string): EvidenceItem {
  return {
    id: item.id,
    investigation_id: investigationId,
    type: item.type,
    service: item.service,
    ts_start: item.from ?? item.at ?? null,
    ts_end: item.to ?? item.at ?? null,
    // The live API's shape: the text, the moment of an event, and the values under "data".
    summary: { text: item.summary, ...(item.at ? { at: item.at } : {}), data: item.data },
    query: '',
    source_url: null,
  }
}

export const s7EvidenceItems: EvidenceItem[] = rawPackEvidence.map((item) =>
  mapPackEvidence(item, s7InvestigationId),
)

export const s7ExampleAnswer: InvestigationResult = {
  summary:
    'Checkout errors began right after payment moved from 1.4.0 to 1.5.0. Payment 1.5.0 fails charges in JPY and KRW with a new rounding error, and order and gateway return 5xx as a result. The catalog rollout two minutes earlier shows no change in catalog health.',
  symptom_services: ['gateway', 'order'],
  hypotheses: [
    {
      rank: 1,
      suspected_service: 'payment',
      fault_category: 'deployment_regression',
      mechanism:
        'Payment 1.5.0 mishandles amounts in zero-decimal currencies, raises a rounding error, returns 500 to order, and order returns 5xx to gateway on checkout.',
      supporting_evidence: [
        { evidence_id: 'E-C-002', claim: 'payment image changed 1.4.0 -> 1.5.0 at 10:07:12Z.' },
        { evidence_id: 'E-M-004', claim: 'payment 5xx ratio rose from 0 to about 18% from 10:08Z.' },
        {
          evidence_id: 'E-L-002',
          claim: 'A new error template about currency rounding appeared at 10:07:41Z, only on 1.5.0 pods.',
        },
        {
          evidence_id: 'E-T-003',
          claim: 'The deepest error span in a failed checkout is payment.charge on 1.5.0 with currency JPY.',
        },
        {
          evidence_id: 'E-V-001',
          claim: 'During the rollout, 1.5.0 pods returned 17.6% 5xx while 1.4.0 pods returned none.',
        },
      ],
      contradicting_evidence: [
        {
          evidence_id: 'E-T-002',
          claim: 'Some 1.5.0 charges succeed (USD), so the failure is partial, not total.',
        },
      ],
      missing_evidence: ['Code diff between payment 1.4.0 and 1.5.0 for currency handling.'],
      related_change_ids: ['E-C-002'],
      causality_note:
        'Errors start within 30s of the payment rollout, appear only on 1.5.0 pods in the version split, and the trace shows the error originates in payment, not upstream.',
      confidence: 'high',
      confirm_by:
        'Send a JPY checkout to a 1.4.0 pod and a 1.5.0 pod and compare responses, or diff currency rounding code between the two versions.',
    },
    {
      rank: 2,
      suspected_service: 'catalog',
      fault_category: 'deployment_regression',
      mechanism: 'Catalog 2.3.1 could return bad product prices that payment then rejects.',
      supporting_evidence: [
        {
          evidence_id: 'E-C-001',
          claim: 'catalog image changed 2.3.0 -> 2.3.1 at 10:05:10Z, shortly before errors.',
        },
      ],
      contradicting_evidence: [
        { evidence_id: 'E-M-003', claim: 'catalog 5xx and p95 latency are flat through the incident.' },
        {
          evidence_id: 'E-T-003',
          claim: 'catalog.get_product returns 200 in the failed checkout trace.',
        },
        {
          evidence_id: 'E-V-001',
          claim: 'Payment 1.4.0 pods saw the same catalog data and returned no errors.',
        },
      ],
      missing_evidence: [],
      related_change_ids: ['E-C-001'],
      causality_note:
        'Timing alone links this change; no catalog signal moved and errors only appear on payment 1.5.0.',
      confidence: 'low',
      confirm_by: 'Compare product prices returned by catalog 2.3.0 and 2.3.1 for a JPY item.',
    },
  ],
  considered_changes: [
    {
      evidence_id: 'E-C-001',
      verdict: 'coincidental',
      reason: 'Catalog metrics (E-M-003) are flat and payment 1.4.0 pods had no errors (E-V-001).',
    },
    {
      evidence_id: 'E-C-002',
      verdict: 'likely_causal',
      reason: 'Errors begin with the rollout and are confined to 1.5.0 pods (E-V-001, E-L-002).',
    },
  ],
  data_gaps: ['No code diff for payment 1.5.0.', 'No per-currency payment error metric.'],
  uncertainty:
    'If 1.5.0 also changed a dependency or config that affects rounding, a config rollback rather than an image rollback might be the real fix.',
  evidence_requests: [
    {
      tool: 'get_change_diff',
      service: 'payment',
      detail: 'Diff 1.4.0 -> 1.5.0 for currency and rounding code to confirm the mechanism.',
    },
  ],
  recommended_next_step:
    'Confirm with the on-call lead that the payment 1.5.0 rollback is acceptable, then approve the rollback.',
  proposed_action: {
    action_id: 'rollback_deployment',
    target: 'payment',
    rationale: '1.4.0 served the same traffic without errors (E-V-001).',
    expected_effect:
      'payment, order and gateway 5xx ratios return to their pre-10:07Z baseline within two minutes.',
    risk: 'low',
  },
}

const s7Hypotheses: HypothesisView[] = s7ExampleAnswer.hypotheses.map((h) => ({
  id: `HYP-000${h.rank}`,
  rank: h.rank,
  suspected_service: h.suspected_service,
  fault_category: h.fault_category,
  mechanism: h.mechanism,
  causality_note: h.causality_note,
  confirm_by: h.confirm_by,
  status: h.rank === 1 ? 'evidence_verified' : 'proposed',
  confidence: h.confidence,
  supporting_evidence: h.supporting_evidence.map((c) => ({
    ...c,
    verification: 'verified' as const,
  })),
  contradicting_evidence: (h.contradicting_evidence ?? []).map((c) => ({
    ...c,
    verification: 'contradicted' as const,
  })),
  missing_evidence: h.missing_evidence ?? [],
  related_change_ids: h.related_change_ids ?? [],
  allowed_verdicts: h.rank === 1 ? ['confirm', 'correct', 'reject'] : ['correct'],
  review: null,
  confidence_breakdown:
    h.rank === 1
      ? {
          verified_share: 1.0,
          scorer_agreement: 0.95,
          coverage: 0.85,
          model_label: 'high',
          contradiction_penalty: 0.05,
        }
      : {
          verified_share: 1.0,
          scorer_agreement: 0.25,
          coverage: 0.3,
          model_label: 'low',
          contradiction_penalty: 0.45,
        },
}))

export const s7Coverage: CoverageMatrix = {
  gateway: { metrics: 'available', logs: 'missing', traces: 'available', events: 'missing' },
  auth: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
  catalog: { metrics: 'available', logs: 'missing', traces: 'partial', events: 'missing' },
  order: { metrics: 'available', logs: 'available', traces: 'available', events: 'missing' },
  payment: { metrics: 'available', logs: 'available', traces: 'available', events: 'available' },
  inventory: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
  postgres: { metrics: 'missing', logs: 'missing', traces: 'partial', events: 'missing' },
}

export const s7Candidates: CandidatePrior[] = [
  { service: 'payment', score: 0.94, onset: '2026-11-30T10:07:41Z' },
  { service: 'order', score: 0.72, onset: '2026-11-30T10:07:43Z' },
  { service: 'gateway', score: 0.55, onset: '2026-11-30T10:08:00Z' },
]

export const s7Topology: IncidentTopology = {
  nodes: [
    { service: 'gateway', anomaly: 'critical', role: 'symptom' },
    { service: 'auth', anomaly: 'none', role: 'healthy' },
    { service: 'catalog', anomaly: 'none', role: 'healthy' },
    { service: 'order', anomaly: 'critical', role: 'symptom' },
    { service: 'inventory', anomaly: 'none', role: 'healthy' },
    { service: 'payment', anomaly: 'critical', role: 'origin' },
    { service: 'postgres', anomaly: 'none', role: 'healthy' },
  ],
  // Edges aligned with backend/app/telemetry/topology.yaml; metrics from s7_minimal_pack.json.
  edges: [
    { from: 'gateway', to: 'auth', error_rate: 0.0, p95: null },
    { from: 'gateway', to: 'catalog', error_rate: 0.001, p95: 42 },
    { from: 'gateway', to: 'order', error_rate: 0.158, p95: 212 },
    { from: 'order', to: 'inventory', error_rate: 0.0, p95: null },
    { from: 'order', to: 'payment', error_rate: 0.184, p95: 212 },
    { from: 'order', to: 'postgres', error_rate: 0.0, p95: null },
    { from: 'catalog', to: 'postgres', error_rate: 0.0, p95: null },
    { from: 'inventory', to: 'postgres', error_rate: 0.0, p95: null },
  ],
}

export const s7LlmCalls: LlmCall[] = [
  {
    id: 'llm-s7-0001',
    purpose: 'investigate',
    model: 'gemini-2.5-flash',
    attempt: 1,
    status: 'ok',
    http_code: 200,
    latency_ms: 1840,
    input_tokens: 3420,
    output_tokens: 680,
    thinking_tokens: 410,
    est_cost_usd: 0.0012,
    pack_bytes: 12480,
    created_at: '2026-11-30T10:11:13Z',
  },
]

export const s7Investigation: Investigation = {
  id: s7InvestigationId,
  incident_id: s7IncidentId,
  status: 'done',
  mode: 'bundle',
  telemetry: {
    source: 'bundle',
    bundle_run_id: 's7-minimal',
    captured_at: '2026-11-30T10:10:48Z',
    window_start: '2026-11-30T09:55:00Z',
    window_end: '2026-11-30T10:10:40Z',
  },
  started_at: '2026-11-30T10:11:10Z',
  finished_at: '2026-11-30T10:11:15Z',
  created_at: '2026-11-30T10:11:10Z',
  error: null,
  model: 'gemini-2.5-flash',
  degraded: false,
  degraded_reason: null,
  summary: s7ExampleAnswer.summary,
  symptom_services: s7ExampleAnswer.symptom_services,
  uncertainty: s7ExampleAnswer.uncertainty,
  data_gaps: s7ExampleAnswer.data_gaps ?? [],
  considered_changes: (s7ExampleAnswer.considered_changes ?? []).map((cc) => ({
    ...cc,
    service: cc.evidence_id === 'E-C-001' ? 'catalog' : 'payment',
    kind: 'rollout',
    at: cc.evidence_id === 'E-C-001' ? '2026-11-30T10:05:10Z' : '2026-11-30T10:07:12Z',
  })),
  hypotheses: s7Hypotheses,
  evidence_ids: s7EvidenceItems.map((item) => item.id),
  coverage: s7Coverage,
  candidates: s7Candidates,
  llm_calls: s7LlmCalls,
  hallucinated_dropped: 0,
}

export const s7InvestigationSummary: InvestigationSummary = {
  id: s7Investigation.id,
  status: s7Investigation.status,
  mode: s7Investigation.mode,
  started_at: s7Investigation.started_at,
  finished_at: s7Investigation.finished_at,
}

export const s7IncidentSummary: IncidentSummary = {
  id: s7IncidentId,
  title: 'Checkout 5xx across gateway, order and payment',
  status: 'diagnosed',
  severity: 'critical',
  opened_at: s7PackAlerts[0].started_at,
  window_start: '2026-11-30T10:00:00Z',
  window_end: '2026-11-30T10:14:00Z',
  alert_count: s7PackAlerts.length,
  services: ['gateway', 'order', 'payment'],
}

export const s7ProposedAction: ActionRecord = {
  id: 'ACT-0001',
  incident_id: s7IncidentId,
  hypothesis_id: 'HYP-0001',
  investigation_id: s7InvestigationId,
  action_id: 'rollback_deployment',
  target: 'payment',
  // The real API sends {} for a rollback: the target is the Deployment name.
  params: {},
  status: 'proposed',
  risk: 'medium',
  rationale: s7ExampleAnswer.proposed_action.rationale,
  expected_effect: s7ExampleAnswer.proposed_action.expected_effect,
  dry_run_diff: null,
  action_hash: null,
  result: null,
  verification: null,
  executed_at: null,
  verified_at: null,
  created_at: '2026-11-30T10:11:16Z',
}

export const GENESIS_AUDIT_HASH = '0'.repeat(64)

export function computeMockAuditHash(
  prevHash: string,
  entry: Omit<AuditLogEntry, 'id' | 'prev_hash' | 'hash'>,
): string {
  const input = `${prevHash}|${entry.at}|${entry.actor}|${entry.event}|${entry.entity}|${entry.entity_id}|${JSON.stringify(entry.payload)}`
  let h1 = 0x811c9dc5
  let h2 = 0x9e3779b9
  let h3 = 0x85ebca6b
  let h4 = 0xc2b2ae35
  for (let i = 0; i < input.length; i += 1) {
    const code = input.charCodeAt(i)
    h1 = Math.imul(h1 ^ code, 0x01000193) >>> 0
    h2 = Math.imul(h2 ^ (code + i), 0x85ebca6b) >>> 0
    h3 = Math.imul(h3 ^ (code << 3), 0xc2b2ae35) >>> 0
    h4 = Math.imul(h4 ^ (code + (i << 1)), 0x27d4eb2f) >>> 0
  }
  const part = (n: number) => n.toString(16).padStart(8, '0')
  return `${part(h1)}${part(h2)}${part(h3)}${part(h4)}${part(h1 ^ h3)}${part(h2 ^ h4)}${part(h1 ^ h4)}${part(h2 ^ h3)}`
}

function buildSeedAuditLog(): AuditLogEntry[] {
  const seeds: {
    at: string
    actor: AuditActor
    event: string
    entity: string
    entity_id: string
    payload: Record<string, unknown>
    actor_user_id: string | null
  }[] = [
    {
      at: '2026-11-30T10:09:20Z',
      actor: 'system',
      event: 'alert.received',
      entity: 'alert',
      entity_id: 'ALT-0001',
      payload: { name: 'HighErrorRate', service: 'gateway', severity: 'critical' },
      actor_user_id: null,
    },
    {
      at: '2026-11-30T10:09:21Z',
      actor: 'system',
      event: 'incident.created',
      entity: 'incident',
      entity_id: s7IncidentId,
      payload: { title: s7IncidentSummary.title, services: ['gateway', 'order', 'payment'] },
      actor_user_id: null,
    },
    {
      at: '2026-11-30T10:11:10Z',
      actor: 'system',
      event: 'investigation.started',
      entity: 'investigation',
      entity_id: s7InvestigationId,
      payload: { incident_id: s7IncidentId, mode: 'bundle' },
      actor_user_id: null,
    },
    {
      at: '2026-11-30T10:11:13Z',
      actor: 'gemini',
      event: 'llm.called',
      entity: 'investigation',
      entity_id: s7InvestigationId,
      payload: { model: 'gemini-2.5-flash', purpose: 'investigate', status: 'ok', attempt: 1 },
      actor_user_id: null,
    },
    {
      at: '2026-11-30T10:11:15Z',
      actor: 'gemini',
      event: 'hypothesis.proposed',
      entity: 'hypothesis',
      entity_id: 'HYP-0001',
      payload: { incident_id: s7IncidentId, service: 'payment', category: 'deployment_regression', rank: 1 },
      actor_user_id: null,
    },
    {
      at: '2026-11-30T10:11:16Z',
      actor: 'system',
      event: 'action.proposed',
      entity: 'action',
      entity_id: s7ProposedAction.id,
      payload: { incident_id: s7IncidentId, action_id: s7ProposedAction.action_id, target: s7ProposedAction.target },
      actor_user_id: null,
    },
  ]

  const entries: AuditLogEntry[] = []
  let prevHash = GENESIS_AUDIT_HASH
  for (let i = 0; i < seeds.length; i += 1) {
    const base = seeds[i]
    const hash = computeMockAuditHash(prevHash, base)
    entries.push({
      id: i + 1,
      ...base,
      prev_hash: prevHash,
      hash,
    })
    prevHash = hash
  }
  return entries
}

export const s7AuditLog: AuditLogEntry[] = buildSeedAuditLog()
