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
  at?: string
  summary: string
  data?: Record<string, unknown>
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
    summary: 'gateway p95 latency 910ms > 800ms for 2m',
  },
]

const rawPackEvidence: RawPackEvidence[] = [
  {
    id: 'E-C-001',
    type: 'change',
    service: 'catalog',
    at: '2026-11-30T10:05:10Z',
    summary: 'Deployment catalog image 2.3.0 -> 2.3.1, rollout complete 10:05:52Z',
    data: {
      kind: 'Deployment',
      field: 'spec.template.spec.containers[0].image',
      from: 'shoplite/catalog:2.3.0',
      to: 'shoplite/catalog:2.3.1',
      revision: 4,
    },
  },
  {
    id: 'E-C-002',
    type: 'change',
    service: 'payment',
    at: '2026-11-30T10:07:12Z',
    summary: 'Deployment payment image 1.4.0 -> 1.5.0, rollout complete 10:07:58Z',
    data: {
      kind: 'Deployment',
      field: 'spec.template.spec.containers[0].image',
      from: 'shoplite/payment:1.4.0',
      to: 'shoplite/payment:1.5.0',
      revision: 7,
    },
  },
  {
    id: 'E-K-001',
    type: 'k8s_event',
    service: 'payment',
    at: '2026-11-30T10:07:58Z',
    summary:
      'ScalingReplicaSet: scaled up payment-7c9f5d to 2, scaled down payment-5b8d4c to 0. No restarts, no OOMKilled, no failed probes.',
  },
  {
    id: 'E-M-001',
    type: 'metric',
    service: 'gateway',
    summary: 'gateway 5xx ratio (1m rate)',
    data: {
      unit: 'ratio',
      points: [
        ['10:00', 0.002],
        ['10:04', 0.002],
        ['10:06', 0.002],
        ['10:08', 0.041],
        ['10:10', 0.079],
        ['10:12', 0.081],
      ],
    },
  },
  {
    id: 'E-M-002',
    type: 'metric',
    service: 'order',
    summary: 'order 5xx ratio (1m rate)',
    data: {
      unit: 'ratio',
      points: [
        ['10:00', 0.001],
        ['10:04', 0.001],
        ['10:06', 0.001],
        ['10:08', 0.083],
        ['10:10', 0.158],
        ['10:12', 0.161],
      ],
    },
  },
  {
    id: 'E-M-003',
    type: 'metric',
    service: 'catalog',
    summary: 'catalog 5xx ratio and p95 latency (ms)',
    data: {
      unit: 'ratio | ms',
      points: [
        ['10:00', 0.001, 41],
        ['10:04', 0.001, 42],
        ['10:06', 0.001, 44],
        ['10:08', 0.001, 43],
        ['10:10', 0.001, 42],
        ['10:12', 0.001, 43],
      ],
    },
  },
  {
    id: 'E-M-004',
    type: 'metric',
    service: 'payment',
    summary: 'payment 5xx ratio (1m rate)',
    data: {
      unit: 'ratio',
      points: [
        ['10:00', 0.0],
        ['10:04', 0.0],
        ['10:06', 0.0],
        ['10:08', 0.097],
        ['10:10', 0.184],
        ['10:12', 0.186],
      ],
    },
  },
  {
    id: 'E-M-005',
    type: 'metric',
    service: 'payment',
    summary: 'payment CPU (cores) and memory working set (MiB) per pod, max',
    data: {
      unit: 'cores | MiB',
      points: [
        ['10:00', 0.08, 182],
        ['10:06', 0.09, 184],
        ['10:08', 0.09, 179],
        ['10:12', 0.1, 185],
      ],
    },
  },
  {
    id: 'E-L-001',
    type: 'log_cluster',
    service: 'order',
    summary: "Template 'Payment call returned status <*> for order <*>'",
    data: {
      level: 'ERROR',
      first_seen: '2026-11-30T10:07:43Z',
      count_window: 398,
      count_prior_window: 0,
      sample: 'Payment call returned status 500 for order 88213',
    },
  },
  {
    id: 'E-L-002',
    type: 'log_cluster',
    service: 'payment',
    summary: "New template 'Charge failed: rounding error for currency <*>'",
    data: {
      level: 'ERROR',
      first_seen: '2026-11-30T10:07:41Z',
      count_window: 412,
      count_prior_window: 0,
      top_values: { JPY: 301, KRW: 111 },
      pod_versions: { '1.5.0': 412 },
    },
  },
  {
    id: 'E-T-001',
    type: 'trace',
    service: 'gateway',
    at: '2026-11-30T10:03:12Z',
    summary: 'POST /checkout 200 in 184ms (before any change)',
    data: {
      spans: [
        ['gateway', 'POST /checkout', 200],
        ['order', 'create_order', 200],
        ['payment', 'charge', 200, { version: '1.4.0', currency: 'JPY' }],
        ['postgres', 'INSERT payments', 'ok'],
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
      spans: [
        ['gateway', 'POST /checkout', 200],
        ['order', 'create_order', 200],
        ['payment', 'charge', 200, { version: '1.5.0', currency: 'USD' }],
        ['postgres', 'INSERT payments', 'ok'],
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
      spans: [
        ['gateway', 'POST /checkout', 502],
        ['catalog', 'get_product', 200],
        ['order', 'create_order', 500],
        [
          'payment',
          'charge',
          500,
          { version: '1.5.0', currency: 'JPY', error_origin: true, exception: 'ValueError' },
        ],
      ],
    },
  },
  {
    id: 'E-V-001',
    type: 'version_split',
    service: 'payment',
    summary: 'payment 5xx ratio by pod version during rollout 10:07:12-10:07:58',
    data: {
      '1.4.0': { requests: 1204, ratio_5xx: 0.0 },
      '1.5.0': { requests: 1187, ratio_5xx: 0.176 },
    },
  },
]

function mapPackEvidence(item: RawPackEvidence, investigationId: string): EvidenceItem {
  const ts = item.at ?? null
  return {
    id: item.id,
    investigation_id: investigationId,
    type: item.type,
    service: item.service,
    ts_start: ts,
    ts_end: ts,
    summary: { text: item.summary, ...(item.data ?? {}) },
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
        { evidence_id: 'E-C-002', claim: 'payment image changed 1.4.0 -> 1.5.0 at 10:07:12.' },
        { evidence_id: 'E-M-004', claim: 'payment 5xx ratio rose from 0 to about 18% from 10:08.' },
        {
          evidence_id: 'E-L-002',
          claim: 'A new error template about currency rounding appeared at 10:07:41, only on 1.5.0 pods.',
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
          claim: 'catalog image changed 2.3.0 -> 2.3.1 at 10:05:10, shortly before errors.',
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
      'payment, order and gateway 5xx ratios return to their pre-10:07 baseline within two minutes.',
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
  started_at: '2026-11-30T10:11:10Z',
  finished_at: '2026-11-30T10:11:15Z',
  created_at: '2026-11-30T10:11:10Z',
  error: null,
  model: 'gemini-2.5-flash',
  degraded: false,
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
  params: {
    namespace: 'shop',
    deployment: 'payment',
    from_image: 'shoplite/payment:1.5.0',
    to_image: 'shoplite/payment:1.4.0',
    target_revision: 6,
  },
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
