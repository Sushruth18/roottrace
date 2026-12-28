import { useState } from 'react'
import { ScrollBox } from '@/components/layout/ScrollBox'
import { Button } from '@/components/ui/button'
import type { CodeFixResponse } from '@/types/codefix'
import { Source } from './CodeContext'

export function CodeFixDraft({ fix }: { fix: CodeFixResponse }) {
  return (
    <>
      {fix.status === 'refused' ? <strong>Refused</strong> : <strong>Drafted by AI</strong>}
      {fix.status === 'rejected' && <p>Rejected</p>}
      {fix.reason && <p>{fix.reason}</p>}
      <p>{fix.explanation}</p>
      <p className="font-mono">{fix.path}</p>
      <div className="grid min-w-0 gap-5 lg:grid-cols-2">
        {(['before', 'after'] as const).map((key) => {
          const label = key === 'before' ? 'Before' : 'After'
          const lines = fix[key]
          return (
            lines && (
              <div key={key} className="min-w-0">
                <h3 className="mb-2 text-xl font-bold">{label}</h3>
                <div
                  className={
                    key === 'before'
                      ? 'border-l-4 border-line-strong text-diff-removed'
                      : 'border-l-4 border-link font-bold text-diff-added'
                  }
                >
                  <Source label={label} lines={lines} />
                </div>
              </div>
            )
          )
        })}
      </div>
      {fix.test_name && <h3 className="font-bold">New test — {fix.test_name}</h3>}
      {fix.test_code && (
        <ScrollBox label="New test code">
          <pre className="bg-diff-bg p-3 text-[15px] whitespace-pre-wrap wrap-anywhere">{fix.test_code}</pre>
        </ScrollBox>
      )}
      {fix.checks.length > 0 && (
        <>
          <h3 className="text-xl font-bold">Checks</h3>
          <ul>
            {fix.checks.map((c, i) => (
              <li key={i}>
                {c.ok ? 'Passed' : 'Failed'} — {c.name}
              </li>
            ))}
          </ul>
        </>
      )}
      {fix.approved_by && <p>Approved by {fix.approved_by}</p>}
    </>
  )
}
export function Confirmation({
  service,
  busy,
  submit,
}: {
  service: string | null
  busy: boolean
  submit: (action: 'approve' | 'reject', input: string) => void
}) {
  const [target, setTarget] = useState('')
  const [reason, setReason] = useState('')
  const input = 'mt-2 block min-h-11 w-full rounded-control border border-line-strong bg-tile px-3 text-ink'
  return (
    <fieldset disabled={busy} className="grid min-w-0 gap-6 md:grid-cols-2">
      <div className="space-y-3">
        {service ? (
          <label className="block">
            Type {service} to approve this draft
            <input
              autoComplete="off"
              className={input}
              value={target}
              onChange={(e) => setTarget(e.target.value)}
            />
          </label>
        ) : (
          <p>Service unavailable. Approval disabled.</p>
        )}
        <Button
          size="street"
          variant="solid"
          disabled={!service || target !== service}
          onClick={() => submit('approve', target)}
        >
          Approve
        </Button>
      </div>
      <div className="space-y-3">
        <label className="block">
          Reason for rejection
          <input className={input} value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
        <Button size="street" variant="line" disabled={!reason.trim()} onClick={() => submit('reject', reason)}>
          Reject
        </Button>
      </div>
    </fieldset>
  )
}
