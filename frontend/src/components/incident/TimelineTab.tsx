import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import type {
  ActionRecord,
  Alert,
  CitationVerification,
  Investigation,
  Service,
  TimelineEvent,
  TimelineEventKind,
} from '@/types/api'

const KIND_STYLES: Record<TimelineEventKind, string> = {
  alert: 'border-critical/50 bg-critical/10 text-critical',
  change: 'border-warning/50 bg-warning/10 text-warning',
  investigation: 'border-ai/50 bg-ai/10 text-ai',
  review: 'border-primary/50 bg-primary/10 text-primary',
  action: 'border-border bg-muted text-foreground',
}

function isValidTimestamp(iso: string | null | undefined): iso is string {
  return Boolean(iso && iso.trim() && !Number.isNaN(Date.parse(iso)))
}

function formatUtcTimestamp(iso: string): string {
  return new Date(iso).toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}

interface TimelineTabProps {
  alerts: Alert[]
  investigation: Investigation | null
  actions: ActionRecord[] | null | undefined
  selectedService: Service | null
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

export function TimelineTab({
  alerts,
  investigation,
  actions,
  selectedService,
  onSelectEvidence,
}: TimelineTabProps) {
  const events: TimelineEvent[] = []
  const validEvidenceIds = new Set<string>(investigation?.evidence_ids ?? [])

  for (const alert of alerts) {
    if (!isValidTimestamp(alert.started_at)) continue
    events.push({
      id: `alert-${alert.id}`,
      at: alert.started_at,
      kind: 'alert',
      title: `Alert firing: ${alert.name}`,
      detail: alert.summary || `${alert.severity} alert`,
      service: alert.service,
      badge: alert.severity,
    })
  }

  if (investigation) {
    if (isValidTimestamp(investigation.started_at)) {
      events.push({
        id: `inv-start-${investigation.id}`,
        at: investigation.started_at,
        kind: 'investigation',
        title: `Investigation started (${investigation.mode ?? 'live'})`,
        detail: `Status: ${investigation.status}`,
        badge: investigation.id.slice(0, 8),
      })
    }
    if (isValidTimestamp(investigation.finished_at)) {
      events.push({
        id: `inv-end-${investigation.id}`,
        at: investigation.finished_at,
        kind: 'investigation',
        title: `Investigation ${investigation.status}`,
        detail: investigation.model ? `Model: ${investigation.model}` : 'Completed',
        badge: investigation.status,
      })
    }

    for (const cc of investigation.considered_changes) {
      if (!isValidTimestamp(cc.at)) continue
      const hasValidChip = Boolean(cc.evidence_id && validEvidenceIds.has(cc.evidence_id))
      events.push({
        id: `change-${cc.change_event_id ?? cc.evidence_id ?? cc.at}`,
        at: cc.at,
        kind: 'change',
        title: `Change evaluated (${cc.verdict})`,
        detail: cc.reason,
        service: (cc.service as Service | null | undefined) ?? null,
        badge: cc.verdict,
        evidence_id: hasValidChip ? cc.evidence_id : null,
        verification: 'verified',
      })
    }

    for (const hyp of investigation.hypotheses) {
      if (hyp.review && isValidTimestamp(hyp.review.at)) {
        events.push({
          id: `review-${hyp.id}`,
          at: hyp.review.at,
          kind: 'review',
          title: `Hypothesis #${hyp.rank} ${hyp.review.verdict} by ${hyp.review.user.name}`,
          detail: hyp.review.note ?? `Status: ${hyp.status}`,
          service: hyp.suspected_service,
          badge: hyp.status,
        })
      }
    }
  }

  for (const action of actions ?? []) {
    if (isValidTimestamp(action.created_at)) {
      events.push({
        id: `action-created-${action.id}`,
        at: action.created_at,
        kind: 'action',
        title: `Action proposed: ${action.action_id}`,
        detail: action.rationale ?? `Target: ${action.target}`,
        service: action.target,
        badge: action.risk,
      })
    }
    if (isValidTimestamp(action.executed_at)) {
      events.push({
        id: `action-executed-${action.id}`,
        at: action.executed_at,
        kind: 'action',
        title: `Action executed: ${action.action_id}`,
        detail: `Target: ${action.target}`,
        service: action.target,
        badge: 'executed',
      })
    }
    if (isValidTimestamp(action.verified_at)) {
      events.push({
        id: `action-verified-${action.id}`,
        at: action.verified_at,
        kind: 'action',
        title: `Action ${action.status}: ${action.action_id}`,
        detail: `Post-remediation checks on ${action.target}`,
        service: action.target,
        badge: action.status,
      })
    }
  }

  const filteredEvents = selectedService
    ? events.filter((ev) => !ev.service || ev.service === selectedService)
    : events

  const sortedEvents = [...filteredEvents].sort(
    (a, b) => Date.parse(a.at) - Date.parse(b.at),
  )

  return (
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <CardTitle className="text-sm font-medium">Timeline</CardTitle>
        <CardDescription>
          Chronological sequence of alerts, considered changes, investigation milestones, reviews,
          and actions.
        </CardDescription>
      </CardHeader>

      <CardContent>
        {sortedEvents.length === 0 ? (
          <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
            No timestamped events recorded yet.
          </div>
        ) : (
          <ol className="flex flex-col gap-4 border-l pl-6">
            {sortedEvents.map((ev) => (
              <li key={ev.id} className="flex flex-col gap-2 rounded-lg border bg-background p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-muted-foreground">
                      {formatUtcTimestamp(ev.at)}
                    </span>
                    <Badge variant="outline" className={cn('capitalize', KIND_STYLES[ev.kind])}>
                      {ev.kind}
                    </Badge>
                    {ev.service ? (
                      <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
                        {ev.service}
                      </Badge>
                    ) : null}
                  </div>
                  {ev.badge ? (
                    <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
                      {ev.badge}
                    </Badge>
                  ) : null}
                </div>

                <p className="text-sm font-medium text-foreground">{ev.title}</p>
                <p className="text-xs text-muted-foreground">{ev.detail}</p>

                {ev.evidence_id ? (
                  <div>
                    <Button
                      type="button"
                      variant="outline"
                      size="xs"
                      className="font-mono text-primary"
                      onClick={() => onSelectEvidence(ev.evidence_id!, ev.verification)}
                    >
                      Inspect {ev.evidence_id}
                    </Button>
                  </div>
                ) : null}
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  )
}
