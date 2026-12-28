import { Button } from '@/components/ui/button'
import { suspectParts } from '@/lib/challenge'
import { useSecondOpinion } from '@/lib/queries'
import type { HypothesisView, SecondOpinion, SecondOpinionRival } from '@/types/api'

type AiAnswer = Pick<HypothesisView, 'id' | 'suspected_service' | 'fault_category'> | null

const named = (rival: SecondOpinionRival) => {
  const { service, category } = suspectParts({ service: rival.service ?? '', category: rival.category })
  return service ? `${service}, ${category}` : category
}

/** The sentence, and the rival it names if it names one. rivals[].text is not shown: nobody picked a suspect. */
function sentence(opinion: SecondOpinion, answer: AiAnswer): { text: string; rival?: SecondOpinionRival } {
  const { status, compared, equal, rivals } = opinion
  // Among rivals that tie, one about another service: "agrees on the service" must not hide it.
  const rival = rivals.find((r) => r.service !== answer?.suspected_service) ?? rivals[0]
  if (status === 'cannot_compare') return { text: 'Second opinion: not enough evidence to compare.' }
  if (status === 'no_ai_answer') {
    return rival
      ? { text: `Gemini gave no answer. Our checklist points to ${named(rival)}. Check it before you act.`, rival }
      : { text: 'Gemini gave no answer, and our checklist could not single out a suspect.' }
  }
  if (status === 'disagrees' && rival) {
    // "No clear fault" blames no service, whatever the answer carries in that field.
    const sameService = answer?.fault_category !== 'no_clear_fault' && rival.service === answer?.suspected_service
    const first = sameService
      ? `Our checklist agrees on ${rival.service}, but ${suspectParts({ service: '', category: rival.category }).category} fits the stored evidence better.`
      : `Our checklist disagrees: ${named(rival)} fits the stored evidence better.`
    const others = rivals.length - 1
    const tie =
      others === 0 ? '' : ` ${others} other ${others === 1 ? 'suspect fits' : 'suspects fit'} just as well as it.`
    return { text: first + tie, rival }
  }
  const same = equal === 0 ? '' : ` ${equal} ${equal === 1 ? 'fits' : 'fit'} equally well.`
  return {
    text:
      (compared === 1
        ? 'Second opinion: the 1 suspect we could compare does not fit better.'
        : `Second opinion: none of the ${compared} suspects we could compare fits better.`) + same,
  }
}

/**
 * Fixed rules next to the AI's answer (DESIGN.md). Advice only: nothing here touches review or actions, and the
 * answer never waits for it.
 */
export function SecondOpinionLine({
  investigationId,
  answer,
  controls,
  onCompare,
}: {
  /** A finished run, or null: then nothing is asked or shown. */
  investigationId: string | null
  answer: AiAnswer
  /** The id of the challenge band while it is open. */
  controls?: string
  onCompare: (rival: SecondOpinionRival) => void
}) {
  const { data, isError } = useSecondOpinion(investigationId, answer?.id ?? null)
  if (!investigationId || (!data && !isError)) return null
  const { text, rival } = data ? sentence(data, answer) : { text: 'Second opinion unavailable.', rival: undefined }

  return (
    <div data-testid="second-opinion" aria-live="polite" className="mt-6 flex flex-col items-start gap-3">
      <p className="max-w-[60ch] text-base font-bold wrap-anywhere">{text}</p>
      {rival ? (
        <Button type="button" variant="line" size="street" aria-controls={controls} onClick={() => onCompare(rival)}>
          {answer ? 'Compare the two' : 'See the signs'}
        </Button>
      ) : null}
    </div>
  )
}
