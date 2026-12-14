/**
 * JIN-186 (A1): the sign-in screens carry the landing's "9host by Echo9" lockup, and only the
 * public login and signup pages offer a "← echo9.net" link back to the marketing site.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

vi.hoisted(() => {
  // jsdom has no matchMedia; the theme hook (via BrandMark's module) reads it at import time.
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

vi.mock("aws-amplify/auth", () => ({
  signIn: vi.fn(),
  confirmSignIn: vi.fn(),
  signUp: vi.fn(),
  confirmSignUp: vi.fn(),
}))
vi.mock("aws-amplify/utils", () => ({ Hub: { dispatch: vi.fn(), listen: vi.fn(() => () => {}) } }))

import { AuthLayout } from "@/components/auth-layout"
import { Login } from "@/pages/login"
import { Signup } from "@/pages/signup"
import { AuthConfirm } from "@/pages/auth-confirm"

afterEach(cleanup)

const inRouter = (ui: React.ReactNode) => render(<MemoryRouter>{ui}</MemoryRouter>)
const backLink = () => screen.queryByRole("link", { name: "Back to echo9.net" })

describe("AuthLayout lockup", () => {
  it('renders "9host by Echo9", not the old "Echo9 / console · 9host"', () => {
    inRouter(<AuthLayout title="Sign in">form</AuthLayout>)
    expect(screen.getByText("by Echo9")).toBeDefined()
    expect(screen.getByText("by Echo9").parentElement?.textContent).toBe("9host by Echo9")
    expect(screen.queryByText(/console · 9host/)).toBeNull()
  })

  it("renders no echo9.net link unless asked", () => {
    inRouter(<AuthLayout title="Sign in">form</AuthLayout>)
    expect(backLink()).toBeNull()
  })
})

describe('"← echo9.net" link', () => {
  it.each([
    ["login", <Login />],
    ["signup", <Signup />],
  ])("%s links back to https://echo9.net in the same tab, arrow hidden", (_name, page) => {
    inRouter(page)
    const link = backLink()
    expect(link).not.toBeNull()
    expect(link!.getAttribute("href")).toBe("https://echo9.net")
    expect(link!.hasAttribute("target")).toBe(false)
    expect(link!.querySelector('[aria-hidden="true"]')?.textContent).toBe("←")
  })

  it("is absent from auth-confirm (not a public entry page)", () => {
    inRouter(<AuthConfirm />)
    expect(screen.getByText("by Echo9")).toBeDefined()
    expect(backLink()).toBeNull()
  })
})
