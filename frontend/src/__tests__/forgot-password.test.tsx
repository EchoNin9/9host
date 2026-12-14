/** JIN-181: the "Forgot password?" reset flow at /login/forgot (plan rev 2, section 6). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { createMemoryRouter, RouterProvider, useLocation } from "react-router-dom"

vi.hoisted(() => {
  // jsdom has no matchMedia; the theme hook (via BrandMark's module) reads it at import time.
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

const amplify = vi.hoisted(() => ({
  signIn: vi.fn(),
  confirmSignIn: vi.fn(),
  signUp: vi.fn(),
  confirmSignUp: vi.fn(),
  resetPassword: vi.fn(),
  confirmResetPassword: vi.fn(),
}))
vi.mock("aws-amplify/auth", () => amplify)
vi.mock("aws-amplify/utils", () => ({ Hub: { dispatch: vi.fn(), listen: vi.fn(() => () => {}) } }))

import { ForgotPassword, type ForgotState } from "@/pages/forgot-password"
import { AuthLayout } from "@/components/auth-layout"

const authError = (name: string, message = name) => Object.assign(new Error(message), { name })

function LoginProbe() {
  const location = useLocation()
  return <div data-testid="login-probe">{JSON.stringify(location.state)}</div>
}

function renderForgot(state?: ForgotState) {
  const router = createMemoryRouter(
    [
      { path: "/login/forgot", element: <ForgotPassword /> },
      { path: "/login", element: <LoginProbe /> },
      { path: "/auth/confirm", element: <div>confirm page</div> },
    ],
    { initialEntries: [{ pathname: "/login/forgot", state: state ?? null }] }
  )
  render(<RouterProvider router={router} />)
  return router
}

const field = (label: string | RegExp) => screen.getByLabelText(label) as HTMLInputElement
const type = (label: string | RegExp, value: string) => fireEvent.change(field(label), { target: { value } })
const submitStep1 = () => fireEvent.click(screen.getByRole("button", { name: "Send reset code" }))
const submitStep2 = () => fireEvent.click(screen.getByRole("button", { name: "Reset password" }))
const errorFor = (id: string) => document.getElementById(`${id}-error`)?.textContent ?? null

/** Advance fake time one second at a time, flushing React effects between ticks. */
async function tick(ms: number) {
  for (let t = 0; t < ms; t += 1000) {
    await act(async () => {
      vi.advanceTimersByTime(1000)
    })
  }
}

const step2 = (email = "adam@x.io", sentAt?: number) => renderForgot({ step: "confirm", email, sentAt })

function fillStep2({ code = "123456", password = "Abcdefg1", confirm }: { code?: string; password?: string; confirm?: string } = {}) {
  type("Code", code)
  type("New password", password)
  type("Confirm new password", confirm ?? password)
}

