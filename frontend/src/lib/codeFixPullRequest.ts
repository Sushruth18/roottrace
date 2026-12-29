// Match the whole canonical URL so credentials, queries and fragments never become links.
export function githubPullUrl(value: string): string | null {
  const match = /^https:\/\/github\.com\/([a-z\d-]+)\/([a-z\d_.-]+)\/pull\/[1-9]\d*$/i.exec(value)
  if (!match || match[0] !== value || ['.', '..'].includes(match[2])) return null
  return value
}
