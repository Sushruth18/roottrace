import { cn } from '@/lib/utils'
import type { AuditActor } from '@/types/api'

/** Who did it, as a mark on the line. It only repeats the word next to it. */
const FILLS: Record<AuditActor, string> = {
  system: 'bg-ink',
  gemini: 'bg-cobalt',
  user: 'bg-glow',
  executor: 'bg-paper',
}

export function AuditMark({ actor }: { actor: AuditActor }) {
  return (
    <span
      aria-hidden="true"
      data-who={actor}
      className={cn('relative inline-block size-6.5 flex-none rounded-full border-6 border-ink', FILLS[actor] ?? 'bg-track')}
    />
  )
}
