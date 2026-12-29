import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { approvalExpiry, canCancel, configMapHold, isInFlight } from '@/lib/actionState'
import { ApiError } from '@/lib/apiError'
import { AUDIT_PAGE_SIZE, type AuditUrlFilters } from '@/lib/auditView'
import { hasCodeSample } from '@/mocks/codefix'
import { USE_MOCKS } from '@/lib/config'
import {
  approveAction,
  decideAction,
  dryRunAction,
  executeAction,
  getChallenge,
  getCode,
  getCodeFix,
  writeCodeFix,
  getSecondOpinion,
  getEvalResults,
  getIncident,
  getInvestigation,
  getStats,
  getTopology,
  listActions,
  listAlerts,
  listAuditLog,
  listEvidence,
  listInvestigations,
  listIncidents,
  listLlmCalls,
  postAlert,
  rerunInvestigation,
  reviewHypothesis,
  verifyAuditChain,
} from '@/lib/api'
import { istInputToUtc } from '@/lib/time'
import type { ChallengePick } from '@/lib/challenge'
import type {
  ActionRecord,
  ActionReasonPayload,
  ApproveActionPayload,
  AuditVerifyResult,
  EvidenceFilters,
  HypothesisReviewPayload,
  IncidentDetail,
  IncidentStatus,
  ListAlertsParams,
  NewAlert,
} from '@/types/api'

export const queryKeys = {
  incidents: (status?: IncidentStatus) => ['incidents', status ?? 'all'] as const,
  incident: (id: string) => ['incident', id] as const,
  code: (id: string) => ['code', id] as const,
  codeFix: (id: string) => ['code-fix', id] as const,
  investigation: (id: string) => ['investigation', id] as const,
  investigations: (incidentId: string) => ['investigations', incidentId] as const,
  // Evidence IDs are unique ONLY per investigation; investigationId must be in the key.
  evidenceList: (investigationId: string, filters?: EvidenceFilters) =>
    ['evidence', investigationId, 'list', filters?.type ?? 'all', filters?.service ?? 'all'] as const,
  // The answer is part of the key, so a result is never shown next to another answer.
  challenge: (investigationId: string, answerId: string | null, pick: ChallengePick | null) =>
    ['challenge', investigationId, answerId ?? 'no answer', pick?.service ?? '', pick?.category ?? ''] as const,
  secondOpinion: (investigationId: string, answerId: string | null) =>
    ['second-opinion', investigationId, answerId ?? 'no answer'] as const,
  llmCalls: (investigationId: string) => ['llm-calls', investigationId] as const,
  alerts: (params?: ListAlertsParams) =>
    ['alerts', params?.since ?? '', params?.status ?? 'all', params?.limit ?? 0] as const,
  stats: () => ['stats'] as const,
  topology: (incidentId: string) => ['topology', incidentId] as const,
  actions: (incidentId: string) => ['actions', incidentId] as const,
  // The log list lives outside the ['audit'] prefix that writes invalidate: its pages are cursors,
  // and refetching them one by one after new rows arrived would drop or repeat entries.
  auditList: (filters: AuditUrlFilters) =>
    ['auditLog', 'list', filters.actor ?? '', filters.entity ?? '', filters.q ?? '', filters.since ?? ''] as const,
  auditEntry: (id: number) => ['auditLog', 'entry', id] as const,
  auditVerify: () => ['audit', 'verify'] as const,
  evaluation: () => ['evaluation'] as const,
}

/**
 * How often the Inbox reads its lists again. Nothing tells the browser that an incident was opened, so it asks.
 * A refresh keeps the rows it has until the new ones arrive, so focus and scroll stay where they are.
 */
export const INBOX_REFRESH_MS = 5000

export function useIncidents(status?: IncidentStatus) {
  return useQuery({
    queryKey: queryKeys.incidents(status),
    queryFn: () => listIncidents(status),
    refetchInterval: INBOX_REFRESH_MS,
  })
}

/** How often the incident page asks for the run's state while the event stream is down. */
export const POLL_MS = 3000

/**
 * How often an unresolved incident is read again with the stream up: the stream says nothing when an alert
 * joins the incident, so its alerts and services would otherwise stay as the page first read them.
 */
export const INCIDENT_REFRESH_MS = 5000

/** `pollMs` while the event stream is down; else every few seconds until the incident is resolved. */
export function incidentPollMs(data: IncidentDetail | undefined, streamPollMs: number): number | false {
  if (streamPollMs > 0) return streamPollMs
  return data?.incident.status === 'resolved' ? false : INCIDENT_REFRESH_MS
}

