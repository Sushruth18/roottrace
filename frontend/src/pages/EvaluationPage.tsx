import { useRef, useState, type ChangeEvent } from 'react'
import { UploadIcon, XIcon } from 'lucide-react'
import { toast } from 'sonner'

import { FailureList } from '@/components/evaluation/FailureList'
import { RunTable } from '@/components/evaluation/RunTable'
import { SummaryTable } from '@/components/evaluation/SummaryTable'
import { PageHeader } from '@/components/layout/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { useEvalResults } from '@/lib/queries'
import type { EvalResults } from '@/types/api'

function isValidEvalResults(value: unknown): value is EvalResults {
  if (typeof value !== 'object' || value === null) return false
  const obj = value as Record<string, unknown>
  return (
    obj.version === 1 &&
    Array.isArray(obj.summary) &&
    Array.isArray(obj.runs) &&
    Array.isArray(obj.failures)
  )
}

function formatUtcTimestamp(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}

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
      if (!isValidEvalResults(parsed)) {
        toast.error(
          'Invalid report JSON: expected version 1 with summary, runs, and failures arrays.',
        )
        return
      }
      setUploadedReport({ filename: file.name, data: parsed })
      toast.success(`Loaded ${file.name} (${parsed.eval_id})`)
    } catch {
      toast.error('Failed to parse JSON report file.')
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
                <XIcon />
                Clear uploaded report
              </Button>
            ) : null}
            <Button
              type="button"
              variant="outline"
              onClick={() => fileInputRef.current?.click()}
            >
              <UploadIcon />
              Load report JSON
            </Button>
          </div>
        }
      />

      {!uploadedReport && isLoading ? (
        <div className="grid gap-6">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-64 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      ) : !uploadedReport && isError ? (
        <Card>
          <CardContent className="p-6 text-sm text-critical">
            {error instanceof Error ? error.message : 'Failed to load evaluation results.'}
          </CardContent>
        </Card>
      ) : !activeResults ? (
        <Card>
          <CardContent className="flex flex-col gap-4 p-6 text-sm text-muted-foreground">
            <p>Evaluation API endpoint is not yet available on backend.</p>
            <p>
              Use <span className="font-medium text-foreground">Load report JSON</span> above to
              inspect any <span className="font-mono">eval/reports/*/results.json</span> file
              directly in the browser.
            </p>
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-6">
          <Card>
            <CardContent className="flex flex-col gap-4 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="flex flex-wrap items-center gap-2">
                  {uploadedReport ? (
                    <Badge variant="outline" className="border-primary/50 font-mono text-primary">
                      file: {uploadedReport.filename}
                    </Badge>
                  ) : null}
                  <Badge variant="outline" className="font-mono text-foreground">
                    eval_id: {activeResults.eval_id}
                  </Badge>
                  <Badge variant="outline" className="font-mono text-muted-foreground">
                    git: {activeResults.git_sha}
                    {activeResults.git_dirty ? ' (dirty)' : ''}
                  </Badge>
                  <Badge variant="outline" className="font-mono text-muted-foreground">
                    k={activeResults.k}
                  </Badge>
                  <Badge variant="outline" className="font-mono text-muted-foreground">
                    B1 cap: {activeResults.b1_token_cap.toLocaleString()} tokens
                  </Badge>
                </div>
                <span className="font-mono text-muted-foreground">
                  generated {formatUtcTimestamp(activeResults.generated_at)}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2 font-mono text-muted-foreground">
                {Object.entries(activeResults.prompts).map(([sys, info]) => (
                  <Badge key={sys} variant="outline" className="font-mono text-xs text-muted-foreground">
                    {sys} {info.version} ({info.sha256.slice(0, 8)})
                  </Badge>
                ))}
                {activeResults.excluded.length > 0 ? (
                  <span>excluded: {activeResults.excluded.join(', ')}</span>
                ) : null}
                {activeResults.unscored.length > 0 ? (
                  <span>unscored: {activeResults.unscored.join(', ')}</span>
                ) : null}
              </div>
            </CardContent>
          </Card>

          <SummaryTable
            summary={activeResults.summary}
            citationGrades={activeResults.citation_grades}
          />

          <RunTable runs={activeResults.runs} />

          <FailureList failures={activeResults.failures} />

          <div className="grid gap-4 md:grid-cols-2">
            <Card className="gap-2">
              <CardHeader>
                <CardTitle className="text-sm font-medium">B1 baseline limitation</CardTitle>
              </CardHeader>
              <CardContent className="text-sm text-muted-foreground">
                {activeResults.b1_limitation}
              </CardContent>
            </Card>

            <Card className="gap-2">
              <CardHeader>
                <CardTitle className="text-sm font-medium">Threats to validity</CardTitle>
              </CardHeader>
              <CardContent>
                {activeResults.threats.length === 0 ? (
                  <p className="text-sm text-muted-foreground">None listed.</p>
                ) : (
                  <ul className="flex flex-col gap-2 text-sm text-muted-foreground">
                    {activeResults.threats.map((threat) => (
                      <li key={threat}>• {threat}</li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </>
  )
}
