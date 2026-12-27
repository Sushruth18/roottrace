import type { ReactNode } from 'react'

import { Band, StreetColumn } from '@/components/street/Band'
import { attemptsPerRun, namesNoCause, ourSystemFirst, OUR_SYSTEM, scoreIntro, scoreName, triesNote } from '@/lib/evalView'
import type { EvalResults, EvalSystemSummary } from '@/types/api'

const TITLE = 'How often is it right?'

/** The top of the page: the question. With a report, each system's score with one square per answer to a known cause. */
export function ScoreBand({ report, children }: { report: EvalResults | null; children?: ReactNode }) {
  const intro = report ? scoreIntro(report) : null
  const systems = report && intro ? ourSystemFirst(report.summary) : []
  return (
    <Band as="section" tone="sun" ground aria-label={report ? 'Score' : 'Evaluation'}>
      <StreetColumn className="pt-6.5 pb-15 max-[901px]:pb-11">
        <div className="score" data-systems={systems.length}>
          <div className="flex min-w-0 flex-col items-start gap-4">
            <h1 className="type-street-title">{TITLE}</h1>
            {intro ? (
              <>
                <p className="max-w-[27em] text-[21px] leading-normal max-[901px]:text-[18px]">{intro.question}</p>
                <p className="max-w-[30em] text-base">{intro.sample}</p>
              </>
            ) : report ? (
              <p className="max-w-[27em] text-[18px] leading-normal">
                This report has no runs with a known cause, so there is no score to give.
              </p>
            ) : null}
            {children}
          </div>
          {systems.length > 0 && report ? (
            <ul aria-label={attemptsPerRun(report) === 1 ? 'Right on the first answer' : 'Right answers'} className="score-list">
              {systems.map((system) => (
                <Score key={system.system} system={system} report={report} />
              ))}
            </ul>
          ) : null}
        </div>
      </StreetColumn>
    </Band>
  )
}

/** The most squares that still read as squares in one row. */
const PER_ROW = 14

function Score({ system, report }: { system: EvalSystemSummary; report: EvalResults }) {
  const { correct, total } = system.top1.all
  const { name, note } = scoreName(system, report)
  const tries = triesNote(report, system.system)
  const service = system.service_top1.all
  const percent = total > 0 ? `${Math.round((correct / total) * 100)}%` : null
  const rows = Math.ceil(total / PER_ROW)
  return (
    <li className="min-w-0">
      <div className="flex items-end justify-between gap-5">
        <div className="min-w-0 text-[22px] leading-tight font-extrabold wrap-anywhere">
          <span translate="no">{name}</span>
          <span className="block text-base font-medium">{[note, percent].filter(Boolean).join(', ')}</span>
        </div>
        {total > 0 ? (
          <p className="score-number shrink-0">
            {correct}
            <span> of {total}</span>
          </p>
        ) : namesNoCause(system) ? null : (
          <p className="shrink-0 text-base">No runs with a known cause</p>
        )}
      </div>
      {namesNoCause(system) ? (
        <p className="mt-2 text-base">
          <b>Not judged</b> on the cause: it names only a service. It named the right service {service.correct} of{' '}
          {service.total} times.
        </p>
      ) : tries ? (
        <p className="mt-2 text-base">{tries}</p>
      ) : null}
      {total > 0 ? (
        <div
          aria-hidden="true"
          className="score-squares"
          data-ours={system.system === OUR_SYSTEM ? '' : undefined}
          data-rows={rows > 1 ? '' : undefined}
          style={{ gridTemplateColumns: `repeat(${Math.ceil(total / rows)}, minmax(0, 1fr))` }}
        >
          {Array.from({ length: total }, (_, i) => (
            <i key={i} data-square={i < correct ? 'right' : 'wrong'} />
          ))}
        </div>
      ) : null}
    </li>
  )
}
