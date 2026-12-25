// Run from frontend/: node --test "src/**/*.test.mjs"
// The Diagnosis tab, rendered on the S7 mock.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { after, before, test } from 'node:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from './ssrTestServer.mjs'

let server
let board
let mocks

before(async () => {
  server = await ssrTestServer()
  board = await server.ssrLoadModule('/src/components/incident/DiagnosisTab.tsx')
  mocks = await server.ssrLoadModule('/src/mocks/s7.ts')
  // The map's code is a lazy chunk: one render starts loading it, then every render below draws it.
  render()
  await server.ssrLoadModule('/src/components/incident/ServiceMap.tsx')
  await new Promise((resolve) => setTimeout(resolve, 0))
})
after(() => server.close())

function render({ incident, investigation, topology, evidence, actions, ...props } = {}) {
  const client = new QueryClient()
  client.setQueryData(['topology', mocks.s7IncidentId], topology ?? mocks.s7Topology)
  if (actions) client.setQueryData(['actions', mocks.s7IncidentId], actions)
  if (evidence) {
    client.setQueryData(['evidence', mocks.s7Investigation.id, 'list', 'all', 'all'], evidence)
  }
  return renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client },
      createElement(board.DiagnosisTab, {
        incident: { ...mocks.s7IncidentSummary, ...incident },
        investigation:
          investigation === null ? null : { ...mocks.s7Investigation, ...investigation },
        selectedService: null,
        onSelectService: () => {},
        onClearServiceFilter: () => {},
        onSelectEvidence: () => {},
        onOpenActions: () => {},
        ...props,
      }),
    ),
  ).replaceAll('<!-- -->', '')
}

const text = (html) => html.replace(/<[^>]+>/g, '').replaceAll('&#x27;', "'")

/** The hypotheses with rank 1 replaced by the given fields. */
const lead = (fields) => ({
  hypotheses: mocks.s7Investigation.hypotheses.map((h) =>
    h.rank === 1 ? { ...h, ...fields } : h,
  ),
})

const allAvailable = (coverage) =>
  Object.fromEntries(
    Object.entries(coverage).map(([service, signals]) => [
      service,
      Object.fromEntries(Object.keys(signals).map((signal) => [signal, 'available'])),
    ]),
  )

/** The markup of the rank-1 answer. */
const answer = (html) => html.slice(html.indexOf('aria-label="Hypothesis 1"')).split('</article>')[0]

/** The markup of the section with this h2. */
const under = (html, title) => {
  const part = html.split('<section').find((s) => s.match(/<h2[^>]*>([^<]*)<\/h2>/)?.[1].replaceAll('&#x27;', "'") === title)
  assert.ok(part, `no section "${title}"`)
  return part.split('</section>')[0]
}

const button = (html, label) => {
  const match = [...html.matchAll(/<button([^>]*)>([\s\S]*?)<\/button>/g)].find(
    ([, , inner]) => text(inner) === label,
  )
  return match && { disabled: / disabled=""/.test(match[1]) }
}

test('the parts come in the order of the page', () => {
  const html = render()
  const order = [
    'aria-label="Hypothesis 1"',
    'role="img" aria-label="From the shop front down: ',
    '>4 alerts</b>',
    '>The proof</h2>',
    '>What we don&#x27;t know</h2>',
    '>Suggested fix</h2>',
    'aria-label="All the evidence"',
    '>More detail</h2>',
    'aria-label="Other possible causes"',
    'aria-label="Service map"',
    'aria-label="Considered changes"',
    'aria-label="Investigation summary"',
    'aria-label="Gemini call log"',
  ]
  const at = order.map((label) => html.indexOf(label))
  assert.ok(!at.includes(-1), `missing: ${order[at.indexOf(-1)]}`)
  assert.deepEqual(at, [...at].sort((a, b) => a - b))
})

test('under the picture is what was grouped and which services stayed quiet', () => {
  const html = text(render())
  assert.ok(html.includes('4 alerts from gateway, order and payment were grouped into INC-0001.'))
  assert.ok(html.includes('Auth, catalog, inventory and postgres stayed quiet.'))

  const one = text(render({ incident: { alert_count: 1, services: ['order'] } }))
  assert.ok(one.includes('1 alert from order was grouped into INC-0001.'))
})

