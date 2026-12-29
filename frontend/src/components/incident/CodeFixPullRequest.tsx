import { githubPullUrl } from '@/lib/codeFixPullRequest'
import type { CodeFixResponse } from '@/types/codefix'

export function CodeFixPullRequest({ fix }: { fix?: CodeFixResponse | null }) {
  const pr = fix?.pull_request
  if (!fix?.branch && !pr) return null
  const href = pr && githubPullUrl(pr.url)
  return (
    <section className="min-w-0 space-y-3">
      <h2 className="type-street-heading">Pull request</h2>
      {fix?.branch && (
        <p>
          Branch: <code>{fix.branch}</code>
        </p>
      )}
      {pr ? (
        <>
          {href ? (
            <a className="text-link underline" href={href} target="_blank" rel="noopener noreferrer">
              View pull request on GitHub
            </a>
          ) : (
            <p>GitHub link unavailable.</p>
          )}
          <p>CI checks: {pr.checks}</p>
          <p>{pr.merged ? 'Merged' : 'Unmerged'}</p>
        </>
      ) : (
        fix?.status === 'proven' && (
          <p>Correction verified. Pull request creation is handled manually by the maintainer.</p>
        )
      )}
    </section>
  )
}
