import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { findPastCases, type Knowledge } from '@/lib/knowledge'
import type { CodeFixResponse, CodeResponse } from '@/types/codefix'
import { KnowledgeGraph } from './KnowledgeGraph'

interface Props {
  incidentId: string | undefined
  investigationId: string
  code: CodeResponse
  fix: CodeFixResponse | null
}

/** Loads nothing until asked, so opening the tab costs no extra request. */
export function KnowledgePanel({ incidentId, investigationId, code, fix }: Props) {
  const [open, setOpen] = useState(false)
  const past = useQuery<Knowledge>({
    queryKey: ['knowledge', investigationId],
    queryFn: () => findPastCases({ incidentId, investigationId, code }),
    enabled: open,
    retry: false,
  })
  return (
    <section className="min-w-0 space-y-4" aria-label="Incident knowledge">
      <h2 className="type-street-heading">Have we seen this before?</h2>
      {!open && (
        <Button variant="line" size="street" onClick={() => setOpen(true)}>
          Show knowledge graph
        </Button>
      )}
      {open && past.isLoading && <p role="status">Checking earlier incidents…</p>}
      {past.isError && (
        <p role="alert">
          Could not check earlier incidents.{' '}
          <Button variant="line" onClick={() => void past.refetch()}>
            Retry
          </Button>
        </p>
      )}
      {past.data && (
        <>
          <p role="status" className="font-bold">
            {summary(past.data)}
          </p>
          <KnowledgeGraph
            incidentId={incidentId ?? 'This incident'}
            code={code}
            fix={fix}
            cases={past.data.cases}
          />
          {past.data.cases.map((c) => (
            <p key={c.incidentId}>
              <a className="underline" href={`/incidents/${c.incidentId}?tab=code-fix`}>
                {c.incidentId}
              </a>
              {c.match === 'same' ? ' — same failure. ' : ' — similar code, check the differences. '}
              Proven fix: {c.fix.explanation}
            </p>
          ))}
          <p className="text-base">
            Exact comparison of stored records: service, file, function, exception, trigger and
            release. A match is a lead to check; it approves and changes nothing.
          </p>
        </>
      )}
    </section>
  )
}

function summary({ cases, checked, unreadable }: Knowledge) {
  const same = cases.filter((c) => c.match === 'same').length
  const similar = cases.length - same
  const skipped = unreadable ? ` ${unreadable} could not be read.` : ''
  if (!cases.length)
    return `No proven fix for this failure in the last ${checked} earlier incidents.${skipped}`
  return `Seen before: ${same} same, ${similar} similar, out of ${checked} earlier incidents.${skipped}`
}
