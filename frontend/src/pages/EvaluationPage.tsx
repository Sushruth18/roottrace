import { useRef, useState, type ChangeEvent } from 'react'
import { toast } from 'sonner'

import { FailureList } from '@/components/evaluation/FailureList'
import { ReportDetails } from '@/components/evaluation/ReportDetails'
import { ResultsTable } from '@/components/evaluation/ResultsTable'
import { RunTable } from '@/components/evaluation/RunTable'
import { TermsList } from '@/components/evaluation/TermsList'
import { PageHeader } from '@/components/layout/PageHeader'
import { Section, StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { PRODUCT_NAME } from '@/lib/brand'
import { validateEvalResults } from '@/lib/evalValidation'
import { buildHeadline } from '@/lib/evalView'
import { useEvalResults } from '@/lib/queries'
import type { EvalResults } from '@/types/api'

export function EvaluationPage() {
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [uploadedReport, setUploadedReport] = useState<{
    filename: string
    data: EvalResults
  } | null>(null)

  const { data: apiResults, isPending, isError, error, refetch } = useEvalResults()

  const activeResults = uploadedReport?.data ?? apiResults ?? null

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

  return (
    <>
      <PageHeader
        title="Evaluation"
        subtitle={`${PRODUCT_NAME} against baselines on recorded incidents.`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept=".json,application/json"
              className="hidden"
              onChange={handleFileChange}
            />
            {uploadedReport ? (
              <Button
                type="button"
                variant="ghost"
                onClick={() => setUploadedReport(null)}
              >
                Clear uploaded report
              </Button>
            ) : null}
            <Button
              type="button"
              variant="outline"
              onClick={() => fileInputRef.current?.click()}
            >
              Load report JSON
            </Button>
          </div>
        }
      />

      {!uploadedReport && isPending ? (
        <div className="grid gap-6">
          <p className="text-sm text-muted-foreground">Loading evaluation results…</p>
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      ) : !uploadedReport && isError ? (
        <div className="flex flex-col items-start gap-2">
          <StateNote tone="critical" className="pb-0">
            {error instanceof Error ? error.message : 'Evaluation results could not be loaded.'}
          </StateNote>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            Try again
          </Button>
        </div>
      ) : !activeResults ? (
        <div className="flex max-w-prose flex-col gap-2 text-sm text-muted-foreground">
          <p>The backend does not serve evaluation results yet.</p>
          <p>
            Use <span className="font-bold text-foreground">Load report JSON</span> to open any{' '}
            <span className="text-foreground">eval/reports/*/results.json</span> file here in the browser.
          </p>
        </div>
      ) : (
        <div className="flex min-w-0 flex-col gap-8">
          {uploadedReport ? (
            <p className="text-sm text-muted-foreground">
              Showing your uploaded file <span className="wrap-anywhere text-foreground">{uploadedReport.filename}</span>, not the
              report the app ships with.
            </p>
          ) : null}

          <Section landmark title="Result">
            <div className="flex max-w-prose flex-col gap-2">
              {buildHeadline(activeResults).map((line, index) => (
                <p key={line} className={index === 0 ? 'text-lg text-foreground' : 'text-sm text-foreground'}>
                  {line}
                </p>
              ))}
            </div>
          </Section>

          <TermsList />

          <ResultsTable summary={activeResults.summary} citationGrades={activeResults.citation_grades} />

          <FailureList failures={activeResults.failures} attempts={activeResults.k} />

          <RunTable runs={activeResults.runs} />

          <Section title="Limits of this evaluation">
            <div className="grid gap-8 md:grid-cols-2">
              <Section variant="subsection" title="Raw-log baseline (B1) limitation">
                <p className="max-w-prose text-sm wrap-anywhere text-foreground">{activeResults.b1_limitation}</p>
              </Section>

              <Section variant="subsection" title="Threats to validity">
                {(activeResults.threats ?? []).length === 0 ? (
                  <p className="text-sm text-muted-foreground">None listed.</p>
                ) : (
                  <ul className="flex max-w-prose list-disc flex-col gap-2 pl-5 text-sm text-foreground">
                    {(activeResults.threats ?? []).map((threat) => (
                      <li key={threat} className="wrap-anywhere">
                        {threat}
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
            </div>
          </Section>

          <ReportDetails report={activeResults} filename={uploadedReport?.filename} />
        </div>
      )}
    </>
  )
}
