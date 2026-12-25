/**
 * The whole life of an action as one row of steps, and the colour of the band it opens with. Both come from the
 * backend's record (lib/actionState.ts) and nothing else.
 */
import { actionPhase, dryRunRefusal, isConfirmedByRemediation } from '@/lib/actionState'
import type { BandTone } from '@/lib/pageBand'
import type { ActionRecord } from '@/types/api'

const LABELS = ['Dry-run', 'Approval', 'Running', 'Checking', 'Result'] as const
const [DRY_RUN, APPROVAL, RUNNING, CHECKING, RESULT] = [0, 1, 2, 3, 4]

export interface ActionStep {
  key: string
  label: (typeof LABELS)[number]
  state: 'done' | 'current' | 'waiting' | 'skipped' | 'failed' | 'degraded'
  /** For screen readers, after the label. */
  note?: string
  /** The step it stands at, or ended at. */
  here: boolean
}

function stand(at: number, state: ActionStep['state'], note?: string): ActionStep[] {
  return LABELS.map((label, i) => ({
    key: label,
    label,
    here: i === at,
    ...(i < at ? { state: 'done', note: 'done' } : i > at ? { state: 'waiting', note: 'not yet' } : { state, note }),
  }))
}

export function actionSteps(action: ActionRecord): ActionStep[] {
  const phase = actionPhase(action)
  switch (phase) {
    case 'proposed':
      return stand(DRY_RUN, 'current')
    case 'dry_run_done':
    case 'approved': // approved, and not started
      return stand(APPROVAL, 'current')
    case 'executing':
      return stand(RUNNING, 'current')
    case 'verifying':
      return stand(CHECKING, 'current')
    case 'verified':
      return stand(RESULT, 'done', 'verified')
    case 'not_verified':
      return stand(RESULT, 'degraded', 'not verified')
    case 'unknown':
      return stand(RESULT, 'degraded', 'unknown')
    case 'failed':
      return stand(RUNNING, 'failed', 'stopped')
    case 'blocked':
    case 'cancelled':
      // It never went further than the dry-run it has, or has not.
      return stand(action.dry_run_diff !== null && dryRunRefusal(action) === null ? APPROVAL : DRY_RUN, 'skipped', phase)
  }
}

/** Sun while something can still happen, sky once it is verified, a warning colour for any other end. */
export function actionBand(action: ActionRecord): BandTone {
  switch (actionPhase(action)) {
    case 'verified':
      return 'sky'
    case 'not_verified':
    case 'unknown':
      return 'amber'
    case 'failed':
      return 'coral'
    case 'blocked':
    case 'cancelled':
      return 'fog'
    default:
      return 'sun'
  }
}

/** The API's order, with a verified action first: the finished band is the top of the tab. */
export function actionsInOrder(actions: readonly ActionRecord[]): ActionRecord[] {
  return [...actions.filter(isConfirmedByRemediation), ...actions.filter((a) => !isConfirmedByRemediation(a))]
}

/** When the latest fix was verified, or null. */
export function fixVerifiedAt(actions: readonly ActionRecord[] | null | undefined): string | null {
  let latest: string | null = null
  for (const action of actions ?? []) {
    if (!isConfirmedByRemediation(action) || !action.verified_at) continue
    if (latest === null || Date.parse(action.verified_at) > Date.parse(latest)) latest = action.verified_at
  }
  return latest
}
