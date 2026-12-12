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

function render(text, valid, verification = new Map()) {
  return renderToStaticMarkup(
    createElement(chips.MechanismText, {
      text,
      validEvidenceIds: new Set(valid),
      verificationById: verification,
      onSelectEvidence: () => {},
    }),
  ).replaceAll('<!-- -->', '')
}

const chipCount = (html) => (html.match(/<button/g) ?? []).length
const visibleText = (html) => html.replace(/<button[\s\S]*?<\/button>/g, '#').replace(/<[^>]+>/g, '')

test('a bracketed run of IDs becomes one chip each, brackets dropped', () => {
  const html = render('errors rose [E-L-001, E-M-006] after the rollout', ['E-L-001', 'E-M-006'])
  assert.equal(chipCount(html), 2)
  assert.equal(visibleText(html), 'errors rose # # after the rollout')
})

test('parenthesised IDs drop their parentheses', () => {
  const html = render('confined to 1.5.0 pods (E-V-001, E-L-002).', ['E-V-001', 'E-L-002'])
  assert.equal(chipCount(html), 2)
  assert.equal(visibleText(html), 'confined to 1.5.0 pods # #.')
})

test('unlisted IDs in a bracket render as nothing, and an empty bracket vanishes', () => {
  const partial = render('rose [E-L-001, E-M-999] here', ['E-L-001'])
  assert.equal(chipCount(partial), 1)
  assert.ok(!partial.includes('E-M-999'))
  assert.equal(visibleText(partial), 'rose # here')

  const none = render('metrics are flat (E-M-999).', [])
  assert.equal(chipCount(none), 0)
  assert.equal(visibleText(none), 'metrics are flat.')

  const hallucinated = render('see [E-L-001]', ['E-L-001'], new Map([['E-L-001', 'hallucinated']]))
  assert.equal(chipCount(hallucinated), 0)
})

test('a bare ID still renders as a chip, and prose brackets are left alone', () => {
  const html = render('E-M-001 rose (sharply) [twice]', ['E-M-001'])
  assert.equal(chipCount(html), 1)
  assert.equal(visibleText(html), '# rose (sharply) [twice]')
})

test('as="span" renders inline for list items', () => {
  const html = renderToStaticMarkup(
    createElement(chips.MechanismText, {
      text: 'gap',
      as: 'span',
      validEvidenceIds: new Set(),
      onSelectEvidence: () => {},
    }),
  )
  assert.ok(html.startsWith('<span'))
})
