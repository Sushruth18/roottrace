import { describe, expect, it } from 'vitest'

import {
  changeFacts,
  formatDuration,
  formatMetricValue,
  k8sFacts,
  logFacts,
  metricFacts,
  traceFacts,
  versionFacts,
} from '@/lib/signalFacts'
import { liveEvidence } from '@/test/liveEvidence'
import type { EvidenceItem } from '@/types/api'

const live = (id: string) => liveEvidence.find((item) => item.id === id) as EvidenceItem
const bare = (type: EvidenceItem['type'], summary: EvidenceItem['summary'] = {}): EvidenceItem => ({
  id: 'E-M-001',
  investigation_id: 'i',
  type,
  service: null,
  ts_start: null,
  ts_end: null,
  summary,
  query: '',
  source_url: null,
})

describe('metrics, as the live API sends them', () => {
  it('read baseline, peak and onset from the backend values, not from the points', () => {
    expect(metricFacts(live('E-M-001'))).toEqual({
      name: '5xx ratio (1m rate)',
      unit: 'ratio',
      baseline: 0,
      peak: 0.2246,
      onset: '2026-12-13T12:23:00Z',
      z: 44.9251,
    })
  })

  it('leave onset out when the backend found none', () => {
    const facts = metricFacts(live('E-M-004'))
    expect(facts.onset).toBeUndefined()
    expect(facts).toMatchObject({ name: 'p95 latency (ms)', unit: 'ms', baseline: 168.9904, peak: 325.6579 })
  })

  it('never compute a peak from the points when the window has none', () => {
    const item = bare('metric', {
      text: 'x',
      data: { unit: 'ms', points: [['12:00', 1], ['12:01', 99]] },
    })
    expect(metricFacts(item)).toEqual({ name: 'x', unit: 'ms' })
  })

  it('keep the whole text as the name when it does not start with the service', () => {
    expect(metricFacts({ ...live('E-M-001'), service: 'order' }).name).toBe('gateway 5xx ratio (1m rate)')
  })
})

describe('log clusters', () => {
  it('read template, level, count, count before and first seen', () => {
    expect(logFacts(live('E-L-003'))).toEqual({
      template: 'Charge failed: rounding error for currency USD',
      level: 'ERROR',
      count: 500,
      before: 0,
      firstSeen: '2026-12-13T12:22:23Z',
      isNew: true,
    })
  })

  it('reads a template the text does not call new', () => {
    const item = bare('log_cluster', { text: "Template 'Payment call returned status <*>'", data: { count_window: 3 } })
    expect(logFacts(item)).toMatchObject({ template: 'Payment call returned status <*>', count: 3 })
  })

  it('leaves the template out when the text is not in that form', () => {
    expect(logFacts(bare('log_cluster', { text: 'something else', data: {} })).template).toBeUndefined()
  })
})

describe('traces', () => {
  it('read the status and duration of the first span, and the kind', () => {
    expect(traceFacts(live('E-T-001'))).toMatchObject({
      request: 'GET /api/products',
      kind: 'slow',
      status: 200,
      durationMs: 3374.439,
    })
  })

  it('name the error origin the backend gives', () => {
    expect(traceFacts(live('E-T-002'))).toMatchObject({
      status: 502,
      kind: 'error',
      errorOrigin: 'payment.POST /charge',
    })
  })

  it('leave the error origin out for a trace that has none', () => {
    expect(traceFacts(live('E-T-001')).errorOrigin).toBeUndefined()
  })

  it('prefers a span marked as the origin', () => {
    const item = bare('trace', {
      text: 'POST /x 502 in 10ms',
      data: { spans: [['a', 'POST /x', 502, { duration_ms: 10 }], ['b', 'op', 500, { error_origin: true }]] },
    })
    expect(traceFacts(item).errorOrigin).toBe('b.op')
  })
})

describe('Kubernetes events', () => {
  it('read object, count, times and the last message', () => {
    expect(k8sFacts(live('E-K-001'))).toEqual({
      object: 'Pod/payment-588b8b7b5f-4sftm',
      count: 6,
      firstAt: '2026-12-13T10:40:26Z',
      lastAt: '2026-12-13T12:22:50Z',
      message:
        'Readiness probe failed: Get "http://10.244.0.22:8000/readyz": dial tcp 10.244.0.22:8000: connect: connection refused',
    })
  })
})

describe('changes and version splits', () => {
  it('read what changed', () => {
    expect(changeFacts(live('E-C-001'))).toEqual({
      kind: 'rollout',
      object: 'Deployment/payment',
      from: 'shoplite:payment-1.4.0',
      to: 'shoplite:payment-1.5.0',
      revision: 26,
      commit: 'a1b2c3d payment: refactor currency rounding',
    })
  })

  it('read one line per version', () => {
    expect(versionFacts(live('E-V-001'))).toEqual([
      { version: '1.4.0', requests: 12917, ratio5xx: 0 },
      { version: '1.5.0', requests: 11310, ratio5xx: 0.6087 },
    ])
  })
})

describe('an item with nothing in it', () => {
  it('gives no values, and does not throw', () => {
    for (const type of ['metric', 'log_cluster', 'trace', 'k8s_event', 'change'] as const) {
      const item = bare(type)
      expect(() => [metricFacts(item), logFacts(item), traceFacts(item), k8sFacts(item), changeFacts(item)]).not.toThrow()
    }
    expect(versionFacts(bare('version_split'))).toEqual([])
    expect(k8sFacts(bare('k8s_event'))).toEqual({})
  })
})

describe('formatting only, no new numbers', () => {
  it('shows a ratio as a percent', () => {
    expect(formatMetricValue(0.2246, 'ratio')).toBe('22.5%')
    expect(formatMetricValue(0, 'ratio')).toBe('0%')
    expect(formatMetricValue(0.0007, 'ratio')).toBe('0.07%')
  })

  it('keeps other units as the backend named them', () => {
    expect(formatMetricValue(325.6579, 'ms')).toBe('326 ms')
    expect(formatMetricValue(14.5402, 'req/s')).toBe('14.5 req/s')
    expect(formatMetricValue(3, undefined)).toBe('3')
  })

  it('shows a duration in ms under a second and in s above', () => {
    expect(formatDuration(35.395)).toBe('35 ms')
    expect(formatDuration(3374.439)).toBe('3.37 s')
  })
})
