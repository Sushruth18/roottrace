// "Copy hash" says what happened: copied, for two seconds, or that it could not.
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { DiffView } from '@/components/actions/DryRunPanel'
import { ACTION_HASH, makeAction } from '@/test/actionFixtures'

const writeText = vi.fn<(text: string) => Promise<void>>()
beforeEach(() => {
  vi.useFakeTimers()
  writeText.mockReset()
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
const press = async (name: string) => {
  await act(async () => void fireEvent.click(screen.getByRole('button', { name })))
}
const FAILED = "Couldn't copy. Select the hash instead."

it('says "Copied", then offers the copy again after two seconds', async () => {
  writeText.mockResolvedValue()
  render(<DiffView action={makeAction()} />)
  await press('Copy hash')
  expect(writeText).toHaveBeenCalledWith(ACTION_HASH)
  expect(screen.getByRole('button', { name: 'Copied' })).toBeTruthy()
  expect(screen.getByRole('status').textContent).toBe('Hash copied.')
  act(() => void vi.advanceTimersByTime(2000))
  expect(screen.getByRole('button', { name: 'Copy hash' })).toBeTruthy()
  expect(screen.getByRole('status').textContent).toBe('')
})

it('says so when the browser refuses, until a copy works', async () => {
  writeText.mockRejectedValueOnce(new Error('denied'))
  render(<DiffView action={makeAction()} />)
  await press('Copy hash')
  expect(screen.getByRole('status').textContent).toBe(FAILED)
  act(() => void vi.advanceTimersByTime(5000))
  expect(screen.getByText(FAILED)).toBeTruthy()
  writeText.mockResolvedValue()
  await press('Copy hash')
  expect(screen.queryByText(FAILED)).toBeNull()
})
