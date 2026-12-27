// Writes src/mocks/challenge.gen.json: what the backend's own rules say about the mock incident's evidence, for
// every suspect. Run it again when the rules (backend/app/challenge) or the mock evidence (src/mocks/s7.ts) change:
//   node scripts/gen-challenge-mock.mjs
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { ssrTestServer } from '../src/components/incident/ssrTestServer.mjs'

const root = fileURLToPath(new URL('..', import.meta.url))
const backend = path.join(root, '../backend')
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'challenge-mock-'))

function ask(name, input) {
  const from = path.join(work, `${name}.in.json`)
  const to = path.join(work, `${name}.out.json`)
  fs.writeFileSync(from, JSON.stringify(input))
  execFileSync('uv', ['run', 'python', '-m', 'app.challenge.mock_export', from, to], { cwd: backend, stdio: 'inherit' })
  return JSON.parse(fs.readFileSync(to, 'utf8'))
}

// The picker does not offer `unknown`.
const mapped = (results, pick) =>
  Object.fromEntries(
    Object.entries(results)
      .filter(([key]) => !key.endsWith('/unknown'))
      .map(([key, out]) => [key, pick(out)]),
  )

const server = await ssrTestServer()
try {
  const { s7Investigation: inv, s7EvidenceItems: items } = await server.ssrLoadModule('/src/mocks/s7.ts')
  const answerOf = (h, category) => ({
    hypothesis_id: h.id,
    service: h.suspected_service,
    category,
    status: h.status,
  })
  const lead = inv.hypotheses.find((h) => h.rank === 1)
  const stored = { investigation_id: inv.id, coverage: inv.coverage, data_gaps: inv.data_gaps, items }
  const bare = { investigation_id: inv.id, coverage: {}, data_gaps: [], items: [] }

  const set = (name, input, answer) => {
    const withAnswer = ask(name, { ...input, answer })
    const alone = ask(`${name}-alone`, { ...input, answer: null })
    return {
      answer: Object.values(withAnswer)[0].answer,
      challengers: mapped(alone, (out) => out.challenger),
      compared: mapped(withAnswer, (out) => out.comparison),
      alone: mapped(alone, (out) => out.comparison),
    }
  }
  const out = {
    // The mock incident, and the same evidence without an answer (a degraded run).
    stored: set('stored', stored, answerOf(lead, lead.fault_category)),
    // An incident made from a manual alert: no evidence, and an answer that names no cause.
    bare: set('bare', bare, answerOf(lead, 'unknown')),
  }
  fs.writeFileSync(path.join(root, 'src/mocks/challenge.gen.json'), `${JSON.stringify(out, null, 1)}\n`)
} finally {
  await server.close()
  fs.rmSync(work, { recursive: true, force: true })
}
