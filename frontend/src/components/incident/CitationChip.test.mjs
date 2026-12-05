// Run from frontend/: node --test "src/**/*.test.mjs"
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from './ssrTestServer.mjs'

let server
let chips

before(async () => {
  server = await ssrTestServer()
  chips = await server.ssrLoadModule('/src/components/incident/CitationChip.tsx')
})
after(() => server.close())

const ID = 'E-M-001'
const LABEL = 'cited, not listed as supporting'

function inText(verification) {
  return renderToStaticMarkup(
    createElement(chips.MechanismText, {
      text: `errors rose (${ID})`,
      validEvidenceIds: new Set([ID]),
      verificationById: new Map(verification ? [[ID, verification]] : []),
      onSelectEvidence: () => {},
    }),
  )
}

test('an ID without a verification record is a neutral chip', () => {
  const html = inText()
  assert.ok(html.includes(`title="${LABEL}"`))
  assert.ok(html.includes(`aria-label="${ID}: ${LABEL}"`))
  assert.ok(!html.includes('<svg'), 'no warning icon')
  assert.doesNotMatch(html, /healthy|critical|warning/)
})

test('recorded statuses keep their styles', () => {
  const unverified = inText('unverified')
  assert.ok(unverified.includes('<svg'))
  assert.ok(unverified.includes('bg-muted'))
  assert.ok(inText('contradicted').includes('text-critical'))
  assert.ok(inText('verified').includes('text-healthy'))
  for (const status of ['unverified', 'contradicted', 'verified']) {
    assert.ok(!inText(status).includes(LABEL))
  }
  assert.ok(!inText('hallucinated').includes('<button'))
})
