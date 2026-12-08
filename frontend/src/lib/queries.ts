import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  decideAction,
  dryRunAction,
  getEvidence,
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
  ActionApprovalPayload,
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
  evidence: (investigationId: string, evidenceId: string) =>
    ['evidence', investigationId, evidenceId] as const,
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

export function useIncident(id: string) {
  return useQuery({
    queryKey: queryKeys.incident(id),
    queryFn: () => getIncident(id),
    enabled: Boolean(id),
  })
}

export function useInvestigation(id: string) {
  return useQuery({
    queryKey: queryKeys.investigation(id),
    queryFn: () => getInvestigation(id),
    enabled: Boolean(id),
  })
}

export function useEvidence(investigationId: string, evidenceId: string) {
  return useQuery({
    queryKey: queryKeys.evidence(investigationId, evidenceId),
    queryFn: () => getEvidence(investigationId, evidenceId),
    enabled: Boolean(investigationId && evidenceId),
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

export function useActions(incidentId: string) {
  return useQuery({
    queryKey: queryKeys.actions(incidentId),
    queryFn: () => listActions(incidentId),
    enabled: Boolean(incidentId),
  })
}

export function useDryRunAction(incidentId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (actionId: string) => dryRunAction(actionId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.actions(incidentId) })
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
    },
  })
}

export function useDecideAction(incidentId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({
      actionId,
      payload,
    }: {
      actionId: string
      payload: ActionApprovalPayload
    }) => decideAction(actionId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.actions(incidentId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.incident(incidentId) })
      void queryClient.invalidateQueries({ queryKey: ['investigation'] })
      void queryClient.invalidateQueries({ queryKey: ['incidents'] })
      void queryClient.invalidateQueries({ queryKey: queryKeys.topology(incidentId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.stats() })
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
    },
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
