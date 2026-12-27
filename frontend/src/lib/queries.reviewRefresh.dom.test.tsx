// A review can stop an action, and only the server says so: the actions are read again after one.
import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { expect, it, vi } from 'vitest'

import { queryKeys, useReviewHypothesis } from '@/lib/queries'
import { s7IncidentId, s7Investigation } from '@/mocks/s7'

it('a saved review reads the actions again', async () => {
  const client = new QueryClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
  const { result } = renderHook(() => useReviewHypothesis(s7IncidentId), { wrapper })
  await act(() => result.current.mutateAsync({ hypothesisId: s7Investigation.hypotheses[0].id, payload: { verdict: 'reject', note: 'No.' } }))
  expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.actions(s7IncidentId) })
})
