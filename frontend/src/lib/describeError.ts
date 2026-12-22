import { ApiError } from '@/lib/api'

/**
 * The server's reason as plain text. A refusal carries its own message (policy, hash, token, status);
 * anything else means the request may not have arrived, which the person needs to know.
 */
export function describeError(err: unknown): string {
  if (err instanceof ApiError) return err.message
  const detail = err instanceof Error && err.message ? ` (${err.message})` : ''
  return `The request did not get an answer${detail}. Check the action's status before trying again.`
}
