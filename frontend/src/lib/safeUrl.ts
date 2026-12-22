/**
 * The URL to put in an href, only when it is an absolute http: or https: URL; otherwise null, and the
 * caller shows the value as text. Evidence data is not trusted to pick a scheme (javascript:, data:, …).
 */
export function httpUrl(value: string | null | undefined): string | null {
  if (!value) return null
  let parsed: URL
  try {
    parsed = new URL(value)
  } catch {
    return null
  }
  return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? value : null
}
