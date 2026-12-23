// The Audit page: chain banner, ruled table, URL filters, older entries, and its states.
// The API module is mocked: these tests send no request anywhere.
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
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
      <RouterProvider router={router} />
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
    expect(await within(banner()).findByText(/Checking the audit chain/)).toBeTruthy()
    expect(within(banner()).queryByText(/intact/i)).toBeNull()
  })

  it('shows "Audit chain intact, N entries checked" with the time of the check, in neutral ink', async () => {
    setup()
    const b = banner()
    expect(await within(b).findByText('Audit chain intact, 43 entries checked')).toBeTruthy()
    expect(within(b).getByText(/Last checked/).textContent).toMatch(/^Last checked \d{1,2} [A-Z][a-z]{2} \d{4}, \d\d:\d\d:\d\d IST$/)
    // DESIGN.md: green is for verified citations and remediation only.
    expect(b.className).not.toMatch(/healthy|green/)
    expect(b.innerHTML).not.toMatch(/healthy|green/)
  })

  it('shows "Audit chain broken at entry N" as critical, with a link that shows that entry', async () => {
    vi.mocked(verifyAuditChain).mockResolvedValue({ valid: false, checked_entries: 4, broken_at_id: 4 })
    server = rows(8)
    const { router, user } = setup()
    const b = banner()
    expect(await within(b).findByText('Audit chain broken at entry 4')).toBeTruthy()
    expect(within(b).getByRole('alert')).toBeTruthy()
    expect(within(b).queryByText(/intact/i)).toBeNull()
    await user.click(within(b).getByRole('link', { name: 'Show entry 4' }))
    expect(search(router).get('entry')).toBe('4')
    const pinned = await screen.findByRole('region', { name: 'Entry 4' })
    expect(await within(pinned).findByRole('group', { name: 'Details of entry 4' })).toBeTruthy()
    expect(listAuditLog).toHaveBeenCalledWith({ before_id: 5, limit: 1 })
  })

  it('says "Couldn\'t check the chain" when the request fails, and never looks intact', async () => {
    vi.mocked(verifyAuditChain).mockRejectedValue(new ApiError(500, 'GET /audit/verify failed: 500'))
    setup()
    const b = banner()
    expect(await within(b).findByText("Couldn't check the chain")).toBeTruthy()
    expect(within(b).queryByText(/intact/i)).toBeNull()
    expect(within(b).queryByText(/entries checked/)).toBeNull()
    expect(screen.queryByText(/Audit chain intact/)).toBeNull()
  })

  it('does not call an answer without the expected fields intact', async () => {
    vi.mocked(verifyAuditChain).mockResolvedValue({} as AuditVerifyResult)
    setup()
    expect(await within(banner()).findByText("Couldn't check the chain")).toBeTruthy()
  })

  it('"Check again" asks again and shows the new answer, not the old one, meanwhile', async () => {
    const { user } = setup()
    await within(banner()).findByText('Audit chain intact, 43 entries checked')
    let release: (v: AuditVerifyResult) => void = () => {}
    vi.mocked(verifyAuditChain).mockReturnValue(new Promise((r) => (release = r)))
    await user.click(within(banner()).getByRole('button', { name: 'Check again' }))
    expect(await within(banner()).findByText(/Checking the audit chain/)).toBeTruthy()
    expect(within(banner()).queryByText(/intact/i)).toBeNull()
    release({ valid: false, checked_entries: 44, broken_at_id: 44 })
    expect(await within(banner()).findByText('Audit chain broken at entry 44')).toBeTruthy()
    expect(verifyAuditChain).toHaveBeenCalledTimes(2)
  })

  it('a failed re-check replaces an earlier "intact"', async () => {
    const { user } = setup()
    await within(banner()).findByText('Audit chain intact, 43 entries checked')
    vi.mocked(verifyAuditChain).mockRejectedValue(new ApiError(503, 'down'))
    await user.click(within(banner()).getByRole('button', { name: 'Check again' }))
    expect(await within(banner()).findByText("Couldn't check the chain")).toBeTruthy()
    expect(within(banner()).queryByText(/intact/i)).toBeNull()
  })

  it('is not changed by the filters: they neither ask again nor alter it', async () => {
    const { user } = setup('/audit?actor=user&q=nothing-matches')
    await within(banner()).findByText('Audit chain intact, 43 entries checked')
    expect(verifyAuditChain).toHaveBeenCalledTimes(1)
    expect(vi.mocked(verifyAuditChain).mock.calls[0]).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Clear filters' }))
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(verifyAuditChain).toHaveBeenCalledTimes(1)
    expect(within(banner()).getByText('Audit chain intact, 43 entries checked')).toBeTruthy()
  })

  it('works when the list fails, and the list works when the check fails', async () => {
    vi.mocked(listAuditLog).mockRejectedValue(new ApiError(500, 'boom'))
    const first = setup()
    expect(await within(banner()).findByText('Audit chain intact, 43 entries checked')).toBeTruthy()
    expect(await screen.findByText(/Couldn't load the audit log/)).toBeTruthy()
    first.router.dispose()
    document.body.innerHTML = ''

    vi.mocked(listAuditLog).mockImplementation(async () => rows(3))
    vi.mocked(verifyAuditChain).mockRejectedValue(new ApiError(500, 'boom'))
    setup()
    expect(await screen.findAllByRole('button', { name: /^Details for entry/ })).toHaveLength(3)
    expect(await within(banner()).findByText("Couldn't check the chain")).toBeTruthy()
  })
})

