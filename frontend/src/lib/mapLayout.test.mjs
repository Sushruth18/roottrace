// Run from frontend/: node --test "src/**/*.test.mjs"
// Service map layout: computed from the topology, layered by call depth from the entry service.
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'

import { ssrTestServer } from '../components/incident/ssrTestServer.mjs'

let server
let layoutServiceMap
let fitLabel

before(async () => {
  server = await ssrTestServer()
  ;({ layoutServiceMap, fitLabel } = await server.ssrLoadModule('/src/lib/mapLayout.ts'))
})
after(() => server.close())

// backend/app/telemetry/topology.yaml
const SERVICES = ['gateway', 'auth', 'catalog', 'order', 'payment', 'inventory', 'postgres']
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

/** Layer index to the names in it, top to bottom. */
function layers(layout) {
  const out = []
  for (const node of [...layout.nodes].sort((a, b) => a.layer - b.layer || a.y - b.y)) {
    ;(out[node.layer] ??= []).push(node.service)
  }
  return out
}

function assertNoOverlap(layout) {
  for (const a of layout.nodes) {
    for (const b of layout.nodes) {
      if (a === b) continue
      const apart =
        a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y
      assert.ok(apart, `${a.service} overlaps ${b.service}`)
    }
  }
}

/** An edge that skips layers runs along its lane past them; the lane must miss every box there. */
function assertLanesClear(layout) {
  const byName = new Map(layout.nodes.map((n) => [n.service, n]))
  for (const edge of layout.edges) {
    const from = byName.get(edge.from)
    const to = byName.get(edge.to)
    if (to.layer - from.layer < 2) continue
    assert.equal(typeof edge.lane, 'number', `${edge.from} to ${edge.to} has no lane`)
    for (const node of layout.nodes) {
      if (node.layer <= from.layer || node.layer >= to.layer) continue
      assert.ok(
        edge.lane < node.y || edge.lane > node.y + node.height,
        `${edge.from} to ${edge.to} runs through ${node.service}`,
      )
    }
  }
}

test('services are layered by their longest call depth from the entry service', () => {
  assert.deepEqual(layers(layoutServiceMap(SERVICES, EDGES)), [
    ['gateway'],
    ['auth', 'catalog', 'order'],
    ['inventory', 'payment'],
    ['postgres'],
  ])
})

test('layers run left to right and every edge is drawn', () => {
  const layout = layoutServiceMap(SERVICES, EDGES)
  const x = Object.fromEntries(layout.nodes.map((n) => [n.service, n.x]))
  assert.ok(x.gateway < x.order && x.order < x.payment && x.payment < x.postgres)
  assert.equal(layout.edges.length, EDGES.length)
  for (const edge of layout.edges) assert.match(edge.path, /^M[\d.-]/)
})

test('the order in the input does not change the picture', () => {
  assert.deepEqual(
    layoutServiceMap([...SERVICES].reverse(), [...EDGES].reverse()),
    layoutServiceMap(SERVICES, EDGES),
  )
})

test('boxes do not overlap, stay inside the view box and no edge runs through one', () => {
  const layout = layoutServiceMap(SERVICES, EDGES)
  assertNoOverlap(layout)
  assertLanesClear(layout)
  const { x, y, width, height } = layout.viewBox
  for (const node of layout.nodes) {
    assert.ok(node.x >= x && node.x + node.width <= x + width, node.service)
    assert.ok(node.y >= y && node.y + node.height <= y + height, node.service)
  }
})

test('unknown services are placed too, listed or only named by an edge', () => {
  const layout = layoutServiceMap(
    [...SERVICES, 'fraud-check', 'mailer'],
    [...EDGES, { from: 'payment', to: 'fraud-check' }, { from: 'order', to: 'ledger' }],
  )
  assert.equal(layout.nodes.length, SERVICES.length + 3)
  const layer = Object.fromEntries(layout.nodes.map((n) => [n.service, n.layer]))
  assert.equal(layer['fraud-check'], 3) // one call below payment
  assert.equal(layer.ledger, 2) // one call below order
  assert.equal(layer.mailer, 0) // calls nothing and is called by nothing
  assertNoOverlap(layout)
  assertLanesClear(layout)
})

test('a call cycle still places every service once', () => {
  const layout = layoutServiceMap(
    ['a', 'b', 'c'],
    [
      { from: 'a', to: 'b' },
      { from: 'b', to: 'c' },
      { from: 'c', to: 'a' },
    ],
  )
  assert.deepEqual(layers(layout), [['a'], ['b'], ['c']])
  assert.equal(layout.edges.length, 3)
})

test('a self call is not drawn and a repeated edge is drawn once', () => {
  const layout = layoutServiceMap(
    ['a', 'b'],
    [
      { from: 'a', to: 'a' },
      { from: 'a', to: 'b' },
      { from: 'a', to: 'b' },
    ],
  )
  assert.equal(layout.edges.length, 1)
})

test('boxes widen for long names up to a cap, and longer names are cut', () => {
  const short = layoutServiceMap(['gateway'], []).nodes[0].width
  const long = layoutServiceMap(['notification-service'], []).nodes[0].width
  const huge = layoutServiceMap(['x'.repeat(80)], []).nodes[0].width
  assert.ok(long > short)
  assert.ok(huge < 80 * 8)
  assert.equal(fitLabel('gateway', short), 'gateway')
  assert.equal(fitLabel('notification-service', long), 'notification-service')
  const cut = fitLabel('x'.repeat(80), huge)
  assert.ok(cut.endsWith('…') && cut.length < 25)
})

test('no services gives an empty layout', () => {
  const layout = layoutServiceMap([], [])
  assert.deepEqual(layout.nodes, [])
  assert.deepEqual(layout.edges, [])
})
