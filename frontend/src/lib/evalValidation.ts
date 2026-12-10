import type { EvalResults } from '@/types/api'

export type EvalValidationResult =
  | { ok: true; data: EvalResults }
  | { ok: false; error: string }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isString(value: unknown): value is string {
  return typeof value === 'string'
}

function isOptionalString(value: unknown): boolean {
  return value === undefined || value === null || typeof value === 'string'
}

export function validateEvalResults(value: unknown): EvalValidationResult {
  if (!isRecord(value)) {
    return { ok: false, error: 'Report root must be a JSON object.' }
  }

  if (value.version !== 1) {
    return { ok: false, error: `Unsupported report version: expected 1, got ${String(value.version)}.` }
  }

  if (!isString(value.eval_id) || !value.eval_id.trim()) {
    return { ok: false, error: 'Missing or invalid top-level field: eval_id (expected non-empty string).' }
  }

  if (!isString(value.generated_at) || !value.generated_at.trim()) {
    return { ok: false, error: 'Missing or invalid top-level field: generated_at (expected string).' }
  }

  if (!Array.isArray(value.summary)) {
    return { ok: false, error: 'Missing or invalid top-level field: summary (expected array).' }
  }

  if (!Array.isArray(value.runs)) {
    return { ok: false, error: 'Missing or invalid top-level field: runs (expected array).' }
  }

  if (!Array.isArray(value.failures)) {
    return { ok: false, error: 'Missing or invalid top-level field: failures (expected array).' }
  }

  for (let i = 0; i < value.summary.length; i += 1) {
    const item = value.summary[i]
    if (!isRecord(item)) {
      return { ok: false, error: `summary[${i}] must be an object.` }
    }
    if (!isString(item.system)) {
      return { ok: false, error: `summary[${i}].system must be a string.` }
    }
    if (!isRecord(item.top1)) {
      return { ok: false, error: `summary[${i}].top1 must be an object.` }
    }
    if (!isRecord(item.citations)) {
      return { ok: false, error: `summary[${i}].citations must be an object.` }
    }
    if (!isRecord(item.api)) {
      return { ok: false, error: `summary[${i}].api must be an object.` }
    }
  }

  for (let i = 0; i < value.runs.length; i += 1) {
    const run = value.runs[i]
    if (!isRecord(run)) {
      return { ok: false, error: `runs[${i}] must be an object.` }
    }
    for (const field of ['run_id', 'system', 'split', 'kind', 'status'] as const) {
      if (!isString(run[field])) {
        return { ok: false, error: `runs[${i}].${field} must be a string.` }
      }
    }
  }

  for (let i = 0; i < value.failures.length; i += 1) {
    const failure = value.failures[i]
    if (!isRecord(failure)) {
      return { ok: false, error: `failures[${i}] must be an object.` }
    }
    for (const field of ['run_id', 'system', 'split', 'kind', 'detail'] as const) {
      if (!isString(failure[field])) {
        return { ok: false, error: `failures[${i}].${field} must be a string.` }
      }
    }
    if (!isOptionalString(failure.answer)) {
      return {
        ok: false,
        error: `failures[${i}].answer must be a string or null (got ${typeof failure.answer}).`,
      }
    }
    if (!isOptionalString(failure.truth)) {
      return {
        ok: false,
        error: `failures[${i}].truth must be a string or null (got ${typeof failure.truth}).`,
      }
    }
  }

  return { ok: true, data: value as unknown as EvalResults }
}

export function formatFailureField(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value || '—'
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)

  if (isRecord(value)) {
    // Answer shape: { service, category, level }
    if (typeof value.service === 'string' && typeof value.category === 'string') {
      const level = typeof value.level === 'string' ? ` (${value.level})` : ''
      return `${value.service} / ${value.category}${level}`
    }
    // Truth shape: { service, categories, harmless }
    if (Array.isArray(value.categories)) {
      const svc = typeof value.service === 'string' && value.service ? value.service : 'none'
      const cats = value.categories.map((c) => String(c)).join(', ') || '—'
      const harmless =
        Array.isArray(value.harmless) && value.harmless.length > 0
          ? ` [harmless: ${value.harmless.map((h) => String(h)).join(', ')}]`
          : ''
      return `${svc} / ${cats}${harmless}`
    }
  }

  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}
