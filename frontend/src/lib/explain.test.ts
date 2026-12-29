// The evidence drawer's sentences (lib/explain.ts), from real and incomplete items of every type.
import { describe, expect, it } from 'vitest'

import { PRODUCT_NAME } from '@/lib/brand'
import {
  authorOf,
  checkOf,
  howWeGotIt,
  isRunnable,
  NOT_PROOF,
  notProvenBy,
  plain,
  quoteOf,
  whatItShows,
} from '@/lib/explain'
import source from '@/lib/explain.ts?raw'
import { parseLogCap } from '@/lib/logCap'
import { liveEvidence } from '@/test/liveEvidence'
import type { EvidenceItem, EvidenceType } from '@/types/api'

const live = (id: string) => liveEvidence.find((item) => item.id === id) as EvidenceItem
const make = (type: EvidenceType, text: string | undefined, data: unknown, rest: Partial<EvidenceItem> = {}) =>
  ({
    id: 'E-M-900',
    investigation_id: 'inv',
    type,
    service: 'payment',
    ts_start: null,
    ts_end: null,
    summary: { ...(text === undefined ? {} : { text }), ...(data === undefined ? {} : { data }) },
    query: '',
    source_url: null,
    ...rest,
  }) as unknown as EvidenceItem
const shows = (item: EvidenceItem, cap: Parameters<typeof whatItShows>[1] = null) => plain(whatItShows(item, cap))

const timeLost = make(
  'metric',
  "order call(s) payment: median time lost between caller and service per call 1.8 ms before, 214 ms during the incident; payment's own work 9 ms before, 9 ms during",
  { unit: 'ms', callers: ['order'], baseline: { mean: 2, median: 1.8, samples: 40 }, window: { mean: 220, median: 214.2, max: 400, samples: 31 } },
)
const podStatus = make('k8s_event', 'OOMKilled on Pod/payment-7c9f5d-x2k8m (pod status)', {
  source: 'pod_status',
  object: 'Pod/payment-7c9f5d-x2k8m',
  reason: 'OOMKilled',
  exit_code: 137,
  restart_count: 3,
  last_at: '2026-12-13T12:22:50Z',
  last_message: 'Container payment last stopped: OOMKilled, exit code 137',
})

