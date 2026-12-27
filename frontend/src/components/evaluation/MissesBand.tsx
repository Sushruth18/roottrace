import { Band, StreetColumn } from '@/components/street/Band'
import { attemptsBySystem, missesByCause, numberWord, OUR_SYSTEM, triesNote } from '@/lib/evalView'
import { cn } from '@/lib/utils'
import type { EvalResults } from '@/types/api'

/**
 * What our own system got wrong, by the real cause: what it answered, what it was, and the report's own reasons.
 * No explanation is added here. Nothing is shown when the report has no run with a known cause.
 */
export function MissesBand({ report }: { report: EvalResults }) {
  const groups = missesByCause(report)
  const count = groups.reduce((n, group) => n + group.misses.length, 0)
  const score = report.summary.find((s) => s.system === OUR_SYSTEM)?.top1.all
  const attempts = attemptsBySystem(report).get(OUR_SYSTEM) ?? 1

  if (count === 0) {
    if (!score || score.total === 0 || score.correct !== score.total) return null
    return (
      <Band as="section" tone="fog" aria-labelledby="misses-title">
        <StreetColumn className="py-11">
          <h2 id="misses-title" className="type-street-heading">
            It got every one right.
          </h2>
        </StreetColumn>
      </Band>
    )
  }

  return (
    <Band as="section" tone="coral" aria-labelledby="misses-title">
      <StreetColumn className="pt-13 pb-14 max-[901px]:pt-10 max-[901px]:pb-11">
        <div className="misses">
          <div className="flex min-w-0 flex-col gap-3">
            <h2 id="misses-title" className="type-street-heading">
              The {numberWord(count)} {attempts > 1 ? (count === 1 ? 'answer ' : 'answers ') : ''}it got wrong
            </h2>
            {attempts > 1 && score ? (
              <p className="text-base">
                Out of {score.total} answers: {triesNote(report, OUR_SYSTEM)}.
              </p>
            ) : null}
          </div>
          <div className="misses-groups">
            {groups.map(({ cause, misses }) => (
              <div key={cause} className="min-w-0">
                <h3 className="text-[19px] leading-snug font-bold">
                  <span className="mb-2 block text-[60px] leading-[0.98] font-extrabold tracking-[-0.03em] [font-stretch:112%]">
                    {misses.length}
                  </span>
                  {cause}
                </h3>
                <ul className="mt-3 flex flex-col gap-3.5">
                  {misses.map((miss) => (
                    <li key={`${miss.runId}-${miss.repetition}`} className="border-t border-current pt-3 text-base wrap-anywhere">
                      <p className="font-mono text-[14px]">
                        <span translate="no">{miss.runId}</span>
                        {attempts > 1 ? <span className="font-sans">{`, attempt ${miss.repetition} of ${attempts}`}</span> : null}
                      </p>
                      <p>{miss.sentence}</p>
                      {miss.reasons.length > 0 ? (
                        <ul aria-label="Why the report counts it as wrong" className={cn('mt-1 text-[15px]', miss.reasons.length > 1 && 'list-disc pl-4.5')}>
                          {miss.reasons.map((reason) => (
                            <li key={reason}>
                              {reason}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      </StreetColumn>
    </Band>
  )
}
