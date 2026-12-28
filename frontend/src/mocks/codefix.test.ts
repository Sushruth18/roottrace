import { expect, it } from 'vitest'
import { sampleFix, mockFix, mockWrite } from './codefix'
it('keeps independent drafts and checks the reviewed hash', () => {
  mockWrite('a', 'draft')
  expect(mockFix('b')).toBeNull()
  expect(mockFix('a')).toEqual(sampleFix)
  expect(sampleFix.before).not.toEqual(sampleFix.after)
  expect(() => mockWrite('a', 'approve', { typed_target: 'inventory', draft_hash: 'stale' })).toThrow()
})

it('reserves inventory data and actions for the dedicated investigation', async () => {
  const { getCode, writeCodeFix, getIncident } = await import('@/lib/api')
  const demo = await getIncident('INC-9001')
  const id = demo.latest_investigation!.id
  expect((await getCode(id)).service).toBe('inventory')
  for (const other of ['INC-0001', 'INC-0018']) {
    const incident = await getIncident(other)
    const key = incident.latest_investigation?.id ?? 'unrelated'
    expect((await getCode(key)).status).toBe('unavailable')
    await expect(writeCodeFix(key, 'draft')).rejects.toThrow()
  }
})