test('the answer has a trust line; its evidence on both sides and what we do not know follow', () => {
  const html = render()
  assert.ok(answer(html).includes(`data-trust="${mocks.s7Investigation.hypotheses[0].status}"`))
  assert.ok(text(answer(html)).includes('Rank 1 of 2'))
  const proof = text(under(html, 'The proof'))
  assert.match(proof, /E-T-002TraceAgainst/)
  assert.ok(proof.includes('Verified share'))
  const unknowns = text(under(html, "What we don't know"))
  assert.ok(unknowns.includes(mocks.s7Investigation.uncertainty))
  assert.ok(unknowns.includes('Coverage: '))
})

const picture = (props) => render(props).match(/role="img" aria-label="([^"]*)"[^>]*>/)
const starred = (html) => html.includes('data-ground-star')

test('the ground picture: a layer per service, the likely origin at the bottom, and the same in words', () => {
  const html = render()
  assert.deepEqual([...html.matchAll(/data-layer="(\w+)"/g)].map((m) => m[1]), ['gateway', 'order', 'payment'])
  assert.ok(starred(html))
  assert.equal(
    picture()[1],
    'From the shop front down: gateway, alerting; order, alerting; payment, likely origin. One crack runs down to payment.',
  )
})

test('the ground picture: an origin with no alert, and more than four services', () => {
  assert.ok(picture({ incident: { services: ['order', 'gateway'] } })[1].includes('payment, likely origin, no alert.'))
  const html = render({
    incident: { services: ['payment', 'inventory', 'order', 'catalog', 'auth', 'gateway'], alert_count: 6 },
  })
  assert.equal([...html.matchAll(/data-layer=/g)].length, 4)
  assert.ok(text(html).includes('and 2 more'))
})

test('the ground picture: corrected, rejected and unsupported answers', () => {
  const corrected = render({ investigation: lead(CORRECTION) })
  assert.match(corrected, /data-layer="order" data-origin="true"/)
  assert.ok(text(corrected).includes('Corrected origin'))
  for (const status of ['human_rejected', 'unsupported']) {
    const html = render({ investigation: lead({ status }) })
    assert.ok(!starred(html), `${status}: no star`)
    assert.doesNotMatch(html, /data-origin/)
    assert.match(html, /role="img" aria-label="[^"]*No likely origin\."/)
    assert.doesNotMatch(mapOf(html), /data-look="origin"/, `${status}: the service map says the same`)
  }
})

test('the ground picture: a verified action on the origin closes the crack', () => {
  const action = {
    ...mocks.s7ProposedAction,
    status: 'verified',
    verified_at: '2026-11-30T10:30:00Z',
    verification: { outcome: 'verified' },
  }
  const html = render({ actions: [action] })
  assert.match(html, /role="img"[^>]*data-healed="true"/)
  assert.match(html, /aria-label="[^"]*The crack down to payment is closed\."/)
  assert.ok(text(html).includes('The crack is closed: the fix on payment ran and passed its checks.'))
  assert.doesNotMatch(render({ actions: [{ ...action, status: 'executed' }] }), /data-healed/)
})

test('the suggested fix has a plain title for the four known actions, and today\'s wording for any other', () => {
  const first = mocks.s7ProposedAction
  const titles = {
    rollback_deployment: 'Suggested fix: roll back payment',
    restart_deployment: 'Suggested fix: restart payment',
    scale_deployment: 'Suggested fix: scale payment',
    revert_configmap: 'Suggested fix: revert the config of payment',
  }
  for (const [action_id, title] of Object.entries(titles)) {
    assert.ok(render({ actions: [{ ...first, action_id }] }).includes(`>${title}</h2>`), title)
  }
  const other = render({ actions: [{ ...first, action_id: 'drain_node' }] })
  assert.ok(other.includes('>Suggested fix</h2>'))
  assert.ok(other.includes('>Drain node on payment</h3>'))

  const two = render({ actions: [first, { ...first, id: 'ACT-9', action_id: 'restart_deployment' }] })
  assert.ok(two.includes('>Suggested fixes</h2>'))
  assert.ok(two.includes('>Roll back payment</h3>') && two.includes('>Restart payment</h3>'))
  assert.ok(text(render({ actions: [] })).includes('No remediation action has been proposed for this incident yet.'))
  assert.ok(text(render()).includes('Loading actions…'))
})

test('"Nothing changes until a person approves it." only while nobody has', () => {
  const says = (status) =>
    text(render({ actions: [{ ...mocks.s7ProposedAction, status }] })).includes('Nothing changes until a person approves it.')
  for (const status of ['proposed', 'dry_run_done']) assert.ok(says(status), status)
  for (const status of ['approved', 'executing', 'executed', 'verified', 'verification_failed', 'blocked', 'cancelled', 'failed']) {
    assert.ok(!says(status), status)
  }
})

