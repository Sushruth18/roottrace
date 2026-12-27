/**
 * Actions whose reason is gone (backend/app/actions/reason.py), and answers nobody can confirm. Pick one with `?mock=`
 * in the page URL of INC-0001:
 *   blocked-reason     the server blocked the action, nobody had approved it
 *   blocked-approved   approved, then blocked by the server at the start
 *   blocked-old        an old record: blocked when it was proposed, no reason stored
 *   failed-reason      the worker stopped just before the change was sent
 *   held-rejected, held-service, held-category, held-unsupported, held-confirmed, held-newer, held-no-fault, held-resolved
 *                      a dry-run is done, and the server does not allow the action any more. held-confirmed: a person
 *                      confirmed another cause; held-newer: a newer run found a different one; held-no-fault: none
 *   held-version       the dry-run found that an earlier rollback removed the version this one would bring back
 *   held-approved      approved, not started, and then its cause was rejected
 *   newer-note         a newer run ended without a supported answer: a note, and the action can go on
 *   gone-on-approve, gone-on-execute   someone else rejects the cause as the request arrives: the server's 409
 *   answer-unsupported, answer-unknown   rank 1 without proof, or without a cause: no action, no Confirm
 */
import { REASON_GONE_CODE, REASONS, VERSION_REMOVED_RULE, versionRemoved } from '@/mocks/actionRules'
import { s7Investigation, s7ProposedAction } from '@/mocks/s7'
import type { ActionRecord, FaultCategory, HypothesisView, Investigation, Service } from '@/types/api'

export const DRY_RUN_HASH = 'e5bc2c693570bdbc99cbca555d8174da872458ad35975e0adc9a9cb000f8f191'

/** The two versions of payment: the release that broke it, and the one before. */
const BAD = { revision: 28, image: 'shoplite:payment-1.5.0' }
const GOOD = { revision: 27, image: 'shoplite:payment-1.4.0' }

/**
 * What the executor's dry-run of the rollback answers. After a rollback the previous version is the bad one, so
 * `again` would go back to that.
 */
export const dryRunDiff = (actionId: string, again = false): Record<string, unknown> => {
  const [from, to] = again ? [{ ...GOOD, revision: 29 }, BAD] : [BAD, GOOD]
  return {
    resource: 'Deployment/payment',
    namespace: 'shop',
    from_revision: from.revision,
    to_revision: to.revision,
    replicas: 2,
    dry_run_server_side: 'passed',
    warnings: [],
    changes: [
      `- image (payment): ${from.image}`,
      `+ image (payment): ${to.image}`,
      `- annotation roottrace.io/action-id: 36bad4e1-e271-463d-8e6a-acd1642cd62b`,
      `+ annotation roottrace.io/action-id: ${actionId}`,
      '  replicas: 2 (unchanged)',
    ],
    expected: {
      from_revision: from.revision,
      to_revision: to.revision,
      from_images: { payment: from.image },
      to_images: { payment: to.image },
    },
  }
}

const REVIEWER = { id: 'd3c3b75b-291e-4292-aee9-8f2b41d77793', name: 'Local Responder' }
const REVIEWED_AT = '2026-11-30T10:14:00Z'

export function rejected(h: HypothesisView): HypothesisView {
  const note = 'Payment was slow before the release too.'
  return {
    ...h,
    status: 'human_rejected',
    allowed_verdicts: [],
    review: { verdict: 'reject', corrected_service: null, corrected_category: null, note, user: REVIEWER, at: REVIEWED_AT },
    review_note: note,
  }
}

function corrected(h: HypothesisView, service: Service, category: FaultCategory): HypothesisView {
  const note = `The signals point to ${service}.`
  return {
    ...h,
    status: 'human_corrected',
    allowed_verdicts: [],
    review: { verdict: 'correct', corrected_service: service, corrected_category: category, note, user: REVIEWER, at: REVIEWED_AT },
    review_note: note,
    corrected_service: service,
    corrected_category: category,
  }
}

const confirmed = (h: HypothesisView): HypothesisView => ({
  ...h,
  status: 'human_confirmed',
  allowed_verdicts: [],
  review: { verdict: 'confirm', corrected_service: null, corrected_category: null, note: null, user: REVIEWER, at: REVIEWED_AT },
})

const unsupported = (h: HypothesisView): HypothesisView => ({
  ...h,
  status: 'unsupported',
  confidence: 'low',
  allowed_verdicts: ['correct', 'reject'],
})

const refused = (reason: string) => ({ outcome: 'refused', code: REASON_GONE_CODE, reason })

/** The answer of a new run: the same causes, as rows of their own that nobody has reviewed. */
export function freshHypotheses(investigationId: string): HypothesisView[] {
  return s7Investigation.hypotheses.map((h) => ({ ...h, id: `HYP-${investigationId}-${h.rank}` }))
}

