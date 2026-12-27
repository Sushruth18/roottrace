import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import examples from '../../../../docs/configmap-action-examples.json'
import { ActionCard } from '@/components/actions/ActionCard'
import { AuditSingle } from '@/components/audit/AuditLine'
import { approveAction, executeAction } from '@/lib/api'
import { ApiError } from '@/lib/apiError'
import { actionPhase, configMapChanges, dryRunReturned } from '@/lib/actionState'
import { auditTitle } from '@/lib/auditView'
import type { ActionRecord, AuditLogEntry } from '@/types/api'

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  approveAction: vi.fn(),
  executeAction: vi.fn(),
}))

// The examples are HTTP captures. JSON imports widen the status and service literals to string.
const preview = examples.dry_run_done as ActionRecord
const approved: ActionRecord = {
  ...examples.approved as ActionRecord,
  latest_approval: { ...examples.approved.latest_approval, decision: 'approve', expires_at: '2099-01-01T00:00:00Z' },
}
const button = 'Approve config revert'
const withDiff = (fields: Record<string, unknown>): ActionRecord => ({
  ...preview, dry_run_diff: { ...preview.dry_run_diff, ...fields },
})

function show(action: ActionRecord) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
  const card = (row: ActionRecord) => (
    <QueryClientProvider client={client}><ActionCard action={row} /></QueryClientProvider>
  )
  const view = render(card(action))
  return { ...view, update: (row: ActionRecord) => view.rerender(card(row)) }
}

beforeEach(() => {
  vi.mocked(approveAction).mockReset()
  vi.mocked(executeAction).mockReset()
})

describe('server-supplied ConfigMap plan', () => {
  it.each(['catalog', 'order', 'payment', 'inventory'] as const)('shows the separate names for %s', (target) => {
    show({ ...examples.proposed as ActionRecord, target, configmap: `${target}-config` })
    expect(screen.getByRole('heading', { name: 'Revert ConfigMap' })).toBeTruthy()
    for (const text of [target, `${target}-config`, 'shop', 'Proposed', 'Medium risk']) {
      expect(screen.getByText(text)).toBeTruthy()
    }
    expect(screen.getByRole('button', { name: 'Request dry-run' })).toBeTruthy()
    expect(screen.queryByText('Configuration restored.')).toBeNull()
  })

  it('shows public multi-key changes as text, including a long key, long value and empty restore', () => {
    const key = 'LONG_KEY_'.repeat(20)
    const value = '<b>literal</b>' + 'v'.repeat(500)
    const view = show(withDiff({
      key_changes: [...examples.dry_run_done.dry_run_diff.key_changes, { key, current_value: value, restored_value: '' }],
      expected: { changes: ['PRIVATE'] }, changes: ['PRIVATE'], warnings: ['PRIVATE'],
    }))
    const diff = within(screen.getByRole('list', { name: 'Configuration changes' }))
    expect(diff.getAllByText('Current')).toHaveLength(2)
    expect(diff.getAllByText('Restore to')).toHaveLength(2)
    for (const text of ['PAYMENT_TIMEOUT_MS', '40', '1500', key, value, 'Empty string']) {
      expect(diff.getByText(text)).toBeTruthy()
    }
    expect(view.container.textContent).not.toContain('PRIVATE')
    expect(screen.getByText('Applying these changes will restart the order Deployment.')).toBeTruthy()
  })

  it.each([
    { deployment: 'catalog' }, { configmap: 'other' }, { namespace: 'other' }, { service: 'payment' },
    { resource: 'Deployment/order' }, { restart_required: false }, { dry_run_server_side: 'failed' },
    { key_changes: [] }, { key_changes: [{ key: 'X', current_value: '1' }] },
    { key_changes: [{ key: 'X', current_value: '1', restored_value: null }] },
    { key_changes: Array(2).fill({ key: 'X', current_value: '2', restored_value: '1' }) },
  ])('rejects incomplete or conflicting public diff %j', (fields) => {
    const row = withDiff(fields)
    expect(configMapChanges(row)).toBeNull()
    expect(dryRunReturned(row)).toBe(false)
  })

  it('withholds approval and execution for an incomplete record without falling back to internal values', () => {
    const view = show({ ...preview, configmap: undefined })
    expect(screen.getByText(/preview is incomplete/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: button })).toBeNull()
    view.update({ ...approved, dry_run_diff: null })
    expect(screen.queryByRole('button', { name: 'Execute approved action' })).toBeNull()
  })
})

