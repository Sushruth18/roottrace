import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { CodeResponse } from '@/types/codefix'
import { CodeFixTab } from './CodeFixTab'

vi.mock('@/lib/config', () => ({ USE_MOCKS: false, API_BASE_URL: '' }))
afterEach(() => vi.unstubAllGlobals())

// The quote example in backend/tests/test_code_api.py, with stand-in commit IDs.
const id = '10000000-0000-4000-8000-000000000001'
const next = '20000000-0000-4000-8000-000000000002'
const url = `/api/investigations/${id}/code`
const location = {
  path: 'pkg/quote.py',
  function: 'quote',
  line: 6,
  error: "TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'",
  evidence_id: 'E-L-001',
  line_confirmed: true,
  added_by_release: true,
  snippet: [
    '',
    'def quote(base, rate=None):',
    '    scale = 100',
    '    return base - base * rate // scale',
    '# note',
  ].map((text, i) => ({ n: i + 3, text, failing: i === 3 })),
}
const trigger = {
  field: 'rate',
  value: null,
  shown_as: 'empty',
  failing_with_value: 8,
  failing_total: 8,
  working_with_value: 0,
  working_total: 10,
  example_field: 'item',
  examples: Array.from({ length: 8 }, (_, i) => 'A-' + i),
  examples_total: 8,
}
const change = {
  old_commit: 'a123456',
  new_commit: 'b123456',
  author: 'Grace Dev',
  message: 'quote: apply rates',
  removed_by_rollback: ['quote: apply rates', 'quote: add a note'],
}
const found: CodeResponse = { status: 'found', reason: null, service: 'catalog', location, trigger, change }
const partial: CodeResponse = { ...found, status: 'partial', reason: 'no field qualifies', trigger: null }
const codes: Record<number, string> = {
  401: 'unauthorized',
  403: 'forbidden',
  404: 'not_found',
  500: 'internal_error',
}
const failure = (status: number, message: string) =>
  Response.json({ error: { code: codes[status], message } }, { status })

function setup(source: (path: string) => Response | Promise<Response>, initial = id) {
  const requests = vi.fn(async (path: string, init: RequestInit) => {
    expect(init.method ?? 'GET').toBe('GET')
    return path.endsWith('/code-fix') ? failure(404, 'Not Found') : source(path)
  })
  vi.stubGlobal('fetch', requests)
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: 10000 } } })
  const open = vi.fn()
  const view = (key: string) => (
    <QueryClientProvider client={client}>
      <CodeFixTab
        investigationId={key}
        onSelectEvidence={open}
        evidence={[
          {
            id: 'E-L-001',
            investigation_id: id,
            service: 'catalog',
            type: 'log_cluster',
            summary: {},
            query: '',
            source_url: null,
            ts_start: null,
            ts_end: null,
          },
        ]}
      />
    </QueryClientProvider>
  )
  const { rerender } = render(view(initial))
  return { open, requests, switchTo: (key: string) => rerender(view(key)) }
}

