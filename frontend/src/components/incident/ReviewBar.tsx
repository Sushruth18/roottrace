import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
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
import { cn } from '@/lib/utils'
import type { FaultCategory, HypothesisView, ReviewVerdict, Service } from '@/types/api'
import { FAULT_CATEGORIES, SERVICES } from '@/types/domain'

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

  const effectiveHypothesisId = hypotheses.some((h) => h.id === selectedHypothesisId)
    ? selectedHypothesisId
    : (hypotheses[0]?.id ?? '')

  const trimmedNote = note.trim()
  const isValid =
    Boolean(effectiveHypothesisId) &&
    (verdict === 'confirm' ||
      (verdict === 'reject' && trimmedNote.length > 0) ||
      (verdict === 'correct' &&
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
        `Hypothesis #${response.hypothesis.rank} marked ${response.hypothesis.status}`,
      )
      setNote('')
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        toast.info('Hypothesis review is not yet available on backend')
      } else {
        toast.error(err instanceof Error ? err.message : 'Failed to submit review')
      }
    }
  }

  return (
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <CardTitle className="text-sm font-medium">Human review</CardTitle>
        <CardDescription>
          Confirm, correct, or reject the ranked root cause before proposing remediation.
        </CardDescription>
      </CardHeader>

      <CardContent>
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
                      #{h.rank} {h.suspected_service} ({h.fault_category})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="grid gap-2">
              <Label>Decision</Label>
              <div className="flex flex-wrap gap-2">
                {(['confirm', 'correct', 'reject'] as const).map((option) => (
                  <Button
                    key={option}
                    type="button"
                    size="sm"
                    variant={verdict === option ? 'default' : 'outline'}
                    onClick={() => setVerdict(option)}
                    className={cn(
                      'capitalize',
                      verdict === option && option === 'reject' && 'bg-muted text-foreground',
                    )}
                  >
                    {option}
                  </Button>
                ))}
              </div>
            </div>
          </div>

          {verdict === 'correct' ? (
            <div className="grid gap-4 rounded-lg border bg-background p-4 sm:grid-cols-2">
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
                      <SelectItem key={svc} value={svc}>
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
                        {cat}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
          ) : null}

          <div className="grid gap-2">
            <Label htmlFor="review-note">
              Note {verdict === 'confirm' ? '(optional)' : '(required)'}
            </Label>
            <Textarea
              id="review-note"
              placeholder={
                verdict === 'correct'
                  ? 'Explain the true origin service/category and supporting signals...'
                  : verdict === 'reject'
                    ? 'Explain why this hypothesis does not match telemetry...'
                    : 'Optional confirmation notes for the audit log...'
              }
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </div>

          <div className="flex justify-end">
            <Button type="submit" disabled={!isValid || reviewMutation.isPending}>
              {reviewMutation.isPending ? 'Saving review...' : 'Submit review'}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  )
}
