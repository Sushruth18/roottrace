import { CitationChip, MechanismText } from '@/components/incident/CitationChip'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import type {
  CitationVerification,
  Confidence,
  HypothesisStatus,
  HypothesisView,
} from '@/types/api'

const HYPOTHESIS_STATUS_STYLES: Record<HypothesisStatus, string> = {
  proposed: 'border-ai/50 bg-ai/10 text-ai',
  evidence_verified: 'border-primary text-primary',
  unsupported: 'border-warning/50 bg-warning/10 text-warning',
  human_confirmed: 'border-primary bg-primary text-primary-foreground',
  human_rejected: 'border-border bg-muted text-muted-foreground',
  human_corrected: 'border-border bg-muted text-muted-foreground',
  confirmed_by_remediation: 'border-healthy/50 bg-healthy/10 text-healthy',
  remediation_inconclusive: 'border-warning/50 bg-warning/10 text-warning',
}

const HYPOTHESIS_STATUS_LABELS: Record<HypothesisStatus, string> = {
  proposed: 'Proposed',
  evidence_verified: 'Evidence-verified',
  unsupported: 'Unsupported',
  human_confirmed: 'Human-confirmed',
  human_rejected: 'Human-rejected',
  human_corrected: 'Human-corrected',
  confirmed_by_remediation: 'Confirmed-by-remediation',
  remediation_inconclusive: 'Remediation-inconclusive',
}

const CONFIDENCE_STYLES: Record<Confidence, string> = {
  high: 'border-primary/50 text-primary',
  medium: 'border-warning/50 text-warning',
  low: 'border-border text-muted-foreground',
}

interface HypothesisCardProps {
  hypothesis: HypothesisView
  model: string | null
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

export function HypothesisCard({
  hypothesis,
  model,
  validEvidenceIds,
  onSelectEvidence,
}: HypothesisCardProps) {
  const supporting = hypothesis.supporting_evidence.filter(
    (c) => validEvidenceIds.has(c.evidence_id) && c.verification !== 'hallucinated',
  )
  const contradicting = hypothesis.contradicting_evidence.filter(
    (c) => validEvidenceIds.has(c.evidence_id) && c.verification !== 'hallucinated',
  )

  const verificationById = new Map<string, CitationVerification>()
  for (const c of supporting) {
    verificationById.set(c.evidence_id, c.verification)
  }
  for (const c of contradicting) {
    if (!verificationById.has(c.evidence_id)) {
      verificationById.set(c.evidence_id, c.verification)
    }
  }

  return (
    <Card className="gap-4 border-l-2 border-l-ai">
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-medium text-muted-foreground">
              #{hypothesis.rank}
            </span>
            <Badge variant="outline" className="border-critical/50 font-mono text-xs text-critical">
              origin: {hypothesis.suspected_service}
            </Badge>
            <Badge variant="outline" className="font-mono text-xs text-foreground">
              {hypothesis.fault_category}
            </Badge>
            <Badge
              variant="outline"
              className={cn('capitalize', CONFIDENCE_STYLES[hypothesis.confidence])}
            >
              confidence: {hypothesis.confidence}
            </Badge>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline" className="border-ai/50 font-mono text-xs text-ai">
              {model ?? '—'}
            </Badge>
            <Badge variant="outline" className={HYPOTHESIS_STATUS_STYLES[hypothesis.status]}>
              {HYPOTHESIS_STATUS_LABELS[hypothesis.status]}
            </Badge>
          </div>
        </div>
      </CardHeader>

      <CardContent className="flex flex-col gap-4">
        <div className="space-y-2">
          <p className="text-xs font-medium text-muted-foreground">Mechanism</p>
          <MechanismText
            text={hypothesis.mechanism}
            validEvidenceIds={validEvidenceIds}
            verificationById={verificationById}
            onSelectEvidence={onSelectEvidence}
          />
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-2 rounded-lg border bg-background p-4">
            <p className="text-xs font-medium text-muted-foreground">Why cause, not correlation</p>
            <p className="text-sm text-foreground">
              {hypothesis.causality_note ?? 'Not reported by backend'}
            </p>
          </div>
          <div className="space-y-2 rounded-lg border bg-background p-4">
            <p className="text-xs font-medium text-muted-foreground">Confirm by</p>
            <p className="text-sm text-foreground">
              {hypothesis.confirm_by ?? 'Not reported by backend'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap gap-4 rounded-lg border bg-background px-4 py-2 font-mono text-xs text-muted-foreground">
          {hypothesis.confidence_breakdown ? (
            <>
              <span>
                verified: {Math.round(hypothesis.confidence_breakdown.verified_share * 100)}%
              </span>
              <span>
                agreement: {Math.round(hypothesis.confidence_breakdown.scorer_agreement * 100)}%
              </span>
              <span>
                coverage: {Math.round(hypothesis.confidence_breakdown.coverage * 100)}%
              </span>
              <span>
                contradiction penalty:{' '}
                {Math.round(hypothesis.confidence_breakdown.contradiction_penalty * 100)}%
              </span>
              <span>model label: {hypothesis.confidence_breakdown.model_label}</span>
            </>
          ) : (
            <span>confidence breakdown: Not reported by backend</span>
          )}
        </div>

        {hypothesis.review || hypothesis.review_note || hypothesis.corrected_service ? (
          <div className="space-y-2 rounded-lg border bg-muted p-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="font-medium text-foreground">Responder review note</p>
              {hypothesis.review ? (
                <span className="font-mono text-muted-foreground">
                  {hypothesis.review.user.name} ·{' '}
                  {hypothesis.review.at.replace('T', ' ').slice(0, 19)}Z
                </span>
              ) : null}
            </div>
            {hypothesis.corrected_service || hypothesis.corrected_category ? (
              <p className="font-mono text-muted-foreground">
                corrected: {hypothesis.corrected_service ?? '—'} ·{' '}
                {hypothesis.corrected_category ?? '—'}
              </p>
            ) : null}
            {hypothesis.review_note ? (
              <p className="text-sm text-foreground">{hypothesis.review_note}</p>
            ) : null}
          </div>
        ) : null}

        <Separator />

        <div className="space-y-2">
          <p className="text-xs font-medium text-muted-foreground">
            Supporting evidence ({supporting.length})
          </p>
          {supporting.length === 0 ? (
            <p className="text-xs text-muted-foreground">No verified supporting citations.</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {supporting.map((citation) => (
                <li
                  key={`${citation.evidence_id}-${citation.claim}`}
                  className="flex flex-wrap items-start gap-2 text-sm"
                >
                  <CitationChip
                    evidenceId={citation.evidence_id}
                    validEvidenceIds={validEvidenceIds}
                    verification={citation.verification}
                    onSelect={onSelectEvidence}
                  />
                  <span className="text-foreground">{citation.claim}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        {contradicting.length > 0 ? (
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">
              Contradicting evidence ({contradicting.length})
            </p>
            <ul className="flex flex-col gap-2">
              {contradicting.map((citation) => (
                <li
                  key={`${citation.evidence_id}-${citation.claim}`}
                  className="flex flex-wrap items-start gap-2 text-sm"
                >
                  <CitationChip
                    evidenceId={citation.evidence_id}
                    validEvidenceIds={validEvidenceIds}
                    verification={citation.verification}
                    onSelect={onSelectEvidence}
                  />
                  <span className="text-foreground">{citation.claim}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}
