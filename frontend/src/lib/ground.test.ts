import { describe, expect, it } from 'vitest'

import { groundOf, groundText, isHealed } from '@/lib/ground'
import type { ActionRecord, Alert, HypothesisStatus, Service } from '@/types/api'

const EDGES = [
  ['gateway', 'auth'],
  ['gateway', 'catalog'],
  ['gateway', 'order'],
  ['order', 'inventory'],
  ['order', 'payment'],
  ['order', 'postgres'],
  ['catalog', 'postgres'],
  ['inventory', 'postgres'],
].map(([from, to]) => ({ from, to }))

const answer = (suspected_service: Service, status: HypothesisStatus = 'evidence_verified', corrected: Service | null = null) => ({
  status,
  suspected_service,
  fault_category: 'deployment_regression' as const,
  corrected_service: corrected,
  corrected_category: null,
})
const firing = (service: Service, status = 'firing', started_at = '2026-11-30T10:09:20Z') =>
  ({ service, status, started_at }) as Alert
const names = (ground: ReturnType<typeof groundOf>) => ground.layers.map((l) => l.service)

describe('the layers of the ground picture', () => {
  it('come from the shop front down, by the service map, whatever order the alerts came in', () => {
    const ground = groundOf({ services: ['payment', 'order', 'gateway'], answer: answer('payment'), edges: EDGES })
    expect(names(ground)).toEqual(['gateway', 'order', 'payment'])
    expect(ground.layers.map((l) => l.label)).toEqual(['Alerting', 'Alerting', 'Likely origin'])
  })

  it('end at the likely origin, even when the map draws it higher up', () => {
    const ground = groundOf({ services: ['gateway', 'order', 'payment'], answer: answer('order'), edges: EDGES })
    expect(names(ground)).toEqual(['gateway', 'payment', 'order'])
  })

  it('follow the edges, not known names', () => {
    const edges = [{ from: 'postgres', to: 'auth' }, { from: 'auth', to: 'gateway' }]
    const ground = groundOf({ services: ['gateway', 'auth', 'postgres'], edges })
    expect(names(ground)).toEqual(['postgres', 'auth', 'gateway'])
  })

  it('keep the order of the incident without a map, and do not claim another', () => {
    const ground = groundOf({ services: ['order', 'gateway', 'payment'], answer: answer('payment') })
    expect(names(ground)).toEqual(['order', 'gateway', 'payment'])
    expect(groundText(ground, false)).not.toContain('shop front')
  })

  it('include an origin that has no alert of its own, and say so', () => {
    const ground = groundOf({ services: ['order', 'gateway'], answer: answer('postgres'), edges: EDGES })
    expect(names(ground)).toEqual(['gateway', 'order', 'postgres'])
    expect(ground.layers.at(-1)).toMatchObject({ origin: true, label: 'Likely origin, no alert' })
  })

  it('are four at most: the rest is counted, and the origin always stays', () => {
    const services: Service[] = ['payment', 'inventory', 'order', 'catalog', 'auth', 'gateway']
    const ground = groundOf({ services, answer: answer('payment'), edges: EDGES })
    expect(ground.layers).toHaveLength(4)
    expect(names(ground)[0]).toBe('gateway')
    expect(names(ground)[3]).toBe('payment')
    expect(ground.more).toHaveLength(2)
    expect(new Set([...names(ground), ...ground.more])).toEqual(new Set(services))
    expect(groundText(ground, false)).toContain('and 2 more, ')
  })

  it('are exactly four without a remainder', () => {
    const ground = groundOf({ services: ['gateway', 'order', 'catalog', 'payment'], answer: answer('payment'), edges: EDGES })
    expect(ground.layers).toHaveLength(4)
    expect(ground.more).toEqual([])
  })

  it('use the service a person corrected the answer to', () => {
    const ground = groundOf({
      services: ['gateway', 'order', 'payment'],
      answer: answer('payment', 'human_corrected', 'catalog'),
      edges: EDGES,
    })
    expect(names(ground)).toEqual(['gateway', 'order', 'payment', 'catalog'])
    expect(ground.origin).toBe('catalog')
    expect(ground.layers.at(-1)?.label).toBe('Corrected origin, no alert')
  })

  it.each(['human_rejected', 'unsupported'] as const)('have no origin when the answer is %s', (status) => {
    const ground = groundOf({ services: ['payment', 'gateway'], answer: answer('payment', status), edges: EDGES })
    expect(ground.origin).toBeNull()
    expect(names(ground)).toEqual(['gateway', 'payment'])
    expect(ground.layers.some((l) => l.origin)).toBe(false)
    expect(groundText(ground, false)).toBe('From the shop front down: gateway, alerting; payment, alerting. No likely origin.')
  })

  it('do not call a service alerting once its alerts have ended', () => {
    const ground = groundOf({
      services: ['gateway', 'order', 'payment'],
      alerts: [firing('gateway'), firing('order', 'resolved'), firing('payment', 'resolved')],
      answer: answer('payment'),
      edges: EDGES,
    })
    expect(ground.layers.map((l) => l.label)).toEqual(['Alerting', 'Alerts ended', 'Likely origin'])
  })
})

describe('the crack', () => {
  const verified = {
    target: 'payment',
    status: 'verified',
    verified_at: '2026-11-30T10:20:00Z',
    verification: { outcome: 'verified' },
  } as unknown as ActionRecord

  it('is closed by a verified action on the origin', () => {
    expect(isHealed('payment', [verified], [firing('payment')])).toBe(true)
  })
  it('stays open for another target, an unverified action, or no origin', () => {
    expect(isHealed('order', [verified], [])).toBe(false)
    expect(isHealed('payment', [{ ...verified, status: 'executed' } as unknown as ActionRecord], [])).toBe(false)
    expect(isHealed(null, [verified], [])).toBe(false)
    expect(isHealed('payment', undefined, undefined)).toBe(false)
  })
  it('opens again when an alert starts after the check', () => {
    expect(isHealed('payment', [verified], [firing('payment', 'firing', '2026-11-30T10:30:00Z')])).toBe(false)
  })
})
