import type {
  CodeResponse,
  CodeFixResponse,
  CodeFixStatus,
  ApproveCodeFixRequest,
  RejectCodeFixRequest,
  CreatePullRequestRequest,
} from '@/types/codefix'
import type { IncidentDetail, Investigation, EvidenceItem } from '@/types/api'

const before = '    return price_cents - price_cents * discount_percent // 100'
const after = '    return price_cents - price_cents * (discount_percent or 0) // 100'
const path = 'shoplite/services/inventory.py'
const error = "TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'"
export const sampleCode: CodeResponse = {
  status: 'found',
  reason: null,
  service: 'inventory',
  change: {
    old_commit: '750bffb',
    new_commit: 'ec05ac0',
    author: 'Mrudula Shivaraju',
    message: 'inventory: product discounts',
    removed_by_rollback: ['inventory: product discounts'],
  },
  location: {
    path,
    function: 'quoted_price',
    line: 35,
    error,
    evidence_id: 'E-L-901',
    line_confirmed: true,
    added_by_release: true,
    snippet: [
      { n: 33, text: 'def quoted_price(price_cents: int, discount_percent: int) -> int:', failing: false },
      { n: 34, text: `    """The unit price after the product's discount."""`, failing: false },
      { n: 35, text: before, failing: true },
    ],
  },
  trigger: {
    field: 'discount_percent',
    value: null,
    shown_as: 'empty',
    failing_with_value: 20,
    failing_total: 20,
    working_with_value: 0,
    working_total: 30,
    example_field: 'sku',
    examples: ['ELE-001', 'HOM-002'],
    examples_total: 20,
  },
}
// Direct-link fixture. Keep it outside inbox counts and the scripted run history.
export const demoRun: Investigation = {
  id: 'INV-9001',
  incident_id: 'INC-9001',
  status: 'done',
  mode: null,
  started_at: null,
  finished_at: null,
  created_at: null,
  error: null,
  model: null,
  degraded: false,
  summary: 'Sample data — inventory pricing errors.',
  symptom_services: ['inventory'],
  uncertainty: null,
  data_gaps: [],
  considered_changes: [],
  hypotheses: [
    {
      id: 'sample-pricing',
      rank: 1,
      suspected_service: 'inventory',
      fault_category: 'deployment_regression',
      mechanism: 'Sample data — quoting a price fails when the discount is empty.',
      causality_note: null,
      confirm_by: null,
      status: 'evidence_verified',
      confidence: 'high',
      confidence_breakdown: null,
      missing_evidence: [],
      contradicting_evidence: [],
      allowed_verdicts: [],
      supporting_evidence: [
        { evidence_id: 'E-L-901', claim: 'The pricing calculation raised a TypeError.', verification: 'verified' },
      ],
    },
  ],
  evidence_ids: ['E-L-901'],
  coverage: {},
  llm_calls: [],
  hallucinated_dropped: null,
}
export const demoIncident: IncidentDetail = {
  incident: {
    id: demoRun.incident_id,
    title: 'Sample data — inventory pricing errors',
    status: 'diagnosed',
    severity: 'critical',
    opened_at: '', // The isolated sample has no recorded first alert.
    alert_count: 0,
    services: ['inventory'],
  },
  alerts: [],
  latest_investigation: {
    id: demoRun.id,
    status: demoRun.status,
    mode: null,
    started_at: null,
    finished_at: null,
  },
}
export function hasCodeSample(id: string) {
  return id === demoRun.id
}
export const unavailableCode: CodeResponse = {
  status: 'unavailable',
  reason: 'No sample code is linked to this investigation.',
  service: null,
  location: null,
  trigger: null,
  change: null,
}

