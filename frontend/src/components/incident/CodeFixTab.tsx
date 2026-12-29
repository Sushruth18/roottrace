import { useLayoutEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/apiError'
import { USE_MOCKS } from '@/lib/config'
import type { SelectEvidence } from '@/lib/openEvidence'
import { useCodeReview } from '@/lib/queries'
import { useSingleFlight } from '@/lib/useSingleFlight'
import { approvedLocally, hasCodeSample, selectSample } from '@/mocks/codefix'
import type { Alert, IncidentSummary, Investigation, EvidenceItem } from '@/types/api'
import { CodeContext } from './CodeContext'
import { CodeFixDraft, Confirmation } from './CodeFixDraft'
import { CodeFixSteps } from './CodeFixSteps'
import { CopyRecordValues } from './CodeFixRecords'
import { CodeFixPullRequest } from './CodeFixPullRequest'
import { CodeFixProof } from './CodeFixProof'

const reviewMessages = {
  drafted: 'Awaiting human approval.',
  testing: 'Testing in progress.',
  proven: 'Testing completed successfully.',
  rejected: 'Draft rejected.',
  refused: 'Fix generation refused.',
  not_proven: 'Correction could not be verified.',
}
interface Props {
  incident?: IncidentSummary
  investigation?: Investigation | null
  alerts?: Alert[]
  investigationId: string
  evidence: EvidenceItem[]
  onSelectEvidence: SelectEvidence
}
export function CodeFixTab(props: Props) {
  if (!props.investigationId) return <p role="status">No active investigation.</p>
  if (!USE_MOCKS && hasCodeSample(props.investigationId)) {
    return <p role="status">This investigation requires mock mode.</p>
  }
  return <Review key={props.investigationId} {...props} />
}

function Review({ investigationId: id, incident, investigation, alerts, evidence, onSelectEvidence }: Props) {
  const { code, fix, write, refresh, lock, acquire, setLock } = useCodeReview(id)
  const single = useSingleFlight()
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const draft = fix.data
  const service = code.data?.service ?? null
  const hash = draft?.draft_hash
  const identity = JSON.stringify([id, service, hash, draft?.status])
  const active = useRef(false)
  useLayoutEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])
  const submit = (action: 'approve' | 'reject' | 'draft' | 'pull-request', input = '') =>
    single(async () => {
      if (!acquire()) return
      let uncertain = false
      setBusy(true)
      setNotice('')
      try {
        const [current, source] = await Promise.all([fix.refetch(), code.refetch()])
        if (!active.current) return
        if (current.isError || source.isError) {
          setNotice('Could not check the current correction and service. Refresh before trying again.')
          return
        }
        if (action === 'draft') {
          if (current.data === null && source.data?.location?.line_confirmed &&
              service && source.data.service === service && source.data.change) {
            await write.mutateAsync([id, 'draft'])
          }
          return
        }
        if (action === 'pull-request') {
          if (USE_MOCKS && current.data?.status === 'proven' && !current.data.pull_request &&
              hash && current.data.draft_hash === hash && service && source.data?.service === service && input === service) {
            await write.mutateAsync([id, 'pull-request', { typed_target: input }])
          }
          return
        }
        if (!hash || draft?.status !== 'drafted' || !input.trim()) return
        if (
          current.data?.status !== 'drafted' ||
          current.data.draft_hash !== hash ||
          source.data?.service !== service ||
          current.data.approved_by !== null
        ) {
          setNotice('The draft or service changed or could not be checked. Review it again.')
          return
        }
        if (action === 'approve') {
          if (service && input === service)
            await write.mutateAsync([id, 'approve', { typed_target: input, draft_hash: hash }])
        } else {
          // The reason-only API cannot guard against a redraft between this read and the write.
          await write.mutateAsync([id, 'reject', { reason: input.trim() }])
        }
      } catch (error) {
        uncertain = true
        setNotice(
          error instanceof ApiError && error.code && ['forbidden', 'not_found', 'cannot_draft', 'fix_locked', 'gemini_unavailable', 'service_unavailable'].includes(error.code)
            ? error.message
            : 'Could not confirm the result. Refresh before trying again. ' + (error instanceof Error ? error.message : ''),
        )
      } finally {
        setLock(uncertain ? 'uncertain' : 'ready')
        setBusy(false)
      }
    })
  const steps = (
    <CodeFixSteps
      id={id}
      incident={incident}
      investigation={investigation}
      alerts={alerts}
      evidence={evidence}
      code={code.isError ? undefined : code.data}
      fix={fix.isError ? undefined : draft}
      sample={USE_MOCKS}
      localApproval={USE_MOCKS && approvedLocally(id, hash)}
    />
  )
  if (USE_MOCKS && !hasCodeSample(id))
    return (
      <section className="space-y-3">
        {steps}
        <h2 className="type-street-heading">Code unavailable</h2>
        <p>Sample data — no code fix is linked to this investigation.</p>
      </section>
    )
  const locked = busy || lock !== 'ready' || write.isPending
  return (
    <div className="min-w-0 divide-y divide-line-strong wrap-anywhere text-lg leading-normal [&>section]:py-6 [&_h2]:text-3xl">
      {USE_MOCKS && (
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4">
          <strong>Sample data — all actions and test results are simulated locally.</strong>
          <label>
            Sample state{' '}
            <select
              className="rounded-control border border-line-strong bg-tile p-2 text-ink"
              disabled={lock !== 'ready'}
              value={draft?.status ?? 'none'}
              onChange={(e) => {
                selectSample(id, e.target.value as Parameters<typeof selectSample>[1])
                setNotice('')
                write.reset()
                void refresh()
              }}
            >
              <option value="none">No draft</option>
              <option value="drafted">Drafted</option>
              <option value="refused">Refusal</option>
              <option value="rejected">After rejection</option>
              <option value="testing">Running tests</option>
              <option value="not_proven">Setup failure</option>
              <option value="proven">Successful run</option>
            </select>
          </label>
        </div>
      )}
      {steps}
      {code.isLoading && <p role="status">Loading code…</p>}
      {code.isError && (
        <p role="alert">
          Could not load code. {code.error.message}{' '}
          <Button variant="line" onClick={() => void code.refetch()}>
            Retry code
          </Button>
        </p>
      )}
      {code.data && (
        <CodeContext
          code={code.data}
          evidence={evidence.filter((e) => e.investigation_id === id)}
          onSelectEvidence={onSelectEvidence}
        >
          {code.data.trigger && (
            <CopyRecordValues key={JSON.stringify(code.data.trigger.examples)}
              examples={code.data.trigger.examples ?? []}
              partial={(code.data.trigger.examples?.length ?? 0) < code.data.trigger.examples_total} />
          )}
        </CodeContext>
      )}
      <section className="min-w-0 space-y-4">
        <h2 className="type-street-heading">The fix</h2>
        {USE_MOCKS && <strong className="block">Sample data</strong>}
        {fix.isLoading && <p role="status">Loading fix…</p>}
        {fix.isError && (
          <p role="alert">
            Could not load the current fix. {fix.error.message}{' '}
            <Button variant="line" onClick={() => void refresh()}>
              Retry fix
            </Button>
          </p>
        )}
        {draft === null && !fix.isError && (
          <>
            <p role="status">{lock === 'pending' ? 'Checking or generating the correction…' : 'No draft yet.'}</p>
            {code.isSuccess && code.data.location?.line_confirmed && service && code.data.change && (
              <Button
                variant="solid"
                size="street"
                disabled={locked || fix.isFetching || code.isFetching}
                onClick={() => void submit('draft')}
              >
                Draft a fix
              </Button>
            )}
          </>
        )}
        {draft && <CodeFixDraft fix={draft} />}
      </section>
      <section className="space-y-4">
        <h2 className="type-street-heading">Approve and Reject</h2>
        <p role="status" className="font-bold">
          {fix.isError
            ? 'Review status unavailable.'
            : draft
              ? reviewMessages[draft.status]
              : draft === null
                ? 'Awaiting fix generation.'
                : 'Loading review…'}
        </p>
        {!USE_MOCKS ? (
          <p>Live approval and rejection are unavailable.</p>
        ) : (
          <>
            <strong>Sample data — local review only</strong>
            {draft?.status === 'drafted' && hash && !draft.approved_by && !fix.isError && !code.isError && (
              <Confirmation key={identity} service={service} busy={locked} submit={submit} />
            )}
          </>
        )}
        {busy && <p role="status">Checking request…</p>}
        {notice && <p role="alert">{notice}</p>}
        {lock === 'uncertain' && !notice && <p role="alert">Refresh the stored correction before trying again.</p>}
        {lock === 'uncertain' && (
          <Button
            variant="line"
            disabled={busy}
            onClick={async () => {
              if (!acquire('uncertain')) return
              const result = await fix.refetch()
              if (result.isSuccess) {
                setLock('ready')
                write.reset()
                setNotice('')
              } else {
                setLock('uncertain')
              }
            }}
          >
            Refresh status
          </Button>
        )}
      </section>
      <CodeFixProof sample={USE_MOCKS} fix={draft ?? null} />
      <CodeFixPullRequest key={identity} fix={draft} service={service} sample={USE_MOCKS}
        ready={fix.isSuccess && code.isSuccess} disabled={locked} submit={target => void submit('pull-request', target)} />
    </div>
  )
}
