/**
 * Synthetic mock data for building the UI before the backend exists.
 * Will be replaced by fixtures generated into contracts/mocks/.
 */
import type { IncidentSummary } from '@/types/domain'

export const mockIncidents: IncidentSummary[] = [
  {
    id: 'INC-0001',
    title: 'Checkout 5xx across gateway, order and payment',
    status: 'awaiting_review',
    opened_at: '2026-11-30T10:09:20Z',
    alert_count: 4,
    services: ['gateway', 'order', 'payment'],
  },
]
