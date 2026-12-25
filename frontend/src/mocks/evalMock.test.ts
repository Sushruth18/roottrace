// Mock mode shows the report the app ships with, the same as the live page: never invented numbers.
import { expect, it } from 'vitest'

import { getEvalResults } from '@/lib/api'
import { USE_MOCKS } from '@/lib/config'
import { getStaticEvalResults } from '@/lib/evalStatic'
import { realReport, summaryOf } from '@/test/evalFixtures'

it('serves the bundled report in mock mode', async () => {
  expect(USE_MOCKS).toBe(true)
  const report = (await getEvalResults())!
  expect(report).toEqual(getStaticEvalResults())
  expect(report.eval_id).toBe(realReport().eval_id)
  expect(summaryOf(report, 'RT').top1.all).toEqual({ correct: 6, total: 11 })
})
