import { Button } from '@/components/ui/button'
import { codeTriggerValue } from '@/lib/codeTriggerValue'
import { USE_MOCKS } from '@/lib/config'
import { useInvestigationCode } from '@/lib/queries'
import { answerOf } from '@/lib/trustLine'
import type { HypothesisView } from '@/types/api'

export function DiagnosisCodeReference({
  id,
  answer,
  onOpen,
}: {
  id: string
  answer: HypothesisView
  onOpen: () => void
}) {
  const { data, isError } = useInvestigationCode(id)
  if (
    isError ||
    !data?.location ||
    data.status === 'unavailable' ||
    answer.rank !== 1 ||
    data.service !== answerOf(answer).service
  )
    return null
  const { location, trigger } = data
  return (
    <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-line pt-4 text-base wrap-anywhere">
      <p>
        {USE_MOCKS && <strong>Sample data — </strong>}
        {location.line_confirmed ? (
          <>
            Fails at{' '}
            <code>
              {location.path}:{location.line}
            </code>
            .
          </>
        ) : (
          <>
            Related code, line not confirmed. <code>{location.path}</code>
          </>
        )}
        {trigger && (
          <>
            {' '}
            <code>{trigger.field}</code> is{' '}
            <code className="whitespace-pre-wrap">{codeTriggerValue(trigger.value)}</code>.
          </>
        )}
      </p>
      {data.status === 'partial' && <p className="basis-full">Partial code information — {data.reason}</p>}
      <Button variant="line" size="street" type="button" onClick={onOpen}>
        View Code Fix
      </Button>
    </div>
  )
}