describe('what this shows', () => {
  it('metric: normal average, peak and when it changed', () => {
    expect(shows(live('E-M-003'))).toBe(
      'On average, 0% of requests to payment failed with a server error before the incident. At the peak it was 65.7%. The change began at 17:53:00 IST.',
    )
    expect(shows(live('E-M-004'))).toBe(
      'On average, the slowest 5% of requests to gateway took at least 169 ms before the incident. At the peak it was 326 ms. No clear start of a change was found.',
    )
  })

  it('metric: a request rate, and a signal it does not know', () => {
    const rate = make('metric', 'payment request rate (req/s)', { unit: 'req/s', baseline: { mean: 12.04 }, window: { mean: 3.2, max: 13 } })
    expect(shows(rate)).toBe(
      'On average, payment received 12 requests per second before the incident and 3.2 during it. The peak was 13. No clear start of a change was found.',
    )
    const cpu = make('metric', 'payment CPU (cores), max per pod', { unit: 'cores', baseline: { mean: 0.085 }, window: { max: 0.1 } })
    expect(shows(cpu)).toBe(
      'payment CPU (cores), max per pod averaged 0.09 cores before the incident. At the peak it was 0.1 cores. No clear start of a change was found.',
    )
  })

  it('time lost between two services', () => {
    expect(shows(timeLost)).toBe(
      'A typical call from order to payment lost 1.8 ms between the two services before the incident, and 214 ms during it.',
    )
  })

  it('log: the count in the window and before it, and first seen', () => {
    const item = make('log_cluster', "New template 'Charge failed for <*>'", {
      level: 'ERROR', first_seen: '2026-12-13T12:22:23Z', count_window: 1412, count_prior_window: 0,
    })
    expect(shows(item)).toBe(
      'payment logged this error 1,412 times in the incident window and 0 times before it. It was first seen at 17:52:23 IST.',
    )
    expect(quoteOf(item)).toBe('Charge failed for <*>')
  })

  it('log: a capped service gives a minimum, below the limit too', () => {
    const cap = parseLogCap(['error log lines capped at 500 for payment: counts are lower bounds'])
    expect(shows(live('E-L-003'), cap)).toContain('at least 500 times in the incident window')
    const part = make('log_cluster', "Template 'x'", { count_window: 1, count_prior_window: 3 })
    expect(shows(part, cap)).toBe('payment logged this message at least 1 time in the incident window and 3 times before it.')
    expect(plain(howWeGotIt(live('E-L-003'), null, cap).steps)).toContain('the count is a minimum')
  })

  it('trace: the request, its result and time, and where the deepest error was', () => {
    expect(shows(live('E-T-002'))).toBe(
      'One request, POST /api/orders, returned 502 after 35 ms. It started at 18:33:40 IST. The deepest error was in payment.',
    )
    expect(shows(live('E-T-001'))).toBe(
      'One request, GET /api/products, returned 200 after 3.37 s. It started at 18:02:40 IST. Most of the time was spent in catalog.',
    )
  })

  it('Kubernetes event: what, on what, how often, when', () => {
    expect(shows(live('E-K-001'))).toBe(
      'Kubernetes reported "Unhealthy" on Pod/payment-588b8b7b5f-4sftm 6 times, from 16:10:26 IST to 17:52:50 IST.',
    )
    const once = make('k8s_event', 'Killing on Pod/a, once', { count: 1, object: 'Pod/a', first_at: '2026-12-13T12:00:00Z', last_at: '2026-12-13T12:00:00Z' })
    expect(shows(once)).toBe('Kubernetes reported "Killing" on Pod/a once, at 17:30:00 IST.')
  })

  it('pod status is a status, not an event', () => {
    expect(shows(podStatus)).toBe(
      'The status of Pod/payment-7c9f5d-x2k8m showed "OOMKilled". It last stopped at 17:52:50 IST, with exit code 137. It has restarted 3 times.',
    )
    expect(plain(howWeGotIt(podStatus, null, null).steps)).toContain('This is a status, not an event')
  })

  it('change: from, to and when', () => {
    expect(shows(live('E-C-001'))).toBe(
      'Deployment/payment went from payment-1.4.0 to payment-1.5.0 at 17:51:51 IST.',
    )
  })

  it('change: scale, restart, settings, and hidden values', () => {
    const at = { ts_start: '2026-12-13T12:00:00Z' }
    const change = (data: unknown) => shows(make('change', 'x', data, at))
    expect(change({ kind: 'scale', object: 'Deployment/a', keys: { 'spec.replicas': { from: '2', to: '0' } } })).toBe(
      'Deployment/a went from 2 to 0 copies at 17:30:00 IST.',
    )
    expect(change({ kind: 'restart', object: 'Deployment/a', keys: { restartedAt: { to: 'x' } } })).toBe(
      'Deployment/a was restarted at 17:30:00 IST.',
    )
    expect(change({ kind: 'configmap', object: 'ConfigMap/a', keys: { TIMEOUT_MS: { from: '900', to: '30' } } })).toBe(
      'Settings changed in ConfigMap/a at 17:30:00 IST: TIMEOUT_MS went from 900 to 30.',
    )
    expect(
      change({ kind: 'configmap', object: 'ConfigMap/a', keys: { URL: { from: '[REDACTED:config_value:1]', to: '[REDACTED:config_value:2]' }, NEW: { to: '5' } } }),
    ).toBe('Settings changed in ConfigMap/a at 17:30:00 IST: URL changed, values hidden; NEW is now 5, earlier value not recorded.')
    expect(
      change({ kind: 'rollout', object: 'Deployment/a', from: 'r:a-1', to: 'r:a-1', keys: { 'env.LIMIT': { from: '1', to: '2' } } }),
    ).toBe('Settings changed in Deployment/a at 17:30:00 IST: LIMIT went from 1 to 2.')
  })

  it('version split: requests and failure rate of each version', () => {
    expect(shows(live('E-V-001'))).toBe('Version 1.4.0 failed 0% of 12,917 requests. Version 1.5.0 failed 60.9% of 11,310 requests.')
  })

  it('reads values that sit directly in the summary', () => {
    const flat = make('version_split', 'x', undefined)
    flat.summary = { text: 'x', '1.0.0': { requests: 4, ratio_5xx: 0.5 } } as unknown as EvidenceItem['summary']
    expect(shows(flat)).toBe('Version 1.0.0 failed 50% of 4 requests.')
  })
})

