import { Badge } from '@/components/ui/badge'
import { Section } from '@/components/layout/Section'
import { formatFailureField } from '@/lib/evalValidation'
import { humanize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { EvalFailure, EvalFailureKind } from '@/types/api'

const FAILURE_STYLES: Partial<Record<EvalFailureKind, string>> = {
  miss: 'border-critical text-critical',
  false_positive: 'border-critical text-critical',
  invented_citation: 'border-critical text-critical',
  unsupported_citation: 'border-warning text-warning',
  degraded: 'border-warning text-warning',
  failed: 'border-critical text-critical',
}

export function FailureList({ failures }: { failures: EvalFailure[] }) {
  return (
    <Section
      title={`Failures (${failures.length})`}
    >
        {failures.length === 0 ? (
          <p className="text-sm text-muted-foreground">No failures recorded in this report.</p>
        ) : (
          <ul className="flex flex-col divide-y">
            {failures.map((f, index) => (
              <li
                key={`${f.run_id}-${f.system}-${f.kind}-${index}`}
                className="flex flex-col gap-2 py-4 first:pt-0"
              >
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <Badge
                    variant="outline"
                    className={cn(FAILURE_STYLES[f.kind] ?? 'border-line-strong text-muted-foreground')}
                  >
                    {humanize(f.kind)}
                  </Badge>
                  <span className="text-primary">{f.run_id}</span>
                  <span className="text-foreground">{f.system}</span>
                  <span className="text-muted-foreground">{f.split} split</span>
                </div>

                <p className="max-w-prose text-sm text-foreground">{formatFailureField(f.detail)}</p>

                <dl className="grid gap-2 text-sm md:grid-cols-2">
                  <div className="flex gap-2">
                    <dt className="text-muted-foreground">Answer</dt>
                    <dd className="text-foreground">{formatFailureField(f.answer)}</dd>
                  </div>
                  <div className="flex gap-2">
                    <dt className="text-muted-foreground">Truth</dt>
                    <dd className="text-foreground">{formatFailureField(f.truth)}</dd>
                  </div>
                </dl>
              </li>
            ))}
          </ul>
        )}
    </Section>
  )
}
