import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { ApiError } from '@/lib/api'
import { useDraft } from '@/lib/drafts'
import { useReviewHypothesis } from '@/lib/queries'
import { humanize } from '@/lib/statusStyles'
import { takeFocusIfLost } from '@/lib/takeFocusIfLost'
import { cn } from '@/lib/utils'
import type { FaultCategory, HypothesisView, ReviewVerdict, Service } from '@/types/api'
import { FAULT_CATEGORIES, SERVICES } from '@/types/domain'

interface ReviewBarProps {
  incidentId: string
  hypothesis: HypothesisView
  /** The answer's own block, on its dark band. */
  last?: boolean
}

// In normal flow like any other content, the last part of the answer.
const LAST = 'mt-auto pt-1'

/** Confirm, Correct and Reject: white on the answer's dark band, the usual ones in the list of other causes. */
const VARIANTS = {
  band: ['chalk', 'line', 'band'],
  plain: ['solid', 'line', 'band'],
} as const

/** One word on the button; which hypothesis it is about is said to screen readers, as every rank has these. */
function Verb({ rank, children }: { rank: number; children: string }) {
  return (
    <span>
      {children} <span className="sr-only">hypothesis {rank}</span>
    </span>
  )
}

/** Review of one hypothesis. Confirm is one click; Correct and Reject open a form first. */
export function ReviewBar({ incidentId, hypothesis, last = false }: ReviewBarProps) {
  const [form, setForm] = useState<'correct' | 'reject' | null>(null)
  // Back returns keyboard focus to the button that opened the form.
  const [closed, setClosed] = useState<'correct' | 'reject' | null>(null)
  const [correctedService, setCorrectedService] = useState<Service | ''>('')
  const [correctedCategory, setCorrectedCategory] = useState<FaultCategory | ''>('')
  const [note, setNote] = useDraft(`review ${hypothesis.id}`)
  // A review this person just saved here: the block says what they decided, not that it was already reviewed.
  const [decided, setDecided] = useState<{
    hypothesisId: string
    verdict: ReviewVerdict
    service: Service | null
    category: FaultCategory | null
  } | null>(null)
  const id = useId()
  const [first, second, third] = VARIANTS[last ? 'band' : 'plain']

  const reviewMutation = useReviewHypothesis(incidentId)

  const allowed = hypothesis.allowed_verdicts
  const locked = allowed !== undefined && allowed.length === 0
  // An answer without proof, or without a cause, names nothing to confirm: it can only be corrected or rejected.
  const confirmable = hypothesis.status !== 'unsupported' && hypothesis.fault_category !== 'unknown'
  const can = (verdict: ReviewVerdict) => (verdict !== 'confirm' || confirmable) && (!allowed || allowed.includes(verdict))
  // The server can withdraw a verdict while its form is open.
  const openForm = form && can(form) ? form : null

  const trimmedNote = note.trim()
  const formComplete =
    trimmedNote.length > 0 &&
    (openForm !== 'correct' || (Boolean(correctedService) && Boolean(correctedCategory)))

  const submit = async (verdict: ReviewVerdict) => {
    try {
      const response = await reviewMutation.mutateAsync({
        hypothesisId: hypothesis.id,
        payload: {
          verdict,
          note: trimmedNote,
          ...(verdict === 'correct'
            ? {
                corrected_service: correctedService as Service,
                corrected_category: correctedCategory as FaultCategory,
              }
            : {}),
        },
      })
      setDecided({
        hypothesisId: hypothesis.id,
        verdict,
        service: verdict === 'correct' ? (correctedService as Service) : null,
        category: verdict === 'correct' ? (correctedCategory as FaultCategory) : null,
      })
      toast.success(
        `Hypothesis ${response.hypothesis.rank} is now ${humanize(response.hypothesis.status)}`,
      )
      setNote('')
      setForm(null)
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        toast.info('Hypothesis review is not yet available on backend')
      } else if (err instanceof ApiError && err.status === 409) {
        toast.info(err.message)
      } else {
        toast.error(err instanceof Error ? err.message : 'The review was not saved')
      }
    }
  }

  const handleFormSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (openForm && formComplete) void submit(openForm)
  }

  // The buttons go once the review is in. Focus goes on to the text that takes their place.
  const showsDecision = locked && decided?.hypothesisId === hypothesis.id
  const decisionRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    if (showsDecision) takeFocusIfLost(decisionRef.current)
  }, [showsDecision])

  if (showsDecision) {
    const rank = hypothesis.rank
    return (
      <p ref={decisionRef} tabIndex={-1} className={cn('text-sm text-ink', last && LAST)}>
        {decided.verdict === 'confirm'
          ? `You confirmed hypothesis ${rank}.`
          : decided.verdict === 'reject'
            ? `You rejected hypothesis ${rank}. The server will not dry-run or approve an action proposed for it.`
            : `You corrected hypothesis ${rank}: the origin is ${decided.service}, ${humanize(decided.category ?? '')}.`}
      </p>
    )
  }

  if (locked) {
    return (
      <p className={cn('text-sm text-ink-muted', last && LAST)}>
        This hypothesis was already reviewed or cannot be reviewed in its current state (
        <span className="text-ink">{humanize(hypothesis.status)}</span>).
      </p>
    )
  }

  const rank = hypothesis.rank

  if (openForm) {
    return (
      <form
        onSubmit={handleFormSubmit}
        aria-label={`${openForm === 'correct' ? 'Correct' : 'Reject'} hypothesis ${rank}`}
        data-review-block=""
        className={cn('flex flex-col gap-3', last && LAST)}
      >
        {openForm === 'correct' ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-service`}>Corrected origin service</Label>
              <Select
                value={correctedService}
                onValueChange={(v) => setCorrectedService(v as Service)}
              >
                <SelectTrigger id={`${id}-service`} className="w-full" autoFocus>
                  <SelectValue placeholder="Select service" />
                </SelectTrigger>
                <SelectContent>
                  {SERVICES.map((svc) => (
                    <SelectItem key={svc} value={svc} translate="no">
                      {svc}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-category`}>Corrected fault category</Label>
              <Select
                value={correctedCategory}
                onValueChange={(v) => setCorrectedCategory(v as FaultCategory)}
              >
                <SelectTrigger id={`${id}-category`} className="w-full">
                  <SelectValue placeholder="Select category" />
                </SelectTrigger>
                <SelectContent>
                  {FAULT_CATEGORIES.map((cat) => (
                    <SelectItem key={cat} value={cat}>
                      {humanize(cat)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
        ) : null}

        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-note`}>Note (required)</Label>
          <Textarea
            id={`${id}-note`}
            autoFocus={openForm === 'reject'}
            placeholder={
              openForm === 'correct'
                ? 'Name the real origin and category, and the signals that show it'
                : 'Explain why this hypothesis does not match the telemetry'
            }
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>

        <div className="flex flex-wrap gap-2.5">
          <Button type="submit" variant={first} size="street" disabled={!formComplete || reviewMutation.isPending}>
            {reviewMutation.isPending
              ? 'Saving review…'
              : openForm === 'correct'
                ? 'Save correction'
                : `Reject hypothesis ${rank}`}
          </Button>
          <Button
            type="button"
            variant={third}
            size="street"
            onClick={() => {
              setClosed(openForm)
              setForm(null)
            }}
          >
            Back
          </Button>
        </div>
      </form>
    )
  }

  return (
    <div data-review-block="" className={cn('flex flex-col gap-3', last && LAST)}>
      <p className="max-w-[60ch] text-[14px] text-ink-muted">
        Review is optional. Rejecting stops its action from being dry-run or approved; correcting the service or the category stops an action that was suggested for the old cause.
      </p>
      {can('confirm') ? (
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-confirm-note`}>Note (optional)</Label>
          <Input
            id={`${id}-confirm-note`}
            placeholder="Anything the audit log should record"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2.5">
        {confirmable ? (
          <Button
            type="button"
            variant={first}
            size="street"
            disabled={!can('confirm') || reviewMutation.isPending}
            onClick={() => void submit('confirm')}
          >
            {reviewMutation.isPending ? 'Saving review…' : <Verb rank={rank}>Confirm</Verb>}
          </Button>
        ) : null}
        <Button
          type="button"
          variant={confirmable ? second : first}
          size="street"
          autoFocus={closed === 'correct'}
          disabled={!can('correct') || reviewMutation.isPending}
          onClick={() => setForm('correct')}
        >
          <Verb rank={rank}>Correct</Verb>
        </Button>
        <Button
          type="button"
          variant={third}
          size="street"
          aria-describedby={`${id}-about`}
          autoFocus={closed === 'reject'}
          disabled={!can('reject') || reviewMutation.isPending}
          onClick={() => setForm('reject')}
        >
          Reject
        </Button>
        {/* Its name stays the one word; screen readers hear which hypothesis as its description. */}
        <span id={`${id}-about`} hidden>
          hypothesis {rank}
        </span>
      </div>
    </div>
  )
}
