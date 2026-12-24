import type { AlertSeverity, IncidentStatus } from '@/types/api'

/** For the dark cards under the ground: the same colours in light and night. */
export const LABEL_TONES = {
  alarm: 'border-alarm bg-alarm text-drawn',
  glow: 'border-glow bg-glow text-drawn',
  white: 'border-on-layer bg-on-layer text-drawn',
  'glow-line': 'border-glow text-glow',
  line: 'border-on-layer text-on-layer',
  dashed: 'border-dashed border-on-layer text-on-layer',
} as const

export type LabelTone = keyof typeof LABEL_TONES

export const SEVERITY_LABEL_TONE: Record<AlertSeverity, LabelTone> = {
  critical: 'alarm',
  warning: 'glow-line',
  info: 'line',
}

/** `glow` is kept for an answer that is ready to check. */
export const STATUS_LABEL_TONE: Record<IncidentStatus, LabelTone> = {
  open: 'white',
  investigating: 'dashed',
  diagnosed: 'glow',
  mitigating: 'line',
  resolved: 'line',
}
