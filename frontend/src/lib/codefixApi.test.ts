import { afterEach, expect, it, vi } from 'vitest'
import { getCode, getCodeFix } from './api'
vi.mock('./config', () => ({ USE_MOCKS: false, API_BASE_URL: '' }))
afterEach(() => vi.unstubAllGlobals())
it.each([404, 500])('preserves HTTP %s without samples', async (status) => {
  const fetch = vi.fn().mockImplementation(async () => new Response('missing', { status }))
  vi.stubGlobal('fetch', fetch)
  await expect(getCode('a/b')).rejects.toThrow()
  await expect(getCodeFix('a/b')).rejects.toThrow()
  expect(fetch.mock.calls.map((c) => c[0])).toEqual([
    '/api/investigations/a%2Fb/code',
    '/api/investigations/a%2Fb/code-fix',
  ])
})
it('does not replace a timeout with a sample', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('timeout')))
  await expect(getCodeFix('x')).rejects.toThrow('timeout')
})
it('cannot dispatch local confirmations to live handlers', async () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  const { writeCodeFix } = await import('./api')
  await expect(writeCodeFix('id', 'approve', { typed_target: 'example', draft_hash: 'sample' })).rejects.toThrow()
  expect(fetch).not.toHaveBeenCalled()
})

it.each([
  [404, 'not_found', 'no code fix for this investigation', true],
  [404, 'not_found', 'investigation not found', false],
  [404, 'unknown', 'no code fix for this investigation', false],
  [500, 'not_found', 'no code fix for this investigation', false],
] as const)('distinguishes fix absence from %s %s %s', async (status, code, message, absent) => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ error: { code, message } }, { status })),
  )
  if (absent) await expect(getCodeFix('run')).resolves.toBeNull()
  else await expect(getCodeFix('run')).rejects.toThrow(message)
  await expect(getCode('run')).rejects.toThrow(message)
})

it('generates with a single bodyless POST and returns the exact correction', async () => {
  const { writeCodeFix } = await import('./api')
  const fix = { status: 'refused', reason: 'Change is too broad' }
  const fetch = vi.fn().mockResolvedValue(Response.json(fix))
  vi.stubGlobal('fetch', fetch)
  expect(await writeCodeFix('a/b', 'draft')).toEqual(fix)
  expect(fetch).toHaveBeenCalledTimes(1)
  const [url, init] = fetch.mock.calls[0]
  expect(url).toBe('/api/investigations/a%2Fb/code-fix')
  expect(init.method).toBe('POST')
  expect(init.body).toBeUndefined()
})

it.each([[403,'forbidden'],[404,'not_found'],[409,'cannot_draft'],[409,'fix_locked'],
  [503,'gemini_unavailable'],[503,'service_unavailable']])('preserves %s %s on generation', async (status, code) => {
  const { writeCodeFix } = await import('./api')
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ error: { code, message: 'Server explanation' } }, { status: Number(status) })))
  await expect(writeCodeFix('real','draft')).rejects.toMatchObject({ status, code, message: 'Server explanation' })
})
