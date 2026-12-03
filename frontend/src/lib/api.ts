import { API_BASE_URL, USE_MOCKS } from '@/lib/config'
import {
  mockGetEvidence,
  mockGetIncident,
  mockGetInvestigation,
  mockGetStats,
  mockGetTopology,
  mockListAlerts,
  mockListIncidents,
  mockPostAlert,
  mockRerunInvestigation,
  mockReviewHypothesis,
} from '@/mocks/store'
import type {
  Alert,
  EvidenceItem,
  HypothesisReviewPayload,
  HypothesisReviewResponse,
  InboxStats,
  IncidentDetail,
  IncidentStatus,
  IncidentSummary,
  IncidentTopology,
  Investigation,
  ListAlertsParams,
  NewAlert,
  PostAlertResponse,
} from '@/types/api'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export async function apiGet<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE_URL}/api${path}`, {
    ...init,
    headers: { Accept: 'application/json', ...init?.headers },
  })
  if (!res.ok) {
    throw new ApiError(res.status, `GET ${path} failed: ${res.status} ${res.statusText}`)
  }
  return (await res.json()) as T
}

export async function apiPost<TBody, TResponse>(
  path: string,
  body: TBody,
  init?: RequestInit,
): Promise<TResponse> {
  const res = await fetch(`${API_BASE_URL}/api${path}`, {
    method: 'POST',
    ...init,
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      ...init?.headers,
    },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    throw new ApiError(res.status, `POST ${path} failed: ${res.status} ${res.statusText}`)
  }
  return (await res.json()) as TResponse
}

export async function listIncidents(status?: IncidentStatus): Promise<IncidentSummary[]> {
  if (USE_MOCKS) return mockListIncidents(status)
  const qs = status ? `?status=${encodeURIComponent(status)}` : ''
  return apiGet<IncidentSummary[]>(`/incidents${qs}`)
}

export async function getIncident(id: string): Promise<IncidentDetail> {
  if (USE_MOCKS) return mockGetIncident(id)
  return apiGet<IncidentDetail>(`/incidents/${encodeURIComponent(id)}`)
}

export async function getInvestigation(id: string): Promise<Investigation> {
  if (USE_MOCKS) return mockGetInvestigation(id)
  return apiGet<Investigation>(`/investigations/${encodeURIComponent(id)}`)
}

export async function getEvidence(
  investigationId: string,
  evidenceId: string,
): Promise<EvidenceItem> {
  if (USE_MOCKS) return mockGetEvidence(investigationId, evidenceId)
  const qs = new URLSearchParams({ investigation_id: investigationId }).toString()
  return apiGet<EvidenceItem>(`/evidence/${encodeURIComponent(evidenceId)}?${qs}`)
}

export async function listAlerts(params?: ListAlertsParams): Promise<Alert[]> {
  if (USE_MOCKS) return mockListAlerts(params)
  const search = new URLSearchParams()
  if (params?.since) search.set('since', params.since)
  if (params?.status) search.set('status', params.status)
  const qs = search.toString()
  return apiGet<Alert[]>(`/alerts${qs ? `?${qs}` : ''}`)
}

export async function postAlert(payload: NewAlert): Promise<PostAlertResponse> {
  if (USE_MOCKS) return mockPostAlert(payload)
  return apiPost<NewAlert, PostAlertResponse>('/alerts', payload)
}

export async function getStats(): Promise<InboxStats> {
  if (USE_MOCKS) return mockGetStats()
  return apiGet<InboxStats>('/stats')
}

export async function rerunInvestigation(
  incidentId: string,
  reason?: string,
): Promise<Investigation> {
  if (USE_MOCKS) return mockRerunInvestigation(incidentId)
  return apiPost<{ reason?: string }, Investigation>(
    `/incidents/${encodeURIComponent(incidentId)}/investigations`,
    reason ? { reason } : {},
  )
}

export async function getTopology(incidentId: string): Promise<IncidentTopology> {
  if (USE_MOCKS) return mockGetTopology(incidentId)
  return apiGet<IncidentTopology>(`/incidents/${encodeURIComponent(incidentId)}/topology`)
}

export async function reviewHypothesis(
  hypothesisId: string,
  payload: HypothesisReviewPayload,
): Promise<HypothesisReviewResponse> {
  if (USE_MOCKS) return mockReviewHypothesis(hypothesisId, payload)
  return apiPost<HypothesisReviewPayload, HypothesisReviewResponse>(
    `/hypotheses/${encodeURIComponent(hypothesisId)}/review`,
    payload,
  )
}
