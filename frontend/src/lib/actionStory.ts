/**
 * What an action is doing, and what it did, in words, from the record the API returns. Revisions and images
 * come from the executor's result when it has them, else from the dry-run the person approved.
 */
import { latestSamples } from '@/lib/actionState'
import { capitalize, humanize } from '@/lib/statusStyles'
import { formatDuration, listNames } from '@/lib/words'
import type { ActionRecord } from '@/types/api'

const num = (value: unknown): number | null => (typeof value === 'number' && Number.isFinite(value) ? value : null)
const str = (value: unknown): string | null => (typeof value === 'string' && value ? value : null)

/** The rollback's revisions and images, as far as the record says. */
function rollback(action: ActionRecord) {
  const diff = action.dry_run_diff ?? {}
  const expected = (typeof diff.expected === 'object' && diff.expected !== null ? diff.expected : {}) as Record<string, unknown>
  const image = (images: unknown) =>
    typeof images === 'object' && images !== null ? str((images as Record<string, unknown>)[action.target]) : null
  return {
    from: num(action.result?.from_revision) ?? num(expected.from_revision) ?? num(diff.from_revision),
    to: num(action.result?.to_revision) ?? num(expected.to_revision) ?? num(diff.to_revision),
    fromImage: image(expected.from_images),
    toImage: image(expected.to_images),
  }
}

/** Only the two outcome flags can confirm the writes. A timeout can leave either unknown. */
export function configMapOutcome(action: ActionRecord): string {
  const r = action.result
  if (r?.outcome === 'refused' && !r.configmap_restored && !r.needs_inspection) return 'Configuration restoration refused.'
  const notes: string[] = []
  if (r?.outcome === 'indeterminate' || r?.outcome === 'unknown' || (r?.code === 'worker_lost_lock' && !r.reconciled)) {
    notes.push('Kubernetes outcome uncertain.')
  }
  notes.push(r?.configmap_restored === true ? 'Configuration restored.' : 'Configuration restoration unconfirmed.')
  notes.push(r?.restart_confirmed === true ? 'Deployment restart confirmed.' : 'Deployment restart unconfirmed.')
  if (r?.code === 'rollout_failed') notes.push('Deployment rollout failed.')
  if (r?.code === 'rollout_superseded') notes.push('A later rollout superseded this restart.')
  if (r?.needs_inspection || r?.outcome === 'needs_inspection') notes.push('Manual inspection required.')
  return notes.join(' ')
}

/**
 * While the executor works (status executing). For a rollback it sends the patch and then waits for the
 * rollout (docs/executor.md, Execute); the other actions are named without claiming more.
 */
export function executingLine(action: ActionRecord): string {
  const { target } = action
  switch (action.action_id) {
    case 'rollback_deployment': {
      const { to } = rollback(action)
      return `Rolling ${target} back to ${to === null ? 'the previous revision' : `revision ${to}`} and waiting for its new pods to be ready.`
    }
    case 'restart_deployment':
      return `Restarting ${target}.`
    case 'scale_deployment':
      return `Scaling ${target}.`
    case 'revert_configmap':
      return action.result
        ? configMapOutcome(action)
        : `Waiting for confirmation of the configuration restore and the ${target} Deployment restart.`
    default:
      return `The executor is applying the change to ${target}.`
  }
}

/** What was done, for the finished message. */
export function doneLine(action: ActionRecord): string {
  const { target } = action
  switch (action.action_id) {
    case 'rollback_deployment': {
      const { from, to, fromImage, toImage } = rollback(action)
      const revisions = from !== null && to !== null ? ` from revision ${from} to ${to}` : to !== null ? ` to revision ${to}` : ' to the previous revision'
      const images = fromImage && toImage ? ` (${fromImage} to ${toImage})` : ''
      return `Rolled back ${target}${revisions}${images}.`
    }
    case 'restart_deployment':
      return `Restarted ${target}.`
    case 'scale_deployment':
      return `Scaled ${target}.`
    case 'revert_configmap':
      return configMapOutcome(action)
    default:
      return `${capitalize(humanize(action.action_id))} on ${target} done.`
  }
}

/** The services the check watched, and how long they held. */
export function recoveredLine(action: ActionRecord): string {
  const services = latestSamples(action.verification).map((sample) => sample.service)
  if (services.length === 0) return 'The services recovered.'
  const held = action.verification?.stable_s
  const verb = services.length === 1 ? 'was' : 'were'
  return held
    ? `The services recovered: ${listNames(services)} stayed healthy for ${Math.round(held)} s.`
    : `The services recovered: ${listNames(services)} ${verb} healthy.`
}

/** "7 min 48 s", from the incident's first alert to the check that passed; null if either moment is missing. */
export function firstAlertToVerified(firstAlertAt: string | null | undefined, verifiedAt: string | null | undefined): string | null {
  if (!firstAlertAt || !verifiedAt) return null
  return formatDuration(Date.parse(verifiedAt) - Date.parse(firstAlertAt))
}

/** The earliest start among the incident's alerts, or null. */
export function firstAlertAt(alerts: readonly { started_at: string }[] | undefined): string | null {
  let first: string | null = null
  let firstMs = Infinity
  for (const alert of alerts ?? []) {
    const ms = Date.parse(alert.started_at)
    if (!Number.isNaN(ms) && ms < firstMs) {
      firstMs = ms
      first = alert.started_at
    }
  }
  return first
}

/** What the action would do, as an instruction, for the four in backend/app/actions/catalog.py. Null for any other. */
export function fixPhrase(action: Pick<ActionRecord, 'action_id' | 'target'>): string | null {
  const { target } = action
  switch (action.action_id) {
    case 'rollback_deployment':
      return `roll back ${target}`
    case 'restart_deployment':
      return `restart ${target}`
    case 'scale_deployment':
      return `scale ${target}`
    case 'revert_configmap':
      return `revert the config of ${target}`
    default:
      return null
  }
}
