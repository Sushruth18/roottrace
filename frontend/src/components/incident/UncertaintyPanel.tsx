import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type {
  CoverageStatus,
  HypothesisView,
  Investigation,
  ServiceCoverage,
} from '@/types/api'
import { SERVICES } from '@/types/domain'

const COVERAGE_STYLES: Record<CoverageStatus, string> = {
  available: 'border-primary/40 bg-primary/10 text-primary',
  partial: 'border-warning/50 bg-warning/10 text-warning',
  missing: 'border-critical/40 bg-critical/10 text-critical',
}

const SIGNAL_KEYS: (keyof ServiceCoverage)[] = ['metrics', 'logs', 'traces', 'events']

interface UncertaintyPanelProps {
  investigation: Investigation
  activeHypothesis?: HypothesisView
}

export function UncertaintyPanel({ investigation, activeHypothesis }: UncertaintyPanelProps) {
  const topHypothesis = activeHypothesis ?? investigation.hypotheses[0]
  const alternatives = investigation.hypotheses.filter(
    (h) => !topHypothesis || h.id !== topHypothesis.id,
  )
  const hypothesisMissing = investigation.hypotheses.flatMap((h) =>
    (h.missing_evidence ?? []).map((item) => ({
      rank: h.rank,
      service: h.suspected_service,
      text: item,
    })),
  )

  return (
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <CardTitle className="text-sm font-medium">What we don&apos;t know</CardTitle>
        <CardDescription>
          Confidence breakdown, telemetry coverage gaps, and alternative explanations.
        </CardDescription>
      </CardHeader>

      <CardContent className="flex flex-col gap-6">
        <div className="space-y-2 rounded-lg border bg-background p-4">
          <p className="text-xs font-medium text-muted-foreground">Key uncertainty</p>
          <p className="text-sm text-foreground">
            {investigation.uncertainty ?? 'Not reported by backend'}
          </p>
        </div>

        {topHypothesis ? (
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">
              Confidence breakdown (rank #{topHypothesis.rank} · {topHypothesis.suspected_service})
            </p>
            {topHypothesis.confidence_breakdown ? (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                <div className="rounded-lg border bg-background p-2">
                  <p className="text-xs text-muted-foreground">Verified share</p>
                  <p className="mt-2 font-mono text-sm font-medium text-foreground">
                    {Math.round(topHypothesis.confidence_breakdown.verified_share * 100)}%
                  </p>
                </div>
                <div className="rounded-lg border bg-background p-2">
                  <p className="text-xs text-muted-foreground">Agreement</p>
                  <p className="mt-2 font-mono text-sm font-medium text-foreground">
                    {Math.round(topHypothesis.confidence_breakdown.scorer_agreement * 100)}%
                  </p>
                </div>
                <div className="rounded-lg border bg-background p-2">
                  <p className="text-xs text-muted-foreground">Coverage</p>
                  <p className="mt-2 font-mono text-sm font-medium text-foreground">
                    {Math.round(topHypothesis.confidence_breakdown.coverage * 100)}%
                  </p>
                </div>
                <div className="rounded-lg border bg-background p-2">
                  <p className="text-xs text-muted-foreground">Contradiction</p>
                  <p className="mt-2 font-mono text-sm font-medium text-foreground">
                    {Math.round(topHypothesis.confidence_breakdown.contradiction_penalty * 100)}%
                  </p>
                </div>
                <div className="rounded-lg border bg-background p-2">
                  <p className="text-xs text-muted-foreground">Model label</p>
                  <p className="mt-2 font-mono text-sm font-medium text-ai">
                    {topHypothesis.confidence_breakdown.model_label}
                  </p>
                </div>
              </div>
            ) : (
              <p className="rounded-lg border bg-background p-4 text-xs text-muted-foreground">
                Not reported by backend
              </p>
            )}
          </div>
        ) : null}

        <div className="space-y-2">
          <p className="text-xs font-medium text-muted-foreground">Telemetry coverage</p>
          <div className="rounded-lg border bg-background">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Service</TableHead>
                  <TableHead>Metrics</TableHead>
                  <TableHead>Logs</TableHead>
                  <TableHead>Traces</TableHead>
                  <TableHead>Events</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {SERVICES.map((service) => {
                  const row = investigation.coverage[service]
                  return (
                    <TableRow key={service}>
                      <TableCell className="font-mono text-xs text-foreground">{service}</TableCell>
                      {SIGNAL_KEYS.map((key) => {
                        const status = row?.[key] ?? 'missing'
                        return (
                          <TableCell key={key}>
                            <Badge
                              variant="outline"
                              className={cn('font-mono text-xs', COVERAGE_STYLES[status])}
                            >
                              {status}
                            </Badge>
                          </TableCell>
                        )
                      })}
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
        </div>

        <Separator />

        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">
              Data gaps ({investigation.data_gaps.length})
            </p>
            {investigation.data_gaps.length === 0 ? (
              <p className="text-xs text-muted-foreground">No telemetry data gaps reported.</p>
            ) : (
              <ul className="flex flex-col gap-2 text-sm text-foreground">
                {investigation.data_gaps.map((gap) => (
                  <li key={gap} className="rounded-md border bg-background px-4 py-2">
                    {gap}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">
              Missing evidence ({hypothesisMissing.length})
            </p>
            {hypothesisMissing.length === 0 ? (
              <p className="text-xs text-muted-foreground">No missing evidence items listed.</p>
            ) : (
              <ul className="flex flex-col gap-2 text-sm text-foreground">
                {hypothesisMissing.map((item) => (
                  <li
                    key={`${item.rank}-${item.text}`}
                    className="rounded-md border bg-background px-4 py-2"
                  >
                    <span className="mr-2 font-mono text-xs text-muted-foreground">
                      #{item.rank} {item.service}
                    </span>
                    {item.text}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        {alternatives.length > 0 ? (
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">
              Alternative hypotheses ({alternatives.length})
            </p>
            <ul className="flex flex-col gap-2">
              {alternatives.map((alt) => (
                <li
                  key={alt.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-background px-4 py-2 text-xs"
                >
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-muted-foreground">#{alt.rank}</span>
                    <span className="font-mono text-foreground">{alt.suspected_service}</span>
                    <span className="font-mono text-muted-foreground">{alt.fault_category}</span>
                  </div>
                  <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
                    confidence: {alt.confidence}
                  </Badge>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}
