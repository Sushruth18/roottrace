import { useState } from 'react'
import { AlertTriangleIcon } from 'lucide-react'

import { ScrollBox } from '@/components/layout/ScrollBox'
import { FieldLabel, Section } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { canRequestDryRun, dryRunRefusal } from '@/lib/actionState'
import { describeError } from '@/lib/describeError'
import { useDryRunAction } from '@/lib/queries'
import { useNow } from '@/lib/useNow'
import { useSingleFlight } from '@/lib/useSingleFlight'
import { cn } from '@/lib/utils'
import type { ActionRecord } from '@/types/api'

/** After this long without a result the worker may be down; say so. */
const SLOW_DRY_RUN_S = 20

function asText(value: unknown): string | null {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : null
}

/** The returned dry-run: what changes (before and after), its blast radius and any warnings. */
export function DiffView({ action }: { action: ActionRecord }) {
  const [copied, setCopied] = useState(false)
  const diff = action.dry_run_diff ?? {}
  const changes = Array.isArray(diff.changes) ? diff.changes.map(String) : []
  const warnings = Array.isArray(diff.warnings) ? diff.warnings.map(String) : []

  const from = asText(diff.from_revision)
  const to = asText(diff.to_revision)
  const scope: [string, string][] = [
    ['Resource', asText(diff.resource)],
    ['Namespace', asText(diff.namespace)],
    ['Revision', from && to ? `${from} now, ${to} after` : null],
    ['Replicas', asText(diff.replicas)],
    ['Server-side dry-run', asText(diff.dry_run_server_side)],
  ].filter((row): row is [string, string] => row[1] !== null)

  const copyHash = async () => {
    if (!action.action_hash) return
    try {
      await navigator.clipboard.writeText(action.action_hash)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {scope.length > 0 ? (
        <div className="flex flex-col gap-1">
          <FieldLabel>Blast radius</FieldLabel>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
            {scope.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="min-w-0 wrap-anywhere text-foreground">{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}

      <div className="flex flex-col gap-1">
        <FieldLabel>Change, before and after</FieldLabel>
        {changes.length > 0 ? (
          <ScrollBox label="Change, before and after" className="rounded-control bg-diff-bg">
            <pre className="p-4 font-mono text-[13px] leading-relaxed">
              {changes.map((line, i) => (
                <div
                  key={i}
                  className={cn(
                    'whitespace-pre',
                    line.startsWith('-') && 'text-diff-removed',
                    line.startsWith('+') && 'font-bold text-diff-added',
                    !line.startsWith('-') && !line.startsWith('+') && 'text-foreground',
                  )}
                >
                  {line}
                </div>
              ))}
            </pre>
          </ScrollBox>
        ) : (
          <p className="text-sm text-muted-foreground">The dry-run reported no line-by-line change.</p>
        )}
        <p className="text-[13px] text-muted-foreground">A minus line is the state now. A plus line is the state after.</p>
      </div>

      {warnings.length > 0 ? (
        <ul className="flex flex-col gap-1 text-sm text-warning-text">
          {warnings.map((w) => (
            <li key={w} className="flex gap-2">
              <AlertTriangleIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
              <span className="wrap-anywhere">{w}</span>
            </li>
          ))}
        </ul>
      ) : null}

      {action.action_hash ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <span className="text-muted-foreground">Approval is bound to this hash</span>
          <span className="font-mono text-[13px] break-all text-foreground">{action.action_hash}</span>
          <Button type="button" variant="ghost" size="xs" onClick={copyHash}>
            {copied ? 'Copied' : 'Copy hash'}
          </Button>
        </div>
      ) : null}
    </div>
  )
}

export function DryRunPanel({
  action,
  held = false,
}: {
  action: ActionRecord
  /** The server will not dry-run it (the card says why): no request is offered. */
  held?: boolean
}) {
  const dryRun = useDryRunAction(action.incident_id)
  const run = useSingleFlight()
  const refusal = dryRunRefusal(action)
  const canRequest = canRequestDryRun(action) && !held
  const queued = dryRun.isSuccess && canRequest && !refusal
  const now = useNow(queued)
  const slow = queued && now - dryRun.submittedAt > SLOW_DRY_RUN_S * 1000

  const request = () => run(() => dryRun.mutateAsync(action.id).catch(() => undefined))
  const hasDiff = action.dry_run_diff !== null && !refusal

  return (
    <Section
      variant="subsection"
      title="Dry-run"
      description="A server-side dry-run of the exact change. Nothing is applied. Approval is bound to its result."
    >
      {hasDiff ? <DiffView action={action} /> : null}

      {refusal ? (
        <p role="alert" className="text-sm text-critical-text">
          The dry-run was refused: <span className="wrap-anywhere">{refusal.reason}</span>{' '}
          <span className="text-muted-foreground">({refusal.code})</span>
        </p>
      ) : null}

      {dryRun.isError ? (
        <p role="alert" className="text-sm text-critical-text">
          {describeError(dryRun.error)}
        </p>
      ) : null}

      {dryRun.isPending ? (
        <p className="text-sm text-muted-foreground" aria-busy="true">
          Requesting the dry-run…
        </p>
      ) : null}

      {queued ? (
        <p className="text-sm text-muted-foreground">
          The dry-run is queued. The result appears here when the worker finishes.
          {slow
            ? ' It is taking longer than usual: the worker may be down. Request it again if nothing changes.'
            : ''}
        </p>
      ) : null}

      {!hasDiff && !refusal && !canRequest && !held ? (
        <p className="text-sm text-muted-foreground">No dry-run result was stored for this action.</p>
      ) : null}

      {canRequest ? (
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" disabled={dryRun.isPending} onClick={request}>
            Request dry-run
          </Button>
          {!refusal ? (
            <span className="text-sm text-muted-foreground">Approval needs a dry-run first.</span>
          ) : null}
        </div>
      ) : null}
    </Section>
  )
}
