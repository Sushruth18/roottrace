import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { sampleCode, sampleFix } from '@/mocks/codefix'
import { CodeFixTab } from './CodeFixTab'

vi.mock('@/lib/config', () => ({ USE_MOCKS: false, API_BASE_URL: '' }))
afterEach(() => vi.unstubAllGlobals())
const absence = () =>
  Response.json(
    { error: { code: 'not_found', message: 'no code fix for this investigation' } },
    { status: 404 },
  )
function workspace(lookup: (url: string) => Response, generate = vi.fn()) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return generate(url)
      if (url.endsWith('/code')) return Response.json({ ...sampleCode, trigger: null })
      return lookup(url)
    }),
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (id: string) => (
    <QueryClientProvider client={client}>
      <CodeFixTab investigationId={id} evidence={[]} onSelectEvidence={vi.fn()} />
    </QueryClientProvider>
  )
  const result = render(view('first'))
  return (id: string) => result.rerender(view(id))
}

it('preserves a correction arriving before dispatch', async () => {
  let saved = false
  const post = vi.fn()
  workspace(() => (saved ? Response.json(sampleFix) : absence()), post)
  const draft = await screen.findByRole('button', { name: 'Draft a fix' })
  saved = true
  fireEvent.click(draft)
  await screen.findByText(sampleFix.explanation)
  expect(post).not.toHaveBeenCalled()
})
it('retains the returned correction after remount and a failed refresh', async () => {
  let finish!: (res: Response) => void
  let failed = false
  const post = vi.fn(
    () =>
      new Promise<Response>((done) => {
        finish = done
      }),
  )
  const switchTo = workspace(() => (failed ? new Response('', { status: 500 }) : absence()), post)
  const button = await screen.findByRole('button', { name: 'Draft a fix' })
  fireEvent.click(button)
  fireEvent.click(button)
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
  switchTo('other')
  await screen.findByRole('button', { name: 'Draft a fix' })
  switchTo('first')
  failed = true
  await act(async () => finish(Response.json(sampleFix)))
  await screen.findByText(sampleFix.explanation)
  expect(post).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('button', { name: 'Draft a fix' })).toBeNull()
})
it('blocks an uncertain write across navigation until a status refresh', async () => {
  const post = vi.fn().mockRejectedValue(Error('Connection lost'))
  const switchTo = workspace(absence, post)
  fireEvent.click(await screen.findByRole('button', { name: 'Draft a fix' }))
  await screen.findByText(/Connection lost/)
  switchTo('other')
  switchTo('first')
  const refresh = await screen.findByRole('button', { name: 'Refresh status' })
  expect(screen.getByRole('button', { name: 'Draft a fix' }).matches(':disabled')).toBe(true)
  fireEvent.click(refresh)
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Draft a fix' }).matches(':disabled')).toBe(false),
  )
  expect(post).toHaveBeenCalledTimes(1)
})
it.each(['waiting', 'passed', 'failed'])(
  'reads a saved GitHub PR with CI %s and waits for deployment',
  async (checks) => {
    const post = vi.fn()
    workspace(
      () =>
        Response.json({
          ...sampleFix,
          status: 'proven',
          branch: 'review/one',
          pull_request: { url: 'https://github.com/team/shop/pull/1', checks, merged: true },
        }),
      post,
    )
    await screen.findByText('CI checks: ' + checks)
    expect(screen.getByText('Merged')).toBeTruthy()
    expect(screen.getByRole('link', { name: /GitHub/ }).getAttribute('rel')).toContain('noopener')
    expect(screen.getByText(/Waiting for confirmation that the corrected code has been deployed/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Open pull request' })).toBeNull()
    expect(post).not.toHaveBeenCalled()
  },
)
it('shows stored refusal reasons and failed checks after an explicit request', async () => {
  const refused = {
    ...sampleFix,
    status: 'refused',
    reason: 'Too many changed lines',
    checks: [{ name: 'Change size', ok: false }],
  }
  let stored = false
  const post = vi.fn(() => {
    stored = true
    return Response.json(refused)
  })
  workspace(() => (stored ? Response.json(refused) : absence()), post)
  fireEvent.click(await screen.findByRole('button', { name: 'Draft a fix' }))
  await screen.findByText('Failed — Change size')
  expect(screen.getAllByText('Too many changed lines').length).toBeGreaterThan(0)
  expect(screen.queryByText('Draft a fix')).toBeNull()
  expect(screen.queryByText('Sample data')).toBeNull()
  expect(post).toHaveBeenCalledTimes(1)
})

it('requires a successful fresh lookup before dispatching', async () => {
  let blocked = false
  const post = vi.fn()
  workspace(() => (blocked ? new Response('', { status: 503 }) : absence()), post)
  const button = await screen.findByRole('button', { name: 'Draft a fix' })
  blocked = true
  fireEvent.click(button)
  await screen.findByText(/Could not load the current fix/)
  expect(screen.queryByRole('button', { name: 'Draft a fix' })).toBeNull()
  expect(post).not.toHaveBeenCalled()
})
