import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { githubPullUrl } from '@/lib/codeFixPullRequest'
import type { CodeFixResponse } from '@/types/codefix'

interface Props {
  fix?: CodeFixResponse | null
  service: string | null
  sample: boolean
  disabled: boolean
  ready: boolean
  submit: (target: string) => void
}

export function CodeFixPullRequest({ fix, service, sample, disabled, ready, submit }: Props) {
  const [target, setTarget] = useState('')
  const pr = fix?.pull_request
  const href = pr && !sample && githubPullUrl(pr.url)
  let availability = 'Waiting for current correction details.'
  if (ready) {
    availability = fix
      ? {
          drafted: 'The correction is awaiting approval.',
          testing: 'Tests are running.',
          refused: 'Generation was refused.',
          rejected: 'The correction was rejected.',
          not_proven: 'The correction did not pass verification.',
          proven: 'Waiting for the service and reviewed correction.',
        }[fix.status]
      : 'A correction is required before opening a pull request.'
  }
  if (!sample && fix?.status === 'proven') availability = 'Live pull request creation is unavailable.'
  const canCreate = sample && ready && service && fix?.status === 'proven' && fix.draft_hash && !pr
  return (
    <section className="min-w-0 space-y-3">
      <h2 className="type-street-heading">Pull request</h2>
      {sample && <strong>Sample data — local pull request simulation</strong>}
      {pr ? (
        <>
          {href ? (
            <a className="text-link underline" href={href} target="_blank" rel="noopener noreferrer">
              View pull request on GitHub
            </a>
          ) : (
            <p>{sample ? 'Simulated pull request opened.' : 'GitHub link unavailable.'}</p>
          )}
          {fix.branch && (
            <p>
              Branch: <code>{fix.branch}</code>
            </p>
          )}
          <p>CI checks: {pr.checks}</p>
          <p>{pr.merged ? 'Merged' : 'Unmerged'}</p>
        </>
      ) : canCreate ? (
        <div className="space-y-2">
          <p>Create a sample pull request for human review.</p>
          <label className="block">
            Confirm service for pull request: type <b>{service}</b>
            <input
              className="block max-w-full rounded-control border border-line-strong bg-tile px-3 py-2"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              disabled={disabled}
            />
          </label>
          <Button
            variant="solid"
            size="street"
            disabled={disabled || target !== service}
            onClick={() => submit(target)}
          >
            Open pull request
          </Button>
        </div>
      ) : (
        <p>{availability}</p>
      )}
    </section>
  )
}
