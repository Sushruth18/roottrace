import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi, afterEach } from 'vitest'
import { CodeFixTab } from './CodeFixTab'
import { CodeContext } from './CodeContext'
import { CodeFixProof } from './CodeFixProof'
import { sampleCode, sampleFix } from '@/mocks/codefix'
import * as api from '@/lib/api'

// Unit tests use synthetic investigation IDs to exercise switching. The real mapping
// is covered separately in the store and workspace tests.
vi.mock('@/mocks/codefix', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/mocks/codefix')>()),
  hasCodeSample: () => true,
}))
afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
function setup(id: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (key: string) => (
    <QueryClientProvider client={client}>
      <CodeFixTab investigationId={key} evidence={[]} onSelectEvidence={vi.fn()} />
    </QueryClientProvider>
  )
  const rendered = render(view(id))
  return { ...rendered, switchTo: (key: string) => rendered.rerender(view(key)), client }
}
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const type = (name: RegExp, value: string) =>
  fireEvent.change(screen.getByRole('textbox', { name }), { target: { value } })

it('keeps sample actions local, requires exact confirmation and submits once', async () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  const write = vi.spyOn(api, 'writeCodeFix')
  setup('approve')
  await screen.findByText('Draft a fix')
  expect(write).not.toHaveBeenCalled()
  await click('Draft a fix')
  const button = await screen.findByRole('button', { name: 'Approve' })
  type(/Type inventory/, 'Inventory')
  expect(button.matches(':disabled')).toBe(true)
  type(/Type inventory/, 'inventory')
  fireEvent.click(button)
  fireEvent.click(button)
  await screen.findByText('Testing')
  expect(await screen.findByText('Approved locally')).toBeTruthy()
  expect(write).toHaveBeenCalledTimes(2)
  expect(write).toHaveBeenLastCalledWith('approve', 'approve', {
    typed_target: 'inventory',
    draft_hash: sampleFix.draft_hash,
  })
  expect(fetch).not.toHaveBeenCalled()
})
it('rejects only with a reason and isolates investigations', async () => {
  const { switchTo } = setup('reject')
  await click('Draft a fix')
  const reject = await screen.findByRole('button', { name: 'Reject' })
  type(/Reason/, '  ')
  expect(reject.matches(':disabled')).toBe(true)
  type(/Reason/, 'Wrong change')
  fireEvent.click(reject)
  await screen.findByText('Rejected')
  switchTo('')
  await screen.findByText(/No active investigation/)
  switchTo('other')
  await screen.findByText('Draft a fix')
})
it('invalidates confirmation if the draft changes during submission', async () => {
  const read = vi.spyOn(api, 'getCodeFix').mockResolvedValue(sampleFix)
  const write = vi.spyOn(api, 'writeCodeFix')
  setup('changed')
  const approve = await screen.findByRole('button', { name: 'Approve' })
  type(/Type inventory/, 'inventory')
  read.mockResolvedValue({ ...sampleFix, draft_hash: 'other' })
  fireEvent.click(approve)
  await waitFor(() =>
    expect((screen.getByRole('textbox', { name: /Type inventory/ }) as HTMLInputElement).value).toBe(''),
  )
  expect(write).not.toHaveBeenCalled()
})
it.each([0, false, null])('preserves %s and does not link unknown logs', (value) => {
  const code = {
    ...sampleCode,
    service: 'catalog',
    trigger: { ...sampleCode.trigger!, field: 'quantity', value, shown_as: 'raw', working_total: 0 },
    location: { ...sampleCode.location!, line_confirmed: false },
  }
  render(<CodeContext code={code} evidence={[]} onSelectEvidence={vi.fn()} />)
  expect(screen.getByText('Related code, line not confirmed')).toBeTruthy()
  expect(screen.getByText(value === null ? 'empty' : String(value))).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})