test('an item that both supports and contradicts the answer says so in the table', () => {
  const cite = { evidence_id: 'E-L-001', claim: 'a claim', verification: 'verified' }
  const html = render({
    investigation: lead({
      mechanism: 'seen in [E-L-001].',
      supporting_evidence: [cite],
      contradicting_evidence: [{ ...cite, verification: 'contradicted' }],
    }),
    evidence: [
      {
        id: 'E-L-001',
        investigation_id: mocks.s7Investigation.id,
        type: 'log',
        service: 'payment',
        ts_start: null,
        ts_end: null,
        summary: { text: 'a log cluster' },
        query: '',
        source_url: null,
      },
    ],
  })
  const table = html.slice(html.indexOf('aria-label="All the evidence"'))
  assert.ok(text(table.split('</section>')[0]).includes('Supports, against'))
  // Nor may the paragraph mark it as verified support.
  assert.match(answer(html), /aria-label="E-L-001, contradicts"/)
})

test('a considered change is a plain reference: no check, no green, no verification wording', () => {
  const html = render()
  const changes = html.slice(html.indexOf('aria-label="Considered changes"')).split('</section>')[0]
  assert.match(changes, /<button[^>]*aria-label="E-C-001"/)
  assert.ok(changes.includes('lucide-git-commit-horizontal'), 'a change icon')
  assert.match(changes, /<svg[^>]*lucide-git-commit-horizontal[^>]*text-ink-muted|<svg[^>]*text-ink-muted[^>]*lucide-git-commit-horizontal/)
  assert.doesNotMatch(changes, /healthy|lucide-check|lucide-triangle-alert/)
  assert.doesNotMatch(changes, /verified|not listed as supporting/i)
  assert.match(changes, /border-line-strong/)
  // The same holds for the IDs inside the reason text.
  assert.ok(!changes.includes('border-dashed'), 'no "unlisted" dashed chip')
})

test('the coverage table starts closed behind a one-line summary; the unknowns stay in view', () => {
  const html = under(render(), "What we don't know")
  const details = html.match(/<details[^>]*>(?:(?!<\/details>)[\s\S])*Coverage:[\s\S]*?<\/details>/)[0]
  assert.doesNotMatch(details.match(/<details[^>]*>/)[0], /\sopen/, 'closed by default')
  assert.match(text(details.match(/<summary[\s\S]*?<\/summary>/)[0]), /^Coverage: \d+ gaps?$/)
  assert.ok(details.includes('<table'), 'the table is still there to open')
  // What we don't know stays visible: it is not inside the disclosure.
  const open = html.replace(details, '')
  for (const heading of ['Key uncertainty', 'Data gaps (', 'Missing evidence (']) {
    assert.ok(text(open).includes(heading), heading)
  }

  const none = under(
    render({ investigation: { coverage: allAvailable(mocks.s7Investigation.coverage) } }),
    "What we don't know",
  )
  assert.match(text(none.match(/<summary[\s\S]*?Coverage:[\s\S]*?<\/summary>/)[0]), /Coverage: all signals available/)
})

const evidenceRows = (count) =>
  Array.from({ length: count }, (_, i) => ({
    id: `E-L-${String(i + 1).padStart(3, '0')}`,
    investigation_id: mocks.s7Investigation.id,
    type: 'log',
    service: 'payment',
    ts_start: null,
    ts_end: null,
    summary: { text: `log cluster ${i + 1}` },
    query: '',
    source_url: null,
  }))

/** The evidence table's markup, and how many data rows it has. */
function evidenceTile(props) {
  const html = render(props)
  const tile = html.slice(html.indexOf('aria-label="All the evidence"')).split('</section>')[0]
  const body = tile.match(/<tbody[\s\S]*<\/tbody>/)?.[0] ?? ''
  return { tile, rows: [...body.matchAll(/<tr[ >]/g)].length }
}

test('a long evidence table shows 12 rows and a button for the rest', () => {
  const { tile, rows } = evidenceTile({ evidence: evidenceRows(48) })
  assert.equal(rows, 12)
  assert.ok(text(tile).includes('Showing 12 of 48'))
  const toggle = tile.match(/<button([^>]*)>Show all 48 rows<\/button>/)
  assert.ok(toggle, 'a "Show all 48 rows" button')
  // The label says what it will do and changes with the state, so aria-expanded would say it twice.
  assert.doesNotMatch(toggle[1], /\saria-expanded=/)
  const table = tile.match(/<table[^>]*id="([^"]+)"/)
  assert.ok(table, 'the table has an id')
  assert.ok(toggle[1].includes(`aria-controls="${table[1]}"`), 'the button names the table it opens')
})