describe('missing values', () => {
  const types: EvidenceType[] = ['metric', 'log_cluster', 'trace', 'k8s_event', 'change', 'version_split']
  const broken: unknown[] = [
    undefined, null, {}, [], 'text',
    { baseline: { mean: null }, window: { max: NaN }, onset: 'soon', unit: null },
    { count_window: null, first_seen: 'x', count: null, first_at: null, object: null },
    { spans: [] }, { spans: [[]] }, { spans: [[null, null, null, null]] },
    { source: 'pod_status' }, { kind: 'rollout' }, { kind: 'configmap', keys: { A: null, B: {} } }, { kind: 'scale', keys: {} },
    { '1.0': {} }, { '1.0': { requests: null, ratio_5xx: null } },
  ]

  it.each(types)('%s never shows undefined, null or NaN, and always says something', (type) => {
    for (const data of broken) {
      for (const text of [undefined, '', 'something']) {
        for (const service of ['payment', null]) {
          const item = make(type, text, data, { service: service as EvidenceItem['service'] })
          const all = [shows(item), quoteOf(item) ?? '', ...Object.values(howWeGotIt(item, null, null)).map((v) => plain(v))]
          expect(all.filter(Boolean).join(' ')).not.toMatch(/undefined|null|NaN|Invalid|\[object| {2}|\(\)/)
          expect(shows(item)).toMatch(/\S.*\.$/)
        }
      }
    }
  })

  it('leaves out what is missing and names what matters', () => {
    expect(shows(make('metric', 'payment 5xx ratio (1m rate)', { unit: 'ratio', window: { max: 0.2 } }))).toBe(
      'At the peak, 20% of requests to payment failed with a server error. The normal average was not recorded. No clear start of a change was found.',
    )
    expect(shows(make('metric', 'payment 5xx ratio (1m rate)', {}))).toBe('The values of payment 5xx ratio (1m rate) were not recorded.')
    expect(shows(make('change', 'x', { kind: 'rollout', object: 'Deployment/a', to: 'r:a-2' }))).toBe(
      'Deployment/a went to a-2. The earlier version was not recorded. The time was not recorded.',
    )
    expect(shows(make('version_split', 'x', { '1.0': { requests: 5 } }))).toBe('Version 1.0 had 5 requests, failure rate not recorded.')
  })
})

describe('how we got it', () => {
  const telemetry = {
    source: 'live' as const, bundle_run_id: null, captured_at: null,
    window_start: '2026-12-13T11:36:00Z', window_end: '2026-12-13T12:32:00Z',
  }
  it('names the source, the window in IST, and live or recorded data', () => {
    const how = howWeGotIt(live('E-M-003'), telemetry, null)
    expect(plain(how.source)).toBe('Prometheus, which stores measurements over time. Read live.')
    expect(plain(how.window)).toBe('13 Dec 2026, 17:06:00 to 18:02:00 IST')
    const replay = howWeGotIt(live('E-M-003'), { ...telemetry, source: 'bundle', captured_at: '2026-12-13T12:40:00Z' }, null)
    expect(plain(replay.source)).toContain('Read from a recording made at 13 Dec 2026, 18:10:00 IST.')
  })
  it('a window over midnight gives both days, and a missing one is "not recorded"', () => {
    const over = howWeGotIt(live('E-M-003'), { ...telemetry, window_end: '2026-12-13T19:00:00Z' }, null)
    expect(plain(over.window)).toBe('13 Dec 2026, 17:06:00 IST to 14 Dec 2026, 00:30:00 IST')
    expect(plain(howWeGotIt(live('E-M-003'), null, null).window)).toBe('not recorded')
  })
  it('uses the right source for each type', () => {
    const from = (item: EvidenceItem) => plain(howWeGotIt(item, null, null).source)
    expect(from(timeLost)).toContain('Jaeger')
    expect(from(live('E-L-003'))).toContain('Loki')
    expect(from(live('E-T-002'))).toContain('Jaeger')
    expect(from(live('E-K-001'))).toContain('Kubernetes')
    expect(from(live('E-C-001'))).toContain(PRODUCT_NAME)
    expect(from(live('E-V-001'))).toContain('Prometheus')
  })
})

describe('how it was checked, and who wrote it', () => {
  const cited = (verification: 'verified' | 'unverified' | 'contradicted', contradicts = false, category = 'config_error') =>
    checkOf({ verification, contradicts, category: category as never })

  it('verified never claims the sentence was checked', () => {
    expect(cited('verified').label).toBe('Verified')
    expect(cited('verified').text).toBe(
      'The cited item exists, and the evidence for this answer includes a type that fits the suspected cause. The sentence itself was not checked.',
    )
  })
  it('verified, for an answer that needs no type of evidence', () => {
    for (const category of ['no_clear_fault', 'unknown']) {
      expect(cited('verified', false, category).text).toBe(
        'The cited item exists. This kind of answer needs no particular type of evidence. The sentence itself was not checked.',
      )
    }
  })
  it('not verified, for and against', () => {
    expect(cited('unverified').label).toBe('Not verified')
    expect(cited('unverified').text).toContain('The item exists, but the check did not support using it')
    expect(cited('unverified', true).text).toContain('not from the suspected service or a service with symptoms')
  })
  it('contradicted, and not cited', () => {
    expect(cited('contradicted', true).label).toBe('Counted against the answer')
    expect(cited('contradicted', true).text).toContain('counted it against the answer')
    expect(checkOf(null)).toEqual({ label: 'Not checked', text: 'No hypothesis cites this item, so no check was made.' })
  })
  it('names the model only where the AI wrote the claim', () => {
    expect(authorOf(false, 'metric', 'model-x')).toBe('AI-written, by model-x')
    expect(authorOf(false, 'metric', null)).toBe('AI-written, model not recorded')
    expect(authorOf(true, 'metric', 'model-x')).toBe('Written by the AI or by a fixed check')
    expect(authorOf(false, 'version_split', 'model-x')).toBe('Written by the AI or by a fixed check')
  })
})

it('one fixed sentence per type on what it does not prove', () => {
  expect(NOT_PROOF.metric).toBe('It shows when a number moved, not why.')
  expect(new Set(Object.values(NOT_PROOF)).size).toBe(6)
  expect(notProvenBy(timeLost)).toBe('It shows where time was lost, not why.')
})

it('only metric and log queries can be run', () => {
  expect(['E-M-003', 'E-L-003', 'E-T-002', 'E-K-001', 'E-C-001', 'E-V-001'].map((id) => isRunnable(live(id)))).toEqual([
    true, true, false, false, false, false,
  ])
  expect(isRunnable(timeLost)).toBe(false)
})

it('names no demo service, field or product', () => {
  expect(source).not.toMatch(/\b(gateway|auth|catalog|orders?|payments?|inventory|postgres|shoplite|checkout|discount\w*|currency|charge)\b/i)
  expect(source).not.toMatch(new RegExp(`${PRODUCT_NAME}|roottrace`, 'i'))
})
