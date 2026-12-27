/**
 * The trust ladder (frontend/DESIGN.md): the backend's hypothesis status as the line under the service name.
 * The line hardens as trust grows. Text stays ink; green is for confirmed-by-remediation only.
 */
import type { FaultCategory, HypothesisStatus, HypothesisView, Service } from '@/types/api'

export type TrustTone = 'muted' | 'ink' | 'healthy' | 'warning' | 'strong'

export interface TrustLineStyle {
  label: string
  width: 1.5 | 2 | 3.5
  dashed: boolean
  tone: TrustTone
  /** The service name and lede go muted. */
  mutedText: boolean
}

function line(
  label: string,
  width: TrustLineStyle['width'],
  dashed: boolean,
  tone: TrustTone,
  mutedText = false,
): TrustLineStyle {
  return { label, width, dashed, tone, mutedText }
}

export const TRUST_LINES: Record<HypothesisStatus, TrustLineStyle> = {
  proposed: line('Proposed', 2, true, 'muted'),
  evidence_verified: line('Evidence-verified', 2, false, 'muted'),
  human_confirmed: line('Human-confirmed', 3.5, false, 'ink'),
  human_corrected: line('Human-corrected', 3.5, false, 'ink'),
  confirmed_by_remediation: line('Confirmed-by-remediation', 3.5, false, 'healthy'),
  unsupported: line('Unsupported', 2, true, 'warning'),
  remediation_inconclusive: line('Remediation-inconclusive', 2, true, 'warning'),
  human_rejected: line('Human-rejected', 1.5, false, 'strong', true),
}

const LIKELY = 'It most likely started in'

/** The short line above the answer's service name. */
export const ANSWER_LINES: Record<HypothesisStatus, string> = {
  proposed: LIKELY,
  evidence_verified: LIKELY,
  confirmed_by_remediation: LIKELY,
  remediation_inconclusive: LIKELY,
  human_confirmed: 'A person confirmed it started in',
  human_corrected: 'A person corrected it to',
  human_rejected: 'A person rejected this answer',
  unsupported: 'Not enough proof for',
}

export interface Answer {
  service: Service
  category: FaultCategory
  /** The model's original value, set only where a person replaced it. */
  struckService: Service | null
  struckCategory: FaultCategory | null
}

/** What to show as the answer: a person's correction wins over the model's hypothesis. */
export function answerOf(
  hypothesis: Pick<
    HypothesisView,
    'suspected_service' | 'fault_category' | 'corrected_service' | 'corrected_category'
  >,
): Answer {
  const { suspected_service, fault_category, corrected_service, corrected_category } = hypothesis
  const service = corrected_service ?? suspected_service
  const category = corrected_category ?? fault_category
  return {
    service,
    category,
    struckService: service === suspected_service ? null : suspected_service,
    struckCategory: category === fault_category ? null : fault_category,
  }
}
