import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { formatFailureField } from '@/lib/evalValidation'
import { cn } from '@/lib/utils'
import type { EvalFailure, EvalFailureKind } from '@/types/api'

const FAILURE_STYLES: Partial<Record<EvalFailureKind, string>> = {
  miss: 'border-critical/50 bg-critical/10 text-critical',
  false_positive: 'border-critical/50 bg-critical/10 text-critical',
  invented_citation: 'border-critical/50 bg-critical/10 text-critical',
  unsupported_citation: 'border-warning/50 bg-warning/10 text-warning',
  degraded: 'border-warning/50 bg-warning/10 text-warning',
  failed: 'border-critical/50 bg-critical/10 text-critical',
}

export function FailureList({ failures }: { failures: EvalFailure[] }) {
  return (
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <CardTitle className="text-sm font-medium">Failures ({failures.length})</CardTitle>
        <CardDescription>
          Every miss, false positive, citation issue, and degraded/failed run.
        </CardDescription>
      </CardHeader>

      <CardContent>
        {failures.length === 0 ? (
          <p className="text-sm text-muted-foreground">No failures recorded in this report.</p>
        ) : (
          <ul className="flex flex-col gap-4">
            {failures.map((f, index) => (
              <li
                key={`${f.run_id}-${f.system}-${f.kind}-${index}`}
                className="flex flex-col gap-2 rounded-lg border bg-background p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge
                      variant="outline"
                      className={cn(
                        'font-mono text-xs',
                        FAILURE_STYLES[f.kind] ?? 'border-border text-muted-foreground',
                      )}
                    >
                      {f.kind}
                    </Badge>
                    <span className="font-mono text-xs text-primary">{f.run_id}</span>
                    <Badge variant="outline" className="font-mono text-xs text-foreground">
                      {f.system}
                    </Badge>
                    <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
                      {f.split}
                    </Badge>
                  </div>
                </div>

                <p className="text-sm text-foreground">{formatFailureField(f.detail)}</p>

                <div className="grid gap-2 text-xs md:grid-cols-2">
                  <div className="rounded bg-surface px-4 py-2 font-mono">
                    <span className="text-muted-foreground">answer: </span>
                    <span className="text-foreground">{formatFailureField(f.answer)}</span>
                  </div>
                  <div className="rounded bg-surface px-4 py-2 font-mono">
                    <span className="text-muted-foreground">truth: </span>
                    <span className="text-foreground">{formatFailureField(f.truth)}</span>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
