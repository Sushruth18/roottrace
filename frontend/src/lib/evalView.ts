/**
 * What the Evaluation page says about a report, derived from the report alone: the score, the names of the
 * systems, what our own system got wrong by its real cause, and the failures grouped one row per run and system.
 * Nothing here is written by hand for a particular report.
 */
import { PRODUCT_NAME } from '@/lib/brand'
import { formatFailureField } from '@/lib/evalValidation'
import { capitalize, humanize } from '@/lib/statusStyles'
import { formatIstDate } from '@/lib/time'
import type { EvalCount, EvalFailure, EvalFailureKind, EvalResults, EvalRun, EvalSystemSummary } from '@/types/api'

/** The system key our own product has in a report; every other key is a baseline. */
export const OUR_SYSTEM = 'RT'
/** The baseline that is the same AI with only the error logs and the alerts. */
export const RAW_LOGS = 'B1'

const BASELINE_NAMES: Record<string, string> = {
  A0: `${PRODUCT_NAME} without Gemini`,
  [RAW_LOGS]: 'Raw-log baseline (B1)',
  B2: 'Loudest service (simple rule)',
}

export function systemLabel(system: string): string {
  if (system === OUR_SYSTEM) return PRODUCT_NAME
  return BASELINE_NAMES[system] ?? system
}

/**
 * The report's own prose names the systems by their keys ("RT and B1 on Flash-Lite"); a reader knows them by the
 * names on this page. B1 keeps its key, which is part of its name.
 */
export const withSystemNames = (text: string) =>
  text.replace(new RegExp(`\\b(?:${OUR_SYSTEM}|A0|B2)\\b`, 'g'), (key) => systemLabel(key))

const unique = (values: (string | null | undefined)[]) => [...new Set(values.filter((v): v is string => Boolean(v)))]

/** Ours first, then the baselines in the order the report has them. */
export function ourSystemFirst<T extends { system: string }>(rows: readonly T[]): T[] {
  return [...rows].sort((a, b) => Number(b.system === OUR_SYSTEM) - Number(a.system === OUR_SYSTEM))
}

/** Halves go to the even number, as in the report's own report.md: a median of 11,574.5 reads 11,574 in both. */
const INT = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0, roundingMode: 'halfEven' })
export const formatInt = (n: number) => INT.format(n)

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

function joinList(parts: string[], word = 'and'): string {
  return parts.length <= 1 ? (parts[0] ?? '') : `${parts.slice(0, -1).join(', ')} ${word} ${parts[parts.length - 1]}`
}

/** Attempts per run: the report's k, 1 when it does not say. */
export const attemptsPerRun = (report: EvalResults) => (typeof report.k === 'number' && report.k > 1 ? report.k : 1)

/** Attempts per run of each system. One that calls no model answers once, whatever the report's k. */
export function attemptsBySystem(report: EvalResults): Map<string, number> {
  const most = new Map<string, number>(Object.entries(report.answers_per_run ?? {}))
  for (const run of report.runs) most.set(run.system, Math.max(most.get(run.system) ?? 1, run.repetition ?? 1))
  return most
}

/** True when a system in the report has fewer attempts per run than the report's k. */
const someAnsweredFewer = (report: EvalResults) => {
  const attempts = attemptsBySystem(report)
  return report.summary.some((s) => (attempts.get(s.system) ?? 1) < attemptsPerRun(report))
}

const withCause = (run: EvalRun) => run.kind === 'fault' || run.kind === 'coincidental'

/**
 * The recorded failures behind our score, each counted once. With k tries at each, the score counts k answers
 * for every one of them, so its total is not this number.
 */
export function recordingsWithCause(report: EvalResults): number {
  const total = ourSystemFirst(report.summary)[0]?.top1.all.total ?? 0
  if (attemptsPerRun(report) === 1) return total
  return new Set(report.runs.filter(withCause).map((run) => run.run_id)).size
}

/** "10 recordings, 2 tries each", for a system in a report with several tries. Null when every one had a single try. */
export function triesNote(report: EvalResults, system: string): string | null {
  if (attemptsPerRun(report) === 1) return null
  const recordings = recordingsWithCause(report)
  const tries = attemptsBySystem(report).get(system) ?? 1
  return `${recordings} ${recordings === 1 ? 'recording' : 'recordings'}, ${tries === 1 ? 'one try' : `${tries} tries`} each`
}

/** True for a system that names a service and never a cause: the report counts no answer of it as a cause. */
export const namesNoCause = (s: EvalSystemSummary) => s.top1.all.total === 0 && s.service_top1.all.total > 0

/** How a system is named beside its score, and what it had to work with. */
export function scoreName(system: EvalSystemSummary, report: EvalResults): { name: string; note: string | null } {
  if (system.system === OUR_SYSTEM) return { name: PRODUCT_NAME, note: null }
  const models = joinList(system.models)
  if (system.system !== RAW_LOGS) return { name: systemLabel(system.system), note: models ? `on ${models}` : null }
  const given = 'given only the error logs and the alerts'
  const ours = report.summary.find((s) => s.system === OUR_SYSTEM)
  const sameModels = models !== '' && ours !== undefined && joinList(ours.models) === models
  return sameModels
    ? { name: 'The same AI', note: given }
    : { name: systemLabel(system.system), note: models ? `on ${models}, ${given}` : given }
}

