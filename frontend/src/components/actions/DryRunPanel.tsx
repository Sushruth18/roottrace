import { useEffect, useState } from 'react'
import { AlertTriangleIcon } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { configMapChanges } from '@/lib/actionState'
import { describeError } from '@/lib/describeError'
import type { DryRunRequest } from '@/lib/useDryRunRequest'
import { cn } from '@/lib/utils'
import type { ActionRecord } from '@/types/api'

/** How long the button says "Copied". */
const COPIED_MS = 2000

function asText(value: unknown): string | null {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : null
}

/** The server supplies both names. The confirmation always uses the service. */
export function ConfigMapIdentity({ action }: { action: ActionRecord }) {
  return (
    <dl className="flex max-w-full flex-wrap gap-x-8 gap-y-2 text-base">
      <div><dt>Service</dt><dd translate="no" className="font-bold">{action.target}</dd></div>
      <div className="min-w-0">
        <dt>ConfigMap</dt>
        <dd translate="no" className="font-bold wrap-anywhere">{action.configmap || 'Unavailable'}</dd>
      </div>
      {action.namespace ? (
        <div className="min-w-0">
          <dt>Namespace</dt>
          <dd translate="no" className="font-bold wrap-anywhere">{action.namespace}</dd>
        </div>
      ) : null}
    </dl>
  )
}

function ConfigMapDiff({ action }: { action: ActionRecord }) {
  const changes = configMapChanges(action)
  if (!changes) return <p className="font-bold text-warning-text">No complete ConfigMap preview is available.</p>
  return (
    <>
      <p className="text-base">Server-side dry-run passed</p>
      <ul aria-label="Configuration changes" className="grid min-w-0 grid-cols-1 gap-3">
        {changes.map(({ key, current_value, restored_value }) => (
          <li key={key} className="min-w-0 rounded-control bg-diff-bg p-4 wrap-anywhere">
            <code translate="no" className="font-mono text-[14px] font-bold">{key}</code>
            <dl className="mt-2 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1 text-[14px]">
              <dt className="text-diff-removed">Current</dt>
              <dd translate="no" className="font-mono whitespace-pre-wrap text-diff-removed">
                {current_value === '' ? <em>Empty string</em> : current_value}
              </dd>
              <dt className="font-bold text-diff-added">Restore to</dt>
              <dd translate="no" className="font-mono font-bold whitespace-pre-wrap text-diff-added">
                {restored_value === '' ? <em>Empty string</em> : restored_value}
              </dd>
            </dl>
          </li>
        ))}
      </ul>
      <p className="flex gap-2 rounded-control bg-warning-tint p-3 text-base font-bold text-warning-text">
        <AlertTriangleIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
        <span>Applying these changes will restart the {action.target} Deployment.</span>
      </p>
    </>
  )
}

/** The returned dry-run: what changes (before and after), its blast radius and any warnings. */
export function DiffView({ action }: { action: ActionRecord }) {
  const [copy, setCopy] = useState<'idle' | 'copied' | 'failed'>('idle')
  useEffect(() => {
    if (copy !== 'copied') return
    const timer = setTimeout(() => setCopy('idle'), COPIED_MS)
    return () => clearTimeout(timer)
  }, [copy])
  const copyHash = async () => {
    if (!action.action_hash) return
    try {
      await navigator.clipboard.writeText(action.action_hash)
      setCopy('copied')
    } catch {
      setCopy('failed')
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {action.action_id === 'revert_configmap' ? <ConfigMapDiff action={action} /> : <DeploymentDiff action={action} />}

      {action.action_hash ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[14px]">
          <span className="text-ink-muted">Approval is bound to this hash</span>
          <span className="font-mono text-[13px] break-all text-ink">{action.action_hash}</span>
          <Button type="button" variant="outline" size="xs" onClick={copyHash}>
            {copy === 'copied' ? 'Copied' : 'Copy hash'}
          </Button>
          <span role="status" className="font-bold text-critical-text">
            {copy === 'failed' ? (
              "Couldn't copy. Select the hash instead."
            ) : copy === 'copied' ? (
              <span className="sr-only">Hash copied.</span>
            ) : null}
          </span>
        </div>
      ) : null}
    </div>
  )
}

function DeploymentDiff({ action }: { action: ActionRecord }) {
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

  return (
    <>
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
          <pre className="rounded-control bg-diff-bg p-4 font-mono text-[13px] leading-relaxed">
            {changes.map((line, i) => (
              <div
                key={i}
                className={cn(
                  // A long line goes on under its own text, clear of the minus and plus.
                  'pl-[2ch] -indent-[2ch] whitespace-pre-wrap wrap-anywhere',
                  line.startsWith('-') && 'text-diff-removed',
                  line.startsWith('+') && 'font-bold text-diff-added',
                  !line.startsWith('-') && !line.startsWith('+') && 'text-ink',
                )}
              >
                {line}
              </div>
            ))}
          </pre>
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
    </>
  )
}

/** What came of asking, until the result is stored on the action. */
export function DryRunNotes({ dryRun }: { dryRun: DryRunRequest }) {
  const { canRequest, refusalToShow: refusal, queued, pending, error, slow } = dryRun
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
