/** How an evidence item reads in a table row, shared by the board and the Signals tab. */

export function formatUtcWindow(start: string | null, end: string | null): string {
  const fmt = (iso: string | null) => {
    if (!iso) return null
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return iso
    return d.toISOString().replace('T', ' ').slice(11, 19) + 'Z'
  }
  const s = fmt(start)
  const e = fmt(end)
  if (!s && !e) return '—'
  if (s && e && s !== e) return `${s} – ${e}`
  return s ?? e ?? '—'
}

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
