/** JIN-181: login's link into the reset flow, the post-reset notice, and the new-password challenge. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { createMemoryRouter, RouterProvider, useLocation } from "react-router-dom"

vi.hoisted(() => {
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
}))
vi.mock("aws-amplify/auth", () => amplify)
vi.mock("aws-amplify/utils", () => ({ Hub: { dispatch: vi.fn(), listen: vi.fn(() => () => {}) } }))
vi.mock("@/lib/api", () => ({
  clearSiteToken: vi.fn(),
  fetchAllTenants: vi.fn(async () => ({ isSuperadmin: false })),
  fetchTenants: vi.fn(async () => []),
  getToken: vi.fn(async () => null),
}))

import { Login } from "@/pages/login"
import { Signup } from "@/pages/signup"
import { AuthConfirm } from "@/pages/auth-confirm"

function Probe({ id }: { id: string }) {
  const location = useLocation()
  return <div data-testid={id}>{JSON.stringify(location.state)}</div>
}

function renderAt(pathname: string, state: unknown = null, page = <Login />) {
  const router = createMemoryRouter(
    [
      { path: pathname, element: page },
      { path: "/login/forgot", element: <Probe id="forgot" /> },
      { path: "/auth/confirm", element: <Probe id="confirm" /> },
      { path: "/login", element: <Probe id="login" /> },
      { path: "/", element: <Probe id="home" /> },
    ],
    { initialEntries: [{ pathname, state }] }
  )
  render(<RouterProvider router={router} />)
  return router
}

const field = (label: string) => screen.getByLabelText(label) as HTMLInputElement
const type = (label: string, value: string) => fireEvent.change(field(label), { target: { value } })
const errorFor = (id: string) => document.getElementById(`${id}-error`)?.textContent ?? null

beforeEach(() => Object.values(amplify).forEach((fn) => fn.mockReset()))
afterEach(cleanup)

describe("Forgot password? link", () => {
  it("points to /login/forgot and carries the typed email", async () => {
    const router = renderAt("/login")
    const link = screen.getByRole("link", { name: "Forgot password?" })
    expect(link.getAttribute("href")).toBe("/login/forgot")
    expect(link.className).toContain("min-h-11")
    type("Email", " adam@x.io ")
    fireEvent.click(link)
    await screen.findByTestId("forgot")
    expect(router.state.location.state).toEqual({ email: "adam@x.io" })
  })
})

describe("post-reset notice", () => {
  it("is absent without router state, and the email is empty", () => {
    renderAt("/login")
    expect(screen.queryByText(/Password updated/)).toBeNull()
    expect(field("Email").value).toBe("")
  })

  it("with reset state: shows the notice, prefills the email, focuses the password, clears state", async () => {
    const router = renderAt("/login", { reset: true, email: "adam@x.io" })
    expect(screen.getByRole("status").textContent).toContain("Password updated. Sign in with your new password.")
    expect(field("Email").value).toBe("adam@x.io")
    expect(document.activeElement).toBe(field("Password"))
    await waitFor(() => expect(router.state.location.state).toBeNull())
    expect(router.state.historyAction).toBe("REPLACE")
    // Still on screen after the state is cleared.
    expect(screen.getByText(/Password updated/)).toBeDefined()
  })

  it("clears on submit", async () => {
    amplify.signIn.mockRejectedValue(Object.assign(new Error("Incorrect username or password."), { name: "NotAuthorizedException" }))
    renderAt("/login", { reset: true, email: "adam@x.io" })
    type("Password", "wrong")
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }))
    await screen.findByRole("alert")
    expect(screen.queryByText(/Password updated/)).toBeNull()
  })
})

describe("sign in", () => {
  it("lowercases and trims the email before signIn", async () => {
    amplify.signIn.mockResolvedValue({ nextStep: { signInStep: "CONFIRM_SIGN_UP" } })
    renderAt("/login")
    type("Email", " Adam@X.io ")
    type("Password", "pw")
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }))
    await screen.findByTestId("confirm")
    expect(amplify.signIn).toHaveBeenCalledWith({ username: "adam@x.io", password: "pw" })
  })

  it("empty fields get field errors (noValidate) and no API call", () => {
    renderAt("/login")
    expect(document.querySelector("form")!.noValidate).toBe(true)
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }))
    expect(errorFor("email")).toBe("Enter your email.")
    expect(errorFor("password")).toBe("Enter your password.")
    expect(amplify.signIn).not.toHaveBeenCalled()
  })

  it("RESET_PASSWORD routes to /login/forgot step 2", async () => {
    amplify.signIn.mockResolvedValue({ nextStep: { signInStep: "RESET_PASSWORD" } })
    const router = renderAt("/login")
    type("Email", "Adam@x.io")
    type("Password", "old")
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }))
    await screen.findByTestId("forgot")
    expect(router.state.location.state).toEqual({ step: "confirm", email: "adam@x.io" })
  })
})

describe("new-password challenge", () => {
  async function toChallenge() {
    amplify.signIn.mockResolvedValue({ nextStep: { signInStep: "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED" } })
    renderAt("/login")
    type("Email", "adam@x.io")
    type("Password", "Temp-pass1")
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }))
    await screen.findByText("Set a new password")
  }

  it("shows the policy checklist", async () => {
    await toChallenge()
    expect(document.getElementById("new-password-rules")!.querySelectorAll("li").length).toBe(4)
    expect(field("New password").getAttribute("aria-describedby")).toBe("new-password-rules")
  })

  it("blocks an 8-character password without an uppercase letter", async () => {
    await toChallenge()
    type("New password", "abcdefg1")
    type("Confirm new password", "abcdefg1")
    fireEvent.click(screen.getByRole("button", { name: "Set password" }))
    expect(errorFor("new-password")).toBe("Your password doesn't meet every requirement yet.")
    expect(amplify.confirmSignIn).not.toHaveBeenCalled()
  })

  it("a mismatched confirm errors under Confirm", async () => {
    await toChallenge()
    type("New password", "Abcdefg1")
    type("Confirm new password", "Abcdefg2")
    fireEvent.click(screen.getByRole("button", { name: "Set password" }))
    expect(errorFor("confirm-password")).toBe("Passwords don't match.")
    expect(amplify.confirmSignIn).not.toHaveBeenCalled()
  })

  it("a valid password calls confirmSignIn with challengeResponse", async () => {
    amplify.confirmSignIn.mockResolvedValue({ nextStep: { signInStep: "DONE" } })
    await toChallenge()
    type("New password", "Abcdefg1")
    type("Confirm new password", "Abcdefg1")
    fireEvent.click(screen.getByRole("button", { name: "Set password" }))
    await waitFor(() => expect(amplify.confirmSignIn).toHaveBeenCalledWith({ challengeResponse: "Abcdefg1" }))
    await screen.findByTestId("home")
  })
})

describe("email normalisation on signup and auth-confirm", () => {
  it("signup sends the lowercased email as username and attribute", async () => {
    amplify.signUp.mockResolvedValue({})
    renderAt("/signup", null, <Signup />)
    type("Email", " Adam@X.io ")
    type("Password", "Abcdefg1")
    fireEvent.click(screen.getByRole("button", { name: "Create account" }))
    await screen.findByTestId("confirm")
    expect(amplify.signUp).toHaveBeenCalledWith({
      username: "adam@x.io",
      password: "Abcdefg1",
      options: { userAttributes: { email: "adam@x.io" } },
    })
  })

  it("auth-confirm sends the lowercased email", async () => {
    amplify.confirmSignUp.mockResolvedValue({})
    renderAt("/auth/confirm-direct", null, <AuthConfirm />)
    type("Email", "Adam@X.io ")
    type("Verification code", "123456")
    fireEvent.click(screen.getByRole("button", { name: "Confirm email" }))
    await screen.findByTestId("login")
    expect(amplify.confirmSignUp).toHaveBeenCalledWith({ username: "adam@x.io", confirmationCode: "123456" })
  })
})
