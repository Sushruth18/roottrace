import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { sampleCode } from '@/mocks/codefix'
import type { CodeResponse } from '@/types/codefix'
import { CodeContext } from './CodeContext'

afterEach(cleanup)

const change = sampleCode.change!
const location = sampleCode.location!
const full = '0123456789abcdef0123456789abcdef01234567'
const link = (code: CodeResponse) => {
  render(<CodeContext code={code} evidence={[]} onSelectEvidence={() => {}} />)
  return screen.queryByRole('link')
}

it.each(['ec05ac0', full])('links the failing line of release %s on GitHub', (commit) => {
  const a = link({
    ...sampleCode,
    change: { ...change, new_commit: commit },
    location: { ...location, path: 'shoplite/my services/a#b?.py', line: 35 },
  })!
  expect(a.textContent).toBe('View line 35 on GitHub')
  expect(a.getAttribute('href')).toBe(
    `https://github.com/mrudu0510/shoplite/blob/${commit}/shoplite/my%20services/a%23b%3F.py#L35`,
  )
  expect(a.getAttribute('target')).toBe('_blank')
  expect(a.getAttribute('rel')).toBe('noopener noreferrer')
})

it.each<[string, Partial<CodeResponse>]>([
  ['another service', { service: 'order' }],
  ['no service', { service: null }],
  ['a name every object has', { service: 'constructor' }],
  ['an unconfirmed line', { location: { ...location, line_confirmed: false } }],
  ['no location', { location: null }],
  ['no release', { change: null }],
  ['main', { change: { ...change, new_commit: 'main' } }],
  ['HEAD', { change: { ...change, new_commit: 'HEAD' } }],
  ['6 characters', { change: { ...change, new_commit: full.slice(0, 6) } }],
  ['41 characters', { change: { ...change, new_commit: full + '8' } }],
  ['a non-hex character', { change: { ...change, new_commit: 'ec05acg' } }],
  ['text after the commit', { change: { ...change, new_commit: 'ec05ac0 release' } }],
])('shows no link for %s', (_, override) => {
  expect(link({ ...sampleCode, ...override })).toBeNull()
})

const traceback = [
  'Traceback (most recent call last):',
  '  File "/site-packages/framework/app.py", line 35, in handle',
  '    return view(request)',
  '  File "/site-packages/shoplite/services/inventory.py", line 35, in quoted_price',
  '    return price_cents - price_cents * discount_percent // 100',
  "TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'",
].join('\n')
const log = {
  at: '2026-12-01T10:30:00+00:00',
  message: 'quote failed',
  trace_id: 'abc123',
  traceback,
  ending_here: 3,
  tracebacks_total: 4,
}
const heading = 'The log that points to this line'
const show = (override: Partial<typeof location>) =>
  render(
    <CodeContext code={{ ...sampleCode, location: { ...location, ...override } }} evidence={[]} onSelectEvidence={() => {}} />,
  )

it('shows the log under where it failed, with only the frame for this line marked', () => {
  const { container } = show({ log })
  const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
  expect(headings.slice(0, 2)).toEqual(['Where it failed', heading])
  const section = screen.getByRole('heading', { name: heading }).closest('section')!
  for (const text of ['Loki', 'inventory', '1 Dec 2026, 16:00:00 IST', 'abc123', 'quote failed', '3 of 4 tracebacks end at this line'])
    expect(section.textContent).toContain(text)
  expect(section.textContent).toContain('checked against the code at the release commit')
  expect(section.textContent).not.toMatch(/metric/i)
  const marked = [...container.querySelectorAll('[data-frame] code')].map((e) => e.textContent)
  expect(marked).toEqual(traceback.split('\n').slice(3, 5))
})

it('does not claim an unconfirmed line was checked', () => {
  show({ log, line_confirmed: false })
  const section = screen.getByRole('heading', { name: heading }).closest('section')!
  expect(section.textContent).toContain('could not be confirmed')
  expect(section.textContent).not.toContain('checked against the code')
})

it.each([undefined, null])('shows nothing when the log is %s', (missing) => {
  show({ log: missing })
  expect(screen.queryByRole('heading', { name: heading })).toBeNull()
})
