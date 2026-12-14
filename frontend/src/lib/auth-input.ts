/**
 * JIN-181: shared input helpers for the Cognito auth pages.
 *
 * The user pool is case-sensitive on the email username, so every page that sends an email to
 * Cognito (login, signup, auth-confirm, forgot-password) must normalise it the same way.
 */

export function normalizeEmail(s: string): string {
  return s.trim().toLowerCase()
}

/**
 * The Cognito exception name of an Amplify error (`UserNotFoundException`, `NetworkError`, …).
 * Duck-typed on purpose: no `instanceof AuthError`, so the auth pages import nothing new from
 * `aws-amplify/auth` and test mocks of that module keep working.
 */
export function authErrorName(err: unknown): string | undefined {
  const name = (err as { name?: unknown } | null | undefined)?.name
  return typeof name === "string" ? name : undefined
}

/** The error's message when it has a non-empty string one. */
export function authErrorMessage(err: unknown): string | undefined {
  const message = (err as { message?: unknown } | null | undefined)?.message
  return typeof message === "string" && message.trim() ? message : undefined
}

/** A basic "looks like an email" check, for client-side field errors before any API call. */
export function looksLikeEmail(s: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s.trim())
}
