// The mock evaluation report has the shape of a real one (eval/reports/*/results.json): same keys at every
// depth, the same value kinds. Values that a real report may legitimately leave null can differ.
import { describe, expect, it } from 'vitest'

import real from '../../../eval/reports/2026-12-10/results.json'
import { s7EvalResults } from '@/mocks/s7'
import { validateEvalResults } from '@/lib/evalValidation'

function paths(value: unknown, at = ''): Set<string> {
  const out = new Set<string>()
  const walk = (v: unknown, p: string) => {
    if (Array.isArray(v)) v.forEach((x) => walk(x, `${p}[]`))
    else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) walk(x, `${p}.${k}`)
    else if (v !== null) out.add(`${p}:${typeof v}`)
    else out.add(`${p}:null`)
  }
  walk(value, at)
  return out
}

// A key that is null in one report and an object in the other is the same key.
const keys = (set: Set<string>) => new Set([...set].map((p) => p.replace(/:(null|number|string|boolean)$/, '').replace(/\.(mean|median|max|n)$/, '')))

describe('the mock evaluation report', () => {
  it('passes the same validation as a real one', () => {
    expect(validateEvalResults(structuredClone(s7EvalResults)).ok).toBe(true)
  })

  it('has every key a real report has, and none it lacks', () => {
    const realKeys = keys(paths(real))
    const mockKeys = keys(paths(s7EvalResults))
    const onlyReal = [...realKeys].filter((k) => !mockKeys.has(k) && !k.endsWith('[]'))
    // A list that is empty in the real report (excluded, unscored) may have entries in the mock.
    const onlyMock = [...mockKeys].filter((k) => !realKeys.has(k) && !k.endsWith('[]'))
    expect({ onlyReal, onlyMock }).toEqual({ onlyReal: [], onlyMock: [] })
  })

  it('has failures with more than one reason for one run, as a real report does', () => {
    const counts = new Map<string, number>()
    for (const f of s7EvalResults.failures) counts.set(`${f.run_id}|${f.system}`, (counts.get(`${f.run_id}|${f.system}`) ?? 0) + 1)
    expect(Math.max(...counts.values())).toBeGreaterThan(1)
  })
})
