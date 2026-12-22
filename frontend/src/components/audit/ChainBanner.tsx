import { RefreshCwIcon, ShieldAlertIcon, ShieldCheckIcon, ShieldEllipsisIcon, TriangleAlertIcon } from 'lucide-react'
import { Link, useLocation } from 'react-router'

import { Button } from '@/components/ui/button'
import { withEntryParam } from '@/lib/auditView'
import { useAuditChain } from '@/lib/queries'
import { formatUtcTimestamp } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'

/**
 * The hash-chain check. It covers the whole log, so it never reads the filters, and a check that did not
 * finish is never drawn as a result: only a reply that says valid reads "intact".
 * Colour: DESIGN.md keeps green for verified citations and remediation, so "intact" is plain ink with a
 * solid line, "checking" has a dashed line (nothing established yet), broken is critical, failed is warning.
 */
export function ChainBanner() {
  const chain = useAuditChain()
  const location = useLocation()

  const checking = chain.isFetching || (!chain.isError && !chain.data)
  const failed = !checking && chain.isError
  const broken = !checking && !failed && chain.data?.valid === false
  const intact = !checking && !failed && chain.data?.valid === true

  const lastAt = Math.max(chain.dataUpdatedAt, chain.errorUpdatedAt)
  const lastChecked = !checking && lastAt > 0 ? formatUtcTimestamp(new Date(lastAt).toISOString()) : null

  const showEntry = broken && chain.data?.broken_at_id != null ? chain.data.broken_at_id : null
  const showEntrySearch =
    showEntry === null ? '' : `?${withEntryParam(new URLSearchParams(location.search), showEntry).toString()}`

  let headline = 'Checking the audit chain…'
  let detail = 'Walking every entry from the first. Nothing is known yet.'
  let Icon = ShieldEllipsisIcon
  if (failed) {
    headline = "Couldn't check the chain"
    detail = `Nothing was checked, so this says nothing about the chain either way. ${describeFailure(chain.error)}`
    Icon = TriangleAlertIcon
  } else if (broken) {
    const at = chain.data?.broken_at_id
    headline = at == null ? 'Audit chain broken' : `Audit chain broken at entry ${at}`
    detail = `The check stopped at the first entry that does not match its record, after ${chain.data?.checked_entries} entries. Later entries were not checked.`
    Icon = ShieldAlertIcon
  } else if (intact) {
    headline = `Audit chain intact, ${chain.data?.checked_entries} entries checked`
    detail = 'Every entry links to the one before it and matches its own hash. This covers the whole log, whatever the filters below.'
    Icon = ShieldCheckIcon
  }

  return (
    <section
      aria-label="Audit chain"
      className={cn(
        'mb-8 flex flex-wrap items-start justify-between gap-x-8 gap-y-4 border-y border-l-[3px] py-4 pr-2 pl-4',
        checking && 'border-dashed border-line-strong',
        intact && 'border-line-strong',
        broken && 'border-critical bg-critical-tint',
        failed && 'border-warning bg-warning-tint',
      )}
    >
      <div className="flex min-w-0 max-w-prose flex-col gap-1">
        <p
          role={broken || failed ? 'alert' : 'status'}
          className={cn(
            'flex items-start gap-2 text-base font-bold',
            broken ? 'text-critical-text' : failed ? 'text-warning-text' : 'text-foreground',
          )}
        >
          <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span>{headline}</span>
        </p>
        <p className="text-sm text-foreground">{detail}</p>
        {showEntry !== null ? (
          <p className="text-sm">
            <Link to={{ search: showEntrySearch }} className="font-bold text-primary underline-offset-4 hover:underline">
              Show entry {showEntry}
            </Link>
          </p>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {lastChecked ? (
          <p className="text-sm text-foreground">
            {failed ? 'Last tried' : 'Last checked'} <span className="whitespace-nowrap">{lastChecked}</span>
          </p>
        ) : null}
        <Button type="button" variant="outline" onClick={() => void chain.refetch()} disabled={checking}>
          <RefreshCwIcon aria-hidden="true" />
          Check again
        </Button>
      </div>
    </section>
  )
}

function describeFailure(error: unknown): string {
  const reason = error instanceof Error && error.message ? error.message : 'the request did not get an answer'
  return `Reason: ${reason}.`
}
