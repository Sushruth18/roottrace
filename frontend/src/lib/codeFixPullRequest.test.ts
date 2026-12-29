import { expect, it } from 'vitest'
import { githubPullUrl } from './codeFixPullRequest'

it('accepts a repository pull request', () => {
  const url = 'https://github.com/team/repo/pull/23'
  expect(githubPullUrl(url)).toBe(url)
})
it.each([
  'javascript:alert(1)',
  'https://github.com.evil.org/a/b/pull/1',
  'https://user@github.com/a/b/pull/1',
  'https://github.com/a/b/pull/1?token=abc',
  'https://github.com/a/b/pull/0',
  'https://github.com/a/b/actions',
])('rejects %s', (url) => {
  expect(githubPullUrl(url)).toBeNull()
})
