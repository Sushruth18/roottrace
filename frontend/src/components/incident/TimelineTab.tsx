import { Section, StateNote } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useEvidenceTrigger, type SelectEvidence } from '@/lib/openEvidence'
import { humanize } from '@/lib/statusStyles'
import type {
  ActionRecord,
  Alert,
  CitationVerification,
  Investigation,
  ReviewVerdict,
  Service,
  TimelineEvent,
  TimelineEventKind,
} from '@/types/api'

const KIND_STYLES: Record<TimelineEventKind, string> = {
  alert: 'border-critical text-critical',
  change: 'border-warning text-warning',
  investigation: 'border-dashed border-ink-muted text-foreground',
  review: 'border-primary text-primary',
  action: 'border-line-strong text-foreground',
}

const KIND_LABELS: Record<TimelineEventKind, string> = {
  alert: 'Alert',
  change: 'Change',
  investigation: 'Investigation',
  review: 'Review',
  action: 'Action',
}

const VERDICT_PAST: Record<ReviewVerdict, string> = {
  confirm: 'confirmed',
  correct: 'corrected',
  reject: 'rejected',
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
  onSelectEvidence: SelectEvidence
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
        detail: `Status: ${humanize(investigation.status)}`,
        badge: investigation.id.slice(0, 8),
      })
    }
    if (isValidTimestamp(investigation.finished_at)) {
      events.push({
        id: `inv-end-${investigation.id}`,
        at: investigation.finished_at,
        kind: 'investigation',
        title: `Investigation ${humanize(investigation.status)}`,
        detail: investigation.model ? `Model: ${investigation.model}` : 'Completed',
        badge: humanize(investigation.status),
      })
    }

    for (const cc of investigation.considered_changes) {
      if (!isValidTimestamp(cc.at)) continue
      const hasValidChip = Boolean(cc.evidence_id && validEvidenceIds.has(cc.evidence_id))
      events.push({
        id: `change-${cc.change_event_id ?? cc.evidence_id ?? cc.at}`,
        at: cc.at,
        kind: 'change',
        title: `Change evaluated: ${humanize(cc.verdict)}`,
        detail: cc.reason,
        service: (cc.service as Service | null | undefined) ?? null,
        badge: humanize(cc.verdict),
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
          title: `Hypothesis ${hyp.rank} ${VERDICT_PAST[hyp.review.verdict] ?? hyp.review.verdict} by ${hyp.review.user.name}`,
          detail: hyp.review.note ?? `Status: ${humanize(hyp.status)}`,
          service: hyp.suspected_service,
          badge: humanize(hyp.status),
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
        title: `Action proposed: ${humanize(action.action_id)}`,
        detail: action.rationale ?? `Target: ${action.target}`,
        service: action.target,
        badge: `${action.risk} risk`,
      })
    }
    if (isValidTimestamp(action.executed_at)) {
      events.push({
        id: `action-executed-${action.id}`,
        at: action.executed_at,
        kind: 'action',
        title: `Action executed: ${humanize(action.action_id)}`,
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
        title: `Action ${humanize(action.status)}: ${humanize(action.action_id)}`,
        detail: `Post-remediation checks on ${action.target}`,
        service: action.target,
        badge: humanize(action.status),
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
    <Section
      title="Timeline"
    >
      {sortedEvents.length === 0 ? (
        <StateNote>No timestamped events recorded yet.</StateNote>
      ) : (
        <ol className="flex flex-col border-l">
          {sortedEvents.map((ev) => (
            <li key={ev.id} className="flex flex-col gap-1 py-3 pl-6">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-muted-foreground">{formatUtcTimestamp(ev.at)}</span>
                <Badge variant="outline" className={KIND_STYLES[ev.kind]}>
                  {KIND_LABELS[ev.kind]}
                </Badge>
                {ev.service ? (
                  <span translate="no" className="text-muted-foreground">
                    {ev.service}
                  </span>
                ) : null}
                {ev.badge ? (
                  <span className="ml-auto text-muted-foreground">{ev.badge}</span>
                ) : null}
              </div>

              <p className="text-sm font-bold text-foreground">{ev.title}</p>
              <p className="max-w-prose text-sm text-muted-foreground">{ev.detail}</p>

              {ev.evidence_id ? (
                <div className="pt-1">
                  <OpenButton
                    evidenceId={ev.evidence_id}
                    verification={ev.verification}
                    onSelectEvidence={onSelectEvidence}
                  />
                </div>
              ) : null}
            </li>
          ))}
        </ol>
      )}
    </Section>
  )
}

function OpenButton({
  evidenceId,
  verification,
  onSelectEvidence,
}: {
  evidenceId: string
  verification?: CitationVerification
  onSelectEvidence: SelectEvidence
}) {
  return (
    <Button
      type="button"
      variant="outline"
      size="xs"
      {...useEvidenceTrigger(evidenceId)}
      onClick={(event) => onSelectEvidence(evidenceId, verification, event.currentTarget)}
    >
      Open <span className="font-mono font-normal">{evidenceId}</span>
    </Button>
  )
}
