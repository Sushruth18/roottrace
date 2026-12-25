import type { AlertSeverity, IncidentStatus } from '@/types/api'

/** Filled ones look the same everywhere. Outlined ones are for the dark cards; `band-*` take a band's text colour. */
export const LABEL_TONES = {
  alarm: 'border-alarm bg-alarm text-drawn',
  glow: 'border-glow bg-glow text-drawn',
  white: 'border-on-layer bg-on-layer text-drawn',
  'glow-line': 'border-glow text-glow',
  line: 'border-on-layer text-on-layer',
  dashed: 'border-dashed border-on-layer text-on-layer',
  'band-line': 'border-current',
  'band-dashed': 'border-dashed border-current',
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

/** The same two on a coloured band: the incident page's header. */
export const SEVERITY_BAND_TONE: Record<AlertSeverity, LabelTone> = {
  critical: 'alarm',
  warning: 'band-line',
  info: 'band-line',
}

export const STATUS_BAND_TONE: Record<IncidentStatus, LabelTone> = {
  open: 'white',
  investigating: 'band-dashed',
  diagnosed: 'glow',
  mitigating: 'band-line',
  resolved: 'band-line',
}