/** A second run that ended after the first, with its own rank 1. It suggests no action here. */
function newerRun(top: (h: HypothesisView) => HypothesisView): Investigation {
  const id = 'INV-0002'
  return {
    ...s7Investigation,
    id,
    started_at: '2026-11-30T10:20:00Z',
    finished_at: '2026-11-30T10:21:00Z',
    created_at: '2026-11-30T10:20:00Z',
    hypotheses: freshHypotheses(id).map((h) => (h.rank === 1 ? top(h) : h)),
  }
}

interface Start {
  investigations: Investigation[]
  actions: ActionRecord[]
  incidentResolved: boolean
}

/** What the store holds at first, for the scenario in the URL. */
export function reasonStart(scenario: string | null): Start {
  const proposed: ActionRecord = { ...s7ProposedAction, params: { ...s7ProposedAction.params }, latest_approval: null }
  const dryRun: ActionRecord = {
    ...proposed,
    status: 'dry_run_done',
    action_hash: DRY_RUN_HASH,
    dry_run_diff: dryRunDiff(proposed.id),
  }
  const approval = {
    id: 'apr-0001',
    action_id: proposed.id,
    user_id: REVIEWER.id,
    decision: 'approve' as const,
    reason: 'The errors started with this release.',
    typed_target: 'payment',
    action_hash: DRY_RUN_HASH,
    nonce: 'nonce-0001',
    expires_at: '2026-11-30T10:18:00Z',
    created_at: '2026-11-30T10:13:00Z',
  }
  const start = (action: ActionRecord | null, rank1?: (h: HypothesisView) => HypothesisView, over: Partial<Start> = {}): Start => ({
    investigations: [
      rank1
        ? { ...s7Investigation, hypotheses: s7Investigation.hypotheses.map((h) => (h.rank === 1 ? rank1(h) : h)) }
        : s7Investigation,
    ],
    actions: action ? [action] : [],
    incidentResolved: false,
    ...over,
  })

  switch (scenario) {
    case 'blocked-reason':
      return start({ ...dryRun, status: 'blocked', result: refused(REASONS.rejected) }, rejected)
    case 'blocked-approved':
      return start({ ...dryRun, status: 'blocked', result: refused(REASONS.corrected), latest_approval: approval }, (h) =>
        corrected(h, 'order', 'deployment_regression'),
      )
    case 'blocked-old':
      return start({ ...proposed, status: 'blocked' })
    case 'failed-reason':
      return start({ ...dryRun, status: 'failed', result: refused(REASONS.rejected), latest_approval: approval }, rejected)
    case 'held-rejected':
      return start(dryRun, rejected)
    case 'held-service':
      return start(dryRun, (h) => corrected(h, 'order', 'deployment_regression'))
    case 'held-category':
      return start(dryRun, (h) => corrected(h, 'payment', 'config_error'))
    case 'held-unsupported':
      return start(dryRun, unsupported)
    case 'held-confirmed':
      return start(dryRun, undefined, {
        investigations: [{ ...s7Investigation, hypotheses: s7Investigation.hypotheses.map((h) => (h.rank === 2 ? confirmed(h) : h)) }],
      })
    case 'held-newer':
      return start(dryRun, undefined, {
        investigations: [s7Investigation, newerRun((h) => ({ ...h, suspected_service: 'catalog', fault_category: 'config_error' }))],
      })
    case 'held-no-fault':
      return start(dryRun, undefined, {
        investigations: [s7Investigation, newerRun((h) => ({ ...h, fault_category: 'no_clear_fault' }))],
      })
    case 'held-version':
      return start({ ...proposed, dry_run_diff: { refused: VERSION_REMOVED_RULE, reason: versionRemoved(proposed.target) } })
    case 'held-approved':
      return start(
        {
          ...dryRun,
          status: 'approved',
          latest_approval: { ...approval, expires_at: new Date(Date.now() + 5 * 60_000).toISOString() },
        },
        rejected,
      )
    case 'newer-note':
      return start(dryRun, undefined, { investigations: [s7Investigation, newerRun(unsupported)] })
    case 'held-resolved':
      return start(dryRun, undefined, { incidentResolved: true })
    case 'gone-on-approve':
    case 'gone-on-execute':
      return start(dryRun)
    case 'answer-unsupported':
      return start(null, unsupported)
    case 'answer-unknown':
      return start(null, (h) => ({
        ...unsupported(h),
        fault_category: 'unknown',
        mechanism: 'Payment returns errors, but the evidence does not point to one cause.',
      }))
    default:
      return start(proposed)
  }
}
