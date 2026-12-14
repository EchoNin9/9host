/**
 * JIN-181: the Cognito password policy, mirrored for client-side feedback.
 *
 * Source of truth: `infra/cognito.tf` (`aws_cognito_user_pool.main.password_policy`).
 * `__tests__/password-policy.test.ts` reads that file and fails if these values drift.
 */

export const PASSWORD_MIN_LENGTH = 8
/** Cognito rejects longer passwords. */
export const PASSWORD_MAX_LENGTH = 256

export type PolicyRule = { id: "length" | "lower" | "upper" | "number"; label: string; test: (pw: string) => boolean }

export const POLICY_RULES: readonly PolicyRule[] = [
  { id: "length", label: `At least ${PASSWORD_MIN_LENGTH} characters`, test: (pw) => pw.length >= PASSWORD_MIN_LENGTH },
  { id: "lower", label: "A lowercase letter", test: (pw) => /[a-z]/.test(pw) },
  { id: "upper", label: "An uppercase letter", test: (pw) => /[A-Z]/.test(pw) },
  { id: "number", label: "A number", test: (pw) => /[0-9]/.test(pw) },
]

export type PasswordCheck = {
  /** Policy rules the password does not meet yet. */
  unmet: PolicyRule[]
  /** Leading or trailing whitespace (Cognito rejects it; we never trim). */
  edgeWhitespace: boolean
  tooLong: boolean
  ok: boolean
}

export function checkPassword(pw: string): PasswordCheck {
  const unmet = POLICY_RULES.filter((r) => !r.test(pw))
  const edgeWhitespace = pw.length > 0 && pw !== pw.trim()
  const tooLong = pw.length > PASSWORD_MAX_LENGTH
  return { unmet, edgeWhitespace, tooLong, ok: unmet.length === 0 && !edgeWhitespace && !tooLong }
}

export const EDGE_WHITESPACE_MESSAGE = "Password can't start or end with a space."
export const TOO_LONG_MESSAGE = `Password can't be longer than ${PASSWORD_MAX_LENGTH} characters.`