it('never infers proof from runs', () => {
  const run = { ok: false, summary: 'Setup error', output: '<script>bad()</script>' }
  const fix = {
    ...sampleFix,
    status: 'not_proven' as const,
    runs: { new_test_before: run, new_test_after: null, all_tests_after: null },
  }
  const { rerender } = render(<CodeFixProof fix={fix} />)
  expect(screen.getByText(run.output)).toBeTruthy()
  expect(screen.queryByText('Proven')).toBeNull()
  rerender(<CodeFixProof fix={{ ...fix, status: 'proven' }} />)
  expect(screen.getByText('Proven')).toBeTruthy()
})
it('polls only while testing and stops on switch, terminal result and unmount', async () => {
  vi.useFakeTimers()
  const testing = { ...sampleFix, status: 'testing' as const }
  const read = vi.spyOn(api, 'getCodeFix').mockResolvedValue(testing)
  const { switchTo, unmount } = setup('one')
  const tick = async (ms: number) => {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
    })
  }
  await tick(1999)
  expect(read).toHaveBeenCalledTimes(1)
  read.mockResolvedValue({ ...testing, status: 'proven' })
  await tick(50)
  await tick(4000)
  expect(read).toHaveBeenCalledTimes(2)
  read.mockResolvedValue(testing)
  switchTo('two')
  await tick(50)
  switchTo('three')
  await tick(2050)
  expect(read.mock.calls.map((c) => c[0])).toEqual(['one', 'one', 'two', 'three', 'three'])
  unmount()
  await tick(4000)
  expect(read).toHaveBeenCalledTimes(5)
})
it('ignores late drafts after a switch', async () => {
  let finish!: (value: typeof sampleFix) => void
  vi.spyOn(api, 'getCodeFix')
    .mockResolvedValue(null)
    .mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
  const { switchTo } = setup('slow')
  switchTo('fast')
  await screen.findByText('Draft a fix')
  await act(async () => finish(sampleFix))
  expect(screen.queryByText('Approve')).toBeNull()
})

it.each(['partial', 'unavailable'] as const)('keeps the change usable with %s code', async (status) => {
  vi.spyOn(api, 'getCode').mockResolvedValue({
    ...sampleCode,
    status,
    reason: 'Source missing',
    location: null,
    trigger: null,
  })
  setup(status)
  await screen.findByText('Source missing')
  expect(screen.getByText('No trigger information available.')).toBeTruthy()
  expect(screen.getByText('A rollback would remove')).toBeTruthy()
})
it('shows a refusal without approval or a draft', async () => {
  setup('refusal')
  await screen.findByText('Draft a fix')
  fireEvent.change(screen.getByLabelText('Sample state'), { target: { value: 'refused' } })
  await screen.findByText('Refused')
  expect(screen.getByText(/exceeded the allowed scope/)).toBeTruthy()
  expect(screen.queryByText('Approve')).toBeNull()
  expect(screen.queryByText('Draft a fix')).toBeNull()
})
it('keeps a request error separate from an empty draft', async () => {
  vi.spyOn(api, 'getCodeFix').mockRejectedValue(Error('Access denied'))
  setup('denied')
  await screen.findByText(/Access denied/)
  expect(screen.queryByText('Draft a fix')).toBeNull()
  expect(screen.getByText('Where it failed')).toBeTruthy()
})
it('blocks another submission after an ambiguous write', async () => {
  vi.spyOn(api, 'getCodeFix').mockResolvedValue(sampleFix)
  const write = vi.spyOn(api, 'writeCodeFix').mockRejectedValue(Error('Timed out'))
  setup('timeout')
  await screen.findByText('Approve')
  type(/Type inventory/, 'inventory')
  await click('Approve')
  await screen.findByText(/Timed out/)
  expect(screen.getByText('Approve').matches(':disabled')).toBe(true)
  expect(write).toHaveBeenCalledTimes(1)
})
it('cancels approval when switching during revalidation', async () => {
  let resolve!: (value: typeof sampleFix) => void
  const read = vi.spyOn(api, 'getCodeFix').mockResolvedValue(sampleFix)
  const write = vi.spyOn(api, 'writeCodeFix')
  const { switchTo } = setup('first')
  await screen.findByText('Approve')
  read.mockReturnValueOnce(
    new Promise((done) => {
      resolve = done
    }),
  )
  type(/Type inventory/, 'inventory')
  await click('Approve')
  switchTo('second')
  await act(async () => resolve(sampleFix))
  expect(write).not.toHaveBeenCalled()
})

