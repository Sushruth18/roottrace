import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { Section } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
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

const VERDICT_LABELS: Record<ReviewVerdict, string> = {
  confirm: 'Confirm',
  correct: 'Correct',
  reject: 'Reject',
}

interface ReviewBarProps {
  incidentId: string
  hypotheses: HypothesisView[]
}

export function ReviewBar({ incidentId, hypotheses }: ReviewBarProps) {
  const defaultId = hypotheses[0]?.id ?? ''
  const [selectedHypothesisId, setSelectedHypothesisId] = useState(defaultId)
  const [verdict, setVerdict] = useState<ReviewVerdict>('confirm')
  const [correctedService, setCorrectedService] = useState<Service | ''>('')
  const [correctedCategory, setCorrectedCategory] = useState<FaultCategory | ''>('')
  const [note, setNote] = useState('')

  const reviewMutation = useReviewHypothesis(incidentId)

  const selectedHypothesis =
    hypotheses.find((h) => h.id === selectedHypothesisId) ?? hypotheses[0]
  const effectiveHypothesisId = selectedHypothesis?.id ?? ''
  const allowedVerdicts = selectedHypothesis?.allowed_verdicts
  const reviewLocked = allowedVerdicts !== undefined && allowedVerdicts.length === 0
  const effectiveVerdict: ReviewVerdict =
    allowedVerdicts && allowedVerdicts.length > 0 && !allowedVerdicts.includes(verdict)
      ? allowedVerdicts[0]
      : verdict

  const trimmedNote = note.trim()
  const isValid =
    Boolean(effectiveHypothesisId) &&
    !reviewLocked &&
    (effectiveVerdict === 'confirm' ||
      (effectiveVerdict === 'reject' && trimmedNote.length > 0) ||
      (effectiveVerdict === 'correct' &&
        Boolean(correctedService) &&
        Boolean(correctedCategory) &&
        trimmedNote.length > 0))

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!isValid) return

    try {
      const response = await reviewMutation.mutateAsync({
        hypothesisId: effectiveHypothesisId,
        payload: {
          verdict: effectiveVerdict,
          note: trimmedNote,
          ...(effectiveVerdict === 'correct'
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

  const submitLabel =
    effectiveVerdict === 'confirm'
      ? `Confirm hypothesis ${selectedHypothesis?.rank ?? ''}`.trim()
      : effectiveVerdict === 'reject'
        ? `Reject hypothesis ${selectedHypothesis?.rank ?? ''}`.trim()
        : 'Save correction'

  return (
    <Section
      title="Human review"
      description="Confirm, correct or reject the ranked root cause before any remediation is proposed."
    >
        <form onSubmit={handleSubmit} className="grid gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="review-hypothesis">Target hypothesis</Label>
              <Select value={effectiveHypothesisId} onValueChange={setSelectedHypothesisId}>
                <SelectTrigger id="review-hypothesis" className="w-full">
                  <SelectValue placeholder="Select hypothesis" />
                </SelectTrigger>
                <SelectContent>
                  {hypotheses.map((h) => (
                    <SelectItem key={h.id} value={h.id}>
                      Rank {h.rank}: {h.suspected_service}, {humanize(h.fault_category)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="grid gap-2">
              <Label>Decision</Label>
              <div className="flex flex-wrap gap-2">
                {(['confirm', 'correct', 'reject'] as const).map((option) => {
                  const isAllowed = !allowedVerdicts || allowedVerdicts.includes(option)
                  const isSelected = effectiveVerdict === option && isAllowed
                  return (
                    <Button
                      key={option}
                      type="button"
                      size="sm"
                      variant={isSelected ? 'default' : 'outline'}
                      disabled={!isAllowed}
                      onClick={() => setVerdict(option)}
                      className={cn(isSelected && option === 'reject' && 'bg-ink text-ground')}
                    >
                      {VERDICT_LABELS[option]}
                    </Button>
                  )
                })}
              </div>
            </div>
          </div>

          {reviewLocked ? (
            <p className="text-sm text-muted-foreground">
              This hypothesis was already reviewed or cannot be reviewed in its current state (
              <span className="text-foreground">
                {selectedHypothesis ? humanize(selectedHypothesis.status) : 'unknown'}
              </span>
              ).
            </p>
          ) : (
            <>
              {effectiveVerdict === 'correct' ? (
                <div className="grid gap-4 border-l-2 border-ink-muted pl-4 sm:grid-cols-2">
                  <div className="grid gap-2">
                    <Label htmlFor="corrected-service">Corrected origin service</Label>
                    <Select
                      value={correctedService}
                      onValueChange={(v) => setCorrectedService(v as Service)}
                    >
                      <SelectTrigger id="corrected-service" className="w-full">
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

                  <div className="grid gap-2">
                    <Label htmlFor="corrected-category">Corrected fault category</Label>
                    <Select
                      value={correctedCategory}
                      onValueChange={(v) => setCorrectedCategory(v as FaultCategory)}
                    >
                      <SelectTrigger id="corrected-category" className="w-full">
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

              <div className="grid gap-2">
                <Label htmlFor="review-note">
                  Note {effectiveVerdict === 'confirm' ? '(optional)' : '(required)'}
                </Label>
                <Textarea
                  id="review-note"
                  placeholder={
                    effectiveVerdict === 'correct'
                      ? 'Name the real origin and category, and the signals that show it'
                      : effectiveVerdict === 'reject'
                        ? 'Explain why this hypothesis does not match the telemetry'
                        : 'Anything the audit log should record about this confirmation'
                  }
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              </div>

              <div className="flex justify-end">
                <Button type="submit" disabled={!isValid || reviewMutation.isPending}>
                  {reviewMutation.isPending ? 'Saving review…' : submitLabel}
                </Button>
              </div>
            </>
          )}
        </form>
    </Section>
  )
}