it('reads the direct response once and keeps it usable when the fix route is missing', async () => {
  const { requests, open, switchTo } = setup(() => Response.json(found))
  await screen.findByText('catalog')
  await screen.findByText(/Could not load the current fix/)
  expect(screen.queryByText('No draft yet.')).toBeNull()
  for (const text of [
    location.path,
    location.function,
    location.error,
    'Confirmed line',
    'Failing line',
    change.new_commit,
    'rate',
    'empty',
    '8 of 8',
    '0 of 10',
    'Showing 8 of 8 examples (item)',
    ...trigger.examples,
    'quote: add a note',
  ])
    expect(screen.getByText(text)).toBeTruthy()
  expect(screen.getByText(/Grace Dev/).textContent).toContain(change.message)
  expect(screen.getByText(/return base/).textContent).toBe(location.snippet[3].text)
  const chip = screen.getByRole('button', { name: 'View log E-L-001' })
  fireEvent.click(chip)
  expect(open).toHaveBeenCalledWith('E-L-001', undefined, chip)
  switchTo('')
  switchTo(id)
  await screen.findByText('catalog')
  expect(requests.mock.calls.map(([path]) => path)).toEqual([url, url + '-fix'])
  expect(screen.queryByText(/Sample data|Draft a fix|Approve$/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Retry fix' }))
  await waitFor(() => expect(requests.mock.calls.map(([path]) => path)).toEqual([url, url + '-fix', url + '-fix']))
})
it('keeps a confirmed line and reason on partial even without change, service, trigger or evidence', async () => {
  setup(() =>
    Response.json({
      ...partial,
      location: { ...location, evidence_id: null, added_by_release: false },
      change: null,
      service: null,
    }),
  )
  await screen.findByText('no field qualifies')
  for (const text of [
    'Confirmed line',
    'Failing line',
    'No log linked.',
    'Service unavailable',
    'No change information available.',
    'No trigger information available.',
    'Release attribution not confirmed',
  ])
    expect(screen.getByText(text)).toBeTruthy()
})
it.each([location.snippet, []].map((snippet) => ({ snippet })))(
  'retains an unconfirmed traceback number and unlisted ID without highlighting',
  async ({ snippet }) => {
    setup(() =>
      Response.json({
        ...partial,
        reason: 'the code does not match',
        location: { ...location, line_confirmed: false, snippet, evidence_id: 'E-L-099' },
      }),
    )
    await screen.findByText('the code does not match')
    expect(screen.getByText('Reported line').nextElementSibling?.textContent).toBe('6')
    expect(screen.queryByText('Failing line')).toBeNull()
    expect(screen.queryByText('Confirmed line')).toBeNull()
    expect(screen.getByText(/E-L-099/).closest('button')).toBeNull()
    if (!snippet.length) expect(screen.getByText('Source snippet unavailable.')).toBeTruthy()
  },
)
it.each([false, 0, '', null, 250])(
  'keeps %s, examples and incomplete release data without a location',
  async (value) => {
    setup(() =>
      Response.json({
        ...partial,
        reason: 'no traceback',
        location: null,
        trigger: { ...trigger, value, shown_as: 'observed', examples: ['A-0'] },
        change: { ...change, author: null, message: null, old_commit: null },
      }),
    )
    await screen.findByText('no traceback')
    expect(screen.getByText(value === null ? 'empty' : value === '' ? '""' : String(value))).toBeTruthy()
    expect(screen.getByText('Showing 1 of 8 examples (item)')).toBeTruthy()
    expect(screen.getByText(/Unknown author/)).toBeTruthy()
    expect(screen.getByText(change.new_commit)).toBeTruthy()
    expect(screen.getByText('Unknown')).toBeTruthy()
  },
)
it('ignores a late result and does not fetch without a run', async () => {
  let resolve!: (value: Response) => void
  const pending = new Promise<Response>((done) => {
    resolve = done
  })
  const { switchTo, requests } = setup(
    (path) =>
      path === url
        ? pending
        : Response.json({
            status: 'unavailable',
            reason: 'this investigation has no ranked hypothesis',
            service: null,
            location: null,
            change: null,
            trigger: null,
          }),
    '',
  )
  expect(requests).not.toHaveBeenCalled()
  switchTo(id)
  switchTo(next)
  await screen.findByText('this investigation has no ranked hypothesis')
  await act(async () => resolve(Response.json(found)))
  expect(screen.queryByText('catalog')).toBeNull()
  expect(screen.getByText('Code unavailable')).toBeTruthy()
  expect(requests.mock.calls.map(([path]) => path)).toContain(`/api/investigations/${next}/code`)
})
it.each([401, 403, 404, 500, 0])('keeps reader errors explicit (%s)', async (status) => {
  const { requests } = setup(() =>
    status ? failure(status, 'reader denied') : Promise.reject(Error('network down')),
  )
  await screen.findByText(status ? /reader denied/ : /network down/)
  expect(screen.queryByText(/inventory|Sample data/)).toBeNull()
  await waitFor(() => expect(requests).toHaveBeenCalledTimes(2))
})

it('keeps the dedicated mock run out of live reads', () => {
  const { requests } = setup(() => Response.json(found), 'INV-9001')
  expect(requests).not.toHaveBeenCalled()
  expect(screen.getByText(/requires mock mode/)).toBeTruthy()
})
