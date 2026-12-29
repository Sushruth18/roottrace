import { useQuery } from '@tanstack/react-query'

import { Band, StreetColumn } from '@/components/street/Band'
import { Button } from '@/components/ui/button'
import { getCodeFix } from '@/lib/api'
import { USE_MOCKS } from '@/lib/config'
import { queryKeys } from '@/lib/queries'

const TESTS = [
  ['new_test_before', 'New test on original code'],
  ['new_test_after', 'New test after the fix'],
  ['all_tests_after', 'All tests after the fix'],
] as const

/** Rollback or code change, once the code fix is proven. It only reads: nothing here runs anything. */
export function FixChoice({ investigationId, onOpenCodeFix }: { investigationId: string; onOpenCodeFix: () => void }) {
  const { data: fix } = useQuery({
    queryKey: queryKeys.codeFix(investigationId),
    queryFn: () => getCodeFix(investigationId),
    enabled: !!investigationId,
    retry: false,
  })
  if (fix?.status !== 'proven') return null
  const card = 'flex min-w-0 flex-col gap-3 rounded-chip border-2 border-line-strong bg-tile p-5'
  return (
    <Band tone="paper">
      <StreetColumn className="flex flex-col gap-4 py-8 wrap-anywhere">
        <h2 className="type-street-heading">Choose how to fix this</h2>
        {USE_MOCKS && <strong>Sample data — simulated proof</strong>}
        <div className="grid gap-4 md:grid-cols-2">
          <section className={card}>
            <h3 className="text-xl font-bold">Roll back the release</h3>
            <p>Stops the errors now, but removes the release's feature.</p>
            <p>Run it with the dry run and approval below.</p>
          </section>
          <section className={card}>
            <h3 className="text-xl font-bold">Change the code</h3>
            <p>Keeps the feature.</p>
            <p>{fix.explanation}</p>
            <ul className="space-y-1">
              {TESTS.map(([key, label]) => {
                const run = fix.runs[key]
                return (
                  <li key={key}>
                    <strong>{label}:</strong>{' '}
                    {run ? `${run.ok ? 'Passed' : 'Failed'} — ${run.summary}` : 'No result'}
                  </li>
                )
              })}
            </ul>
            <p className="font-bold">Tested on a separate copy. Not deployed.</p>
            <Button variant="line" className="self-start" onClick={onOpenCodeFix}>
              View the code change
            </Button>
          </section>
        </div>
      </StreetColumn>
    </Band>
  )
}
