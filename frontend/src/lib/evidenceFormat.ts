/** How an evidence item reads in a table row, shared by the board and the Signals tab. */

export function formatSummaryPreview(summary: Record<string, unknown>): string {
  if (typeof summary.text === 'string' && summary.text.trim()) {
    return summary.text
  }
  const entries = Object.entries(summary)
    .slice(0, 3)
    .map(([key, value]) => {
      const rendered =
        typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
          ? String(value)
          : JSON.stringify(value)
      return `${key}: ${rendered}`
    })
  return entries.join('; ') || '—'
}

/** The letter in an evidence ID is its type (contracts: E-<type>-NNN). */
const KINDS: Record<string, string> = {
  M: 'Metric',
  L: 'Log cluster',
  T: 'Trace',
  K: 'K8s event',
  C: 'Change',
  V: 'Version split',
}

export function evidenceKind(evidenceId: string): string {
  return KINDS[evidenceId.split('-')[1]] ?? 'Evidence'
}
