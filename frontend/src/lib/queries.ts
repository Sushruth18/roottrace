import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { isInFlight } from '@/lib/actionState'
import { USE_MOCKS } from '@/lib/config'
import {
  approveAction,
  decideAction,
  dryRunAction,
  executeAction,
  getEvalResults,
  getIncident,
  getInvestigation,
  getStats,
  getTopology,
  listActions,
  listAlerts,
  listAuditLog,
  listEvidence,
  listIncidents,
  listLlmCalls,
  postAlert,
  rerunInvestigation,
  reviewHypothesis,
  verifyAuditChain,
} from '@/lib/api'
import type {
  ActionRecord,
  ActionReasonPayload,
  ApproveActionPayload,
  AuditLogFilters,
  EvidenceFilters,
  HypothesisReviewPayload,
  IncidentStatus,
  ListAlertsParams,
  NewAlert,
} from '@/types/api'

export const queryKeys = {
  incidents: (status?: IncidentStatus) => ['incidents', status ?? 'all'] as const,
  incident: (id: string) => ['incident', id] as const,
  investigation: (id: string) => ['investigation', id] as const,
  // Evidence IDs are unique ONLY per investigation; investigationId must be in the key.
  evidenceList: (investigationId: string, filters?: EvidenceFilters) =>
    ['evidence', investigationId, 'list', filters?.type ?? 'all', filters?.service ?? 'all'] as const,
  llmCalls: (investigationId: string) => ['llm-calls', investigationId] as const,
  alerts: (params?: ListAlertsParams) =>
    ['alerts', params?.since ?? '', params?.status ?? 'all'] as const,
  stats: () => ['stats'] as const,
  topology: (incidentId: string) => ['topology', incidentId] as const,
  actions: (incidentId: string) => ['actions', incidentId] as const,
  audit: (filters?: AuditLogFilters) =>
    ['audit', filters?.actor ?? 'all', filters?.entity ?? '', filters?.q ?? ''] as const,
  auditVerify: () => ['audit', 'verify'] as const,
  evaluation: () => ['evaluation'] as const,
}

export function useIncidents(status?: IncidentStatus) {
  return useQuery({
    queryKey: queryKeys.incidents(status),
    queryFn: () => listIncidents(status),
  })
}

/** How often the incident page asks for the run's state while the event stream is down. */
export const POLL_MS = 3000

/** `pollMs` re-fetches on that interval: the fallback when the event stream is lost. */
export function useIncident(id: string, pollMs = 0) {
  return useQuery({
    queryKey: queryKeys.incident(id),
    queryFn: () => getIncident(id),
    enabled: Boolean(id),
    refetchInterval: pollMs > 0 ? pollMs : false,
  })
}

export function useInvestigation(id: string, pollMs = 0) {
  return useQuery({
    queryKey: queryKeys.investigation(id),
    queryFn: () => getInvestigation(id),
    enabled: Boolean(id),
    // Polls only while it is not finished: a finished result does not change.
    refetchInterval:
      pollMs > 0
        ? (query) => {
            const status = query.state.data?.status
            return status === 'done' || status === 'degraded' || status === 'failed' ? false : pollMs
          }
        : false,
  })
}

export function useEvidenceList(investigationId: string, filters?: EvidenceFilters) {
  return useQuery({
    queryKey: queryKeys.evidenceList(investigationId, filters),
    queryFn: () => listEvidence(investigationId, filters),
    enabled: Boolean(investigationId),
  })
}

export function useLlmCalls(investigationId: string) {
  return useQuery({
    queryKey: queryKeys.llmCalls(investigationId),
    queryFn: () => listLlmCalls(investigationId),
    enabled: Boolean(investigationId),
  })
}

export function useAlerts(params?: ListAlertsParams) {
  return useQuery({
    queryKey: queryKeys.alerts(params),
    queryFn: () => listAlerts(params),
  })
}

export function useStats() {
  return useQuery({
    queryKey: queryKeys.stats(),
    queryFn: () => getStats(),
  })
}

export function usePostAlert() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (payload: NewAlert) => postAlert(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['incidents'] })
      void queryClient.invalidateQueries({ queryKey: ['alerts'] })
      void queryClient.invalidateQueries({ queryKey: queryKeys.stats() })
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
    },
  })
}

