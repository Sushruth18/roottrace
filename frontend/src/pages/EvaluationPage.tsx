import { useId, useRef, useState, type ChangeEvent, type ReactNode } from 'react'
import { CodeFixEvaluation } from '@/components/evaluation/CodeFixEvaluation'
import { USE_MOCKS } from '@/lib/config'
import { toast } from 'sonner'

import { EvalSection } from '@/components/evaluation/EvalSection'
import { FailureList } from '@/components/evaluation/FailureList'
import { MissesBand } from '@/components/evaluation/MissesBand'
import { ReportDetails } from '@/components/evaluation/ReportDetails'
import { ResultsTable } from '@/components/evaluation/ResultsTable'
import { RunTable } from '@/components/evaluation/RunTable'
import { ScoreBand } from '@/components/evaluation/ScoreBand'
import { TermsList } from '@/components/evaluation/TermsList'
import { Part } from '@/components/incident/Part'
import { RetryButton, StateNote } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { validateEvalResults } from '@/lib/evalValidation'
import { attemptsBySystem, reportNote, withSystemNames } from '@/lib/evalView'
import { pageTitle } from '@/lib/pageTitle'
import { useEvalResults } from '@/lib/queries'
import { cn } from '@/lib/utils'
import type { EvalCitationGrades, EvalResults } from '@/types/api'

const COLUMN = 'pt-14 pb-18 max-[901px]:pt-10 max-[901px]:pb-12'

export function EvaluationPage() {
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [uploadedReport, setUploadedReport] = useState<{
    filename: string
    data: EvalResults
  } | null>(null)

  const { data: apiResults, isPending, isError, error, refetch } = useEvalResults()

  const report = uploadedReport?.data ?? apiResults ?? null

  const handleFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return

    try {
      const text = await file.text()
      const parsed: unknown = JSON.parse(text)
      const result = validateEvalResults(parsed)
      if (!result.ok) {
        toast.error(result.error)
        return
      }
      setUploadedReport({ filename: file.name, data: result.data })
      toast.success(`Loaded ${file.name} (${result.data.eval_id})`)
    } catch {
      toast.error('That file is not valid JSON.')
    }
  }

  const loadButton = (
    <Button type="button" variant="line" size="street" onClick={() => fileInputRef.current?.click()}>
      Load report JSON
    </Button>
  )

  return (
    <>
      <title>{pageTitle('Evaluation')}</title>
      <input ref={fileInputRef} type="file" accept=".json,application/json" className="hidden" onChange={handleFileChange} />

      <ScoreBand report={report}>
        {uploadedReport ? (
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3 pt-2">
            <p className="max-w-[30em] text-base">
              Showing your uploaded file <b className="wrap-anywhere">{uploadedReport.filename}</b>, not the report the app ships with.
            </p>
            <Button type="button" variant="line" size="street" onClick={() => setUploadedReport(null)}>
              Clear uploaded report
            </Button>
          </div>
        ) : report ? null : isPending ? (
          <p role="status" className="text-[18px]">
            Loading evaluation results…
          </p>
        ) : isError ? (
          <>
            <StateNote tone="critical" className="py-0 text-base">
              {error instanceof Error ? error.message : 'Evaluation results could not be loaded.'}
            </StateNote>
            <div className="flex flex-wrap gap-3">
              <RetryButton onRetry={() => void refetch()} />
              {loadButton}
            </div>
          </>
        ) : (
          <>
            <p className="text-[18px]">The backend does not serve evaluation results yet.</p>
            <p className="max-w-[34em] text-base">
              Use <b>Load report JSON</b> to open any <b className="wrap-anywhere">eval/reports/*/results.json</b> file here in the
              browser.
            </p>
            {loadButton}
          </>
        )}
      </ScoreBand>

      {/* A new report starts from the short table and unset filters. */}
      {report ? <Report key={report.eval_id} report={report} filename={uploadedReport?.filename} loadButton={loadButton} /> : null}
      <CodeFixEvaluation sample={USE_MOCKS} />
    </>
  )
}

function Report({ report, filename, loadButton }: { report: EvalResults; filename?: string; loadButton: ReactNode }) {
  const [showAll, setShowAll] = useState(false)
  const tableId = useId()
  const threats = report.threats ?? []
  return (
    <>
      <MissesBand report={report} />

      <Band tone="paper">
        <StreetColumn className={COLUMN}>
          <EvalSection title="Every number" actions={loadButton}>
            <div id={tableId}>
              <ResultsTable summary={report.summary} showAll={showAll} />
            </div>
            <div className="mt-5 flex flex-wrap items-center justify-between gap-x-8 gap-y-4">
              <p className="text-base">{reportNote(report)}</p>
              {report.summary.length > 0 ? (
                <Button
                  type="button"
                  variant="line"
                  size="street"
                  aria-expanded={showAll}
                  aria-controls={tableId}
                  onClick={() => setShowAll(!showAll)}
                >
                  {showAll ? 'Show fewer measures' : 'Show all measures'}
                </Button>
              ) : null}
            </div>
          </EvalSection>
        </StreetColumn>
      </Band>

      <Band tone="fog">
        <StreetColumn className={cn(COLUMN, 'grid gap-x-12.5 gap-y-10 min-[901px]:grid-cols-2')}>
          <TermsList />
          {report.citation_grades ? <CitationCheck grades={report.citation_grades} /> : null}
        </StreetColumn>
      </Band>

      <Band tone="paper">
        <StreetColumn className={cn(COLUMN, 'grid grid-cols-1 gap-y-14')}>
          <FailureList failures={report.failures} attempts={report.k} attemptsOf={attemptsBySystem(report)} />
          <RunTable runs={report.runs} />
        </StreetColumn>
      </Band>

      <Band tone="fog" className="flex-1">
        <StreetColumn className={cn(COLUMN, 'grid grid-cols-1 gap-y-14')}>
          <EvalSection title="Limits of this evaluation">
            <div className="grid gap-x-12.5 gap-y-9 min-[901px]:grid-cols-2">
              <Part title="Raw-log baseline (B1) limitation">
                <p className="max-w-prose text-base wrap-anywhere">{withSystemNames(report.b1_limitation ?? '')}</p>
              </Part>
              <Part title="Threats to validity">
                {threats.length === 0 ? (
                  <p className="text-base">None listed.</p>
                ) : (
                  <ul className="flex max-w-prose list-disc flex-col gap-2 pl-5 text-base">
                    {threats.map((threat) => (
                      <li key={threat} className="wrap-anywhere">
                        {withSystemNames(threat)}
                      </li>
                    ))}
                  </ul>
                )}
              </Part>
            </div>
          </EvalSection>
          <ReportDetails report={report} filename={filename} />
        </StreetColumn>
      </Band>
    </>
  )
}

/** People read a sample of our own citations and graded them. Their count, never green: it is not a machine check. */
function CitationCheck({ grades }: { grades: EvalCitationGrades }) {
  return (
    <EvalSection title="Human check of citations">
      <p className="mb-4 text-base">
        People graded {grades.graded} of {grades.sampled} sampled citations:
      </p>
      <div className="flex flex-wrap gap-2">
        <Badge variant="outline" className="h-8 border-current text-[15px]">
          {grades.supports} support the claim
        </Badge>
        <Badge variant="outline" className="h-8 border-warning text-[15px] text-warning-text">
          {grades.partly} partly
        </Badge>
        <Badge variant="outline" className="h-8 border-critical text-[15px] text-critical-text">
          {grades.does_not_support} do not
        </Badge>
      </div>
    </EvalSection>
  )
}