async function open() {
  const user = userEvent.setup()
  const view = show(preview)
  const opener = screen.getByRole('button', { name: button })
  await user.click(opener)
  const dialog = within(screen.getByRole('dialog'))
  const field = dialog.getByLabelText(/Type the service name/)
  const submit = dialog.getByRole('button', { name: button })
  fireEvent.change(dialog.getByLabelText(/Reason for approving/), { target: { value: 'Reviewed' } })
  return { ...view, user, dialog, field, submit, opener }
}

describe('approval', () => {
  it('requires the exact service and sends only the decision, then starts execution once', async () => {
    vi.mocked(approveAction).mockResolvedValue(approved)
    vi.mocked(executeAction).mockResolvedValue(examples.executing as ActionRecord)
    const { dialog, field, submit } = await open()
    expect(dialog.getByText('order-config')).toBeTruthy()
    expect(dialog.getByText(/restart the order Deployment/)).toBeTruthy()
    expect(dialog.getByText(/verify recovery/)).toBeTruthy()
    for (const value of ['', 'order-config', 'payment', 'Order', ' order', 'order ']) {
      fireEvent.change(field, { target: { value } })
      expect(submit.hasAttribute('disabled')).toBe(true)
    }
    fireEvent.change(field, { target: { value: 'order' } })
    expect(submit.hasAttribute('disabled')).toBe(false)
    act(() => { submit.click(); submit.click() })
    await waitFor(() => expect(executeAction).toHaveBeenCalledTimes(1))
    expect(approveAction).toHaveBeenCalledTimes(1)
    expect(approveAction).toHaveBeenCalledWith(preview.id, { typed_target: 'order', reason: 'Reviewed' })
  })

  it('keeps a 403 refusal visible without starting the action', async () => {
    vi.mocked(approveAction).mockRejectedValue(new ApiError(403, 'Requires approver role', 'forbidden'))
    const { field, submit } = await open()
    fireEvent.change(field, { target: { value: 'order' } })
    fireEvent.click(submit)
    expect((await screen.findByRole('alert')).textContent).toContain('Requires approver role')
    expect(executeAction).not.toHaveBeenCalled()
  })

  it('returns keyboard focus and honors a server hold during approval', async () => {
    const { user, update, opener } = await open()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(document.activeElement).toBe(opener))
    await user.click(opener)
    update({ ...preview, still_allowed: false, not_allowed_reason: 'A later investigation replaced this one.' })
    expect(within(screen.getByRole('dialog')).getByText(/later investigation/)).toBeTruthy()
    expect(screen.queryByLabelText(/Type the service/)).toBeNull()
    expect(approveAction).not.toHaveBeenCalled()
  })

  it.each([
    { ...approved, still_allowed: false },
    { ...approved, action_hash: 'changed', latest_approval: { ...approved.latest_approval!, action_hash: 'changed' } },
    { ...approved, latest_approval: { ...approved.latest_approval!, expires_at: '2000-01-01T00:00:00Z' } },
  ])('withholds the second POST if approval is held, changed or expired (case $#)', async (row) => {
    vi.mocked(approveAction).mockResolvedValue(row)
    const { field, submit } = await open()
    fireEvent.change(field, { target: { value: 'order' } })
    fireEvent.click(submit)
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(approveAction).toHaveBeenCalledTimes(1)
    expect(executeAction).not.toHaveBeenCalled()
  })
})

