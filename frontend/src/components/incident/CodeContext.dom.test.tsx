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