describe('table', () => {
  it('lists newest first with time (IST), actor, event, entity and entity ID', async () => {
    server = [row(1), row(2, { actor: 'user', event: 'hypothesis.reviewed', entity: 'hypothesis' }), row(3)]
    setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(entryIds()).toEqual([3, 2, 1])
    const table = screen.getByRole('table')
    const heads = within(table).getAllByRole('columnheader').map((h) => h.textContent)
    expect(heads).toEqual(expect.arrayContaining(['Time (IST)', 'Actor', 'Event', 'Entity', 'Entity ID']))
    const second = within(table).getAllByRole('row')[2] // header, entry 3, entry 2
    expect(within(second).getByText('13 Dec 2026, 18:30:02 IST')).toBeTruthy()
    expect(within(second).getByText('user')).toBeTruthy()
    expect(within(second).getByText('hypothesis.reviewed')).toBeTruthy()
    expect(within(second).getByText('hypothesis')).toBeTruthy()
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
    expect((screen.getByLabelText('Entity') as HTMLInputElement).value).toBe('action')
    expect((screen.getByLabelText('Search') as HTMLInputElement).value).toBe('dry')
    expect((screen.getByLabelText('Since (IST)') as HTMLInputElement).value).toBe('2026-12-13')
    expect(screen.getByRole('combobox', { name: 'Actor' }).textContent).toMatch(/executor/i)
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
    expect(screen.getByRole('combobox', { name: 'Actor' }).textContent).toBe('nobody')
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
    await user.type(screen.getByLabelText('Entity'), 'action')
    await user.type(screen.getByLabelText('Since (IST)'), '2026-12-13')
    await waitFor(() => expect(search(router).get('entity')).toBe('action'))
    await waitFor(() => expect(search(router).get('since')).toBe('2026-12-13'))
    await waitFor(() =>
      expect(listAuditLog).toHaveBeenLastCalledWith({ entity: 'action', since: '2026-12-12T18:30:00Z', limit: AUDIT_PAGE_SIZE }),
    )
  })

  it('"Clear filters" removes them from the URL and the fields, and is absent without filters', async () => {
    const { router, user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull()
    router.navigate('/audit?actor=executor&q=dry&entity=action')
    await user.click(await screen.findByRole('button', { name: 'Clear filters' }))
    expect(router.state.location.search).toBe('')
    await waitFor(() => expect((screen.getByLabelText('Search') as HTMLInputElement).value).toBe(''))
    expect((screen.getByLabelText('Entity') as HTMLInputElement).value).toBe('')
  })

  it('offers only the four known actors, and does not build the entity list from loaded rows', async () => {
    const { user } = setup()
    await screen.findAllByRole('button', { name: /^Details for entry/ })
    await user.click(screen.getByRole('combobox', { name: 'Actor' }))
    const options = (await screen.findAllByRole('option')).map((o) => o.textContent)
    expect(options).toEqual(['All actors', 'User', 'System', 'Gemini', 'Executor'])
    expect(screen.getByLabelText('Entity').tagName).toBe('INPUT') // free text: any entity can be typed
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
    expect(within(banner()).getByText('Audit chain intact, 43 entries checked')).toBeTruthy()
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
    expect(screen.queryByRole('table')).toBeNull()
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

  it('says so when that entry is not in the log', async () => {
    server = rows(3)
    setup('/audit?entry=99')
    expect(await screen.findByText(/Entry 99 is not in the log/)).toBeTruthy()
  })
})
