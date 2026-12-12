import { AlertRow } from '@/components/inbox/AlertRow'
import { Section, StateNote } from '@/components/layout/Section'
import { useAlerts, useIncidents } from '@/lib/queries'
import type { IncidentStatus } from '@/types/api'

export function AlertFeed({ className }: { className?: string }) {
  const { data: alerts, isLoading, isError, error } = useAlerts()
  // Same query as the unfiltered incident list, so usually already cached.
  const { data: incidents } = useIncidents()
  const statusById = new Map<string, IncidentStatus>(
    (incidents ?? []).map((incident) => [incident.id, incident.status]),
  )

  return (
    <Section title="Alert feed" className={className}>
      {isLoading ? (
        <StateNote>Loading alerts…</StateNote>
      ) : isError ? (
        <StateNote tone="critical">
          {error instanceof Error ? error.message : 'Alerts could not be loaded.'}
        </StateNote>
      ) : !alerts || alerts.length === 0 ? (
        <StateNote>No alerts received yet.</StateNote>
      ) : (
        <ul className="flex flex-col divide-y">
          {alerts.map((alert) => (
            <AlertRow
              key={alert.id}
              alert={alert}
              incidentStatus={alert.incident_id ? statusById.get(alert.incident_id) : undefined}
            />
          ))}
        </ul>
      )}
    </Section>
  )
}
