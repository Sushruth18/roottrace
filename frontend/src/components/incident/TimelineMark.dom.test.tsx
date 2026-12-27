// Fix 8: an alert's mark has its severity's colour. The entry's label says the severity in words.
import { render } from '@testing-library/react'
import { expect, it } from 'vitest'

import { TimelineMark } from '@/components/incident/TimelineMark'

const fillOf = (tone?: 'critical' | 'warning') =>
  render(<TimelineMark entry={{ kind: 'alert', tone }} />).container.querySelector('circle')!.getAttribute('fill')

it('a warning alert has the warning colour, not the critical red', () => {
  expect(fillOf('critical')).toBe('var(--rt-alarm)')
  expect(fillOf('warning')).toBe('var(--rt-warning)')
})

it('an alert that is only information has neither', () => {
  expect(fillOf()).toBe('var(--rt-wall)')
})
