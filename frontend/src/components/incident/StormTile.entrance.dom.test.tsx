// The storm's rows land one by one only the first time an incident's storm is drawn (DESIGN.md, Motion).
// Radix unmounts a tab that is not shown, so coming back to Diagnosis mounts the tile again: that must not
// replay the entrance. An alert that joins later lands without waiting for a stagger slot.
import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { StormTile } from '@/components/incident/StormTile'
import { incidentOf } from '@/test/inboxFixtures'
import type { Alert } from '@/types/api'

const alertAt = (incidentId: string, id: string, at: string): Alert => ({
  id,
  incident_id: incidentId,
  name: 'HighErrorRate',
  service: 'payment',
  severity: 'critical',
  status: 'firing',
  started_at: at,
  received_at: at,
  ends_at: null,
  summary: '',
})

/** Each test uses its own incident: which storms were drawn is remembered for the whole visit. */
function storm(id: string, count: number) {
  const alerts = Array.from({ length: count }, (_, i) =>
    alertAt(id, `${id}-a${i}`, `2026-12-23T15:30:${String(10 + i).padStart(2, '0')}Z`),
  )
  return { incident: incidentOf(id, 'investigating', '2026-12-23T15:30:10Z', { alert_count: count }), alerts }
}

const rows = (container: HTMLElement) => [...container.querySelectorAll('li')]
const landing = (row: HTMLElement) => row.classList.contains('rt-row-in')
const slot = (row: HTMLElement) => row.style.getPropertyValue('--i')

describe('the storm rows entrance', () => {
  it('staggers the rows the first time the storm is drawn', () => {
    const { incident, alerts } = storm('INC-9001', 3)
    const { container } = render(<StormTile incident={incident} alerts={alerts} />)
    expect(rows(container).map(landing)).toEqual([true, true, true])
    expect(rows(container).map(slot)).toEqual(['0', '1', '2'])
  })

  it('does not replay when the tile is drawn again, as on a return to the Diagnosis tab', () => {
    const { incident, alerts } = storm('INC-9002', 3)
    const first = render(<StormTile incident={incident} alerts={alerts} />)
    first.unmount()
    const { container } = render(<StormTile incident={incident} alerts={alerts} />)
    expect(rows(container)).toHaveLength(3)
    expect(rows(container).some(landing)).toBe(false)
  })

  it('lands an alert that joins later at once, and leaves the rows already there alone', () => {
    const { incident, alerts } = storm('INC-9003', 3)
    const { container, rerender } = render(<StormTile incident={incident} alerts={alerts} />)
    const late = alertAt('INC-9003', 'INC-9003-late', '2026-12-23T15:31:00Z')
    rerender(<StormTile incident={{ ...incident, alert_count: 4 }} alerts={[...alerts, late]} />)

    const all = rows(container)
    expect(all).toHaveLength(4)
    // The first three keep their entrance, unchanged, so a running animation is not cut or retimed.
    expect(all.slice(0, 3).map(landing)).toEqual([true, true, true])
    expect(all.slice(0, 3).map(slot)).toEqual(['0', '1', '2'])
    // The newcomer lands with no stagger delay.
    expect(landing(all[3])).toBe(true)
    expect(slot(all[3])).toBe('')
  })

  it('lands a newcomer after a return to the tab, without replaying the others', () => {
    const { incident, alerts } = storm('INC-9004', 2)
    render(<StormTile incident={incident} alerts={alerts} />).unmount()
    const late = alertAt('INC-9004', 'INC-9004-late', '2026-12-23T15:31:00Z')
    const { container } = render(
      <StormTile incident={{ ...incident, alert_count: 3 }} alerts={[...alerts, late]} />,
    )
    expect(rows(container).map(landing)).toEqual([false, false, true])
    expect(slot(rows(container)[2])).toBe('')
  })

  it('remembers each incident on its own', () => {
    const a = storm('INC-9005', 2)
    render(<StormTile incident={a.incident} alerts={a.alerts} />).unmount()
    const b = storm('INC-9006', 2)
    const { container } = render(<StormTile incident={b.incident} alerts={b.alerts} />)
    expect(rows(container).map(landing)).toEqual([true, true])
  })
})
