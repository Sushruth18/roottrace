import { useRef, useState, type ChangeEvent } from 'react'
import { toast } from 'sonner'

import { FailureList } from '@/components/evaluation/FailureList'
import { RunTable } from '@/components/evaluation/RunTable'
import { SummaryTable } from '@/components/evaluation/SummaryTable'
import { PageHeader } from '@/components/layout/PageHeader'
import { Section, StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { validateEvalResults } from '@/lib/evalValidation'
import { useEvalResults } from '@/lib/queries'
import { formatUtcTimestamp } from '@/lib/statusStyles'
import type { EvalResults } from '@/types/api'

export function EvaluationPage() {
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [uploadedReport, setUploadedReport] = useState<{
    filename: string
    data: EvalResults
  } | null>(null)

  const { data: apiResults, isLoading, isError, error } = useEvalResults()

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
        subtitle="RootTrace vs baselines on recorded incidents."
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

      {!uploadedReport && isLoading ? (
        <div className="grid gap-6">
          <p className="text-sm text-muted-foreground">Loading evaluation results…</p>
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-64 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      ) : !uploadedReport && isError ? (
        <StateNote tone="critical">
          {error instanceof Error ? error.message : 'Evaluation results could not be loaded.'}
        </StateNote>
      ) : !activeResults ? (
        <div className="flex max-w-prose flex-col gap-2 text-sm text-muted-foreground">
          <p>The backend does not serve evaluation results yet.</p>
          <p>
            Use <span className="font-bold text-foreground">Load report JSON</span> to open any{' '}
            <span className="text-foreground">eval/reports/*/results.json</span> file here in the
            browser.
          </p>
        </div>
      ) : (
        <div className="flex flex-col gap-8">
          <dl className="flex flex-wrap gap-x-8 gap-y-3 text-sm">
            {uploadedReport ? (
              <div>
                <dt className="text-xs text-muted-foreground">File</dt>
                <dd className="text-foreground">{uploadedReport.filename}</dd>
              </div>
            ) : null}
            <div>
              <dt className="text-xs text-muted-foreground">Evaluation</dt>
              <dd className="text-foreground">{activeResults.eval_id}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Generated</dt>
              <dd className="text-foreground">{formatUtcTimestamp(activeResults.generated_at)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Git commit</dt>
              <dd className="text-foreground">
                {activeResults.git_sha ?? '—'}
                {activeResults.git_dirty ? ' (uncommitted changes)' : ''}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Repetitions (k)</dt>
              <dd className="text-foreground">{activeResults.k ?? '—'}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">B1 token cap</dt>
              <dd className="text-foreground">
                {typeof activeResults.b1_token_cap === 'number'
                  ? activeResults.b1_token_cap.toLocaleString()
                  : '—'}
              </dd>
            </div>
            {Object.entries(activeResults.prompts ?? {}).map(([sys, info]) => (
              <div key={sys}>
                <dt className="text-xs text-muted-foreground">{sys} prompt</dt>
                <dd className="text-foreground">
                  {info.version} ({info.sha256.slice(0, 8)})
                </dd>
              </div>
            ))}
            {(activeResults.excluded ?? []).length > 0 ? (
              <div>
                <dt className="text-xs text-muted-foreground">Excluded</dt>
                <dd className="text-foreground">{activeResults.excluded.join(', ')}</dd>
              </div>
            ) : null}
            {(activeResults.unscored ?? []).length > 0 ? (
              <div>
                <dt className="text-xs text-muted-foreground">Unscored</dt>
                <dd className="text-foreground">{activeResults.unscored.join(', ')}</dd>
              </div>
            ) : null}
          </dl>

          <SummaryTable
            summary={activeResults.summary}
            citationGrades={activeResults.citation_grades}
          />

          <RunTable runs={activeResults.runs} />

          <FailureList failures={activeResults.failures} />

          <Section title="Limits of this evaluation">
            <div className="grid gap-8 md:grid-cols-2">
              <Section variant="subsection" title="B1 baseline limitation">
                <p className="max-w-prose text-sm text-foreground">{activeResults.b1_limitation}</p>
              </Section>

              <Section variant="subsection" title="Threats to validity">
                {(activeResults.threats ?? []).length === 0 ? (
                  <p className="text-sm text-muted-foreground">None listed.</p>
                ) : (
                  <ul className="flex max-w-prose list-disc flex-col gap-2 pl-5 text-sm text-foreground">
                    {(activeResults.threats ?? []).map((threat) => (
                      <li key={threat}>{threat}</li>
                    ))}
                  </ul>
                )}
              </Section>
            </div>
          </Section>
        </div>
      )}
    </>
  )
}