/** `pollMs` re-fetches on that interval: the fallback when the event stream is lost. */
export function useIncident(id: string, pollMs = 0) {
  return useQuery({
    queryKey: queryKeys.incident(id),
    queryFn: () => getIncident(id),
    enabled: Boolean(id),
    refetchInterval: (query) => incidentPollMs(query.state.data, pollMs),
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

/** The incident's runs, newest first. Only asked for when `enabled` (a re-run ended without an answer). */
export function useInvestigations(incidentId: string, enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.investigations(incidentId),
    queryFn: () => listInvestigations(incidentId),
    enabled: enabled && Boolean(incidentId),
  })
}

export function useEvidenceList(investigationId: string, filters?: EvidenceFilters) {
  return useQuery({
    queryKey: queryKeys.evidenceList(investigationId, filters),
    queryFn: () => listEvidence(investigationId, filters),
    enabled: Boolean(investigationId),
  })
}

/** Asked for once a suspect is picked. Each pick has its own entry, so one pick never shows another's result. */
export function useChallenge(investigationId: string, answerId: string | null, pick: ChallengePick | null) {
  return useQuery({
    queryKey: queryKeys.challenge(investigationId, answerId, pick),
    queryFn: () => {
      if (!pick) throw new Error('No suspect picked')
      return getChallenge(investigationId, pick.service, pick.category)
    },
    enabled: pick !== null,
    // A finished run's evidence and the rules do not change while the page is open.
    staleTime: Infinity,
  })
}

/** The key has the answer in it, as for a challenge. No id: nothing is asked. */
export function useSecondOpinion(investigationId: string | null, answerId: string | null) {
  return useQuery({
    queryKey: queryKeys.secondOpinion(investigationId ?? '', answerId),
    queryFn: () => getSecondOpinion(investigationId ?? ''),
    enabled: investigationId !== null,
    staleTime: Infinity,
  })
}

export function useLlmCalls(investigationId: string) {
  return useQuery({
    queryKey: queryKeys.llmCalls(investigationId),
    queryFn: () => listLlmCalls(investigationId),
    enabled: Boolean(investigationId),
  })
}

// The Inbox's feed and counts follow its incident list, so the three never disagree for long.
export function useAlerts(params?: ListAlertsParams, enabled = true) {
  return useQuery({
    queryKey: queryKeys.alerts(params),
    queryFn: () => listAlerts(params),
    enabled,
    refetchInterval: INBOX_REFRESH_MS,
  })
}

export function useStats() {
  return useQuery({
    queryKey: queryKeys.stats(),
    queryFn: () => getStats(),
    refetchInterval: INBOX_REFRESH_MS,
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
      void queryClient.invalidateQueries({ queryKey: queryKeys.investigations(incidentId) })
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
      // A review can stop an action, and only the server says so.
      void queryClient.invalidateQueries({ queryKey: queryKeys.actions(incidentId) })
      void queryClient.invalidateQueries({ queryKey: ['investigation'] })
      void queryClient.invalidateQueries({ queryKey: ['incidents'] })
      void queryClient.invalidateQueries({ queryKey: queryKeys.topology(incidentId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.stats() })
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
    },
  })
}

/** While an action is open or runs, ask again every few seconds (reads only). */
const ACTION_POLL_MS = 5000

/** Open, and the server allows it. Nothing on the stream says when that ends (a resolved incident, another rollback). */
const mayGoOn = (action: ActionRecord) => canCancel(action) && action.still_allowed !== false

/**
 * How often to re-read the actions: `streamPollMs` while the event stream is down (nothing else would say
 * they changed), else every few seconds while one runs or may still be approved or started, else not at all.
 */
export function actionsPollMs(
  data: readonly ActionRecord[] | null | undefined,
  streamPollMs: number,
): number | false {
  if (streamPollMs > 0) return streamPollMs
  return data?.some((a) => isInFlight(a) || mayGoOn(a)) ? ACTION_POLL_MS : false
}

/** `pollMs` is the page's polling while the event stream is down (0 while it is up). */
export function useActions(incidentId: string, pollMs = 0) {
  return useQuery({
    queryKey: queryKeys.actions(incidentId),
    queryFn: () => listActions(incidentId),
    enabled: Boolean(incidentId),
    refetchInterval: (query) => (USE_MOCKS ? false : actionsPollMs(query.state.data, pollMs)),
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
      configMapHash,
      payload,
    }: {
      actionId: string
      configMapHash?: string | null
      payload: ApproveActionPayload
    }): Promise<ApproveResult> => {
      const approved = await approveAction(actionId, payload)
      if ((configMapHash !== undefined || approved.action_id === 'revert_configmap') && (
        approved.action_id !== 'revert_configmap' || approved.action_hash !== configMapHash ||
        approved.id !== actionId || approved.target !== payload.typed_target ||
        approved.status !== 'approved' || approved.still_allowed === false ||
        configMapHold(approved) || approvalExpiry(approved, Date.now(), null).expired
      )) {
        // Refetch the authoritative decision without sending a start request.
        return { action: approved, executeError: null }
      }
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

/**
 * The audit log as pages of AUDIT_PAGE_SIZE, newest first. Each older page asks for before_id = the oldest
 * entry loaded, so a row written meanwhile can neither repeat nor open a gap. The pages are never refetched
 * behind the reader's back (that would shift them); "Refresh" resets to the newest page. `since` is typed in
 * IST and kept so in the URL; the API is sent the UTC instant.
 */
export function useAuditList(filters: AuditUrlFilters) {
  const asked = filters.since ? { ...filters, since: istInputToUtc(filters.since) } : filters
  return useInfiniteQuery({
    queryKey: queryKeys.auditList(filters),
    queryFn: ({ pageParam }) =>
      listAuditLog({ ...asked, limit: AUDIT_PAGE_SIZE, ...(pageParam === null ? {} : { before_id: pageParam }) }),
    initialPageParam: null as number | null,
    getNextPageParam: (lastPage) =>
      lastPage.length >= AUDIT_PAGE_SIZE ? lastPage[lastPage.length - 1].id : undefined,
    retry: false, // a failure is shown with "Try again"; a 422 would only repeat itself
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
}

/** One entry by id: the newest entry below id + 1. Null when the log has no such entry. */
export function useAuditEntry(id: number | null) {
  return useQuery({
    queryKey: queryKeys.auditEntry(id ?? 0),
    queryFn: async () => {
      const [found] = await listAuditLog({ before_id: (id as number) + 1, limit: 1 })
      return found?.id === id ? found : null
    },
    enabled: id !== null,
    retry: false,
    staleTime: Infinity,
  })
}

function isVerifyResult(value: unknown): value is AuditVerifyResult {
  const v = value as Partial<AuditVerifyResult> | null
  return (
    typeof v?.valid === 'boolean' &&
    typeof v.checked_entries === 'number' &&
    (v.valid || typeof v.broken_at_id === 'number')
  )
}

/**
 * The hash-chain check over the whole log. An answer that is not shaped like one is an error, so a bad
 * reply can never read as "intact". It is not retried and not kept: every visit checks again.
 */
export function useAuditChain() {
  return useQuery({
    queryKey: queryKeys.auditVerify(),
    queryFn: async () => {
      const result = await verifyAuditChain()
      if (!isVerifyResult(result)) throw new Error('The check returned an answer that could not be read.')
      return result
    },
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  })
}

export function useEvalResults() {
  return useQuery({
    queryKey: queryKeys.evaluation(),
    queryFn: () => getEvalResults(),
  })
}

export function useInvestigationCode(id: string) {
  return useQuery({
    queryKey: queryKeys.code(id),
    queryFn: () => getCode(id),
    enabled: !!id && (USE_MOCKS || !hasCodeSample(id)),
    retry: false,
    staleTime: 10_000,
  })
}

export function useCodeReview(id: string) {
  const client = useQueryClient()
  const code = useInvestigationCode(id)
  const refresh = () => client.invalidateQueries({ queryKey: queryKeys.codeFix(id), exact: true })
  const fix = useQuery({
    queryKey: queryKeys.codeFix(id),
    queryFn: () => getCodeFix(id),
    // The reader can ship before the fix route. Keep its error until an explicit retry.
    retryOnMount: false,
    refetchOnReconnect: (query) => query.state.status !== 'error',
    enabled: !!id,
    retry: false,
    refetchInterval: (q) => {
      if (
        q.state.status === 'error' &&
        q.state.error instanceof ApiError &&
        [401, 403, 404].includes(q.state.error.status)
      ) {
        return false
      }
      return q.state.data?.status === 'testing' ? 2000 : false
    },
  })
  // The lock belongs to the investigation so navigation cannot reset an uncertain write.
  const lockKey = ['code-fix-write', id] as const
  type Lock = 'ready' | 'pending' | 'uncertain'
  const lock = useQuery<Lock>({
    queryKey: lockKey,
    queryFn: () => 'ready',
    initialData: 'ready',
    enabled: false,
    gcTime: Infinity,
  })
  function setLock(state: Lock) {
    client.setQueryData(lockKey, state)
  }
  function acquire(expected: Lock = 'ready') {
    if (client.getQueryData(lockKey) !== expected) return false
    setLock('pending')
    return true
  }
  const write = useMutation({
    mutationFn: (args: Parameters<typeof writeCodeFix>) => writeCodeFix(...args),
    retry: false,
    networkMode: 'always',
    onSuccess: async (result, [origin]) => {
      const queryKey = queryKeys.codeFix(origin)
      if (result) {
        await client.cancelQueries({ queryKey, exact: true })
        client.setQueryData(queryKey, result)
      }
      await client.invalidateQueries({ queryKey, exact: true })
    },
  })
  return { code, fix, write, refresh, lock: lock.data, acquire, setLock }
}
