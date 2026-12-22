import { describe, expect, it } from 'vitest'

import { alertSeverityLook, sortIncidents } from '@/lib/inboxView'
import type { IncidentSummary } from '@/types/api'

const inc = (id: string, status: IncidentSummary['status'], opened: string): IncidentSummary => ({
  id,
  title: id,
  status,
  severity: 'critical',
  opened_at: opened,
  window_start: null,
  window_end: null,
  alert_count: 1,
  services: [],
})

describe('sortIncidents', () => {
  it('puts every unresolved incident before the resolved ones, keeping the server’s newest-first order inside each group', () => {
    const rows = [
      inc('INC-4', 'resolved', '2026-12-13T10:00:00Z'),
      inc('INC-5', 'open', '2026-12-12T10:00:00Z'),
      inc('INC-1', 'investigating', '2026-12-11T10:00:00Z'),
      inc('INC-3', 'diagnosed', '2026-12-10T10:00:00Z'),
      inc('INC-2', 'resolved', '2026-12-09T10:00:00Z'),
    ]
    expect(sortIncidents(rows).map((r) => r.id)).toEqual(['INC-5', 'INC-1', 'INC-3', 'INC-4', 'INC-2'])
  })

  it('does not change the list it is given', () => {
    const rows = [inc('A', 'resolved', '2026-12-01T00:00:00Z'), inc('B', 'open', '2026-11-01T00:00:00Z')]
    sortIncidents(rows)
    expect(rows.map((r) => r.id)).toEqual(['A', 'B'])
  })

  it('keeps the server order for incidents opened at the same moment', () => {
    const rows = [inc('B', 'open', '2026-12-01T00:00:00Z'), inc('A', 'open', '2026-12-01T00:00:00Z')]
    expect(sortIncidents(rows).map((r) => r.id)).toEqual(['B', 'A'])
  })
})

describe('alertSeverityLook', () => {
  const strength = (look: { badge: boolean }) => (look.badge ? 1 : 0)

  it('never shows critical weaker than warning, whether or not the incident is active', () => {
    for (const active of [true, false]) {
      expect(strength(alertSeverityLook('critical', active))).toBeGreaterThanOrEqual(strength(alertSeverityLook('warning', active)))
    }
  })

  it('shows critical as a badge even when its incident is resolved', () => {
    const look = alertSeverityLook('critical', false)
    expect(look.badge).toBe(true)
    expect(look.className).toMatch(/bg-critical-tint/)
  })

  it('quiets a warning once its incident is resolved, and info always', () => {
    expect(alertSeverityLook('warning', true).badge).toBe(true)
    expect(alertSeverityLook('warning', false).badge).toBe(false)
    expect(alertSeverityLook('info', true).badge).toBe(false)
  })
})
