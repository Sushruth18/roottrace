import { afterEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/lib/api'
import { sampleCode, sampleFix } from '@/mocks/codefix'
import type { CodeResponse } from '@/types/codefix'
import { compare, findPastCases } from './knowledge'

afterEach(() => vi.restoreAllMocks())

const edit = (change: (c: CodeResponse) => void) => {
  const copy = structuredClone(sampleCode)
  change(copy)
  return copy
}

describe('compare', () => {
  it('calls an identical failure the same', () => {
    expect(compare(sampleCode, structuredClone(sampleCode))).toBe('same')
  })
  it('only calls a different trigger or release similar', () => {
    expect(compare(sampleCode, edit((c) => { c.trigger!.field = 'other' }))).toBe('similar')
    expect(compare(sampleCode, edit((c) => { c.change!.new_commit = 'abc1234' }))).toBe('similar')
  })
  it('does not match other code, another exception or an unconfirmed line', () => {
    expect(compare(sampleCode, edit((c) => { c.location!.function = 'other' }))).toBeNull()
    expect(compare(sampleCode, edit((c) => { c.location!.error = 'KeyError: x' }))).toBeNull()
    expect(compare(sampleCode, edit((c) => { c.location!.line_confirmed = false }))).toBeNull()
    expect(compare(sampleCode, edit((c) => { c.service = 'order' }))).toBeNull()
  })
})

describe('findPastCases', () => {
  const stub = (status: string) => {
    vi.spyOn(api, 'listIncidents').mockResolvedValue(
      ['INC-0044', 'INC-0043', 'INC-0042'].map((id) => ({ id }) as never),
    )
    vi.spyOn(api, 'getIncident').mockImplementation(
      async (id) => ({ latest_investigation: { id: `run-${id}` } }) as never,
    )
    vi.spyOn(api, 'getCodeFix').mockResolvedValue({ ...sampleFix, status } as never)
    vi.spyOn(api, 'getCode').mockResolvedValue(sampleCode as never)
  }
  const now = { incidentId: 'INC-0043', investigationId: 'run-INC-0043', code: sampleCode }

  it('keeps only earlier incidents with a proven fix', async () => {
    stub('proven')
    const result = await findPastCases(now)
    expect(result.cases.map((c) => c.incidentId)).toEqual(['INC-0042'])
    expect(result.checked).toBe(1)
  })
  it('ignores a fix that was never proven', async () => {
    stub('drafted')
    expect((await findPastCases(now)).cases).toEqual([])
  })
  it('counts an incident it cannot read', async () => {
    stub('proven')
    vi.spyOn(api, 'getCodeFix').mockRejectedValue(new Error('down'))
    expect((await findPastCases(now)).unreadable).toBe(1)
  })
})
