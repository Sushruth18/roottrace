// Run from frontend/: node --test src/lib/evalValidation.test.mjs
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from '../components/incident/ssrTestServer.mjs'

let server
let validation
let evalStatic
let failureListMod
let mocks

before(async () => {
  server = await ssrTestServer()
  validation = await server.ssrLoadModule('/src/lib/evalValidation.ts')
  evalStatic = await server.ssrLoadModule('/src/lib/evalStatic.ts')
  failureListMod = await server.ssrLoadModule('/src/components/evaluation/FailureList.tsx')
  mocks = await server.ssrLoadModule('/src/mocks/s7.ts')
})
after(() => server.close())

test('valid v1 report passes validation (including nullable citation/metadata fields)', () => {
  const report = structuredClone(mocks.s7EvalResults)
  report.citation_grades = null
  report.summary[1].citations.shown_invented = null
  report.summary[1].citations.dropped_anywhere = null

  const res = validation.validateEvalResults(report)
  assert.equal(res.ok, true)
  if (res.ok) {
    assert.equal(res.data.eval_id, report.eval_id)
  }
})

test('invalid version or missing runs/summary fails with clear error', () => {
  const wrongVersion = validation.validateEvalResults({
    ...mocks.s7EvalResults,
    version: 2,
  })
  assert.equal(wrongVersion.ok, false)
  if (!wrongVersion.ok) {
    assert.match(wrongVersion.error, /version/i)
  }

  const missingRuns = validation.validateEvalResults({
    version: 1,
    eval_id: 'e1',
    generated_at: '2026-12-10T00:00:00Z',
    summary: [],
    failures: [],
  })
  assert.equal(missingRuns.ok, false)
  if (!missingRuns.ok) {
    assert.match(missingRuns.error, /runs/i)
  }

  const missingSummary = validation.validateEvalResults({
    version: 1,
    eval_id: 'e1',
    generated_at: '2026-12-10T00:00:00Z',
    runs: [],
    failures: [],
  })
  assert.equal(missingSummary.ok, false)
  if (!missingSummary.ok) {
    assert.match(missingSummary.error, /summary/i)
  }
})

test('malformed failures[0].answer and failures[0].truth objects fail with field-level errors', () => {
  const badAnswer = structuredClone(mocks.s7EvalResults)
  badAnswer.failures[0].answer = { service: 'order', category: 'cpu_saturation', level: 'medium' }

  const resAnswer = validation.validateEvalResults(badAnswer)
  assert.equal(resAnswer.ok, false)
  if (!resAnswer.ok) {
    assert.match(resAnswer.error, /failures\[0\]\.answer/)
  }

  const badTruth = structuredClone(mocks.s7EvalResults)
  badTruth.failures[0].truth = {
    service: 'order',
    categories: ['memory_exhaustion'],
    harmless: [],
  }

  const resTruth = validation.validateEvalResults(badTruth)
  assert.equal(resTruth.ok, false)
  if (!resTruth.ok) {
    assert.match(resTruth.error, /failures\[0\]\.truth/)
  }
})

test('formatFailureField and FailureList render strings, null, answer, and truth objects safely', () => {
  assert.equal(validation.formatFailureField('order / memory_exhaustion'), 'order / memory_exhaustion')
  assert.equal(validation.formatFailureField(null), '—')
  assert.equal(
    validation.formatFailureField({ service: 'payment', category: 'network_latency', level: 'high' }),
    'payment / network_latency (high)',
  )
  assert.equal(
    validation.formatFailureField({
      service: null,
      categories: ['no_clear_fault'],
      harmless: ['catalog'],
    }),
    'none / no_clear_fault [harmless: catalog]',
  )

  const html = renderToStaticMarkup(
    createElement(failureListMod.FailureList, {
      failures: [
        {
          run_id: 'r-test-001',
          system: 'RT',
          repetition: 1,
          split: 'test',
          kind: 'miss',
          detail: 'legacy object fields',
          answer: { service: 'order', category: 'cpu_saturation', level: 'medium' },
          truth: { service: 'order', categories: ['memory_exhaustion'], harmless: [] },
        },
      ],
    }),
  )
  assert.ok(html.includes('order / cpu_saturation (medium)'))
  assert.ok(html.includes('order / memory_exhaustion'))
  assert.ok(!html.includes('[object Object]'))
})

test('static Dec 10 report passes validateEvalResults and matches evalStatic loader', () => {
  const reportUrl = new URL('../../../eval/reports/2026-12-10/results.json', import.meta.url)
  const raw = JSON.parse(readFileSync(reportUrl, 'utf8'))

  const res = validation.validateEvalResults(raw)
  assert.equal(res.ok, true)

  const bundled = evalStatic.getStaticEvalResults()
  assert.equal(bundled.eval_id, raw.eval_id)
  assert.equal(bundled.runs.length, raw.runs.length)
  assert.equal(bundled.failures.length, raw.failures.length)
})
