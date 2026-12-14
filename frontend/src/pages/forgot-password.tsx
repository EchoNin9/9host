"use client"

/**
 * JIN-181: "Forgot password?" reset flow at /login/forgot.
 *
 * Two steps. The step lives in history state (M3): step 1 → 2 is a push, so a reload keeps
 * step 2 and Back returns to step 1. The pool keeps `prevent_user_existence_errors = ENABLED`,
 * so step 1 always advances with neutral copy and never says whether the account exists.
 */

import { useEffect, useRef, useState } from "react"
import { Link, useLocation, useNavigate } from "react-router-dom"
import { confirmResetPassword, resetPassword } from "aws-amplify/auth"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { AuthLayout, authLinkClass } from "@/components/auth-layout"
import { FormField, Notice } from "@/components/page"
import { PasswordChecklist } from "@/components/password-checklist"
import { authErrorMessage, authErrorName, looksLikeEmail, normalizeEmail } from "@/lib/auth-input"
import { checkPassword, EDGE_WHITESPACE_MESSAGE, TOO_LONG_MESSAGE } from "@/lib/password-policy"

export const FORGOT_PATH = "/login/forgot"

/** Cooldown after any send, and the lock-out after `TooManyRequestsException`. */
export const RESEND_COOLDOWN_MS = 60_000

export type ForgotState = {
  step?: "request" | "confirm"
  email?: string
  /** Epoch ms of the last code send; drives the resend cooldown across reloads. */
  sentAt?: number
} | null

type FormNotice = { tone: "danger" | "info"; text: string }

const COPY = {
  emailEmpty: "Enter your email.",
  emailInvalid: "Enter a valid email address.",
  notAuthorized:
    "This account can't reset its password right now. Sign in with your temporary password, or contact support.",
  codeEmpty: "Enter the code from the email.",
  codeWrong: "That code isn't right. Check the email and try again.",
  codeExpired: "That code has expired or wasn't requested. Send a new one.",
  codeCheck: "Check the code and try again.",
  passwordUnmet: "Your password doesn't meet every requirement yet.",
  mismatch: "Passwords don't match.",
  limit: "Too many attempts. Try again in about an hour, or contact support.",
  tooManyRequests: "Too many requests. Wait a minute and try again.",
  network: "Couldn't reach the server. Check your connection and try again.",
} as const

/** Form-level notice for the errors every step shares; `null` when the caller should handle it. */
function sharedNotice(err: unknown, step: "request" | "confirm"): FormNotice {
  const name = authErrorName(err)
  if (name === "LimitExceededException" || (step === "confirm" && name === "TooManyFailedAttemptsException")) {
    return { tone: "danger", text: COPY.limit }
  }
  if (name === "TooManyRequestsException") return { tone: "danger", text: COPY.tooManyRequests }
  if (name === "NetworkError") return { tone: "danger", text: COPY.network }
  return { tone: "danger", text: authErrorMessage(err) ?? COPY.network }
}

/** A clock that ticks once a second only while `until` is in the future. */
function useClock(until: number) {
  const [now, setNow] = useState(() => Date.now())
  const running = until > now
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [running])
  return [now, setNow] as const
}

export function ForgotPassword() {
  const location = useLocation()
  const state = (location.state as ForgotState) ?? null
  const step = state?.step === "confirm" ? "confirm" : "request"
  // Keyed by step: moving between steps starts with clean fields; a resend (same step) keeps them.
  return step === "confirm" ? (
    <ConfirmStep key="confirm" email={state?.email ?? ""} sentAt={state?.sentAt} />
  ) : (
    <RequestStep key="request" initialEmail={state?.email ?? ""} />
  )
}

