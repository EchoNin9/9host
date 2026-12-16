import { describe, it, expect, vi } from "vitest"
import { cloneElement, isValidElement, type ReactNode } from "react"
import { render, screen } from "@testing-library/react"

vi.hoisted(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
  // jsdom has no ResizeObserver; recharts touches it.
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})

// jsdom does no layout, so give every chart a fixed size instead of a responsive one.
vi.mock("recharts", async (orig) => {
  const actual = await orig<typeof import("recharts")>()
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: ReactNode }) =>
      isValidElement(children)
        ? cloneElement(children as React.ReactElement<{ width: number; height: number }>, { width: 640, height: 240 })
        : null,
  }
})

vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }) }))
vi.mock("@/hooks/use-tenant-metadata", () => ({
  useTenantMetadata: () => ({ tenant: { slug: "acme", name: "Acme", tier: "vip" }, loading: false }),
}))
vi.mock("@/hooks/use-analytics", () => ({
  useAnalytics: () => ({
    loading: false,
    error: null,
    refetch: vi.fn(),
    data: {
      period: "30d",
      total_page_views: 60,
      unique_visitors: 12,
      page_views_over_time: [
        { date: "2026-12-01", count: 10 },
        { date: "2026-12-02", count: 35 },
        { date: "2026-12-03", count: 15 },
      ],
      top_pages: [
        { path: "/", views: 30 },
        { path: "/about", views: 12 },
        { path: "/pricing", views: 8 },
        { path: "/blog", views: 5 },
        { path: "/contact", views: 3 },
        { path: "/faq", views: 2 },
      ],
    },
  }),
}))

import { TenantAnalytics } from "@/pages/tenant-analytics"

/** Accessible description from aria-describedby (the only description source used here). */
const describedBy = (el: Element) =>
  (el.getAttribute("aria-describedby") ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .map((id) => document.getElementById(id)?.textContent?.trim() ?? "")
    .join(" ")

describe("Analytics charts are one accessible image each (JIN-185 F1)", () => {
  it("renders real chart SVGs with no focusable internals", () => {
    const { container } = render(<TenantAnalytics />)
    const surfaces = container.querySelectorAll("svg.recharts-surface")
    // Guard against a vacuous pass: the charts must actually have rendered.
    expect(surfaces.length).toBe(2)
    for (const svg of surfaces) {
      // accessibilityLayer={false}: the surface is no longer a tab stop or an
      // "application" with its own role.
      expect(svg.hasAttribute("tabindex")).toBe(false)
      expect(svg.hasAttribute("role")).toBe(false)
      // Recharts 3.8 hard-codes tabindex="-1" on its internal z-index <g> layers
      // (ZIndexPortal.js, "these g elements should not be tabbable"). -1 keeps them
      // out of the tab order; nothing inside the chart may be a tab stop.
      const tabbable = [...svg.querySelectorAll("[tabindex]")].filter(
        (el) => Number(el.getAttribute("tabindex")) >= 0
      )
      expect(tabbable.map((el) => el.outerHTML.slice(0, 120))).toEqual([])
      const others = [...svg.querySelectorAll("[tabindex]")].filter(
        (el) => !/^recharts-zIndex-layer_/.test(el.getAttribute("class") ?? "")
      )
      expect(others).toHaveLength(0)
    }
  })

  it("names the page-views chart and describes it with a text summary outside it", () => {
    render(<TenantAnalytics />)
    const chart = screen.getByRole("img", { name: "Page views over the last 30 days" })
    expect(describedBy(chart)).toBe("60 page views in total. Busiest day: Dec 2, with 35.")
    const summary = document.getElementById(chart.getAttribute("aria-describedby")!)!
    expect(chart.contains(summary)).toBe(false)
  })

  it("names the top-pages chart and lists the top five with counts", () => {
    render(<TenantAnalytics />)
    const chart = screen.getByRole("img", { name: "Top pages" })
    expect(describedBy(chart)).toBe(
      "Top 5 pages: / (30), /about (12), /pricing (8), /blog (5), /contact (3)."
    )
    const summary = document.getElementById(chart.getAttribute("aria-describedby")!)!
    expect(chart.contains(summary)).toBe(false)
  })
})
