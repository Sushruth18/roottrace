// Mirrors backend/app/codefix/schemas.py. Nullable keys are still required.
export type CodeStatus = 'found' | 'partial' | 'unavailable'
export type CodeFixStatus = 'drafted' | 'refused' | 'testing' | 'proven' | 'not_proven' | 'rejected'
export type PullRequestChecks = 'waiting' | 'passed' | 'failed'

export interface CodeChange {
  old_commit: string | null
  new_commit: string
  message: string | null
  author: string | null
  removed_by_rollback: string[]
}

export interface SnippetLine {
  n: number
  text: string
  failing: boolean
}

export interface CodeLog {
  at: string | null
  message: string
  trace_id: string | null
  traceback: string
  ending_here: number
  tracebacks_total: number
}

export interface CodeLocation {
  path: string
  function: string
  line: number
  error: string
  evidence_id: string | null
  line_confirmed: boolean
  added_by_release: boolean
  snippet: SnippetLine[]
  log?: CodeLog | null
}

export interface CodeTrigger {
  field: string
  value: string | number | boolean | null
  shown_as: string
  failing_with_value: number
  failing_total: number
  working_with_value: number
  working_total: number
  example_field: string
  examples: string[]
  examples_total: number
}

export interface CodeResponse {
  status: CodeStatus
  reason: string | null
  service: string | null
  change: CodeChange | null
  location: CodeLocation | null
  trigger: CodeTrigger | null
}

export interface DiffLine {
  n: number
  text: string
}

export interface FixCheck {
  name: string
  ok: boolean
}

export interface TestRun {
  ok: boolean
  summary: string
  output: string
}

export interface PullRequest {
  url: string
  checks: PullRequestChecks
  merged: boolean
}

export interface FixRuns {
  new_test_before: TestRun | null
  new_test_after: TestRun | null
  all_tests_after: TestRun | null
}

export interface CodeFixResponse {
  status: CodeFixStatus
  reason: string | null
  explanation: string
  path: string
  before: DiffLine[] | null
  after: DiffLine[] | null
  test_name: string | null
  test_code: string | null
  checks: FixCheck[]
  draft_hash: string | null
  approved_by: string | null
  branch: string | null
  pull_request: PullRequest | null
  runs: FixRuns
}

export interface ApproveCodeFixRequest {
  typed_target: string
  draft_hash: string
}

export interface RejectCodeFixRequest {
  reason: string
}