test('twelve rows or fewer have no button', () => {
  const { tile, rows } = evidenceTile({ evidence: evidenceRows(12) })
  assert.equal(rows, 12)
  assert.ok(!text(tile).includes('Show all'))
  assert.doesNotMatch(tile.replace(/<tbody[\s\S]*<\/tbody>/, ''), /aria-expanded=/)
  assert.doesNotMatch(tile, /aria-expanded="true"/)
})

test('an open item that is hidden opens the list; a visible one leaves it closed', () => {
  const hidden = evidenceTile({ evidence: evidenceRows(48), selectedEvidenceId: 'E-L-040' })
  assert.equal(hidden.rows, 48)
  assert.ok(text(hidden.tile).includes('Show first 12 rows'))
  assert.doesNotMatch(hidden.tile.match(/<button([^>]*)>Show first 12 rows<\/button>/)[1], /\saria-expanded=/)

  const visible = evidenceTile({ evidence: evidenceRows(48), selectedEvidenceId: 'E-L-003' })
  assert.equal(visible.rows, 12)
  assert.ok(text(visible.tile).includes('Show all 48 rows'))

  const unknown = evidenceTile({ evidence: evidenceRows(48), selectedEvidenceId: 'E-L-099' })
  assert.equal(unknown.rows, 12, 'an ID that is in no row changes nothing')
})

test('a corrected answer shows the correction and strikes through the original', () => {
  const html = answer(
    render({
      investigation: lead({
        status: 'human_corrected',
        corrected_service: 'order',
        corrected_category: 'config_error',
        allowed_verdicts: [],
      }),
    }),
  )
  assert.match(html, /<h2[^>]*>order<\/h2>/)
  assert.match(html, /<s [^>]*><span class="sr-only">[^<]*<\/span>payment<\/s>/)
  assert.ok(text(html).includes('Config error'))
  assert.ok(text(html).includes('Human-corrected'))
  assert.ok(html.includes('data-trust="human_corrected"'))
})

const mapOf = (html) => html.slice(html.indexOf('aria-label="Service map"')).split('</section>')[0]
const look = (map, service) =>
  map.match(new RegExp(`data-look="(\\w+)"[^>]*aria-label="Filter by ${service}"`))?.[1]
const CORRECTION = {
  status: 'human_corrected',
  corrected_service: 'order',
  corrected_category: 'config_error',
  allowed_verdicts: [],
}

test('the map marks a person\'s corrected service as the origin, and says so', () => {
  const before = mapOf(render())
  assert.equal(look(before, 'payment'), 'origin')
  assert.ok(text(before).includes('Likely origin'))
  assert.ok(!text(before).includes('Corrected origin'))

  const map = mapOf(render({ investigation: lead(CORRECTION) }))
  assert.equal(look(map, 'order'), 'origin')
  assert.equal(look(map, 'payment'), 'alerting', 'the model\'s service is a plain alerting node')
  assert.ok(text(map).includes('Corrected origin'))
  assert.ok(!text(map).includes('Likely origin'))
  assert.ok(map.includes('order is the corrected origin.'), 'the map\'s accessible name')
  assert.ok(text(map).includes('order: corrected origin'))
  assert.equal([...map.matchAll(/data-look="origin"/g)].length, 1)

  // Only the category changed: the origin stays where the model put it.
  const category = mapOf(render({ investigation: lead({ ...CORRECTION, corrected_service: null }) }))
  assert.equal(look(category, 'payment'), 'origin')
  assert.ok(text(category).includes('Likely origin'))
})

test('the summary says it was written before a correction', () => {
  const NOTE = "Model's original summary, written before the correction"
  assert.ok(!text(render()).includes(NOTE))
  assert.ok(text(render({ investigation: lead(CORRECTION) })).includes(NOTE))
  // Rank 2 being corrected does not make the summary stale; rank 1 is what it describes.
  const second = mocks.s7Investigation.hypotheses.map((h) => (h.rank === 2 ? { ...h, ...CORRECTION } : h))
  assert.ok(!text(render({ investigation: { hypotheses: second } })).includes(NOTE))
})