it.each([
  ['drafted', 'Awaiting human approval.'],
  ['testing', 'Testing in progress.'],
  ['proven', 'Testing completed successfully.'],
  ['not_proven', 'Correction could not be verified.'],
  ['refused', 'Fix generation refused.'],
  ['rejected', 'Draft rejected.'],
] as const)('reports %s and renders each proof stage once', async (status, message) => {
  vi.spyOn(api, 'getCodeFix').mockResolvedValue({ ...sampleFix, status })
  setup('review')
  await screen.findByText(message)
  for (const name of ['Proof', 'New test on original code', 'New test after the fix', 'All tests after the fix']) {
    expect(screen.getAllByRole('heading', { name })).toHaveLength(1)
  }
})
it('keeps counts, distinct values and complete numbered source', async () => {
  setup('counts')
  await screen.findByText('Awaiting fix generation.')
  expect(screen.getAllByText('empty')).toHaveLength(1)
  expect(screen.getByText('20 of 20')).toBeTruthy()
  expect(screen.getByText('0 of 30')).toBeTruthy()
  expect(screen.getByText(/Showing 2 of 20/)).toBeTruthy()
  const line = screen.getByText(/return price_cents/)
  expect(line.textContent).toBe(sampleCode.location!.snippet.at(-1)!.text)
  expect(line.classList.contains('whitespace-pre-wrap')).toBe(true)
})
it('exposes output details and leaves errors expanded', () => {
  const failed = { ok: false, summary: 'Setup failed', output: 'Missing environment' }
  render(
    <CodeFixProof
      fix={{ ...sampleFix, status: 'not_proven', runs: { ...sampleFix.runs, new_test_before: failed } }}
    />,
  )
  const output = screen.getByText(failed.output)
  expect(output.closest('details')?.open).toBe(true)
  expect(screen.getByText('Setup failed')).toBeTruthy()
  expect(screen.getByText('Show output for new test on original code')).toBeTruthy()
})

it('distinguishes the empty string from null and retains the display label and zero totals', () => {
  const code = {
    ...sampleCode,
    trigger: { ...sampleCode.trigger!, value: '', shown_as: 'blank text', working_total: 0 },
  }
  render(<CodeContext code={code} evidence={[]} onSelectEvidence={vi.fn()} />)
  expect(screen.getByText('""')).toBeTruthy()
  expect(screen.getByText('Shown as blank text')).toBeTruthy()
  expect(screen.getByText('0 of 0')).toBeTruthy()
})

it('distinguishes simulated interaction from selecting a proof result', async () => {
  setup('proof-selection')
  await screen.findByText('Draft a fix')
  fireEvent.change(screen.getByLabelText('Sample state'), { target: { value: 'proven' } })
  await screen.findByText('Testing completed successfully.')
  expect(screen.queryByText('Approved locally')).toBeNull()
})

it('opens a single local PR after exact service confirmation', async () => {
  setup('pr-demo')
  await screen.findByText('Draft a fix')
  fireEvent.change(screen.getByLabelText('Sample state'), { target: { value: 'proven' } })
  const open = await screen.findByRole('button', { name: 'Open pull request' })
  type(/Confirm service for pull request/, 'Inventory')
  expect(open.matches(':disabled')).toBe(true)
  type(/Confirm service for pull request/, 'inventory')
  fireEvent.click(open)
  fireEvent.click(open)
  await screen.findByText('CI checks: waiting')
  expect(screen.queryByRole('button', { name: 'Open pull request' })).toBeNull()
  expect(screen.queryByRole('link', { name: /GitHub/ })).toBeNull()
})

it.each([2, 62])('copies only the supplied exact values out of %s', async (total) => {
  const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(Error('Denied'))
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  vi.spyOn(api, 'getCode').mockResolvedValue({ ...sampleCode, trigger: { ...sampleCode.trigger!,
    example_field: 'ticket', examples: ['0003',' 09 '], examples_total: total } })
  setup('copy')
  await click('Copy list')
  expect(writeText).toHaveBeenCalledWith('0003\n 09 ')
  await screen.findByText(/Copied 2 displayed values/)
  await click('Copy list')
  await screen.findByText(/Could not copy/)
})

it('requires reconciliation after losing a local PR response', async () => {
  const { mockWrite } = await import('@/mocks/codefix')
  const { switchTo } = setup('pr-lost')
  await screen.findByText('Draft a fix')
  fireEvent.change(screen.getByLabelText('Sample state'), { target: { value: 'proven' } })
  const open = await screen.findByRole('button', { name: 'Open pull request' })
  const post = vi.spyOn(api, 'writeCodeFix').mockImplementationOnce(async () => {
    mockWrite('pr-lost', 'pull-request', {typed_target:'inventory'})
    throw Error('Lost PR response')
  })
  type(/Confirm service for pull request/, 'inventory')
  fireEvent.click(open)
  await screen.findByText(/Lost PR response/)
  expect(open.matches(':disabled')).toBe(true)
  await click('Refresh status')
  await screen.findByText('Simulated pull request opened.')
  switchTo('other-pr')
  switchTo('pr-lost')
  await screen.findByText('Simulated pull request opened.')
  expect(post).toHaveBeenCalledTimes(1)
})
it('shows zero supplied examples without a copy action', async () => {
  vi.spyOn(api, 'getCode').mockResolvedValue({...sampleCode, trigger:{...sampleCode.trigger!, examples:[], examples_total:0}})
  setup('no-examples')
  await screen.findByText('No example values were supplied.')
  expect(screen.queryByRole('button',{name:'Copy list'})).toBeNull()
})