export function useRerunInvestigation(incidentId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (reason?: string) => rerunInvestigation(incidentId, reason),
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.investigation(res.investigation_id) })
      void queryClient.invalidateQueries({ queryKey: ['incidents'] })
      void queryClient.invalidateQueries({ queryKey: queryKeys.stats() })
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
    },
  })
}

export function useTopology(incidentId: string) {
  return useQuery({
    queryKey: queryKeys.topology(incidentId),
    queryFn: () => getTopology(incidentId),
    enabled: Boolean(incidentId),
  })
}

export function useReviewHypothesis(incidentId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({
      hypothesisId,
      payload,
    }: {
      hypothesisId: string
      payload: HypothesisReviewPayload
    }) => reviewHypothesis(hypothesisId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
      void queryClient.invalidateQueries({ queryKey: ['investigation'] })
      void queryClient.invalidateQueries({ queryKey: ['incidents'] })
      void queryClient.invalidateQueries({ queryKey: queryKeys.topology(incidentId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.stats() })
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
    },
  })
}

/** While an action runs, ask again every few seconds in case the event stream dropped (reads only). */
const IN_FLIGHT_POLL_MS = 5000

export function useActions(incidentId: string) {
  return useQuery({
    queryKey: queryKeys.actions(incidentId),
    queryFn: () => listActions(incidentId),
    enabled: Boolean(incidentId),
    refetchInterval: (query) =>
      !USE_MOCKS && query.state.data?.some(isInFlight) ? IN_FLIGHT_POLL_MS : false,
  })
}

/** A write changes what the page shows in several places, so every settle (also a refusal) re-reads them. */
function useRefreshAfterWrite(incidentId: string) {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.actions(incidentId) })
    void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
    void queryClient.invalidateQueries({ queryKey: ['investigation'] })
    void queryClient.invalidateQueries({ queryKey: ['incidents'] })
    void queryClient.invalidateQueries({ queryKey: queryKeys.topology(incidentId) })
    void queryClient.invalidateQueries({ queryKey: queryKeys.stats() })
    void queryClient.invalidateQueries({ queryKey: ['audit'] })
  }
}

// None of the writes below retries: a failed or unanswered POST is shown, and a person decides.

export function useDryRunAction(incidentId: string) {
  const refresh = useRefreshAfterWrite(incidentId)
  return useMutation({
    mutationFn: (actionId: string) => dryRunAction(actionId),
    retry: false,
    onSettled: refresh,
  })
}

export interface ApproveResult {
  action: ActionRecord
  /** Approval went through but starting the execution was refused or failed. Null otherwise. */
  executeError: Error | null
}

/**
 * One click, two writes: approve, then execute only if approve succeeded (the approval token lasts
 * minutes and nothing else starts the execution). A refused approve throws; a refused execute is
 * returned so the card can show it next to the approved action.
 */
export function useApproveAndExecute(incidentId: string) {
  const refresh = useRefreshAfterWrite(incidentId)
  return useMutation({
    mutationFn: async ({
      actionId,
      payload,
    }: {
      actionId: string
      payload: ApproveActionPayload
    }): Promise<ApproveResult> => {
      const approved = await approveAction(actionId, payload)
      try {
        return { action: await executeAction(actionId), executeError: null }
      } catch (err) {
        return { action: approved, executeError: err instanceof Error ? err : new Error(String(err)) }
      }
    },
    retry: false,
    onSettled: refresh,
  })
}

/** The manual start of an action that was approved but not started. */
export function useExecuteAction(incidentId: string) {
  const refresh = useRefreshAfterWrite(incidentId)
  return useMutation({
    mutationFn: (actionId: string) => executeAction(actionId),
    retry: false,
    onSettled: refresh,
  })
}

export function useDecideAction(incidentId: string) {
  const refresh = useRefreshAfterWrite(incidentId)
  return useMutation({
    mutationFn: ({ actionId, payload }: { actionId: string; payload: ActionReasonPayload }) =>
      decideAction(actionId, payload),
    retry: false,
    onSettled: refresh,
  })
}

export function useAuditLog(filters?: AuditLogFilters) {
  return useQuery({
    queryKey: queryKeys.audit(filters),
    queryFn: () => listAuditLog(filters),
  })
}

export function useVerifyAuditChain() {
  return useMutation({
    mutationFn: () => verifyAuditChain(),
  })
}

export function useEvalResults() {
  return useQuery({
    queryKey: queryKeys.evaluation(),
    queryFn: () => getEvalResults(),
  })
}
