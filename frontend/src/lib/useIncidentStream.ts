import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { API_BASE_URL, USE_MOCKS } from '@/lib/config'
import { queryKeys } from '@/lib/queries'
import { subscribeMockActionEvents } from '@/mocks/store'
import type { InvestigationStatus } from '@/types/api'

export type StreamConnectionState = 'idle' | 'live' | 'reconnecting'

interface SseEnvelope<T = Record<string, unknown>> {
  id: string
  incident_id: string
  event: string
  data: T
  at: string
}

interface InvestigationStepData {
  investigation_id: string
  step: string
  status: InvestigationStatus
  detail: Record<string, unknown> | null
}

interface HypothesisUpdatedData {
  investigation_id: string
  hypothesis_id: string
  rank: number
  status: string
}

export function useIncidentStream(incidentId: string): {
  liveStepStatus: InvestigationStatus | null
  connectionState: StreamConnectionState
} {
  const queryClient = useQueryClient()
  const [stepState, setStepState] = useState<{
    incidentId: string
    status: InvestigationStatus | null
  }>({ incidentId: '', status: null })
  const [connState, setConnState] = useState<{
    incidentId: string
    state: StreamConnectionState
  }>({ incidentId: '', state: 'idle' })

  useEffect(() => {
    if (!incidentId) return

    // Mocks have no server: the mock store says when an action changed, like `action.updated` does.
    if (USE_MOCKS) {
      return subscribeMockActionEvents(() => {
        void queryClient.invalidateQueries({ queryKey: queryKeys.actions(incidentId) })
        void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
      })
    }

    const url = `${API_BASE_URL}/api/incidents/${encodeURIComponent(incidentId)}/stream`
    const source = new EventSource(url)

    source.onopen = () => {
      setConnState({ incidentId, state: 'live' })
    }

    source.onerror = () => {
      setConnState({ incidentId, state: 'reconnecting' })
    }

    const onStep = (event: MessageEvent<string>) => {
      try {
        const envelope = JSON.parse(event.data) as SseEnvelope<InvestigationStepData>
        const nextStatus = envelope.data?.status
        const invId = envelope.data?.investigation_id
        if (nextStatus) {
          setStepState({ incidentId, status: nextStatus })
        }
        void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
        if (invId) {
          void queryClient.invalidateQueries({ queryKey: queryKeys.investigation(invId) })
          void queryClient.invalidateQueries({ queryKey: queryKeys.llmCalls(invId) })
          void queryClient.invalidateQueries({ queryKey: ['evidence', invId] })
        }
      } catch {
        // ignore malformed SSE event
      }
    }

    const onHypothesisUpdated = (event: MessageEvent<string>) => {
      try {
        const envelope = JSON.parse(event.data) as SseEnvelope<HypothesisUpdatedData>
        const invId = envelope.data?.investigation_id
        void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
        if (invId) {
          void queryClient.invalidateQueries({ queryKey: queryKeys.investigation(invId) })
        }
      } catch {
        // ignore malformed SSE event
      }
    }

    const onActionUpdated = () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.actions(incidentId) })
    }

    source.addEventListener('investigation.step', onStep)
    source.addEventListener('hypothesis.updated', onHypothesisUpdated)
    source.addEventListener('action.updated', onActionUpdated)

    return () => {
      source.removeEventListener('investigation.step', onStep)
      source.removeEventListener('hypothesis.updated', onHypothesisUpdated)
      source.removeEventListener('action.updated', onActionUpdated)
      source.close()
    }
  }, [incidentId, queryClient])

  return {
    liveStepStatus: stepState.incidentId === incidentId ? stepState.status : null,
    connectionState:
      USE_MOCKS || !incidentId
        ? 'idle'
        : connState.incidentId === incidentId
          ? connState.state
          : 'reconnecting',
  }
}
