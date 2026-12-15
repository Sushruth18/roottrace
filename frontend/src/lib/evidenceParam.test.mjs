// Run from frontend/: node --test "src/**/*.test.mjs"
// The ?ev= link: which evidence item the drawer opens on (DESIGN.md, Evidence drawer).
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'

import { ssrTestServer } from '../components/incident/ssrTestServer.mjs'

let server
let param

before(async () => {
  server = await ssrTestServer()
  param = await server.ssrLoadModule('/src/lib/evidenceParam.ts')
})
after(() => server.close())

test('reads a well-formed evidence ID', () => {
  assert.equal(param.readEvidenceParam(new URLSearchParams('tab=signals&ev=E-C-001')), 'E-C-001')
  assert.equal(param.readEvidenceParam(new URLSearchParams('')), null)
})

test('anything that is not an evidence ID is ignored, since it goes into an API path', () => {
  for (const bad of ['', 'E-C-1', 'e-c-001', 'E-C-001/../x', 'E-C-001 ', '../../etc', 'E-CC-001', 'E-C-0011']) {
    assert.equal(param.readEvidenceParam(new URLSearchParams({ ev: bad })), null, JSON.stringify(bad))
  }
})

test('setting the ID keeps the other parameters; clearing removes only ev', () => {
  const set = param.withEvidenceParam(new URLSearchParams('tab=signals'), 'E-T-002')
  assert.equal(set.get('tab'), 'signals')
  assert.equal(set.get('ev'), 'E-T-002')
  const cleared = param.withEvidenceParam(set, null)
  assert.equal(cleared.get('tab'), 'signals')
  assert.equal(cleared.has('ev'), false)
})

test('it does not change the URLSearchParams it is given', () => {
  const before = new URLSearchParams('tab=signals')
  param.withEvidenceParam(before, 'E-T-002')
  assert.equal(before.has('ev'), false)
})