export function sampleLog(id: string): EvidenceItem {
  return {
    id: 'E-L-901',
    investigation_id: id,
    type: 'log_cluster',
    service: 'inventory',
    ts_start: null,
    ts_end: null,
    summary: { text: 'Sample data — quoted_price: ' + error, level: 'ERROR' },
    query: 'Sample data',
    source_url: null,
  }
}
export const sampleFix: CodeFixResponse = {
  status: 'drafted',
  reason: null,
  explanation:
    'The original calculation multiplies the price by an empty discount. Treating an empty discount as 0 keeps the full price and preserves discounts when supplied.',
  path,
  before: [{ n: 35, text: before }],
  after: [{ n: 35, text: after }],
  test_name: 'test_an_empty_discount_means_full_price',
  test_code: 'def test_an_empty_discount_means_full_price():\n    assert quoted_price(1200, None) == 1200',
  checks: [{ name: 'Only the failing file changes', ok: true }],
  draft_hash: 'sample-review-1',
  approved_by: null,
  branch: null,
  pull_request: null,
  runs: { new_test_before: null, new_test_after: null, all_tests_after: null },
}
// Only a local review click records approval. Selecting a sample result resets it.
const localApprovals = new Map<string, string>()
export function approvedLocally(id: string, hash: string | null | undefined) {
  return !!hash && localApprovals.get(id) === hash
}
const entries = new Map<string, CodeFixResponse>()
const deadlines = new Map<string, number>()
export function selectSample(id: string, status: CodeFixStatus | 'none') {
  localApprovals.delete(id)
  setSample(id, status)
}
function setSample(id: string, status: CodeFixStatus | 'none') {
  deadlines.delete(id)
  if (status === 'none') {
    entries.delete(id)
    return
  }
  const fix = { ...sampleFix, status }
  if (status === 'refused')
    Object.assign(fix, {
      reason: 'The proposed change exceeded the allowed scope.',
      before: null,
      after: null,
      test_name: null,
      test_code: null,
      draft_hash: null,
      checks: [],
      explanation: '',
    })
  if (status === 'rejected') fix.reason = 'Review requested a smaller change.'
  if (status === 'testing') deadlines.set(id, Date.now() + 6000)
  if (status === 'proven' || status === 'not_proven') {
    const passed = status === 'proven'
    fix.runs = {
      new_test_before: passed
        ? { ok: false, summary: '1 failed', output: error }
        : { ok: false, summary: 'Setup error', output: 'Test environment unavailable' },
      new_test_after: passed
        ? { ok: true, summary: '1 passed', output: 'test_an_empty_discount_means_full_price passed' }
        : null,
      all_tests_after: passed ? { ok: true, summary: 'All tests passed', output: 'No failures reported.' } : null,
    }
    if (!passed) fix.reason = 'Test setup failed.'
  }
  entries.set(id, fix)
}
export function mockFix(id: string) {
  if ((deadlines.get(id) ?? Infinity) <= Date.now()) setSample(id, 'proven')
  return entries.get(id) ?? null
}
export function mockWrite(
  id: string,
  action: 'draft' | 'approve' | 'reject' | 'pull-request',
  body?: ApproveCodeFixRequest | RejectCodeFixRequest | CreatePullRequestRequest,
) {
  const current = mockFix(id)
  if (action === 'pull-request') {
    if (current?.status !== 'proven' || current.pull_request || !body ||
        !('typed_target' in body) || body.typed_target !== sampleCode.service) throw Error('Review the proven correction.')
    entries.set(id, { ...current, branch: 'sample/code-fix', pull_request: { url: '', checks: 'waiting', merged: false } })
    return
  }
  if (action === 'draft' && !current) return selectSample(id, 'drafted')
  if (current?.status !== 'drafted' || !body) throw Error('Review the current draft.')
  if (
    action === 'approve' &&
    'typed_target' in body &&
    body.typed_target === sampleCode.service &&
    'draft_hash' in body && body.draft_hash === current.draft_hash
  ) {
    localApprovals.set(id, body.draft_hash)
    return setSample(id, 'testing')
  }
  if (action === 'reject' && 'reason' in body && body.reason.trim()) {
    entries.set(id, { ...current, status: 'rejected', reason: body.reason })
    return
  }
  throw Error('Confirmation does not match this draft.')
}
