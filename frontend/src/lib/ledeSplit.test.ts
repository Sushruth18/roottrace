// The answer's explanation: the first sentence is the lede, the rest follows at body size.
import { afterEach, describe, expect, it, vi } from 'vitest'

import { splitLede } from '@/lib/ledeSplit'

/** Nothing is lost: the parts, joined by the whitespace between them, are the text exactly. */
function expectWhole(text: string) {
  const split = splitLede(text)
  expect(split).not.toBeNull()
  const { first, rest } = split!
  expect(text.startsWith(first)).toBe(true)
  expect(text.endsWith(rest)).toBe(true)
  expect(text.slice(first.length, text.length - rest.length).trim()).toBe('')
  return split!
}

afterEach(() => vi.unstubAllGlobals())

describe('splitLede', () => {
  it('splits after the first sentence', () => {
    const { first, rest } = expectWhole('Payment fails on checkout. Order then returns 5xx to gateway.')
    expect(first).toBe('Payment fails on checkout.')
    expect(rest).toBe('Order then returns 5xx to gateway.')
  })

  it('does not split a sentence at a version like 1.5.0', () => {
    const { first } = expectWhole('Payment 1.5.0 mishandles zero-decimal amounts. Order returns 5xx.')
    expect(first).toBe('Payment 1.5.0 mishandles zero-decimal amounts.')
  })

  it('does not split a sentence at a time like 12:21:51Z', () => {
    const { first } = expectWhole('Payment was updated at 12:21:51Z by the rollout. Errors began 30s later.')
    expect(first).toBe('Payment was updated at 12:21:51Z by the rollout.')
  })

  it('ends the lede at a version or a time that closes the sentence', () => {
    expect(expectWhole('Payment was updated to 1.5.0. Errors rose.').first).toBe('Payment was updated to 1.5.0.')
    expect(expectWhole('Errors began at 12:22:23Z. Order failed.').first).toBe('Errors began at 12:22:23Z.')
  })

  it('keeps evidence IDs with their sentence, bracketed or bare', () => {
    const live =
      'Deployment E-C-001 updated payment to version 1.5.0 at 12:21:51Z E-C-001. Version 1.5.0 causes a ' +
      'currency rounding error on charges E-L-003, returning HTTP 500 with a 60.87% 5xx error ratio on 1.5.0 ' +
      'while 1.4.0 had 0% E-V-001 E-M-003. This causes order to fail [E-L-002, E-M-002].'
    const { first, rest } = expectWhole(live)
    expect(first).toBe('Deployment E-C-001 updated payment to version 1.5.0 at 12:21:51Z E-C-001.')
    expect(rest.startsWith('Version 1.5.0 causes')).toBe(true)
    expect(expectWhole('Errors rose (E-M-001). Order failed (E-L-002).').first).toBe('Errors rose (E-M-001).')
  })

  it('leaves a single sentence alone', () => {
    expect(
      splitLede(
        'Payment 1.5.0 mishandles amounts in zero-decimal currencies, raises a rounding error, returns 500 to order, and order returns 5xx to gateway on checkout.',
      ),
    ).toBeNull()
    expect(splitLede('No full stop at the end')).toBeNull()
    expect(splitLede('')).toBeNull()
  })

  it('gives up when a citation would start the second part', () => {
    expect(splitLede('Errors rose. (E-M-001) Order failed.')).toBeNull()
    expect(splitLede('Errors rose. E-M-001 shows the order failure.')).toBeNull()
    expect(splitLede('Errors rose. [E-M-001] Order failed.')).toBeNull()
  })

  it('gives up when the second part does not start like a sentence', () => {
    expect(splitLede('See fig. 3 for the order failure.')).toBeNull()
  })

  it('gives up without Intl.Segmenter', () => {
    vi.stubGlobal('Intl', { ...Intl, Segmenter: undefined })
    expect(splitLede('Payment fails. Order returns 5xx.')).toBeNull()
  })
})
