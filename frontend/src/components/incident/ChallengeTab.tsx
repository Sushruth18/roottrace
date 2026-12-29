import { ChallengeFrame, ChallengeSection } from '@/components/incident/ChallengeSection'
import { RetryButton } from '@/components/layout/Section'
import { challengeTarget, readForm, writeForm } from '@/lib/challenge'
import { useDraft } from '@/lib/drafts'
import { earlierRunLabel } from '@/lib/earlierAnswer'
import { runIsActive, type RunState } from '@/lib/investigationRun'
import { OpenEvidenceContext, type SelectEvidence } from '@/lib/openEvidence'
import type { Investigation } from '@/types/api'

const FINISHED = ['done', 'degraded', 'failed']

/** The workspace's Challenge tab: the form and its results, or one sentence on why there is nothing to challenge. */
export function ChallengeTab({
  investigation,
  earlier = null,
  run,
  loading = false,
  loadFailed = false,
  onRetryLoad,
  selectedEvidenceId = null,
  earlierOpenEvidence = null,
  onSelectEvidence,
  onSelectEarlierEvidence,
}: {
  investigation: Investigation | null
  /** The newest earlier run, kept when the latest one ended without an answer. */
  earlier?: Investigation | null
  run: RunState
  loading?: boolean
  loadFailed?: boolean
  onRetryLoad: () => void
  selectedEvidenceId?: string | null
  earlierOpenEvidence?: string | null
  onSelectEvidence: SelectEvidence
  onSelectEarlierEvidence: SelectEvidence
}) {
  const busy =
    (investigation !== null && !FINISHED.includes(investigation.status)) ||
    (runIsActive(run) && run.investigationId !== investigation?.id)
  const { challenged, earlierShown, answer } = challengeTarget(investigation, earlier, busy)
  // Kept per run and answer: a new one starts with nothing picked, and another tab does not lose the pick.
  const [formText, setFormText] = useDraft(`challenge ${challenged?.id ?? ''} ${answer?.id ?? ''}`)

  if (!challenged) {
    const failed = !busy && !investigation && loadFailed
    const why = busy
      ? 'The investigation is still running, so there is no finished run to challenge yet.'
      : investigation
        ? 'This run left no answer and no stored evidence, so there is nothing to check a suspect against.'
        : failed
          ? 'The diagnosis could not be loaded, so there is nothing to challenge yet.'
          : loading
            ? 'Loading diagnosis…'
            : 'This incident has no investigation yet, so there is nothing to challenge.'
    return (
      <ChallengeFrame title="Challenge the AI's answer">
        <p className="max-w-[62ch] text-[20px]">{why}</p>
        {failed ? (
          <div>
            <RetryButton onRetry={onRetryLoad} />
          </div>
        ) : null}
      </ChallengeFrame>
    )
  }

  const form = (
    <ChallengeSection
      investigationId={challenged.id}
      answer={answer}
      form={readForm(formText)}
      onChange={(next) => setFormText(writeForm(next))}
      onSelectEvidence={earlierShown ? onSelectEarlierEvidence : onSelectEvidence}
      fromRun={earlierShown ? earlierRunLabel(earlierShown.started_at) : null}
    />
  )
  return (
    <OpenEvidenceContext value={earlierShown ? earlierOpenEvidence : selectedEvidenceId}>{form}</OpenEvidenceContext>
  )
}
