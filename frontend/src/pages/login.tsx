"use client"

import { useEffect, useState } from "react"
import { Link, useLocation, useNavigate } from "react-router-dom"
import { signIn, confirmSignIn } from "aws-amplify/auth"
import { Hub } from "aws-amplify/utils"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { AuthLayout, authLinkClass, LegalLink, PRIVACY_URL, TERMS_URL } from "@/components/auth-layout"
import { FormField, Notice } from "@/components/page"
import { PasswordChecklist } from "@/components/password-checklist"
import { clearSiteToken, fetchAllTenants, fetchTenants, getToken } from "@/lib/api"
import { authErrorMessage, looksLikeEmail, normalizeEmail } from "@/lib/auth-input"
import { checkPassword, EDGE_WHITESPACE_MESSAGE, TOO_LONG_MESSAGE } from "@/lib/password-policy"

/** Router state set by the reset flow (JIN-181) after a successful password reset. */
type LoginState = { reset?: boolean; email?: string } | null

type FieldErrors = { email?: string; password?: string; newPassword?: string; confirmPassword?: string }

export function Login() {
  const navigate = useNavigate()
  const location = useLocation()
  const [initialState] = useState(() => (location.state as LoginState) ?? null)
  const cameFromReset = initialState?.reset === true
  const [email, setEmail] = useState(initialState?.email ?? "")
  const [password, setPassword] = useState("")
  const [newPassword, setNewPassword] = useState("")
  const [confirmPassword, setConfirmPassword] = useState("")
  const [needsNewPassword, setNeedsNewPassword] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({})
  const [highlightUnmet, setHighlightUnmet] = useState(false)
  const [showResetNotice, setShowResetNotice] = useState(cameFromReset)
  const [loading, setLoading] = useState(false)

  // Read the reset state once, then drop it so the notice doesn't come back on reload or Back.
  useEffect(() => {
    if (cameFromReset) navigate(".", { replace: true, state: null })
  }, [cameFromReset, navigate])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setShowResetNotice(false)
    if (needsNewPassword) {
      const check = checkPassword(newPassword)
      const next: FieldErrors = {}
      if (check.edgeWhitespace) next.newPassword = EDGE_WHITESPACE_MESSAGE
      else if (check.tooLong) next.newPassword = TOO_LONG_MESSAGE
      else if (!check.ok) next.newPassword = "Your password doesn't meet every requirement yet."
      else if (newPassword !== confirmPassword) next.confirmPassword = "Passwords don't match."
      setFieldErrors(next)
      setHighlightUnmet(check.unmet.length > 0)
      if (next.newPassword || next.confirmPassword) {
        document.getElementById(next.newPassword ? "new-password" : "confirm-password")?.focus()
        return
      }
    } else {
      const username = normalizeEmail(email)
      const next: FieldErrors = {}
      if (!username) next.email = "Enter your email."
      else if (!looksLikeEmail(username)) next.email = "Enter a valid email address."
      if (!password) next.password = "Enter your password."
      setFieldErrors(next)
      if (next.email || next.password) {
        document.getElementById(next.email ? "email" : "password")?.focus()
        return
      }
    }
    setLoading(true)
    try {
      if (needsNewPassword) {
        await confirmSignIn({ challengeResponse: newPassword })
        const destination = await resolvePostLoginDestination()
        navigate(destination, { replace: true })
        return
      }

      const signedInPromise = new Promise<void>((resolve) => {
        const cancel = Hub.listen("auth", ({ payload }) => {
          if (payload.event === "signedIn") {
            cancel()
            resolve()
          }
        })
        setTimeout(() => {
          cancel()
          resolve()
        }, 3000)
      })

      const username = normalizeEmail(email)
      const { nextStep } = await signIn({ username, password })
      if (nextStep?.signInStep === "CONFIRM_SIGN_UP") {
        navigate("/auth/confirm", { state: { email: username } })
        return
      }
      if (nextStep?.signInStep === "RESET_PASSWORD") {
        // An admin reset the password and Cognito mailed a code: go to step 2. "Resend code" is live there (no cooldown).
        navigate("/login/forgot", { state: { step: "confirm", email: username } })
        return
      }
      if (nextStep?.signInStep === "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED") {
        setNeedsNewPassword(true)
        setLoading(false)
        return
      }

      await signedInPromise

      const destination = await resolvePostLoginDestination()
      navigate(destination, { replace: true })
    } catch (err) {
      setError(authErrorMessage(err) ?? "Sign in failed")
    } finally {
      setLoading(false)
    }
  }

  async function resolvePostLoginDestination(): Promise<string> {
    // A Cognito sign-in ends any site-login (TUSER) session: the auth modes never mix.
    clearSiteToken()
    try {
      const token = await getToken("cognito")
      if (!token) return "/"

      const { isSuperadmin } = await fetchAllTenants(token)
      if (isSuperadmin) return "/admin"

      const tenants = await fetchTenants(token)
      if (tenants.length >= 1) return `/${tenants[0].slug}`
      return "/"
    } catch {
      return "/"
    }
  }

  return (
    <AuthLayout
      backLink
      title={needsNewPassword ? "Set a new password" : "Sign in"}
      description={
        needsNewPassword
          ? "Your account requires a new password before you continue."
          : "Manage your sites, domains and team."
      }
      footer={
        <>
          {!needsNewPassword && (
            <>
              <p>
                No account yet?{" "}
                <Link to="/signup" className={authLinkClass}>
                  Create one
                </Link>
              </p>
              <p>
                Have a site username instead?{" "}
                <Link to="/login/site" className={authLinkClass}>
                  Site sign-in
                </Link>
              </p>
            </>
          )}
          {/* JIN-167: the legal pages, on every login step. */}
          <nav aria-label="Legal">
            <LegalLink href={PRIVACY_URL}>Privacy</LegalLink>
            <span aria-hidden="true"> · </span>
            <LegalLink href={TERMS_URL}>Terms</LegalLink>
          </nav>
        </>
      }
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        {showResetNotice && <Notice tone="success">Password updated. Sign in with your new password.</Notice>}
        {error && <Notice tone="danger">{error}</Notice>}
        {!needsNewPassword ? (
          <>
            <FormField label="Email" htmlFor="email" error={fieldErrors.email} errorId="email-error">
              <Input
                id="email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                aria-invalid={fieldErrors.email ? true : undefined}
                aria-describedby={fieldErrors.email ? "email-error" : undefined}
                required
                autoFocus={!cameFromReset}
              />
            </FormField>
            <div>
              <FormField label="Password" htmlFor="password" error={fieldErrors.password} errorId="password-error">
                <Input
                  id="password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  aria-invalid={fieldErrors.password ? true : undefined}
                  aria-describedby={fieldErrors.password ? "password-error" : undefined}
                  required
                  autoFocus={cameFromReset}
                />
              </FormField>
              <div className="flex justify-end pointer-coarse:mt-1">
                <Link to="/login/forgot" state={{ email: email.trim() }} className={`${authLinkClass} text-sm`}>
                  Forgot password?
                </Link>
              </div>
            </div>
          </>
        ) : (
          <>
            <FormField
              label="New password"
              htmlFor="new-password"
              error={fieldErrors.newPassword}
              errorId="new-password-error"
            >
              <Input
                id="new-password"
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                aria-invalid={fieldErrors.newPassword ? true : undefined}
                aria-describedby={["new-password-rules", fieldErrors.newPassword && "new-password-error"]
                  .filter(Boolean)
                  .join(" ")}
                required
                autoFocus
              />
              <PasswordChecklist id="new-password-rules" password={newPassword} highlightUnmet={highlightUnmet} />
            </FormField>
            <FormField
              label="Confirm new password"
              htmlFor="confirm-password"
              error={fieldErrors.confirmPassword}
              errorId="confirm-password-error"
            >
              <Input
                id="confirm-password"
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                aria-invalid={fieldErrors.confirmPassword ? true : undefined}
                aria-describedby={fieldErrors.confirmPassword ? "confirm-password-error" : undefined}
                required
              />
            </FormField>
          </>
        )}
        <Button type="submit" className="w-full" disabled={loading}>
          {needsNewPassword
            ? loading
              ? "Setting password…"
              : "Set password"
            : loading
              ? "Signing in…"
              : "Sign in"}
        </Button>
      </form>
    </AuthLayout>
  )
}
