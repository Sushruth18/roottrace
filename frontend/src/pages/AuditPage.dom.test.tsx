// The Audit page: the check of the whole line, the entries on it, URL filters, older entries, and its states.
// The API module is mocked: these tests send no request anywhere.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { flushSync } from 'react-dom'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, listAuditLog, verifyAuditChain } from '@/lib/api'
import { AUDIT_PAGE_SIZE } from '@/lib/auditView'
import { AuditPage } from '@/pages/AuditPage'
import type { AuditLogEntry, AuditVerifyResult } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listAuditLog: vi.fn(),
  verifyAuditChain: vi.fn(),
}))

const HASH = 'a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90'
const PREV = '0f9e8d7c6b5a49382716f5e4d3c2b1a00f9e8d7c6b5a49382716f5e4d3c2b1a0'
const USER_ID = 'd3c3b75b-291e-4292-aee9-8f2b41d77793'

function row(id: number, over: Partial<AuditLogEntry> = {}): AuditLogEntry {
  return {
    id,
    at: `2026-12-13T13:${String(Math.floor(id / 60) % 60).padStart(2, '0')}:${String(id % 60).padStart(2, '0')}Z`,
    actor: 'executor',
    event: 'action.dry_run',
    entity: 'action',
    entity_id: `53a71415-dc4a-4990-9feb-${String(id).padStart(12, '0')}`,
    payload: { operation: 'dry_run', outcome: 'ok' },
    prev_hash: id === 1 ? '0'.repeat(64) : `p${id}`,
    hash: `h${id}`,
    actor_user_id: null,
    ...over,
  }
}
const rows = (n: number) => Array.from({ length: n }, (_, i) => row(i + 1))

const INTACT: AuditVerifyResult = { valid: true, checked_entries: 43, broken_at_id: null }

/** What the mocked backend currently holds. It answers like GET /api/audit does. */
let server: AuditLogEntry[]
beforeEach(() => {
  // jsdom has neither; Radix Select needs them to open its menu.
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.hasPointerCapture = vi.fn(() => false)
  Element.prototype.releasePointerCapture = vi.fn()
  server = rows(5)
  vi.mocked(verifyAuditChain).mockResolvedValue(INTACT)
  vi.mocked(listAuditLog).mockImplementation(async (f = {}) => {
    let out = [...server].sort((a, b) => b.id - a.id)
    if (f.actor) out = out.filter((e) => e.actor === f.actor)
    if (f.entity) out = out.filter((e) => e.entity === f.entity)
    if (f.q) out = out.filter((e) => e.event.includes(f.q as string))
    if (f.before_id !== undefined) out = out.filter((e) => e.id < (f.before_id as number))
    return out.slice(0, f.limit ?? 100)
  })
})
afterEach(() => vi.clearAllMocks())

