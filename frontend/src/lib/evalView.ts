/**
 * What the Evaluation page says about a report, derived from the report alone: the plain-language result, the
 * names of the systems and the failures grouped one row per run and system. Nothing here is written by hand
 * for a particular report.
 */
import { PRODUCT_NAME } from '@/lib/brand'
import { formatFailureField } from '@/lib/evalValidation'
import type { EvalCount, EvalFailure, EvalFailureKind, EvalResults, EvalSystemSummary } from '@/types/api'

/** The system key our own product has in a report; every other key is a baseline. */
export const OUR_SYSTEM = 'RT'

const BASELINE_NAMES: Record<string, string> = {
  B1: 'Raw-log baseline (B1)',
}

export function systemLabel(system: string): string {
  if (system === OUR_SYSTEM) return PRODUCT_NAME
  return BASELINE_NAMES[system] ?? system
}

/** Ours first, then the baselines in the order the report has them. */
export function ourSystemFirst<T extends { system: string }>(rows: readonly T[]): T[] {
  return [...rows].sort((a, b) => Number(b.system === OUR_SYSTEM) - Number(a.system === OUR_SYSTEM))
}

export const formatInt = (n: number) => Math.round(n).toLocaleString('en-US')

/** "6 of 11 (55%)", or null when there was nothing to count. */
export function formatCount(c: EvalCount): string | null {
  if (c.total === 0) return null
  return `${c.correct} of ${c.total} (${Math.round((c.correct / c.total) * 100)}%)`
}

/** Runs per system, counted from the run list; one run id is one run. */
export function runsPerSystem(report: EvalResults): Map<string, number> {
  const ids = new Map<string, Set<string>>()
  for (const run of report.runs) {
    if (!ids.has(run.system)) ids.set(run.system, new Set())
    ids.get(run.system)!.add(run.run_id)
  }
  return new Map([...ids].map(([system, set]) => [system, set.size]))
}

