// Run from frontend/: node --test "src/**/*.test.mjs"
// The trust ladder in frontend/DESIGN.md: hypothesis status to the outline of the answer tile.
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from '../components/incident/ssrTestServer.mjs'

let server
let ladder
let components

before(async () => {
  server = await ssrTestServer()
  ladder = await server.ssrLoadModule('/src/lib/trustLine.ts')
  components = await server.ssrLoadModule('/src/components/incident/TrustLine.tsx')
})
after(() => server.close())

// status: [label, width, dashed, tone, mutedText]
const EXPECTED = {
  proposed: ['Proposed', 2, true, 'muted', false],
  evidence_verified: ['Evidence-verified', 2, false, 'muted', false],
  human_confirmed: ['Human-confirmed', 3.5, false, 'ink', false],
  human_corrected: ['Human-corrected', 3.5, false, 'ink', false],
  confirmed_by_remediation: ['Confirmed-by-remediation', 3.5, false, 'healthy', false],
  unsupported: ['Unsupported', 2, true, 'warning', false],
  remediation_inconclusive: ['Remediation-inconclusive', 2, true, 'warning', false],
  human_rejected: ['Human-rejected', 1.5, false, 'strong', true],
}

test('every status maps to its outline', () => {
  assert.deepEqual(Object.keys(ladder.TRUST_LINES).sort(), Object.keys(EXPECTED).sort())
  for (const [status, [label, width, dashed, tone, mutedText]] of Object.entries(EXPECTED)) {
    assert.deepEqual(ladder.TRUST_LINES[status], { label, width, dashed, tone, mutedText }, status)
  }
})

test('only confirmed-by-remediation is green', () => {
  const green = Object.entries(ladder.TRUST_LINES).filter(([, line]) => line.tone === 'healthy')
  assert.deepEqual(green.map(([status]) => status), ['confirmed_by_remediation'])
})

const line = (status) => renderToStaticMarkup(createElement(components.TrustLine, { status }))
const tag = (status) => renderToStaticMarkup(createElement(components.StatusTag, { status }))

test('the line is a hidden SVG rect carrying width, dash and stroke token', () => {
  const proposed = line('proposed')
  assert.match(proposed, /<svg[^>]*aria-hidden="true"/)
  assert.match(proposed, /stroke-width="2"/)
  assert.match(proposed, /stroke-dasharray="9 7"/)
  assert.match(proposed, /stroke-ink-muted/)

  const corrected = line('human_corrected')
  assert.match(corrected, /stroke-width="3.5"/)
  assert.match(corrected, /stroke-dasharray="9 0"/)
  assert.match(corrected, /stroke-ink(?!-)/)
  assert.doesNotMatch(corrected, /healthy/)

  assert.match(line('confirmed_by_remediation'), /stroke-healthy/)
})

test('the tag names the state and repeats the line style', () => {
  assert.match(tag('proposed'), /border-dashed[^>]*>Proposed</)
  assert.match(tag('human_corrected'), />Human-corrected</)
  assert.match(tag('human_rejected'), /text-ink-muted/)
  // Text is never green, not even on the green state.
  assert.doesNotMatch(tag('confirmed_by_remediation'), /text-healthy/)
})

const hypothesis = {
  suspected_service: 'payment',
  fault_category: 'deployment_regression',
  status: 'human_corrected',
  corrected_service: 'order',
  corrected_category: 'config_error',
}

test('a correction shows the new answer and keeps the original to strike through', () => {
  assert.deepEqual(ladder.answerOf(hypothesis), {
    service: 'order',
    category: 'config_error',
    struckService: 'payment',
    struckCategory: 'deployment_regression',
  })
})

test('only what changed is struck through', () => {
  assert.deepEqual(ladder.answerOf({ ...hypothesis, corrected_service: 'payment' }), {
    service: 'payment',
    category: 'config_error',
    struckService: null,
    struckCategory: 'deployment_regression',
  })
})

test('without a correction the hypothesis answer stands', () => {
  for (const corrected_service of [null, undefined]) {
    assert.deepEqual(
      ladder.answerOf({
        ...hypothesis,
        status: 'proposed',
        corrected_service,
        corrected_category: null,
      }),
      {
        service: 'payment',
        category: 'deployment_regression',
        struckService: null,
        struckCategory: null,
      },
    )
  }
})
