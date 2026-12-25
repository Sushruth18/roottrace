import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'

import {
  decideReveal,
  prefersReducedMotion,
  runReveal,
  supportsViewTransition,
} from '@/lib/answerReveal'
import { runIsActive, type RunState } from '@/lib/investigationRun'
import { humanize } from '@/lib/statusStyles'
import { answerOf } from '@/lib/trustLine'
import type { Investigation } from '@/types/api'

const ACTIVE = ['queued', 'collecting', 'scoring', 'gemini', 'verifying']
const FINISHED = ['done', 'degraded', 'failed']

export interface AnswerReveal {
  /** A run is in progress, or its result has not been fetched yet: the page shows the alerts. */
  firing: boolean
  /** The finished result of the shown investigation may be displayed. */
  settled: boolean
  /** An earlier answer from this visit is being kept out of sight by a re-run. */
  replacesAnswer: boolean
  /** The transition to this answer has just played: its trust line closes as the last beat of it. */
  justRevealed: boolean
  /** One sentence for screen readers, set once per watched run, when the result is on screen. */
  announcement: string
}

function announcementFor(inv: Investigation): string {
  const lead = [...inv.hypotheses].sort((a, b) => a.rank - b.rank)[0]
  if (inv.status === 'failed') {
    return `Investigation failed${inv.error ? `: ${inv.error}` : ''}.`
  }
  if (!lead) {
    const reason = inv.degraded_reason
    return `Investigation finished without a model answer${reason ? `: ${reason}` : ''}.`
  }
  const answer = answerOf(lead)
  return `Investigation finished. Top cause: ${answer.service}, ${humanize(answer.category)}.`
}

/**
 * Decides when the investigating block may give way to the result.
 *
 * The change happens in the render after the backend's result has loaded, never on a timer. A run
 * counts as watched when this visit saw it in progress; only then does the change play (and is
 * announced). A result that was already there on arrival is shown at once.
 */
export function useAnswerReveal(investigation: Investigation | null, run: RunState): AnswerReveal {
  const investigationActive = investigation !== null && ACTIVE.includes(investigation.status)
  // The fetched investigation is the authority on its own result. The stream can only add a newer run.
  const newerRun = runIsActive(run) && run.investigationId !== investigation?.id
  const active = investigationActive || newerRun
  const finished = investigation !== null && FINISHED.includes(investigation.status)

  const [settledId, setSettledId] = useState<string | null>(() =>
    investigation !== null && finished && !active ? investigation.id : null,
  )
  const [announcement, setAnnouncement] = useState('')
  const [hadAnswer, setHadAnswer] = useState(
    () => investigation !== null && finished && !active && investigation.hypotheses.length > 0,
  )
  const [playedId, setPlayedId] = useState<string | null>(null)
  const watched = useRef(new Set<string>())
  const revealing = useRef(new Set<string>())

  const watchedId = newerRun ? run.investigationId : investigationActive ? investigation.id : null
  useEffect(() => {
    if (watchedId) watched.current.add(watchedId)
  }, [watchedId])

  useEffect(() => {
    if (!investigation || !finished || active) return
    const id = investigation.id
    if (settledId === id || revealing.current.has(id)) return
    revealing.current.add(id)

    const hasAnswer = investigation.hypotheses.length > 0
    const watching = watched.current.has(id)
    const mode = decideReveal({
      resultLoaded: true,
      watching,
      status: investigation.status,
      hasAnswer,
      reducedMotion: prefersReducedMotion(),
      supportsViewTransition: supportsViewTransition(),
    })
    const apply = () => {
      setSettledId(id)
      setHadAnswer(hasAnswer)
      if (mode === 'transition') setPlayedId(id)
      if (watching) setAnnouncement(announcementFor(investigation))
    }
    // Inside a view transition the browser calls this outside of React, so the state change must
    // reach the DOM before it returns; elsewhere an ordinary update is enough.
    runReveal(mode === 'transition' ? () => flushSync(apply) : apply, mode)
  }, [investigation, finished, active, settledId])

  const settled = investigation !== null && finished && !active && settledId === investigation.id
  return {
    firing: active || (finished && !settled),
    settled,
    justRevealed: settled && playedId === investigation.id,
    replacesAnswer: active && hadAnswer,
    announcement,
  }
}
