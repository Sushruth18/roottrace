import { canRequestDryRun, dryRunRefusal } from '@/lib/actionState'
import { useDryRunAction } from '@/lib/queries'
import { useNow } from '@/lib/useNow'
import { useSingleFlight } from '@/lib/useSingleFlight'
import type { ActionRecord } from '@/types/api'

/** After this long without a result the worker may be down; say so. */
const SLOW_DRY_RUN_S = 20

/** Asking for the dry-run. `held`: the server will not dry-run it (the card says why), so it is not offered. */
export function useDryRunRequest(action: ActionRecord, held: boolean) {
  const dryRun = useDryRunAction(action.incident_id)
  const run = useSingleFlight()
  const refusal = dryRunRefusal(action)
  const canRequest = canRequestDryRun(action) && !held
  const queued = dryRun.isSuccess && canRequest && !refusal
  const now = useNow(queued)
  return {
    canRequest,
    refusal,
    queued,
    pending: dryRun.isPending,
    error: dryRun.isError ? dryRun.error : null,
    slow: queued && now - dryRun.submittedAt > SLOW_DRY_RUN_S * 1000,
    request: () => run(() => dryRun.mutateAsync(action.id).catch(() => undefined)),
  }
}

export type DryRunRequest = ReturnType<typeof useDryRunRequest>