function setup(url = '/audit') {
  const router = createMemoryRouter(
    [
      { path: '/audit', element: <AuditPage /> },
      { path: '/incidents/:id', element: <p>Incident page</p> },
    ],
    { initialEntries: [url] },
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  const user = userEvent.setup()
  render(
    <QueryClientProvider client={client}>
      <RouterProvider flushSync={(draw) => void flushSync(draw)} router={router} />
    </QueryClientProvider>,
  )
  return { router, user }
}

const banner = () => screen.getByRole('region', { name: 'Audit chain' })
const search = (router: ReturnType<typeof setup>['router']) => new URLSearchParams(router.state.location.search)
const detailButtons = () => screen.queryAllByRole('button', { name: /^Details for entry \d+$/ })
const entryIds = () => detailButtons().map((b) => Number(/(\d+)$/.exec(b.getAttribute('aria-label') ?? '')?.[1]))

describe('chain banner', () => {
  it('says it is checking until the answer arrives', async () => {
    vi.mocked(verifyAuditChain).mockReturnValue(new Promise(() => {}))
    setup()
    expect(await within(banner()).findByRole('heading', { level: 1, name: 'Checking the line…' })).toBeTruthy()
    expect(within(banner()).queryByText(/unbroken/i)).toBeNull()
  })

  it('says "The line is unbroken." with how many entries were checked and when, in neutral ink', async () => {
    setup()
    const b = banner()
    expect(await within(b).findByRole('heading', { level: 1, name: 'The line is unbroken.' })).toBeTruthy()
    expect(within(b).getByText(/^43 entries checked\./)).toBeTruthy()
    expect(within(b).getByText(/Last checked/).textContent).toMatch(/^Last checked \d{1,2} [A-Z][a-z]{2} \d{4}, \d\d:\d\d:\d\d IST$/)
    // DESIGN.md: green is for verified citations and remediation only.
    expect(b.className).not.toMatch(/healthy|green/)
    expect(b.innerHTML).not.toMatch(/healthy|green/)
  })

  it('claims only what the check can see: edited entries, not deleted newest ones', async () => {
    setup()
    const text = (await within(banner()).findByText(/^43 entries checked\./)).textContent
    expect(text).toContain('whatever the filters below')
    expect(text).toMatch(/can't tell if the newest entries were deleted/)
    expect(banner().textContent).not.toMatch(/tamper|secure|complete|nothing is missing|guarantee/i)
  })

  it('does not call an empty log unbroken', async () => {
    server = []
    vi.mocked(verifyAuditChain).mockResolvedValue({ valid: true, checked_entries: 0, broken_at_id: null })
    setup()
    expect(await within(banner()).findByRole('heading', { level: 1, name: 'Nothing to check yet.' })).toBeTruthy()
    expect(within(banner()).queryByText(/unbroken/i)).toBeNull()
  })

  it('says "The line breaks at entry N." as an alert, with a link that shows that entry', async () => {
    vi.mocked(verifyAuditChain).mockResolvedValue({ valid: false, checked_entries: 4, broken_at_id: 4 })
    server = rows(8)
    const { router, user } = setup()
    const b = banner()
    expect(await within(b).findByRole('heading', { level: 1, name: 'The line breaks at entry 4.' })).toBeTruthy()
    expect(within(b).getByRole('alert')).toBeTruthy()
    expect(within(b).queryByText(/unbroken/i)).toBeNull()
    await user.click(within(b).getByRole('link', { name: 'Show entry 4' }))
    expect(search(router).get('entry')).toBe('4')
    const pinned = await screen.findByRole('region', { name: 'Entry 4' })
    expect(await within(pinned).findByRole('group', { name: 'Details of entry 4' })).toBeTruthy()
    expect(listAuditLog).toHaveBeenCalledWith({ before_id: 5, limit: 1 })
  })

  it('says "Couldn\'t check the line." when the request fails, and never looks intact', async () => {
    vi.mocked(verifyAuditChain).mockRejectedValue(new ApiError(500, 'GET /audit/verify failed: 500'))
    setup()
    const b = banner()
    expect(await within(b).findByRole('heading', { level: 1, name: "Couldn't check the line." })).toBeTruthy()
    expect(within(b).queryByText(/unbroken/i)).toBeNull()
    expect(within(b).queryByText(/entries checked/)).toBeNull()
    expect(screen.queryByText(/unbroken/i)).toBeNull()
  })

  it('does not call an answer without the expected fields intact', async () => {
    vi.mocked(verifyAuditChain).mockResolvedValue({} as AuditVerifyResult)
    setup()
    expect(await within(banner()).findByRole('heading', { level: 1, name: "Couldn't check the line." })).toBeTruthy()
  })

  it('"Check again" asks again and shows the new answer, not the old one, meanwhile', async () => {
    const { user } = setup()
    await within(banner()).findByRole('heading', { level: 1, name: 'The line is unbroken.' })
    let release: (v: AuditVerifyResult) => void = () => {}
    vi.mocked(verifyAuditChain).mockReturnValue(new Promise((r) => (release = r)))
    await user.click(within(banner()).getByRole('button', { name: 'Check again' }))
    expect(await within(banner()).findByRole('heading', { level: 1, name: 'Checking the line…' })).toBeTruthy()
    expect(within(banner()).queryByText(/unbroken/i)).toBeNull()
    release({ valid: false, checked_entries: 44, broken_at_id: 44 })
    expect(await within(banner()).findByRole('heading', { level: 1, name: 'The line breaks at entry 44.' })).toBeTruthy()
    expect(verifyAuditChain).toHaveBeenCalledTimes(2)
  })

  it('a failed re-check replaces an earlier "unbroken"', async () => {
    const { user } = setup()
    await within(banner()).findByRole('heading', { level: 1, name: 'The line is unbroken.' })
    vi.mocked(verifyAuditChain).mockRejectedValue(new ApiError(503, 'down'))
    await user.click(within(banner()).getByRole('button', { name: 'Check again' }))
    expect(await within(banner()).findByRole('heading', { level: 1, name: "Couldn't check the line." })).toBeTruthy()
    expect(within(banner()).queryByText(/unbroken/i)).toBeNull()
  })

  it('is not changed by the filters: they neither ask again nor alter it', async () => {
    const { user } = setup('/audit?actor=user&q=nothing-matches')
    await within(banner()).findByRole('heading', { level: 1, name: 'The line is unbroken.' })
    expect(verifyAuditChain).toHaveBeenCalledTimes(1)
    expect(vi.mocked(verifyAuditChain).mock.calls[0]).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Clear filters' }))
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(verifyAuditChain).toHaveBeenCalledTimes(1)
    expect(within(banner()).getByRole('heading', { level: 1, name: 'The line is unbroken.' })).toBeTruthy()
  })

  it('works when the list fails, and the list works when the check fails', async () => {
    vi.mocked(listAuditLog).mockRejectedValue(new ApiError(500, 'boom'))
    const first = setup()
    expect(await within(banner()).findByRole('heading', { level: 1, name: 'The line is unbroken.' })).toBeTruthy()
    expect(await screen.findByText(/Couldn't load the audit log/)).toBeTruthy()
    first.router.dispose()
    document.body.innerHTML = ''

    vi.mocked(listAuditLog).mockImplementation(async () => rows(3))
    vi.mocked(verifyAuditChain).mockRejectedValue(new ApiError(500, 'boom'))
    setup()
    expect(await screen.findAllByRole('button', { name: /^Details for entry/ })).toHaveLength(3)
    expect(await within(banner()).findByRole('heading', { level: 1, name: "Couldn't check the line." })).toBeTruthy()
  })
})

describe('the line', () => {
  const list = () => screen.getAllByRole('list', { name: /newest first|^\d/ })
  const item = (id: number) => screen.getByRole('button', { name: `Details for entry ${id}` }).closest('li')!
  const lineOf = (id: number) => item(id).querySelector('[data-line]')!.getAttribute('data-line')

  it('lists newest first with time (IST), title, raw event, who, entity and entity ID', async () => {
    server = [row(1), row(2, { actor: 'user', event: 'hypothesis.reviewed', entity: 'hypothesis' }), row(3)]
    setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(entryIds()).toEqual([3, 2, 1])
    const second = within(item(2))
    const time = second.getByText('18:30:02 IST')
    expect(time.getAttribute('datetime')).toBe('2026-12-13T13:00:02Z')
    expect(second.getByText('Cause reviewed')).toBeTruthy()
    expect(second.getByText('hypothesis.reviewed').className).toMatch(/font-mono/)
    expect(second.getByText('A person')).toBeTruthy()
    expect(second.getByText('hypothesis')).toBeTruthy()
  })

  it('shows the raw name, once, for an event without a plain title', async () => {
    server = [row(1, { event: 'something.new' })]
    setup()
    await screen.findByRole('button', { name: 'Details for entry 1' })
    expect(within(item(1)).getAllByText('something.new')).toHaveLength(1)
  })

  it('groups the entries by their day in India, the newest day first', async () => {
    server = [
      row(1, { at: '2026-12-12T10:00:00Z' }),
      row(2, { at: '2026-12-12T18:29:59Z' }), // 23:59:59 IST on the 12th
      row(3, { at: '2026-12-12T18:30:00Z' }), // midnight IST: the 13th
    ]
    setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(['13 Dec 2026, newest first', '12 Dec 2026'])
    expect(list().map((l) => within(l).getAllByRole('button').length)).toEqual([1, 2])
  })

  it('gives the system, Gemini, a person and the executor different marks, and says who in words', async () => {
    server = (['system', 'gemini', 'user', 'executor'] as const).map((actor, i) => row(i + 1, { actor }))
    setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    const marks = [1, 2, 3, 4].map((id) => item(id).querySelector('[data-who]')!)
    expect(new Set(marks.map((m) => m.className)).size).toBe(4)
    for (const mark of marks) expect(mark.getAttribute('aria-hidden')).toBe('true')
    ;['System', 'Gemini', 'A person', 'Executor'].forEach((who, i) => expect(within(item(i + 1)).getByText(who)).toBeTruthy())
  })

  it('is whole when the check says so', async () => {
    setup()
    await within(banner()).findByRole('heading', { name: 'The line is unbroken.' })
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect([5, 4, 3, 2, 1].map(lineOf)).toEqual(Array(5).fill('checked'))
    expect(document.querySelector('[data-crack]')).toBeNull()
  })

  it('cracks at the entry where the check stopped, and only there: older ones passed, newer ones were not checked', async () => {
    vi.mocked(verifyAuditChain).mockResolvedValue({ valid: false, checked_entries: 3, broken_at_id: 3 })
    setup()
    await within(banner()).findByRole('heading', { name: 'The line breaks at entry 3.' })
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect([5, 4, 3, 2, 1].map(lineOf)).toEqual(['unchecked', 'unchecked', 'broken', 'checked', 'checked'])
    expect(document.querySelectorAll('[data-crack]')).toHaveLength(1)
    expect(item(3).querySelector('[data-crack]')).toBeTruthy()
    expect(within(item(3)).getByText('The line breaks here.')).toBeTruthy()
    expect(screen.getAllByText('The line breaks here.')).toHaveLength(1)
  })

  it.each([
    ['while checking', () => vi.mocked(verifyAuditChain).mockReturnValue(new Promise(() => {}))],
    ['when the check failed', () => vi.mocked(verifyAuditChain).mockRejectedValue(new ApiError(500, 'boom'))],
  ])('is not drawn as checked %s', async (_when, arrange) => {
    arrange()
    setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    await waitFor(() => expect([5, 4, 3, 2, 1].map(lineOf)).toEqual(Array(5).fill('unchecked')))
    expect(document.querySelector('[data-crack]')).toBeNull()
  })

  it('expands a row with a real button, by keyboard too, to show payload, hashes and user id', async () => {
    const payload = { verdict: 'confirm', note_len: 0, nested: { a: [1, 2] } }
    server = [row(5, { payload, hash: HASH, prev_hash: PREV, actor_user_id: USER_ID })]
    const { user } = setup()
    const button = await screen.findByRole('button', { name: 'Details for entry 5' })
    expect(button.tagName).toBe('BUTTON')
    expect(button.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByRole('group', { name: 'Details of entry 5' })).toBeNull()

    button.focus()
    await user.keyboard('{Enter}')
    expect(button.getAttribute('aria-expanded')).toBe('true')
    const panel = screen.getByRole('group', { name: 'Details of entry 5' })
    expect(button.getAttribute('aria-controls')).toBe(panel.closest('[id]')?.id)
    expect(screen.getByLabelText('Payload of entry 5').textContent).toBe(JSON.stringify(payload, null, 2))
    expect(within(panel).getByText(HASH)).toBeTruthy() // in full, not cut
    expect(within(panel).getByText(PREV)).toBeTruthy()
    expect(within(panel).getByText(USER_ID)).toBeTruthy()
    expect(within(panel).getByText('Payload and hashes as stored, in UTC.')).toBeTruthy()

    await user.keyboard(' ')
    expect(button.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByRole('group', { name: 'Details of entry 5' })).toBeNull()
  })

  it('shows "none" for a missing previous hash and user', async () => {
    server = [row(5, { prev_hash: null, actor_user_id: null })]
    const { user } = setup()
    await user.click(await screen.findByRole('button', { name: 'Details for entry 5' }))
    const panel = screen.getByRole('group', { name: 'Details of entry 5' })
    expect(within(panel).getAllByText('none')).toHaveLength(2)
  })

  it('links only an incident entry, and plain-texts an entry that names no incident', async () => {
    server = [
      row(1, { actor: 'system', event: 'incident.created', entity: 'incident', entity_id: 'INC-0001', payload: {} }),
      row(2, { entity: 'action', entity_id: '53a71415-dc4a-4990-9feb-000000000002', payload: { action_id: 'rollback_deployment' } }),
    ]
    setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    const link = screen.getByRole('link', { name: 'INC-0001' })
    expect(link.getAttribute('href')).toBe('/incidents/INC-0001')
    expect(screen.getByText('53a71415-dc4a-4990-9feb-000000000002')).toBeTruthy()
    expect(screen.queryByRole('link', { name: /53a71415/ })).toBeNull()
    expect(screen.getAllByRole('link').filter((a) => a.getAttribute('href')?.startsWith('/incidents'))).toHaveLength(1)
  })
})

describe('filters in the URL', () => {
  it('reads them from the URL on load, into the fields and into the request, with Since sent as UTC', async () => {
    setup('/audit?actor=executor&entity=action&q=dry&since=2026-12-13')
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect((screen.getByLabelText('What') as HTMLInputElement).value).toBe('action')
    expect((screen.getByLabelText('Search') as HTMLInputElement).value).toBe('dry')
    expect((screen.getByLabelText('Since (IST)') as HTMLInputElement).value).toBe('2026-12-13')
    expect(screen.getByRole('combobox', { name: 'Who' }).textContent).toMatch(/executor/i)
    expect(listAuditLog).toHaveBeenCalledWith({
      actor: 'executor',
      entity: 'action',
      q: 'dry',
      since: '2026-12-12T18:30:00Z', // midnight IST on 13 December
      limit: AUDIT_PAGE_SIZE,
    })
  })

  it('shows an actor named in the URL even if it is not one of the four, and asks for it as written', async () => {
    setup('/audit?actor=nobody')
    expect(await screen.findByText('No entries match these filters.')).toBeTruthy()
    expect(screen.getByRole('combobox', { name: 'Who' }).textContent).toBe('nobody')
    expect(listAuditLog).toHaveBeenCalledWith({ actor: 'nobody', limit: AUDIT_PAGE_SIZE })
  })

  it('writes a typed filter to the URL once typing pauses, and asks the API once', async () => {
    const { router, user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    vi.mocked(listAuditLog).mockClear()
    await user.type(screen.getByLabelText('Search'), 'dry')
    expect(search(router).get('q')).toBeNull() // not on every key
    await waitFor(() => expect(search(router).get('q')).toBe('dry'))
    await waitFor(() => expect(listAuditLog).toHaveBeenCalledWith({ q: 'dry', limit: AUDIT_PAGE_SIZE }))
    const asked = vi.mocked(listAuditLog).mock.calls.map(([f]) => f?.q).filter(Boolean)
    expect(asked).toEqual(['dry'])
  })

  it('writes entity and since the same way', async () => {
    const { router, user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    await user.type(screen.getByLabelText('What'), 'action')
    await user.type(screen.getByLabelText('Since (IST)'), '2026-12-13')
    await waitFor(() => expect(search(router).get('entity')).toBe('action'))
    await waitFor(() => expect(search(router).get('since')).toBe('2026-12-13'))
    await waitFor(() =>
      expect(listAuditLog).toHaveBeenLastCalledWith({ entity: 'action', since: '2026-12-12T18:30:00Z', limit: AUDIT_PAGE_SIZE }),
    )
  })

  it('keeps both filters when the second is written before the page has drawn the first', async () => {
    const { router } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    vi.useFakeTimers()
    try {
      fireEvent.change(screen.getByLabelText('What'), { target: { value: 'action' } })
      fireEvent.change(screen.getByLabelText('Since (IST)'), { target: { value: '2026-12-13' } })
      // Both pauses end inside one act, which holds back any draw that may wait: what a busy computer does.
      await act(async () => void (await vi.advanceTimersByTimeAsync(1000)))
    } finally {
      vi.useRealTimers()
    }
    await waitFor(() => expect(search(router).get('since')).toBe('2026-12-13'))
    expect(search(router).get('entity')).toBe('action')
    await waitFor(() =>
      expect(listAuditLog).toHaveBeenLastCalledWith({ entity: 'action', since: '2026-12-12T18:30:00Z', limit: AUDIT_PAGE_SIZE }),
    )
    expect((screen.getByLabelText('What') as HTMLInputElement).value).toBe('action')
  })

  it('"Clear filters" removes them from the URL and the fields, and is absent without filters', async () => {
    const { router, user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull()
    router.navigate('/audit?actor=executor&q=dry&entity=action')
    await user.click(await screen.findByRole('button', { name: 'Clear filters' }))
    expect(router.state.location.search).toBe('')
    await waitFor(() => expect((screen.getByLabelText('Search') as HTMLInputElement).value).toBe(''))
    expect((screen.getByLabelText('What') as HTMLInputElement).value).toBe('')
  })

  it('offers only the four known actors, and does not build the entity list from loaded rows', async () => {
    const { user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    await user.click(screen.getByRole('combobox', { name: 'Who' }))
    const options = (await screen.findAllByRole('option')).map((o) => o.textContent)
    expect(options).toEqual(['Everyone', 'A person', 'System', 'Gemini', 'Executor'])
    expect(screen.getByLabelText('What').tagName).toBe('INPUT') // free text: any entity can be typed
  })

  it('shows a 422 as a plain message beside the field, not as a failure of the page', async () => {
    vi.mocked(listAuditLog).mockRejectedValue(
      new ApiError(422, 'query.since: Input should be a valid datetime or date, input is too short', 'validation_error'),
    )
    setup('/audit?since=abc')
    const since = screen.getByLabelText('Since (IST)')
    const message = await screen.findByText('Input should be a valid datetime or date, input is too short')
    expect(since.getAttribute('aria-invalid')).toBe('true')
    const describedBy = (since.getAttribute('aria-describedby') ?? '').split(' ')
    expect(describedBy.map((id) => document.getElementById(id)?.textContent)).toContain(
      'Input should be a valid datetime or date, input is too short',
    )
    expect(message.closest('div')?.contains(since)).toBe(true) // beside it: same field group
    expect(screen.queryByText(/Couldn't load the audit log/)).toBeNull()
    expect(screen.queryByText('No entries match these filters.')).toBeNull()
    expect(within(banner()).getByRole('heading', { level: 1, name: 'The line is unbroken.' })).toBeTruthy()
  })
})

describe('older entries', () => {
  it('loads older entries by before_id, says how many are loaded, never a total, and ends cleanly', async () => {
    server = rows(120)
    const { user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(entryIds()).toHaveLength(50)
    expect(entryIds()[0]).toBe(120)
    expect(screen.getByText('50 entries loaded')).toBeTruthy()

    await user.click(screen.getByRole('button', { name: 'Load older entries' }))
    await waitFor(() => expect(entryIds()).toHaveLength(100))
    expect(listAuditLog).toHaveBeenLastCalledWith({ before_id: 71, limit: AUDIT_PAGE_SIZE })
    expect(screen.getByText('100 entries loaded')).toBeTruthy()

    await user.click(screen.getByRole('button', { name: 'Load older entries' }))
    await waitFor(() => expect(entryIds()).toHaveLength(120))
    expect(screen.getByText('120 entries loaded')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Load older entries' })).toBeNull()
    expect(screen.getByText('No older entries.')).toBeTruthy()
    expect(screen.queryByText(/total|of 120/i)).toBeNull()
  })

  it('has no duplicates and no gaps when newer entries arrive between loads', async () => {
    server = rows(120)
    const { user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    server = [...server, row(121), row(122), row(123)] // new rows arrive while the page is open
    await user.click(screen.getByRole('button', { name: 'Load older entries' }))
    await waitFor(() => expect(entryIds()).toHaveLength(100))
    const ids = entryIds()
    expect(new Set(ids).size).toBe(100)
    expect(ids).toEqual(Array.from({ length: 100 }, (_, i) => 120 - i)) // 120 down to 21, nothing skipped
  })

  it('"Refresh" starts again from the newest entries', async () => {
    server = rows(120)
    const { user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    server = [...server, row(121), row(122)]
    await user.click(screen.getByRole('button', { name: 'Load older entries' }))
    await waitFor(() => expect(entryIds()).toHaveLength(100))
    await user.click(screen.getByRole('button', { name: 'Refresh' }))
    await waitFor(() => expect(entryIds()[0]).toBe(122))
    expect(entryIds()).toHaveLength(50)
  })

  it('keeps the loaded entries when loading older ones fails, and offers another try', async () => {
    server = rows(120)
    const { user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    vi.mocked(listAuditLog).mockRejectedValueOnce(new ApiError(500, 'boom'))
    await user.click(screen.getByRole('button', { name: 'Load older entries' }))
    expect(await screen.findByText(/Couldn't load older entries/)).toBeTruthy()
    expect(entryIds()).toHaveLength(50)
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(entryIds()).toHaveLength(100))
  })

  it('shows no "Load older entries" when the first page is short', async () => {
    server = rows(5)
    setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(screen.queryByRole('button', { name: 'Load older entries' })).toBeNull()
    expect(screen.getByText('5 entries loaded')).toBeTruthy()
  })
})

describe('states', () => {
  it('says loading while the first page is on its way', async () => {
    vi.mocked(listAuditLog).mockReturnValue(new Promise(() => {}))
    setup()
    expect(await screen.findByText(/Loading audit entries/)).toBeTruthy()
  })

  it('an empty log is not "no matches"', async () => {
    server = []
    setup()
    expect(await screen.findByText('The audit log is empty.')).toBeTruthy()
    expect(screen.queryByText('No entries match these filters.')).toBeNull()
    expect(entryIds()).toEqual([])
  })

  it('no matches is not an empty log, and offers "Clear filters"', async () => {
    setup('/audit?q=zzz')
    expect(await screen.findByText('No entries match these filters.')).toBeTruthy()
    expect(screen.queryByText('The audit log is empty.')).toBeNull()
    expect(screen.getAllByRole('button', { name: 'Clear filters' }).length).toBeGreaterThan(0)
  })

  it('an error is neither of those, and "Try again" asks again', async () => {
    vi.mocked(listAuditLog).mockRejectedValueOnce(new ApiError(500, 'GET /audit failed: 500 Internal Server Error'))
    const { user } = setup()
    expect(await screen.findByText(/Couldn't load the audit log/)).toBeTruthy()
    expect(screen.queryByText('The audit log is empty.')).toBeNull()
    expect(screen.queryByText('No entries match these filters.')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findAllByRole('button', { name: /^Details for entry/ })).toHaveLength(5)
  })
})

describe('a pinned entry', () => {
  it('?entry=N shows that entry, expanded, apart from the filtered list', async () => {
    server = rows(8)
    setup('/audit?entry=4&actor=user')
    const pinned = await screen.findByRole('region', { name: 'Entry 4' })
    expect(await within(pinned).findByRole('group', { name: 'Details of entry 4' })).toBeTruthy()
    expect(listAuditLog).toHaveBeenCalledWith({ before_id: 5, limit: 1 })
  })

  it('shows the crack in the pinned entry too when the line breaks there', async () => {
    server = rows(8)
    vi.mocked(verifyAuditChain).mockResolvedValue({ valid: false, checked_entries: 4, broken_at_id: 4 })
    setup('/audit?entry=4&actor=user')
    const pinned = await screen.findByRole('region', { name: 'Entry 4' })
    expect(await within(pinned).findByText('The line breaks here.')).toBeTruthy()
    expect(pinned.querySelector('[data-crack]')).toBeTruthy()
  })

  it('says so when that entry is not in the log', async () => {
    server = rows(3)
    setup('/audit?entry=99')
    expect(await screen.findByText(/Entry 99 is not in the log/)).toBeTruthy()
  })
})