/** A system's column heading: in plain words first where there are any. */
export function columnName(system: string): { name: string; code: string | null } {
  return system === RAW_LOGS ? { name: 'Error logs and alerts only', code: systemLabel(system) } : { name: systemLabel(system), code: null }
}

/**
 * The sentences above the scores: how many recorded failures were asked about, how many times each, and how much
 * one of them weighs. Null when no run had a known cause, because then there is no score.
 */
export function scoreIntro(report: EvalResults): { question: string; sample: string } | null {
  const runs = recordingsWithCause(report)
  if (runs === 0) return null
  const k = attemptsPerRun(report)
  const points = Math.round(100 / runs)
  const failures = `${runs} recorded ${runs === 1 ? 'failure' : 'failures'}`
  return {
    question:
      `We broke our own test shop on purpose and asked for the cause of ${failures}` +
      (k === 1
        ? '. This is how many each got right on its first answer.'
        : `, ${someAnsweredFewer(report) ? 'up to ' : ''}${k} times each. This is how many of all those answers put the right cause first.`),
    sample:
      k === 1
        ? `A small sample: one run moves a score by about ${points} points. Read it as a direction, not proof.`
        : `A small sample: all the answers to one failure are worth about ${points} points of a score, and asking again does not make the sample larger. Read it as a direction, not proof.`,
  }
}

/** "12 runs each, one attempt per run, on gemini-3.5-flash-lite, 10 Dec 2026." */
export function reportNote(report: EvalResults): string {
  const systems = ourSystemFirst(report.summary)
  const perSystem = runsPerSystem(report)
  const counts = new Set(systems.map((s) => perSystem.get(s.system) ?? 0))
  const k = attemptsPerRun(report)
  const models = [...new Set(systems.flatMap((s) => s.models))]
  const [each] = counts
  return `${[
    counts.size === 1
      ? `${each} ${each === 1 ? 'run' : 'runs'} each`
      : `${systems.map((s) => `${systemLabel(s.system)} ${perSystem.get(s.system) ?? 0}`).join(', ')} runs`,
    k === 1 ? 'one attempt per run' : `${someAnsweredFewer(report) ? 'up to ' : ''}${k} attempts per run`,
    ...(models.length > 0 ? [`on ${joinList(models)}`] : []),
    formatIstDate(report.generated_at),
  ].join(', ')}.`
}

/** The report's categories in plain words. One that is not here is shown in the report's own word. */
const CATEGORY_NAMES: Record<string, string> = {
  deployment_regression: 'Bad release',
  config_error: 'Wrong settings',
  memory_exhaustion: 'Memory running out',
  cpu_saturation: 'Processor overload',
  network_latency: 'Slow connections',
  dependency_unavailable: 'Needed service down',
  database_connectivity: 'Lost database connection',
  database_slow_query: 'Slow database queries',
  pod_failure: 'Failing pod',
  no_clear_fault: 'No clear fault',
  unknown: 'Unknown cause',
}
export const categoryName = (category: string) => CATEGORY_NAMES[category] ?? capitalize(humanize(category))

const inSentence = (names: string[]) => joinList(names, 'or').replace(/^./, (c) => c.toLowerCase())

export interface Miss {
  runId: string
  repetition: number
  /** "Answered failing pod on order, it was memory running out on order." */
  sentence: string
  /** The report's own reasons, word for word. */
  reasons: string[]
}

export interface MissGroup {
  cause: string
  misses: Miss[]
}

/** The runs with a known cause that our own system did not get right, by their real cause, the biggest group first. */
export function missesByCause(report: EvalResults): MissGroup[] {
  const groups = new Map<string, Miss[]>()
  for (const run of report.runs) {
    if (run.system !== OUR_SYSTEM || !withCause(run) || run.correct_top1 === true) continue
    const names = (run.truth?.categories ?? []).map(categoryName)
    const cause = names.length > 0 ? joinList(names, 'or') : 'Cause not given'
    if (!groups.has(cause)) groups.set(cause, [])
    groups.get(cause)!.push({
      runId: run.run_id,
      repetition: run.repetition ?? 1,
      sentence: missSentence(run, names),
      reasons: unique(report.failures.filter((f) => isOf(f, run)).map((f) => f.detail)),
    })
  }
  return [...groups].map(([cause, misses]) => ({ cause, misses })).sort((a, b) => b.misses.length - a.misses.length)
}

const isOf = (f: EvalFailure, run: EvalRun) =>
  f.system === run.system && f.run_id === run.run_id && (f.repetition ?? 1) === (run.repetition ?? 1)

function missSentence(run: EvalRun, truth: string[]): string {
  const on = (service: string | null | undefined) => (service ? ` on ${service}` : '')
  const answered = run.answer ? `Answered ${inSentence([categoryName(run.answer.category)])}${on(run.answer.service)}` : 'No answer'
  return truth.length > 0 ? `${answered}, it was ${inSentence(truth)}${on(run.truth?.service)}.` : `${answered}.`
}

const NUMBER_WORDS = 'one two three four five six seven eight nine ten eleven twelve'.split(' ')
/** "five", and figures above twelve. */
export const numberWord = (n: number) => NUMBER_WORDS[n - 1] ?? String(n)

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
