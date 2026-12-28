import { ScrollBox } from '@/components/layout/ScrollBox'
import type { CodeFixResponse } from '@/types/codefix'

const labels = {
  new_test_before: 'New test on original code',
  new_test_after: 'New test after the fix',
  all_tests_after: 'All tests after the fix',
}
export function CodeFixProof({ fix, sample = false }: { fix: CodeFixResponse | null; sample?: boolean }) {
  const status = fix?.status
  return (
    <section className="min-w-0 space-y-3">
      <div className="flex flex-wrap items-center gap-4">
        <h2 className="type-street-heading">Proof</h2>
        <strong
          role="status"
          className={
            'rounded-chip border-2 px-3 py-1 text-xl ' +
            (status === 'not_proven' ? 'text-warning-text bg-warning-tint' : 'border-line-strong')
          }
        >
          {status === 'proven'
            ? 'Proven'
            : status === 'testing'
              ? 'Testing'
              : status === 'not_proven'
                ? 'Not proven'
                : 'No proof yet'}
        </strong>
        {sample && <strong className="text-base">Sample data — simulated proof</strong>}
      </div>
      <p>
        The new test should fail on the original code. A setup error or unrelated failure does not demonstrate the
        defect.
      </p>
      {(Object.keys(labels) as (keyof typeof labels)[]).map((key, i) => {
        const run = fix?.runs[key]
        return (
          <div key={key} className="min-w-0 space-y-2 border-t border-line pt-3">
            <div className="flex flex-wrap items-center gap-3">
              <span aria-hidden className="font-bold">
                {i + 1}.
              </span>
              <h3 className="text-xl font-bold">{labels[key]}</h3>
              <strong
                className={
                  'rounded-chip border px-2 text-base ' +
                  (run && !run.ok ? 'text-critical-text bg-critical-tint' : 'border-line-strong')
                }
              >
                {run ? (run.ok ? 'Passed' : 'Failed') : 'Pending'}
              </strong>
            </div>
            {run && (
              <>
                <p>{run.summary}</p>
                {run.output && (
                  <details open={!run.ok}>
                    <summary className="cursor-pointer font-bold text-link">
                      Show output for {labels[key].toLowerCase()}
                    </summary>
                    <ScrollBox label={labels[key] + ' output'}>
                      <pre className="bg-diff-bg p-3 text-[15px] whitespace-pre-wrap wrap-anywhere">
                        {run.output}
                      </pre>
                    </ScrollBox>
                  </details>
                )}
              </>
            )}
          </div>
        )
      })}
      <p className="text-base">These tests do not confirm GitHub CI, merge, deployment or production recovery.</p>
    </section>
  )
}
