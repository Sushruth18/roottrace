/**
 * The answer's explanation, split after its first sentence (DESIGN.md, Answer tile): the first sentence is
 * the 20px lede, the rest follows at body size. No word is changed or dropped; only the whitespace between
 * the two parts goes. When the split is not certain, there is none and the text shows as it is.
 */

/** An evidence ID, or a number with dots or colons in it (a version, a time). A boundary never falls inside one. */
const PROTECTED = /E-[A-Z]-\d{3}|\d+(?:[.:]\d+)+Z?/g
/** The first sentence ends on a full stop, question or exclamation mark, maybe inside a quote or bracket. */
const ENDS_SENTENCE = /[.!?]["'”’)\]]*$/
/** The second part begins like a sentence: a capital letter, and not an evidence ID. */
const STARTS_SENTENCE = /^\p{Lu}/u
const STARTS_WITH_ID = /^E-[A-Z]-\d{3}/

export interface LedeSplit {
  first: string
  rest: string
}

export function splitLede(text: string): LedeSplit | null {
  const Segmenter = (Intl as { Segmenter?: typeof Intl.Segmenter }).Segmenter
  if (typeof Segmenter !== 'function' || !text) return null

  const segments = Array.from(new Segmenter('en', { granularity: 'sentence' }).segment(text))
  if (segments.length < 2) return null

  const head = segments[0].segment
  const first = head.trimEnd()
  const rest = text.slice(head.length)
  if (!first || !rest.trim()) return null
  if (!ENDS_SENTENCE.test(first) || !STARTS_SENTENCE.test(rest) || STARTS_WITH_ID.test(rest)) return null

  const boundary = first.length
  for (const match of text.matchAll(PROTECTED)) {
    const start = match.index ?? 0
    if (start < boundary && boundary < start + match[0].length) return null
  }
  return { first, rest }
}
