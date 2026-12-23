/**
 * Who a user id is. The API names a person in one place only, a hypothesis review (`review.user`), while an
 * approval carries only `user_id`; so a person is found by the id their review carries. With no name the
 * words are "an approver": an id is never shown in its place.
 */
import type { HypothesisReviewInfo } from '@/types/api'

export type PeopleById = ReadonlyMap<string, string>

/** A run, as far as names go: its hypotheses' reviews. */
interface ReviewedRun {
  hypotheses?: readonly { review?: HypothesisReviewInfo | null }[]
}

/** Every reviewer of the runs given, by user id. Runs that are not there are skipped. */
export function peopleById(investigations: readonly (ReviewedRun | null | undefined)[]): PeopleById {
  const names = new Map<string, string>()
  for (const investigation of investigations) {
    for (const hypothesis of investigation?.hypotheses ?? []) {
      const user = hypothesis.review?.user
      if (user?.id && user.name?.trim()) names.set(user.id, user.name.trim())
    }
  }
  return names
}

export const UNNAMED_APPROVER = 'an approver'

/** The person's name, or "an approver". */
export function approverName(people: PeopleById, userId: string | null | undefined): string {
  return (userId ? people.get(userId) : undefined) ?? UNNAMED_APPROVER
}
