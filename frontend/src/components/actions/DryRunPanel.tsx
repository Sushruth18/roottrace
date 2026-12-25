import { useState } from 'react'
import { AlertTriangleIcon } from 'lucide-react'

import { ScrollBox } from '@/components/layout/ScrollBox'
import { Button } from '@/components/ui/button'
import { describeError } from '@/lib/describeError'
import type { DryRunRequest } from '@/lib/useDryRunRequest'
import { cn } from '@/lib/utils'
import type { ActionRecord } from '@/types/api'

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
          <p className="text-[14px] font-bold text-ink-muted">Blast radius</p>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-base">
            {scope.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-ink-muted">{label}</dt>
                <dd className="min-w-0 wrap-anywhere text-ink">{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}

      <div className="flex flex-col gap-1">
        <p className="text-[14px] font-bold text-ink-muted">Change, before and after</p>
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
                    !line.startsWith('-') && !line.startsWith('+') && 'text-ink',
                  )}
                >
                  {line}
                </div>
              ))}
            </pre>
          </ScrollBox>
        ) : (
          <p className="text-base text-ink-muted">The dry-run reported no line-by-line change.</p>
        )}
        <p className="text-[14px] text-ink-muted">A minus line is the state now. A plus line is the state after.</p>
      </div>

      {warnings.length > 0 ? (
        <ul className="flex flex-col gap-1 text-base font-bold text-warning-text">
          {warnings.map((w) => (
            <li key={w} className="flex gap-2">
              <AlertTriangleIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
              <span className="wrap-anywhere">{w}</span>
            </li>
          ))}
        </ul>
      ) : null}

      {action.action_hash ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[14px]">
          <span className="text-ink-muted">Approval is bound to this hash</span>
          <span className="font-mono text-[13px] break-all text-ink">{action.action_hash}</span>
          <Button type="button" variant="outline" size="xs" onClick={copyHash}>
            {copied ? 'Copied' : 'Copy hash'}
          </Button>
        </div>
      ) : null}
    </div>
  )
}

/** What came of asking, until the result is stored on the action. */
export function DryRunNotes({ dryRun }: { dryRun: DryRunRequest }) {
  const { canRequest, refusal, queued, pending, error, slow } = dryRun
  return (
    <>
      {canRequest ? (
        <p className="max-w-prose">
          A server-side dry-run of the exact change. Nothing is applied. Approval is bound to its result.
        </p>
      ) : null}
      {refusal ? (
        <p role="alert" className="font-bold text-critical-text">
          The dry-run was refused: <span className="wrap-anywhere">{refusal.reason}</span>{' '}
          <span className="font-normal text-ink-muted">({refusal.code})</span>
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="font-bold text-critical-text">
          {describeError(error)}
        </p>
      ) : null}
      {pending ? <p aria-busy="true">Requesting the dry-run…</p> : null}
      {queued ? (
        <p className="max-w-prose">
          The dry-run is queued. The result appears here when the worker finishes.
          {slow
            ? ' It is taking longer than usual: the worker may be down. Request it again if nothing changes.'
            : ''}
        </p>
      ) : null}
    </>
  )
}