beforeEach(() => {
  Object.values(amplify).forEach((fn) => fn.mockReset())
  amplify.resetPassword.mockResolvedValue({ isPasswordReset: false, nextStep: { resetPasswordStep: "CONFIRM_RESET_PASSWORD_WITH_CODE" } })
  amplify.confirmResetPassword.mockResolvedValue(undefined)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe("step 1: request", () => {
  it("prefills the email from router state", () => {
    renderForgot({ email: "adam@x.io" })
    expect(field("Email").value).toBe("adam@x.io")
  })

  it("calls resetPassword with the normalised email and pushes step 2", async () => {
    const router = renderForgot()
    type("Email", " Adam@X.io ")
    submitStep1()
    await screen.findByText("Check your email")
    expect(amplify.resetPassword).toHaveBeenCalledWith({ username: "adam@x.io" })
    expect(router.state.historyAction).toBe("PUSH")
    expect(router.state.location.state).toMatchObject({ step: "confirm", email: "adam@x.io" })
    expect(screen.getByText("adam@x.io")).toBeDefined()
  })

  it("UserNotFoundException advances with the same neutral copy", async () => {
    amplify.resetPassword.mockRejectedValue(authError("UserNotFoundException"))
    renderForgot()
    type("Email", "nobody@x.io")
    submitStep1()
    await screen.findByText("Check your email")
    expect(document.body.textContent).toContain("If an account exists for nobody@x.io, we've sent a 6-digit code")
    expect(document.body.textContent).not.toMatch(/not found|no account/i)
  })

  it('"Already have a code?" reaches step 2 without calling resetPassword', async () => {
    renderForgot({ email: "adam@x.io" })
    fireEvent.click(screen.getByRole("button", { name: "Already have a code?" }))
    await screen.findByText("Check your email")
    expect(amplify.resetPassword).not.toHaveBeenCalled()
    // No send happened, so Resend is available at once.
    expect((screen.getByRole("button", { name: "Resend code" }) as HTMLButtonElement).disabled).toBe(false)
  })

  it("empty and malformed emails get a field error and no API call", async () => {
    renderForgot()
    submitStep1()
    expect(errorFor("reset-email")).toBe("Enter your email.")
    type("Email", "adam@")
    submitStep1()
    expect(errorFor("reset-email")).toBe("Enter a valid email address.")
    expect(field("Email").getAttribute("aria-invalid")).toBe("true")
    expect(field("Email").getAttribute("aria-describedby")).toBe("reset-email-error")
    expect(amplify.resetPassword).not.toHaveBeenCalled()
  })

  it.each([
    ["InvalidParameterException", "Enter a valid email address."],
    ["NotAuthorizedException", "This account can't reset its password right now."],
  ])("%s lands under the email field", async (name, copy) => {
    amplify.resetPassword.mockRejectedValue(authError(name))
    renderForgot()
    type("Email", "adam@x.io")
    submitStep1()
    await waitFor(() => expect(errorFor("reset-email")).toContain(copy))
    expect(screen.queryByText("Check your email")).toBeNull()
  })

  it("LimitExceededException shows the about-an-hour notice", async () => {
    amplify.resetPassword.mockRejectedValue(authError("LimitExceededException"))
    renderForgot()
    type("Email", "adam@x.io")
    submitStep1()
    expect((await screen.findByRole("alert")).textContent).toContain("Try again in about an hour")
  })

  it("NetworkError falls back to the form notice", async () => {
    amplify.resetPassword.mockRejectedValue(authError("NetworkError", "Network error"))
    renderForgot()
    type("Email", "adam@x.io")
    submitStep1()
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't reach the server")
  })

  it("has exactly one primary button", () => {
    renderForgot()
    expect(document.querySelectorAll('[data-variant="default"]').length).toBe(1)
  })

  it("every text link and text button has a 44 px min height", () => {
    renderForgot()
    for (const name of ["Already have a code?", "Back to sign in"]) {
      const el = screen.getByText(name)
      expect(el.className).toContain("min-h-11")
    }
  })
})

describe("step 2: confirm", () => {
  it("restores from history state (reload keeps step 2)", () => {
    step2()
    expect(screen.getByText("Check your email")).toBeDefined()
    expect(field("Email").value).toBe("adam@x.io")
    expect(field("Email").readOnly).toBe(true)
    expect(field("Email").autocomplete).toBe("username")
    expect(field("Code").getAttribute("inputmode")).toBe("numeric")
    expect(field("Code").autocomplete).toBe("one-time-code")
  })

  it("Back from step 2 returns to step 1", async () => {
    const router = renderForgot()
    type("Email", "adam@x.io")
    submitStep1()
    await screen.findByText("Check your email")
    await act(() => router.navigate(-1))
    expect(screen.getByText("Reset your password")).toBeDefined()
  })

  it("shows the always-visible help with a confirm-account link", () => {
    step2()
    expect(document.body.textContent).toContain("Check spam and the spelling of your email")
    const link = screen.getByRole("link", { name: "Confirm your account" })
    expect(link.getAttribute("href")).toBe("/auth/confirm")
    expect(link.className).toContain("min-h-11")
  })

  it("strips whitespace from the code and never trims the password", async () => {
    const router = step2()
    fillStep2({ code: " 123 456\n", password: "Abc def 1" })
    submitStep2()
    await waitFor(() => expect(amplify.confirmResetPassword).toHaveBeenCalled())
    expect(amplify.confirmResetPassword).toHaveBeenCalledWith({
      username: "adam@x.io",
      confirmationCode: "123456",
      newPassword: "Abc def 1",
    })
    await screen.findByTestId("login-probe")
    expect(router.state.location.pathname).toBe("/login")
    expect(router.state.historyAction).toBe("REPLACE")
    expect(router.state.location.state).toEqual({ reset: true, email: "adam@x.io" })
  })

  it("empty code gets its own field error", () => {
    step2()
    fillStep2({ code: "  " })
    submitStep2()
    expect(errorFor("reset-code")).toBe("Enter the code from the email.")
    expect(amplify.confirmResetPassword).not.toHaveBeenCalled()
  })

  it.each([
    ["CodeMismatchException", "reset-code", "That code isn't right."],
    ["UserNotFoundException", "reset-code", "That code isn't right."],
    ["ExpiredCodeException", "reset-code", "That code has expired or wasn't requested. Send a new one."],
    ["InvalidParameterException", "reset-code", "Check the code"],
  ])("%s lands under the code field", async (name, id, copy) => {
    amplify.confirmResetPassword.mockRejectedValue(authError(name, "1 validation error detected"))
    step2()
    fillStep2()
    submitStep2()
    await waitFor(() => expect(errorFor(id)).toContain(copy))
    expect(field("Code").getAttribute("aria-invalid")).toBe("true")
    expect(field("Code").getAttribute("aria-describedby")).toBe("reset-code-error")
  })

  it("ExpiredCodeException moves focus to Resend", async () => {
    amplify.confirmResetPassword.mockRejectedValue(authError("ExpiredCodeException"))
    step2()
    fillStep2()
    submitStep2()
    await waitFor(() => expect(document.activeElement?.textContent).toBe("Resend code"))
  })

  it("InvalidPasswordException lands under the new password with Cognito's message", async () => {
    amplify.confirmResetPassword.mockRejectedValue(
      authError("InvalidPasswordException", "Password does not conform to policy: Password must have symbol characters")
    )
    step2()
    fillStep2()
    submitStep2()
    await waitFor(() => expect(errorFor("reset-password")).toContain("Password does not conform to policy"))
    expect(field("New password").getAttribute("aria-describedby")).toBe("reset-password-rules reset-password-error")
  })

  it("InvalidParameterException naming the password lands under the new password", async () => {
    amplify.confirmResetPassword.mockRejectedValue(
      authError("InvalidParameterException", "1 validation error detected: Value at 'password' failed to satisfy constraint")
    )
    step2()
    fillStep2()
    submitStep2()
    await waitFor(() => expect(errorFor("reset-password")).toBe("Password can't start or end with a space."))
  })

  it("checklist is visible before typing, ticks live, and blocks submit while unmet", () => {
    step2()
    const list = document.getElementById("reset-password-rules")!
    const met = () => [...list.querySelectorAll("li")].map((li) => li.dataset.met)
    expect(met()).toEqual(["false", "false", "false", "false"])
    expect(field("New password").getAttribute("aria-describedby")).toBe("reset-password-rules")
    type("New password", "abcdefg1")
    expect(met()).toEqual(["true", "true", "false", "true"])
    type("Code", "123456")
    type("Confirm new password", "abcdefg1")
    submitStep2()
    expect(errorFor("reset-password")).toBe("Your password doesn't meet every requirement yet.")
    expect(list.querySelector('[data-rule="upper"]')!.className).toContain("text-destructive")
    expect(list.querySelector('[data-rule="upper"]')!.textContent).toContain("(not yet)")
    expect(amplify.confirmResetPassword).not.toHaveBeenCalled()
  })

  it("blocks a trailing-space password", () => {
    step2()
    fillStep2({ password: "Abcdefg1 " })
    submitStep2()
    expect(errorFor("reset-password")).toBe("Password can't start or end with a space.")
    expect(amplify.confirmResetPassword).not.toHaveBeenCalled()
  })

  it("a mismatched confirm shows an error under Confirm, no API call", () => {
    step2()
    fillStep2({ password: "Abcdefg1", confirm: "Abcdefg2" })
    submitStep2()
    expect(errorFor("reset-confirm")).toBe("Passwords don't match.")
    expect(amplify.confirmResetPassword).not.toHaveBeenCalled()
  })

  it.each(["LimitExceededException", "TooManyFailedAttemptsException"])(
    "%s shows the about-an-hour notice",
    async (name) => {
      amplify.confirmResetPassword.mockRejectedValue(authError(name))
      step2()
      fillStep2()
      submitStep2()
      expect((await screen.findByRole("alert")).textContent).toContain(
        "Too many attempts. Try again in about an hour, or contact support."
      )
    }
  )

  it("TooManyRequestsException disables submit and resend for 60 s", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    amplify.confirmResetPassword.mockRejectedValue(authError("TooManyRequestsException"))
    step2()
    fillStep2()
    submitStep2()
    expect((await screen.findByRole("alert")).textContent).toContain("Too many requests. Wait a minute")
    const submit = screen.getByRole("button", { name: "Reset password" }) as HTMLButtonElement
    const resend = () => screen.getByRole("button", { name: /Resend code/ }) as HTMLButtonElement
    expect(submit.disabled).toBe(true)
    expect(resend().disabled).toBe(true)
    await tick(59_000)
    expect(submit.disabled).toBe(true)
    await tick(2_000)
    expect(submit.disabled).toBe(false)
    expect(resend().disabled).toBe(false)
  })

  it("Resend calls resetPassword again; the cooldown starts at the first send", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    renderForgot()
    type("Email", "adam@x.io")
    submitStep1()
    await screen.findByText("Check your email")
    const resend = () => screen.getByRole("button", { name: /Resend code/ }) as HTMLButtonElement
    expect(resend().disabled).toBe(true)
    expect(resend().textContent).toMatch(/Resend code in (59|60) s/)
    fireEvent.click(resend())
    expect(amplify.resetPassword).toHaveBeenCalledTimes(1)
    await tick(61_000)
    expect(resend().disabled).toBe(false)
    expect(resend().textContent).toBe("Resend code")
    fireEvent.click(resend())
    await waitFor(() => expect(amplify.resetPassword).toHaveBeenCalledTimes(2))
    expect(amplify.resetPassword).toHaveBeenLastCalledWith({ username: "adam@x.io" })
    await waitFor(() => expect(resend().disabled).toBe(true))
  })

  it("NetworkError falls back to the form notice", async () => {
    amplify.confirmResetPassword.mockRejectedValue(authError("NetworkError", "Network error"))
    step2()
    fillStep2()
    submitStep2()
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't reach the server")
  })

  it('"Use a different email" returns to step 1 with the email', async () => {
    step2()
    fireEvent.click(screen.getByRole("button", { name: "Use a different email" }))
    await screen.findByText("Reset your password")
    expect(field("Email").value).toBe("adam@x.io")
  })

  it("has exactly one primary button", () => {
    step2()
    expect(document.querySelectorAll('[data-variant="default"]').length).toBe(1)
  })

  it("every text link and text button has a 44 px min height", () => {
    step2()
    for (const name of ["Resend code", "Use a different email", "Back to sign in", "Confirm your account"]) {
      expect(screen.getByText(name).className).toContain("min-h-11")
    }
  })
})

describe("AuthLayout touch targets", () => {
  it("the auth <main> lifts inputs and buttons to 44 px", () => {
    render(<AuthLayout title="t">x</AuthLayout>)
    const main = document.querySelector("main")!
    expect(main.className).toContain("[&_[data-slot=input]]:h-11")
    expect(main.className).toContain("[&_[data-slot=button]]:h-11")
  })
})
