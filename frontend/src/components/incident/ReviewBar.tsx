import { useId, useState, type FormEvent } from 'react'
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
import { useReviewHypothesis } from '@/lib/queries'
import { humanize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { FaultCategory, HypothesisView, ReviewVerdict, Service } from '@/types/api'
import { FAULT_CATEGORIES, SERVICES } from '@/types/domain'

interface ReviewBarProps {
  incidentId: string
  hypothesis: HypothesisView
  /**
   * The answer tile's bar: it rests at the bottom of the tile and, at 1100px and up, stays pinned to the
   * viewport bottom while the tile is partly on screen. It must be a direct child of the tile.
   */
  pinned?: boolean
}

// Full tile width and the tile's bottom padding, so the bar rests exactly where the tile ends.
const PINNED =
  'mt-auto pt-1 min-[1100px]:sticky min-[1100px]:bottom-0 min-[1100px]:z-[5] min-[1100px]:-mx-8 min-[1100px]:-mb-8 min-[1100px]:rounded-b-tile min-[1100px]:border-t min-[1100px]:border-line min-[1100px]:bg-tile min-[1100px]:px-8 min-[1100px]:pt-4 min-[1100px]:pb-8'

/** Tells CSS how tall the pinned bar is, so focused content scrolls clear of it. */
function publishBarHeight(bar: HTMLDivElement | null) {
  if (!bar) return
  const root = document.documentElement
  const observer = new ResizeObserver(() => {
    root.style.setProperty('--rt-review-bar-h', `${bar.offsetHeight}px`)
  })
  observer.observe(bar)
  return () => {
    observer.disconnect()
    root.style.removeProperty('--rt-review-bar-h')
  }
}

/** Review of one hypothesis. Confirm is one click; Correct and Reject open a form first. */
export function ReviewBar({ incidentId, hypothesis, pinned = false }: ReviewBarProps) {
  const [form, setForm] = useState<'correct' | 'reject' | null>(null)
  // Back returns keyboard focus to the button that opened the form.
  const [closed, setClosed] = useState<'correct' | 'reject' | null>(null)
  const [correctedService, setCorrectedService] = useState<Service | ''>('')
  const [correctedCategory, setCorrectedCategory] = useState<FaultCategory | ''>('')
  const [note, setNote] = useState('')
  const id = useId()

  const reviewMutation = useReviewHypothesis(incidentId)

  const allowed = hypothesis.allowed_verdicts
  const locked = allowed !== undefined && allowed.length === 0
  const can = (verdict: ReviewVerdict) => !allowed || allowed.includes(verdict)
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

  if (locked) {
    return (
      <p className={cn('text-sm text-ink-muted', pinned && 'mt-auto pt-1')}>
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
        className={cn('flex flex-col gap-3', pinned && 'mt-auto pt-1')}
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
          <Button type="submit" disabled={!formComplete || reviewMutation.isPending}>
            {reviewMutation.isPending
              ? 'Saving review…'
              : openForm === 'correct'
                ? 'Save correction'
                : `Reject hypothesis ${rank}`}
          </Button>
          <Button
            type="button"
            variant="ghost"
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
    <div
      ref={pinned ? publishBarHeight : undefined}
      className={cn('flex flex-col gap-3', pinned && PINNED)}
    >
      <p className="text-[13px] text-ink-muted">
        Confirm, correct or reject the ranked root cause before any remediation is proposed.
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
        <Button
          type="button"
          disabled={!can('confirm') || reviewMutation.isPending}
          onClick={() => void submit('confirm')}
        >
          {reviewMutation.isPending ? 'Saving review…' : `Confirm hypothesis ${rank}`}
        </Button>
        <Button
          type="button"
          variant="outline"
          autoFocus={closed === 'correct'}
          disabled={!can('correct') || reviewMutation.isPending}
          onClick={() => setForm('correct')}
        >
          Correct hypothesis {rank}
        </Button>
        <Button
          type="button"
          variant="ghost"
          autoFocus={closed === 'reject'}
          disabled={!can('reject') || reviewMutation.isPending}
          onClick={() => setForm('reject')}
        >
          Reject
        </Button>
      </div>
    </div>
  )
}
