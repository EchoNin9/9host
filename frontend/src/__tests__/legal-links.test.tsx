/** JIN-167: the signup assent sentence and the Privacy · Terms links on both sign-in pages. */
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen, within } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"

vi.hoisted(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

vi.mock("aws-amplify/auth", () => ({ signIn: vi.fn(), confirmSignIn: vi.fn(), signUp: vi.fn() }))
vi.mock("aws-amplify/utils", () => ({ Hub: { dispatch: vi.fn(), listen: vi.fn(() => () => {}) } }))
vi.mock("@/lib/api", () => ({
  clearSiteToken: vi.fn(),
  fetchAllTenants: vi.fn(async () => ({ isSuperadmin: false })),
  fetchTenants: vi.fn(async () => []),
  getToken: vi.fn(async () => null),
  siteLogin: vi.fn(),
  setSiteSession: vi.fn(),
}))

import { Login } from "@/pages/login"
import { Signup } from "@/pages/signup"
import { SiteLogin } from "@/pages/site-login"
import { authLinkClass } from "@/components/auth-layout"

const TERMS = "https://echo9.net/terms.html"
const PRIVACY = "https://echo9.net/privacy.html"

function renderPage(page: React.ReactElement) {
  const router = createMemoryRouter([{ path: "/", element: page }], { initialEntries: ["/"] })
  render(<RouterProvider router={router} />)
}

/** An external legal link: new tab, noopener, sr-only hint, 44 px auth link style. */
function expectLegalLink(link: HTMLElement, href: string) {
  expect(link.getAttribute("href")).toBe(href)
  expect(link.getAttribute("target")).toBe("_blank")
  expect(link.getAttribute("rel")).toBe("noopener")
  const hint = link.querySelector(".sr-only")
  expect(hint?.textContent).toBe(" (opens in a new tab)")
  for (const cls of authLinkClass.split(" ")) expect(link.classList).toContain(cls)
}

afterEach(cleanup)

describe("signup assent sentence (JIN-167)", () => {
  it("sits under the Create account button and links to the Terms and the Privacy Policy", () => {
    renderPage(<Signup />)
    const button = screen.getByRole("button", { name: "Create account" })
    const assent = screen.getByTestId("signup-assent")
    expect(assent.textContent).toBe(
      "By creating an account you agree to the Terms of Service (opens in a new tab) and acknowledge the Privacy Policy (opens in a new tab)."
    )
    // Under the button: the sentence follows it in document order, inside the same form.
    expect(button.compareDocumentPosition(assent) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(button.closest("form")?.contains(assent)).toBe(true)
    expectLegalLink(within(assent).getByRole("link", { name: /Terms of Service/ }), TERMS)
    expectLegalLink(within(assent).getByRole("link", { name: /Privacy Policy/ }), PRIVACY)
  })

  it("has no checkbox: assent is the sentence", () => {
    renderPage(<Signup />)
    expect(screen.queryByRole("checkbox")).toBeNull()
  })
})

describe.each([
  ["login", <Login />],
  ["site login (/login/site)", <SiteLogin />],
])("%s legal links (JIN-167)", (_name, page) => {
  it("shows Privacy · Terms", () => {
    renderPage(page)
    const nav = screen.getByRole("navigation", { name: "Legal" })
    expect(nav.textContent).toBe("Privacy (opens in a new tab) · Terms (opens in a new tab)")
    expectLegalLink(within(nav).getByRole("link", { name: /Privacy/ }), PRIVACY)
    expectLegalLink(within(nav).getByRole("link", { name: /Terms/ }), TERMS)
  })
})
