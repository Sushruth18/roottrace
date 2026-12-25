// Run from frontend/: node --test "src/**/*.test.mjs"
// The Inbox says when an open incident closes by itself. The API does not publish that time, so the number is a
// copy: this fails when the backend's own changes.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')

test('the Inbox says the same closing time as the backend', () => {
  const backend = /^DEFAULT_AUTO_CLOSE_GRACE = timedelta\(minutes=(\d+)\)$/m.exec(
    read('../../../backend/app/investigations/service.py'),
  )
  const here = /export const AUTO_CLOSE_GRACE_MIN = (\d+)/.exec(read('./alertGrouping.ts'))
  assert.ok(backend, 'DEFAULT_AUTO_CLOSE_GRACE is no longer written as timedelta(minutes=…)')
  assert.equal(here?.[1], backend[1])
})
