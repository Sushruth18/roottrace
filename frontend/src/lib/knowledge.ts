// Past incidents as knowledge: which earlier failures match this one, and how they were
// fixed. Read only. Built from the stored code and code-fix records; no AI, no writes.
// The idea of matching repeats on a failure signature is Mrudula's.
import { getCode, getCodeFix, getIncident, getInvestigation, listIncidents } from '@/lib/api'
import type { CodeFixResponse, CodeResponse } from '@/types/codefix'

export const MAX_PAST = 8

export type Match = 'same' | 'similar'

export interface PastCase {
  incidentId: string
  match: Match
  fix: CodeFixResponse
}

export interface Knowledge {
  cases: PastCase[]
  checked: number
  unreadable: number
}

const exception = (error: string) => error.split(':')[0].trim()

/** 'same': same failing code, exception, trigger and release. 'similar': the same code
 *  and exception only. null: different, or too little is known to say. */
export function compare(now: CodeResponse, past: CodeResponse): Match | null {
  const a = now.location
  const b = past.location
  if (!a || !b || !a.line_confirmed || !b.line_confirmed) return null
  if (
    now.service !== past.service ||
    a.path !== b.path ||
    a.function !== b.function ||
    exception(a.error) !== exception(b.error)
  )
    return null
  const x = now.trigger
  const y = past.trigger
  const same =
    !!x && !!y && !!now.change && !!past.change &&
    x.field === y.field && x.value === y.value &&
    now.change.new_commit === past.change.new_commit
  return same ? 'same' : 'similar'
}

/** Whether a person rejected or corrected the diagnosis. The review is asked too: a
 *  verified rollback moves a corrected diagnosis to confirmed_by_remediation. Throws when
 *  there is no diagnosis to read. */
async function turnedDown(investigationId: string) {
  const lead = (await getInvestigation(investigationId)).hypotheses.find((h) => h.rank === 1)
  if (!lead?.status) throw new Error('The diagnosis cannot be read')
  return (
    lead.status === 'human_rejected' ||
    lead.status === 'human_corrected' ||
    lead.review?.verdict === 'reject' ||
    lead.review?.verdict === 'correct'
  )
}

/** Looks through the newest earlier incidents for proven fixes of a matching failure. */
export async function findPastCases(
  current: { incidentId: string | undefined; investigationId: string; code: CodeResponse },
): Promise<Knowledge> {
  const number = (id: string) => Number(id.replace(/\D/g, ''))
  const before = (await listIncidents())
    .filter((i) => i.id !== current.incidentId)
    .filter((i) => !current.incidentId || number(i.id) < number(current.incidentId))
    .sort((p, q) => number(q.id) - number(p.id))
    .slice(0, MAX_PAST)

  let unreadable = 0
  const found = await Promise.all(
    before.map(async ({ id }): Promise<PastCase | null> => {
      try {
        const run = (await getIncident(id)).latest_investigation
        if (!run || run.id === current.investigationId) return null
        const fix = await getCodeFix(run.id)
        if (fix?.status !== 'proven') return null
        const match = compare(current.code, await getCode(run.id))
        if (!match || (await turnedDown(run.id))) return null
        return { incidentId: id, match, fix }
      } catch {
        unreadable += 1
        return null
      }
    }),
  )
  return { cases: found.filter((c): c is PastCase => !!c), checked: before.length, unreadable }
}
