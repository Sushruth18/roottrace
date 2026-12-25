import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { API_BASE_URL, USE_MOCKS } from '@/lib/config'
import { EMPTY_RUN, isRunOutcome, parseStepEnvelope, reduceRun, type RunState } from '@/lib/investigationRun'
import { queryKeys } from '@/lib/queries'
import { subscribeMockActionEvents, subscribeMockHypothesisEvents } from '@/mocks/store'
import { subscribeMockRun } from '@/mocks/runPlayer'

/**
 * idle: no stream (mock data). connecting: before the first open. live: open. reconnecting: the
 * connection dropped; the browser retries, or (once it gives up) this hook opens a new stream after a
 * backoff, and the page polls meanwhile.
 */
export type StreamConnectionState = 'idle' | 'connecting' | 'live' | 'reconnecting'

interface SseEnvelope<T = Record<string, unknown>> {
  id: string
  incident_id: string
  event: string
  data: T
  at: string
}

interface HypothesisUpdatedData {
  investigation_id: string
  hypothesis_id: string
  rank: number
  status: string
}

interface StreamState {
  incidentId: string
  run: RunState
  connection: StreamConnectionState
}

const START: StreamState = { incidentId: '', run: EMPTY_RUN, connection: 'idle' }

/** After the browser gives up on a stream (it does on an error status), the wait before a new one doubles from this. */
export const STREAM_RETRY_BASE_MS = 1000
export const STREAM_RETRY_MAX_MS = 30_000

/**
 * The incident's event stream. `investigation.step` events are folded into `run` (steps in the
 * backend's order; duplicates and late events ignored) and refresh the queries behind the page.
 */
export function useIncidentStream(incidentId: string): {
  run: RunState
  connectionState: StreamConnectionState
} {
  const queryClient = useQueryClient()
  const [state, setState] = useState<StreamState>(START)

  useEffect(() => {
    if (!incidentId) return

    const setConnection = (connection: StreamConnectionState) =>
      setState((prev) => ({
        ...(prev.incidentId === incidentId ? prev : { ...START, incidentId }),
        connection,
      }))

    const refreshIncident = () =>
      void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
    // A run that ends and a review can both stop an action: the server says so when the actions are read.
    const refreshActions = () =>
      void queryClient.invalidateQueries({ queryKey: queryKeys.actions(incidentId) })

    const onStep = (raw: string) => {
      const step = parseStepEnvelope(raw, Date.now())
      if (!step) return // malformed
      setState((prev) => {
        const base = prev.incidentId === incidentId ? prev : { ...START, incidentId }
        const run = reduceRun(base.run, step)
        return run === base.run && base === prev ? prev : { ...base, run }
      })
      refreshIncident()
      const invId = step.investigationId
      void queryClient.invalidateQueries({ queryKey: queryKeys.investigation(invId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.llmCalls(invId) })
      void queryClient.invalidateQueries({ queryKey: ['evidence', invId] })
      if (isRunOutcome(step.step)) refreshActions()
    }

    const onHypothesisUpdated = (raw: string) => {
      try {
        const envelope = JSON.parse(raw) as SseEnvelope<HypothesisUpdatedData>
        const invId = envelope.data?.investigation_id
        refreshIncident()
        refreshActions()
        if (invId) {
          void queryClient.invalidateQueries({ queryKey: queryKeys.investigation(invId) })
        }
      } catch {
        // ignore malformed SSE event
      }
    }

    const onActionUpdated = () => {
      refreshIncident()
      refreshActions()
    }

    // Mocks have no server. The mock store says when an action changed, like `action.updated`, and when a
    // check's end moved a hypothesis, with the stream's own `hypothesis.updated` envelope; the mock run
    // player sends the same messages the real stream does.
    if (USE_MOCKS) {
      const stopRun = subscribeMockRun((message) => {
        if (message.kind === 'connection') setConnection(message.state)
        else if (message.kind === 'step') onStep(message.data)
        else onHypothesisUpdated(message.data)
      })
      const stopActions = subscribeMockActionEvents(() => {
        onActionUpdated()
      })
      const stopHypotheses = subscribeMockHypothesisEvents(onHypothesisUpdated)
      return () => {
        stopRun()
        stopActions()
        stopHypotheses()
      }
    }

    const url = `${API_BASE_URL}/api/incidents/${encodeURIComponent(incidentId)}/stream`
    const onStepEvent = (event: MessageEvent<string>) => onStep(event.data)
    const onHypothesisEvent = (event: MessageEvent<string>) => onHypothesisUpdated(event.data)

    // On reconnect the backend sends only the run's latest step, so what changed in the gap is read again.
    const refreshAfterGap = () => {
      refreshIncident()
      refreshActions()
    }

    let source: EventSource | null = null
    let retry: ReturnType<typeof setTimeout> | null = null
    let failures = 0
    let gap = false
    let disposed = false

    const detach = (es: EventSource) => {
      es.onopen = null
      es.onerror = null
      es.removeEventListener('investigation.step', onStepEvent)
      es.removeEventListener('hypothesis.updated', onHypothesisEvent)
      es.removeEventListener('action.updated', onActionUpdated)
      es.close()
    }

    const open = () => {
      if (disposed) return
      const es = new EventSource(url)
      source = es
      es.onopen = () => {
        failures = 0
        setConnection('live')
        if (gap) {
          gap = false
          refreshAfterGap()
        }
      }
      es.onerror = () => {
        gap = true
        setConnection('reconnecting')
        // CONNECTING: the browser retries by itself. CLOSED: it has given up, so a new stream is opened.
        if (es.readyState !== EventSource.CLOSED) return
        detach(es)
        source = null
        const wait = Math.min(STREAM_RETRY_MAX_MS, STREAM_RETRY_BASE_MS * 2 ** failures)
        failures += 1
        retry = setTimeout(() => {
          retry = null
          open()
        }, wait)
      }
      es.addEventListener('investigation.step', onStepEvent)
      es.addEventListener('hypothesis.updated', onHypothesisEvent)
      es.addEventListener('action.updated', onActionUpdated)
    }

    open()

    return () => {
      disposed = true
      if (retry !== null) clearTimeout(retry)
      if (source) detach(source)
    }
  }, [incidentId, queryClient])

  const mine = state.incidentId === incidentId
  return {
    run: mine ? state.run : EMPTY_RUN,
    connectionState: !incidentId ? 'idle' : mine ? state.connection : USE_MOCKS ? 'idle' : 'connecting',
  }
}
