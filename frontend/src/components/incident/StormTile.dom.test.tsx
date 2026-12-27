// The sentence under the ground picture (DESIGN.md, The ground picture). In INC-0019 it called order and gateway quiet
// while both were alerting; while alerts still fire, a service without one is quiet only so far.
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { StormTile } from '@/components/incident/StormTile'
import { incidentOf } from '@/test/inboxFixtures'
import type { Alert } from '@/types/api'

const incident = incidentOf('INC-0019', 'diagnosed', '2026-12-23T15:30:38Z', {
  alert_count: 2,
  services: ['payment', 'order', 'gateway'],
})

describe('StormTile once the run has ended', () => {
  it('says "so far" instead of "stayed quiet" while alerts are still firing', () => {
    const { container } = render(<StormTile incident={incident} stillFiring />)
    const text = container.textContent ?? ''
    expect(text).not.toMatch(/stayed quiet/i)
    expect(text).toContain('No alerts from auth, catalog, inventory and postgres so far.')
  })

  it('says "stayed quiet" once no alert is firing', () => {
    const { container } = render(<StormTile incident={incident} stillFiring={false} />)
    expect(container.textContent).toContain('Auth, catalog, inventory and postgres stayed quiet.')
  })
})

describe('StormTile while the investigation runs', () => {
  const alert = (id: string, name: string) =>
    ({ id, name, service: 'order', severity: 'critical', status: 'firing', started_at: '2026-12-23T15:30:38Z' }) as Alert

  it('says the alerts are already one incident, with the real count and ID, and lists each one', () => {
    const alerts = ['A', 'B', 'C', 'D'].map((n) => alert(`ALR-${n}`, `Alert${n}`))
    render(<StormTile incident={{ ...incident, id: 'INC-0030', alert_count: 4 }} alerts={alerts} />)
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe(
      '4 alerts, grouped into INC-0030. Looking for the cause.',
    )
    expect(screen.getAllByRole('listitem')).toHaveLength(4)
    expect(document.body.textContent).not.toMatch(/not yet one incident/)
  })

  it('counts one alert as one', () => {
    render(<StormTile incident={{ ...incident, alert_count: 1 }} alerts={[alert('ALR-A', 'AlertA')]} />)
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe(
      '1 alert, grouped into INC-0019. Looking for the cause.',
    )
  })
})