function RequestStep({ initialEmail }: { initialEmail: string }) {
  const navigate = useNavigate()
  const [email, setEmail] = useState(initialEmail)
  const [emailError, setEmailError] = useState<string | null>(null)
  const [notice, setNotice] = useState<FormNotice | null>(null)
  const [blockedUntil, setBlockedUntil] = useState(0)
  const [loading, setLoading] = useState(false)
  const emailRef = useRef<HTMLInputElement>(null)
  const [now, setNow] = useClock(blockedUntil)
  const blocked = blockedUntil > now

  function goToConfirm(sentAt?: number) {
    const value = normalizeEmail(email)
    // "Already have a code?" with nothing usable typed: step 2 asks for the email instead.
    navigate(FORGOT_PATH, {
      state: { step: "confirm", email: looksLikeEmail(value) ? value : "", sentAt } satisfies ForgotState,
    })
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setNotice(null)
    const username = normalizeEmail(email)
    const clientError = !username ? COPY.emailEmpty : !looksLikeEmail(username) ? COPY.emailInvalid : null
    setEmailError(clientError)
    if (clientError) {
      emailRef.current?.focus()
      return
    }
    if (blocked) return
    setLoading(true)
    try {
      await resetPassword({ username })
      goToConfirm(Date.now())
    } catch (err) {
      const name = authErrorName(err)
      if (name === "UserNotFoundException") {
        // Never reveal whether the account exists: advance exactly as on success.
        goToConfirm(Date.now())
        return
      }
      if (name === "InvalidParameterException") {
        setEmailError(COPY.emailInvalid)
        emailRef.current?.focus()
      } else if (name === "NotAuthorizedException") {
        setEmailError(COPY.notAuthorized)
        emailRef.current?.focus()
      } else {
        if (name === "TooManyRequestsException") {
          const at = Date.now()
          setNow(at)
          setBlockedUntil(at + RESEND_COOLDOWN_MS)
        }
        setNotice(sharedNotice(err, "request"))
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      description="Enter the email you sign in with and we'll send you a code to set a new password."
      footer={
        <p>
          <Link to="/login" className={authLinkClass}>
            Back to sign in
          </Link>
        </p>
      }
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
        <FormField label="Email" htmlFor="reset-email" error={emailError} errorId="reset-email-error">
          <Input
            ref={emailRef}
            id="reset-email"
            type="email"
            autoComplete="username"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={emailError ? true : undefined}
            aria-describedby={emailError ? "reset-email-error" : undefined}
            required
            autoFocus
          />
        </FormField>
        <Button type="submit" className="w-full" disabled={loading || blocked}>
          {loading ? "Sending code…" : "Send reset code"}
        </Button>
        <div className="flex justify-center">
          <button type="button" className={`${authLinkClass} text-sm`} onClick={() => goToConfirm(undefined)}>
            Already have a code?
          </button>
        </div>
      </form>
    </AuthLayout>
  )
}

type ConfirmErrors = { email?: string; code?: string; password?: string; confirm?: string }

function ConfirmStep({ email: stateEmail, sentAt }: { email: string; sentAt?: number }) {
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState(stateEmail)
  const [code, setCode] = useState("")
  const [newPassword, setNewPassword] = useState("")
  const [confirmPassword, setConfirmPassword] = useState("")
  const [errors, setErrors] = useState<ConfirmErrors>({})
  const [highlightUnmet, setHighlightUnmet] = useState(false)
  const [notice, setNotice] = useState<FormNotice | null>(null)
  const [resendReadyAt, setResendReadyAt] = useState(sentAt ? sentAt + RESEND_COOLDOWN_MS : 0)
  const [blockedUntil, setBlockedUntil] = useState(0)
  const [loading, setLoading] = useState(false)
  const [resending, setResending] = useState(false)

  const emailRef = useRef<HTMLInputElement>(null)
  const codeRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const confirmRef = useRef<HTMLInputElement>(null)
  const resendRef = useRef<HTMLButtonElement>(null)

  const [now, setNow] = useClock(Math.max(resendReadyAt, blockedUntil))
  const blocked = blockedUntil > now
  const cooldownSeconds = Math.max(0, Math.ceil((Math.max(resendReadyAt, blockedUntil) - now) / 1000))
  const resendDisabled = resending || cooldownSeconds > 0

  const emailLocked = stateEmail !== ""
  const check = checkPassword(newPassword)

  function block() {
    const at = Date.now()
    setNow(at)
    setBlockedUntil(at + RESEND_COOLDOWN_MS)
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setNotice(null)
    const username = normalizeEmail(email)
    const confirmationCode = code.replace(/\s+/g, "")
    const next: ConfirmErrors = {}
    if (!username) next.email = COPY.emailEmpty
    else if (!looksLikeEmail(username)) next.email = COPY.emailInvalid
    if (!confirmationCode) next.code = COPY.codeEmpty
    if (check.edgeWhitespace) next.password = EDGE_WHITESPACE_MESSAGE
    else if (check.tooLong) next.password = TOO_LONG_MESSAGE
    else if (!check.ok) next.password = COPY.passwordUnmet
    if (!next.password && newPassword !== confirmPassword) next.confirm = COPY.mismatch
    setErrors(next)
    setHighlightUnmet(check.unmet.length > 0)
    if (next.email) return emailRef.current?.focus()
    if (next.code) return codeRef.current?.focus()
    if (next.password) return passwordRef.current?.focus()
    if (next.confirm) return confirmRef.current?.focus()
    if (blocked) return

    setLoading(true)
    try {
      await confirmResetPassword({ username, confirmationCode, newPassword })
      navigate("/login", { replace: true, state: { reset: true, email: username } })
    } catch (err) {
      const name = authErrorName(err)
      const message = authErrorMessage(err)
      if (name === "CodeMismatchException" || name === "UserNotFoundException") {
        setErrors({ code: COPY.codeWrong })
        codeRef.current?.focus()
      } else if (name === "ExpiredCodeException") {
        setErrors({ code: COPY.codeExpired })
        // Point the user at the fix. A disabled (cooling-down) Resend can't take focus: use the code field.
        if (resendRef.current && !resendRef.current.disabled) resendRef.current.focus()
        else codeRef.current?.focus()
      } else if (name === "InvalidPasswordException") {
        setErrors({ password: message ?? COPY.passwordUnmet })
        setHighlightUnmet(true)
        passwordRef.current?.focus()
      } else if (name === "InvalidParameterException") {
        if (message && /password/i.test(message)) {
          setErrors({ password: EDGE_WHITESPACE_MESSAGE })
          passwordRef.current?.focus()
        } else {
          setErrors({ code: COPY.codeCheck })
          codeRef.current?.focus()
        }
      } else {
        if (name === "TooManyRequestsException") block()
        setNotice(sharedNotice(err, "confirm"))
      }
    } finally {
      setLoading(false)
    }
  }

  async function handleResend() {
    if (resendDisabled) return
    const username = normalizeEmail(email)
    if (!username || !looksLikeEmail(username)) {
      setErrors((prev) => ({ ...prev, email: username ? COPY.emailInvalid : COPY.emailEmpty }))
      emailRef.current?.focus()
      return
    }
    setNotice(null)
    setResending(true)
    const markSent = () => {
      const at = Date.now()
      setNow(at)
      setResendReadyAt(at + RESEND_COOLDOWN_MS)
      // Keep the cooldown across a reload; replace so Back still goes to step 1.
      navigate(location.pathname, {
        replace: true,
        state: { step: "confirm", email: stateEmail, sentAt: at } satisfies ForgotState,
      })
      setNotice({ tone: "info", text: `If an account exists for ${username}, we've sent a new code.` })
    }
    try {
      await resetPassword({ username })
      markSent()
    } catch (err) {
      const name = authErrorName(err)
      if (name === "UserNotFoundException") markSent()
      else {
        if (name === "TooManyRequestsException") block()
        setNotice(
          name === "NotAuthorizedException" ? { tone: "danger", text: COPY.notAuthorized } : sharedNotice(err, "request")
        )
      }
    } finally {
      setResending(false)
    }
  }

  function goToRequest() {
    navigate(FORGOT_PATH, { state: { step: "request", email: stateEmail || email } satisfies ForgotState })
  }

  const passwordDescribedBy = ["reset-password-rules", errors.password && "reset-password-error"]
    .filter(Boolean)
    .join(" ")

  return (
    <AuthLayout
      title="Check your email"
      description={
        emailLocked ? (
          <>
            If an account exists for <span className="font-medium break-all text-foreground">{stateEmail}</span>, we've sent
            a 6-digit code. It expires in 1 hour.
          </>
        ) : (
          "Enter your email and the 6-digit code we sent you. Codes expire after 1 hour."
        )
      }
      footer={
        <p>
          <Link to="/login" className={authLinkClass}>
            Back to sign in
          </Link>
        </p>
      }
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
        {/* Two lines so the 44 px link doesn't open uneven gaps inside a wrapped sentence. */}
        <div className="text-xs text-muted-foreground">
          <p>Check spam and the spelling of your email.</p>
          <p>
            Never finished signing up?{" "}
            <Link to="/auth/confirm" state={{ email: stateEmail || undefined }} className={authLinkClass}>
              Confirm your account
            </Link>
          </p>
        </div>
        <FormField label="Email" htmlFor="reset-email" error={errors.email} errorId="reset-email-error">
          <Input
            ref={emailRef}
            id="reset-email"
            type="email"
            autoComplete="username"
            value={email}
            readOnly={emailLocked}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={errors.email ? true : undefined}
            aria-describedby={errors.email ? "reset-email-error" : undefined}
            className={emailLocked ? "bg-muted/50 text-muted-foreground" : undefined}
            autoFocus={!emailLocked}
          />
        </FormField>
        <FormField label="Code" htmlFor="reset-code" error={errors.code} errorId="reset-code-error">
          <Input
            ref={codeRef}
            id="reset-code"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="123456"
            className="font-mono tracking-[0.3em]"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            aria-invalid={errors.code ? true : undefined}
            aria-describedby={errors.code ? "reset-code-error" : undefined}
            autoFocus={emailLocked}
          />
        </FormField>
        <FormField label="New password" htmlFor="reset-password" error={errors.password} errorId="reset-password-error">
          <Input
            ref={passwordRef}
            id="reset-password"
            type="password"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            aria-invalid={errors.password ? true : undefined}
            aria-describedby={passwordDescribedBy}
          />
          <PasswordChecklist id="reset-password-rules" password={newPassword} highlightUnmet={highlightUnmet} />
        </FormField>
        <FormField label="Confirm new password" htmlFor="reset-confirm" error={errors.confirm} errorId="reset-confirm-error">
          <Input
            ref={confirmRef}
            id="reset-confirm"
            type="password"
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            aria-invalid={errors.confirm ? true : undefined}
            aria-describedby={errors.confirm ? "reset-confirm-error" : undefined}
          />
        </FormField>
        <Button type="submit" className="w-full" disabled={loading || blocked}>
          {loading ? "Resetting password…" : "Reset password"}
        </Button>
        <div className="flex flex-wrap items-center justify-between gap-x-4 text-sm">
          <button
            ref={resendRef}
            type="button"
            className={authLinkClass}
            onClick={handleResend}
            disabled={resendDisabled}
          >
            {resending ? "Sending…" : cooldownSeconds > 0 ? `Resend code in ${cooldownSeconds} s` : "Resend code"}
          </button>
          <button type="button" className={authLinkClass} onClick={goToRequest}>
            Use a different email
          </button>
        </div>
      </form>
    </AuthLayout>
  )
}