test('the review block is ordinary content at the end of the answer, sticky at no width', () => {
  const html = render({ investigation: lead({ allowed_verdicts: undefined }) })
  const tile = answer(html)
  // No position utility pins anything in the board, bare or behind a breakpoint.
  assert.doesNotMatch(html, /class="[^"]*(^|[ "\]:])(sticky|fixed)( |")/)
  assert.doesNotMatch(tile, /bottom-0/)
  assert.ok(text(tile).includes('Confirm hypothesis 1'))
  assert.match(tile, /data-review-block/)
  // It rests at the tile's bottom, and nothing else in the tile comes after it.
  const block = tile.match(/<div data-review-block[^>]*class="([^"]*)"|<div class="([^"]*)"[^>]*data-review-block/)
  assert.match((block?.[1] ?? block?.[2]) ?? '', /(^| )mt-auto( |$)/)
  assert.ok(tile.indexOf('data-review-block') > tile.indexOf('Rank 1 of 2'))
})

test('the "Review" button is in the Rank row only while review controls exist', () => {
  const open = answer(render({ investigation: lead({ allowed_verdicts: undefined }) }))
  assert.match(open, /Rank 1 of 2[\s\S]*?<button[^>]*>Review<\/button>/)
  const locked = answer(render({ investigation: lead({ allowed_verdicts: [] }) }))
  assert.ok(!/>Review<\/button>/.test(locked))
  assert.ok(!locked.includes('data-review-block'))
})

test('no stylesheet rule or variable remains for a pinned review bar', () => {
  const css = readFileSync(new URL('../../index.css', import.meta.url), 'utf8')
  assert.doesNotMatch(css, /--rt-review-bar-h|scroll-padding-bottom/)
})

test('review buttons follow allowed_verdicts', () => {
  const open = answer(render({ investigation: lead({ allowed_verdicts: undefined }) }))
  for (const label of ['Confirm hypothesis 1', 'Correct hypothesis 1', 'Reject']) {
    assert.deepEqual(button(open, label), { disabled: false }, label)
  }
  assert.ok(text(open).includes('Note (optional)'))
  assert.ok(!text(open).includes('Note (required)'), 'no form until Correct or Reject')

  const confirmOnly = answer(render({ investigation: lead({ allowed_verdicts: ['confirm'] }) }))
  assert.deepEqual(button(confirmOnly, 'Correct hypothesis 1'), { disabled: true })
  assert.deepEqual(button(confirmOnly, 'Reject'), { disabled: true })

  const locked = answer(render({ investigation: lead({ allowed_verdicts: [] }) }))
  assert.ok(text(locked).includes('already reviewed or cannot be reviewed'))
  assert.equal(button(locked, 'Confirm hypothesis 1'), undefined)
})

test('filtering to a service without the answer keeps the map and offers a way back', () => {
  const html = render({ selectedService: 'catalog' })
  assert.ok(!html.includes('aria-label="Hypothesis 1"'))
  assert.ok(text(html).includes('The rank 1 answer is not about catalog.'))
  assert.ok(button(html, 'Show all hypotheses'))
  assert.ok(html.includes('aria-label="Service map"'))
  assert.ok(html.includes('aria-label="Other possible causes"'))
  assert.match(html, /aria-label="Filter by catalog" aria-pressed="true"/)
})

test('a running investigation holds the answer slot without claiming a finding', () => {
  const html = text(render({ investigation: { status: 'scoring', hypotheses: [] } }))
  assert.ok(html.includes('4 alerts, grouped into INC-0001. Looking for the cause.'))
  assert.ok(!html.includes('not yet one incident'))
  assert.ok(html.includes('Not ready'))
  assert.ok(html.includes('Nothing here is a finding yet.'))
  assert.ok(!html.includes('No hypotheses generated yet.'))
})

test('without an investigation the picture, the grouping sentence and the map still show', () => {
  const html = render({ investigation: null })
  assert.ok(text(html).includes('No investigation yet'))
  assert.match(html, /role="img" aria-label="[^"]*No likely origin\."/)
  assert.ok(text(html).includes('were grouped into INC-0001.'))
  assert.ok(html.includes('aria-label="Service map"'))
  // With no unknowns beside it, the suggested fix has the whole width (street.css: a second half makes two columns).
  assert.equal([...html.matchAll(/street-half /g)].length, 1)
})

test('every service is a focusable filter button, unknown ones included', () => {
  const topology = {
    nodes: [...mocks.s7Topology.nodes, { service: 'mailer', anomaly: 'none', role: 'healthy' }],
    edges: mocks.s7Topology.edges,
  }
  const html = render({ topology })
  for (const { service } of topology.nodes) {
    assert.match(
      html,
      new RegExp(`role="button" tabindex="0" aria-label="Filter by ${service}" aria-pressed="false"`),
    )
  }
  assert.ok(text(html).includes('payment: likely origin, critical alerts'))
  assert.ok(text(html).includes('Edge metrics'))
})
