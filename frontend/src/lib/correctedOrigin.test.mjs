// Run from frontend/: node --test "src/**/*.test.mjs"
// After a person corrects the answer, the map marks their service as the origin, not the model's.
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'

import { ssrTestServer } from '../components/incident/ssrTestServer.mjs'

let server
let origin

before(async () => {
  server = await ssrTestServer()
  origin = await server.ssrLoadModule('/src/lib/correctedOrigin.ts')
})
after(() => server.close())

const topology = {
  nodes: [
    { service: 'gateway', anomaly: 'critical', role: 'symptom' },
    { service: 'order', anomaly: 'critical', role: 'symptom' },
    { service: 'payment', anomaly: 'critical', role: 'origin' },
    { service: 'auth', anomaly: 'none', role: 'healthy' },
  ],
  edges: [{ from: 'order', to: 'payment', error_rate: null, p95: null }],
}
const corrected = (fields) => ({
  status: 'human_corrected',
  suspected_service: 'payment',
  corrected_service: 'order',
  ...fields,
})
const role = (result, service) => result.topology.nodes.find((n) => n.service === service)?.role

test('an uncorrected answer leaves the map as the backend drew it', () => {
  for (const answer of [undefined, { status: 'proposed', suspected_service: 'payment' }, { status: 'human_confirmed', suspected_service: 'payment' }]) {
    const result = origin.correctOrigin(topology, answer)
    assert.equal(result.topology, topology)
    assert.equal(result.originLabel, 'Likely origin')
  }
})

test('the corrected service becomes the origin; the model\'s original is a plain alerting node', () => {
  const result = origin.correctOrigin(topology, corrected())
  assert.equal(result.originLabel, 'Corrected origin')
  assert.equal(role(result, 'order'), 'origin')
  assert.equal(role(result, 'payment'), 'symptom')
  assert.equal(result.topology.nodes.find((n) => n.service === 'payment').anomaly, 'critical')
  assert.equal(role(result, 'auth'), 'healthy')
  assert.deepEqual(result.topology.edges, topology.edges)
})

test('a healthy service named by a person is still drawn as the origin', () => {
  const result = origin.correctOrigin(topology, corrected({ corrected_service: 'auth' }))
  assert.equal(role(result, 'auth'), 'origin')
  assert.equal(result.topology.nodes.filter((n) => n.role === 'origin').length, 1)
})

test('a service the topology does not list is added as the origin', () => {
  const result = origin.correctOrigin(topology, corrected({ corrected_service: 'inventory' }))
  assert.equal(role(result, 'inventory'), 'origin')
  assert.equal(result.topology.nodes.length, topology.nodes.length + 1)
})

test('a correction of the category alone does not move the origin', () => {
  for (const fields of [{ corrected_service: null }, { corrected_service: undefined }, { corrected_service: 'payment' }]) {
    const result = origin.correctOrigin(topology, corrected(fields))
    assert.equal(result.topology, topology)
    assert.equal(result.originLabel, 'Likely origin')
  }
})

test('it does not change the topology it is given', () => {
  const copy = JSON.stringify(topology)
  origin.correctOrigin(topology, corrected())
  assert.equal(JSON.stringify(topology), copy)
})
