// The collapsed storm's sentence (DESIGN.md, Alert storm tile). In INC-0019 it called order and gateway quiet
// while both were alerting; while alerts still fire, a service without one is quiet only so far.
import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { StormTile } from '@/components/incident/StormTile'
import { incidentOf } from '@/test/inboxFixtures'

const incident = incidentOf('INC-0019', 'diagnosed', '2026-12-23T15:30:38Z', {
  alert_count: 2,
  services: ['payment', 'order', 'gateway'],
})

describe('StormTile after the collapse', () => {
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
