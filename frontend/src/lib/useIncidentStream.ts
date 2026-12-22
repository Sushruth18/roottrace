import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { API_BASE_URL, USE_MOCKS } from '@/lib/config'
import { EMPTY_RUN, parseStepEnvelope, reduceRun, type RunState } from '@/lib/investigationRun'
import { queryKeys } from '@/lib/queries'
import { subscribeMockActionEvents } from '@/mocks/store'
import { subscribeMockRun } from '@/mocks/runPlayer'

/**
 * idle: no stream (mock data). connecting: before the first open. live: open. reconnecting: the
 * connection dropped; the browser keeps retrying and the page polls meanwhile.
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
    }

    const onHypothesisUpdated = (raw: string) => {
      try {
        const envelope = JSON.parse(raw) as SseEnvelope<HypothesisUpdatedData>
        const invId = envelope.data?.investigation_id
        refreshIncident()
        if (invId) {
          void queryClient.invalidateQueries({ queryKey: queryKeys.investigation(invId) })
        }
      } catch {
        // ignore malformed SSE event
      }
    }

    const onActionUpdated = () => {
      refreshIncident()
      void queryClient.invalidateQueries({ queryKey: queryKeys.actions(incidentId) })
    }

    // Mocks have no server. The mock store says when an action changed, like `action.updated`, and
    // the mock run player sends the same messages the real stream does.
    if (USE_MOCKS) {
      const stopRun = subscribeMockRun((message) => {
        if (message.kind === 'connection') setConnection(message.state)
        else if (message.kind === 'step') onStep(message.data)
        else onHypothesisUpdated(message.data)
      })
      const stopActions = subscribeMockActionEvents(() => {
        onActionUpdated()
      })
      return () => {
        stopRun()
        stopActions()
      }
    }

    const url = `${API_BASE_URL}/api/incidents/${encodeURIComponent(incidentId)}/stream`
    const source = new EventSource(url)

    source.onopen = () => setConnection('live')
    source.onerror = () => setConnection('reconnecting')

    const onStepEvent = (event: MessageEvent<string>) => onStep(event.data)
    const onHypothesisEvent = (event: MessageEvent<string>) => onHypothesisUpdated(event.data)

    source.addEventListener('investigation.step', onStepEvent)
    source.addEventListener('hypothesis.updated', onHypothesisEvent)
    source.addEventListener('action.updated', onActionUpdated)

    return () => {
      source.removeEventListener('investigation.step', onStepEvent)
      source.removeEventListener('hypothesis.updated', onHypothesisEvent)
      source.removeEventListener('action.updated', onActionUpdated)
      source.close()
    }
  }, [incidentId, queryClient])

  const mine = state.incidentId === incidentId
  return {
    run: mine ? state.run : EMPTY_RUN,
    connectionState: !incidentId ? 'idle' : mine ? state.connection : USE_MOCKS ? 'idle' : 'connecting',
  }
}
