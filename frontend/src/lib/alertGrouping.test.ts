// When can an ungrouped alert still join an incident? The backend's rule, in backend/app/ingest/alerts.py
// (_held_alerts): only a held Kubernetes warning has no incident, and a new incident takes it in only while it
// was received within the grouping window and is still firing or ended within that window.
import { describe, expect, it } from 'vitest'

import { ALERT_GROUP_WINDOW_S, alertPlacement } from '@/lib/alertGrouping'

const NOW = Date.parse('2026-12-22T12:00:00Z')
const ago = (seconds: number) => new Date(NOW - seconds * 1000).toISOString()

const ungrouped = (over: Partial<Parameters<typeof alertPlacement>[0]> = {}) => ({
  incident_id: null,
  status: 'firing' as const,
  received_at: ago(60),
  ends_at: null,
  ...over,
})

describe('alertPlacement', () => {
  it('names the incident an alert joined', () => {
    expect(alertPlacement(ungrouped({ incident_id: 'INC-0007' }), NOW)).toEqual({ kind: 'incident', incidentId: 'INC-0007' })
  })

  it('says waiting for a firing alert that arrived inside the window', () => {
    expect(alertPlacement(ungrouped(), NOW)).toEqual({ kind: 'waiting' })
  })

  it('says waiting for an alert that resolved a moment ago: the backend still lets an incident take it in', () => {
    expect(alertPlacement(ungrouped({ status: 'resolved', received_at: ago(120), ends_at: ago(30) }), NOW)).toEqual({ kind: 'waiting' })
  })

  it('says none once the window has passed, however the alert ended', () => {
    const past = ALERT_GROUP_WINDOW_S + 1
    expect(alertPlacement(ungrouped({ received_at: ago(past) }), NOW)).toEqual({ kind: 'none' })
    expect(alertPlacement(ungrouped({ received_at: ago(3 * 86400) }), NOW)).toEqual({ kind: 'none' })
  })

  it('says none for a resolved alert whose resolution is outside the window', () => {
    expect(alertPlacement(ungrouped({ status: 'resolved', received_at: ago(200), ends_at: ago(ALERT_GROUP_WINDOW_S + 5) }), NOW)).toEqual({ kind: 'none' })
  })

  it('says none for a resolved alert with no end time: it cannot be told apart from an old one', () => {
    expect(alertPlacement(ungrouped({ status: 'resolved', ends_at: null }), NOW)).toEqual({ kind: 'none' })
  })

  it('says none when the receive time is missing, the one wording that is always true', () => {
    expect(alertPlacement(ungrouped({ received_at: undefined }), NOW)).toEqual({ kind: 'none' })
    expect(alertPlacement(ungrouped({ received_at: 'not a date' }), NOW)).toEqual({ kind: 'none' })
  })
})