describe('recorded outcomes', () => {
  it('waits for both confirmations and uses the reported stability window', () => {
    const { update } = show(examples.executing as ActionRecord)
    expect(screen.getByText(/Waiting for confirmation/)).toBeTruthy()
    expect(screen.queryByText(/Configuration restored\./)).toBeNull()
    update({ ...examples.executed as ActionRecord, executed_at: new Date().toISOString() })
    expect(screen.getByText(/Configuration restored\. Deployment restart confirmed/)).toBeTruthy()
    expect(screen.getByText('Verification is starting.')).toBeTruthy()
    const v = examples.verified.verification
    update({ ...examples.executed as ActionRecord, verification: { ...v, outcome: null, stable_s: 125 } })
    expect(screen.getByText('Healthy for 60 of 125 s')).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'Finished: confirmed by remediation' })).toBeNull()
  })

  it.each(['partial_failure', 'needs_inspection', 'uncertain_restart'] as const)('keeps %s visible after reopening', (key) => {
    const action = examples[key] as ActionRecord
    const first = show(action)
    first.unmount()
    const { container } = show(action)
    expect(container.textContent).toContain('Manual inspection required.')
    if (key !== 'needs_inspection') expect(container.textContent).toContain('Configuration restored. Deployment restart unconfirmed.')
    if (key === 'uncertain_restart') expect(container.textContent).toContain('Kubernetes outcome uncertain.')
    expect(container.textContent).not.toContain('confirmed by remediation')
    expect(screen.queryByRole('button', { name: /Approve|Execute|Request dry-run/ })).toBeNull()
  })

  it('shows the unsuccessful check and requires verified status, time and outcome for recovery', () => {
    const { update } = show(examples.verification_failed as ActionRecord)
    expect(screen.getByText(examples.verification_failed.verification.next_step)).toBeTruthy()
    for (const blocker of examples.verification_failed.verification.blockers) {
      expect(screen.getByText(blocker.text)).toBeTruthy()
    }
    const verified = examples.verified as ActionRecord
    expect(actionPhase({ ...verified, verified_at: null })).toBe('unknown')
    expect(actionPhase({ ...verified, verification: null })).toBe('unknown')
    expect(actionPhase({ ...verified, result: examples.partial_failure.result })).toBe('unknown')
    update(verified)
    expect(screen.getByRole('heading', { name: 'Finished: confirmed by remediation' })).toBeTruthy()
  })
})

describe('ConfigMap audit', () => {
  const entry: AuditLogEntry = {
    id: 1, entity: 'action', entity_id: preview.id, actor: 'executor', actor_user_id: null,
    at: preview.created_at, hash: 'abc', prev_hash: null, event: 'action.reconciled',
    payload: { action_id: 'revert_configmap', configmap_restored: true, restart_confirmed: false,
      expected: { value: 'PRIVATE' }, reason: 'PRIVATE', approval_token: 'PRIVATE' },
  }
  it('shows a safe subset of the payload without modifying the source entry', () => {
    render(<AuditSingle entry={entry} chain={{ kind: 'intact', checked: 1 }} />)
    expect(screen.getByText('ConfigMap revert reconciled')).toBeTruthy()
    const detail = screen.getByLabelText('Payload of entry 1')
    expect(detail.textContent).toContain('configmap_restored')
    expect(detail.textContent).not.toContain('PRIVATE')
    expect(entry.payload.reason).toBe('PRIVATE')
  })

  it.each(['dry_run_requested', 'approval_rejected', 'execute_requested', 'execution_interrupted', 'reconciled'])('labels %s', (event) => {
    expect(auditTitle({ ...entry, event: 'action.' + event })).toMatch(/ConfigMap/)
    expect(auditTitle({ ...entry, event: 'action.' + event, payload: { type: 'rollback_deployment' } })).not.toMatch(/ConfigMap/)
  })
})