function joinList(parts: string[]): string {
  return parts.length <= 1 ? (parts[0] ?? '') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`
}

/**
 * The result in plain sentences, one string per paragraph: how often each system put the right cause first,
 * input tokens per run, how many runs on which model, and that the sample is small. Empty for a report with no
 * systems.
 */
export function buildHeadline(report: EvalResults): string[] {
  const systems: EvalSystemSummary[] = ourSystemFirst(report.summary)
  if (systems.length === 0) return []

  const lines: string[] = []

  const [lead, ...others] = systems
  const known = systems.filter((s) => s.top1.all.total > 0)
  if (known.length === 0) {
    lines.push('This report has no runs with a known cause, so there is no first-place rate to give.')
  } else {
    const sentence = (s: EvalSystemSummary, first: boolean) => {
      const count = formatCount(s.top1.all)
      if (count === null) return `${systemLabel(s.system)} had no runs with a known cause.`
      const [outOf, percent] = [count.slice(0, count.indexOf(' (')), count.slice(count.indexOf(' ('))]
      return first
        ? `${systemLabel(s.system)} put the right cause first in ${outOf} runs with a known cause${percent}.`
        : `${systemLabel(s.system)} did so in ${outOf}${percent}.`
    }
    lines.push([sentence(lead, true), ...others.map((s) => sentence(s, false))].join(' '))
  }

  const tokens = systems.map((s) => `${systemLabel(s.system)} ${s.tokens.input ? formatInt(s.tokens.input.mean) : 'not reported'}`)
  lines.push(`Input tokens per run, on average: ${tokens.join('; ')}.`)

  const perSystem = runsPerSystem(report)
  const counts = [...new Set(perSystem.values())]
  const models = [...new Set(systems.flatMap((s) => s.models))]
  const attempts = report.k === 1 ? 'one attempt each' : typeof report.k === 'number' ? `${report.k} attempts each` : null
  const runsPart =
    counts.length === 1
      ? `${counts[0]} runs per system`
      : systems.map((s) => `${systemLabel(s.system)} ${perSystem.get(s.system) ?? 0}`).join(', ') + ' runs'
  lines.push(
    [runsPart, attempts, models.length > 0 ? `on ${joinList(models)}` : null].filter(Boolean).join(', ').replace(', on ', ' on ') + '.',
  )

  const weight = lead.top1.all.total > 0 ? Math.round(100 / lead.top1.all.total) : null
  lines.push(
    weight === null
      ? 'That is a small sample, so read it as a direction, not a proven difference.'
      : `That is a small sample: one run moves a rate by about ${weight} points, so read it as a direction, not a proven difference.`,
  )
  return lines
}

export interface FailureReason {
  kind: EvalFailureKind
  detail: string
}

export interface FailureRow {
  runId: string
  system: string
  /** Which attempt of the run this was (1 unless the report ran each case k > 1 times). */
  repetition: number
  split: EvalFailure['split']
  reasons: FailureReason[]
  /** What the system answered, and the truth, as the report words them. Different values for one run are all kept. */
  answer: string
  truth: string
}

const unique = (values: (string | null | undefined)[]) => [...new Set(values.filter((v): v is string => Boolean(v)))]

/**
 * One row per run, system and attempt, with every reason that attempt failed for. Our own rows come first,
 * then the baselines'; inside each, by run id, then attempt.
 */
export function groupFailures(failures: readonly EvalFailure[]): FailureRow[] {
  const rows = new Map<string, FailureRow & { answers: string[]; truths: string[] }>()
  for (const f of failures) {
    const repetition = f.repetition ?? 1
    const key = `${f.system}\u0000${f.run_id}\u0000${repetition}`
    let row = rows.get(key)
    if (!row) {
      row = { runId: f.run_id, system: f.system, repetition, split: f.split, reasons: [], answer: '', truth: '', answers: [], truths: [] }
      rows.set(key, row)
    }
    row.reasons.push({ kind: f.kind, detail: f.detail })
    // The report words them as strings; an older shape may hold objects, which formatFailureField reads safely.
    row.answers.push(formatFailureField(f.answer))
    row.truths.push(formatFailureField(f.truth))
  }
  const grouped = [...rows.values()].map(({ answers, truths, ...row }) => ({
    ...row,
    answer: unique(answers).join('; '),
    truth: unique(truths).join('; '),
  }))
  return ourSystemFirst(grouped.sort((a, b) => a.runId.localeCompare(b.runId) || a.repetition - b.repetition))
}

/** The distinct runs among the rows, per system: one run id is one run, however many attempts failed. */
function runsBySystem(rows: readonly FailureRow[]): Map<string, Set<string>> {
  const runs = new Map<string, Set<string>>()
  for (const row of rows) {
    if (!runs.has(row.system)) runs.set(row.system, new Set())
    runs.get(row.system)!.add(row.runId)
  }
  return runs
}

/** "16 runs failed", "1 run failed", and with several attempts per run "3 runs failed, in 5 attempts". */
export function failedRunsPhrase(rows: readonly FailureRow[]): string {
  const runs = [...runsBySystem(rows).values()].reduce((n, set) => n + set.size, 0)
  const phrase = `${runs} ${runs === 1 ? 'run' : 'runs'} failed`
  return rows.length === runs ? phrase : `${phrase}, in ${rows.length} attempts`
}

/** "5 for Hypocenter, 11 for Raw-log baseline (B1)": the failed runs of each system. */
export function failedRunsBySystem(rows: readonly FailureRow[]): string {
  const counts = new Map<string, number>()
  for (const [system, set] of runsBySystem(rows)) counts.set(system, set.size)
  return ourSystemFirst([...counts].map(([system, n]) => ({ system, n })))
    .map(({ system, n }) => `${n} for ${systemLabel(system)}`)
    .join(', ')
}
