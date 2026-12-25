import { INC30 } from '@/landing/inc0030'
import { API_BASE_URL, USE_MOCKS } from '@/lib/config'

/**
 * Whether the app on this machine has the incident the page tells: one GET, and only a 200 with that very
 * incident counts. Another database can have its own INC-0030, and a static host can answer 200 with a page.
 * On mock data the app never asks the backend, so its answer would say nothing about what a link opens.
 */
export async function isInTheApp(): Promise<boolean> {
  if (USE_MOCKS) return false
  const { id, firstAlertAt } = INC30.incident
  try {
    const res = await fetch(`${API_BASE_URL}/api/incidents/${id.value}`, { headers: { Accept: 'application/json' } })
    if (res.status !== 200) return false
    const body = (await res.json()) as { incident?: { id?: string; first_alert_at?: string } } | null
    const found = body?.incident
    return found?.id === id.value && Date.parse(found.first_alert_at ?? '') === Date.parse(firstAlertAt.value)
  } catch {
    return false // The backend is off, or what answered is not our API.
  }
}
