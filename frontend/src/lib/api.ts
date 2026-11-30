/**
 * API client stub. The FastAPI backend (MS) is not ready: with USE_MOCKS on,
 * calls resolve from src/mocks. Endpoint paths are placeholders until the
 * backend publishes its routes.
 */
import { API_BASE_URL, USE_MOCKS } from '@/lib/config'
import { mockIncidents } from '@/mocks/incidents'
import type { IncidentSummary } from '@/types/domain'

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

export async function listIncidents(): Promise<IncidentSummary[]> {
  if (USE_MOCKS) return mockIncidents
  return apiGet<IncidentSummary[]>('/incidents')
}
