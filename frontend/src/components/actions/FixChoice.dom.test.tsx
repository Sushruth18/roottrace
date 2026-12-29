import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'

import { FixChoice } from '@/components/actions/FixChoice'
import { queryKeys } from '@/lib/queries'
import { sampleFix } from '@/mocks/codefix'
import type { CodeFixResponse } from '@/types/codefix'

const run = (ok: boolean, summary: string) => ({ ok, summary, output: '' })

function setup(over: Partial<CodeFixResponse>, open = () => {}) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
  client.setQueryData(queryKeys.codeFix('inv-1'), { ...sampleFix, ...over })
  return render(
    <QueryClientProvider client={client}>
      <FixChoice investigationId="inv-1" onOpenCodeFix={open} />
    </QueryClientProvider>,
  )
}

it('offers both ways only for a proven fix', () => {
  const open = vi.fn()
  const unproven = setup({ status: 'drafted' })
  expect(unproven.container.textContent).toBe('')
  unproven.unmount()
  setup({
    status: 'proven',
    runs: { new_test_before: run(false, '1 failed'), new_test_after: run(true, '1 passed'), all_tests_after: run(true, '9 passed') },
  }, open)
  screen.getByRole('heading', { name: 'Choose how to fix this' })
  screen.getByText('Tested on a separate copy. Not deployed.')
  expect(screen.getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    'New test on original code: Failed — 1 failed',
    'New test after the fix: Passed — 1 passed',
    'All tests after the fix: Passed — 9 passed',
  ])
  screen.getByRole('button', { name: 'View the code change' }).click()
  expect(open).toHaveBeenCalledOnce()
})
