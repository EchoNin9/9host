/** Centered single-card layout for sign-in, sign-up, confirmation and tenant picking (T-30). */

import type { ReactNode } from "react"
import type { LucideIcon } from "lucide-react"

import { BrandMark } from "@/components/app-shell"
import { cn } from "@/lib/utils"

/**
 * JIN-181: every text link on the auth pages. `min-h-11` gives a 44 px touch target without
 * changing how the link reads inline; the ring keeps it visible for keyboard users.
 */
export const authLinkClass =
  "inline-flex min-h-11 items-center rounded-sm font-medium text-foreground underline underline-offset-4 hover:text-primary focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background focus-visible:outline-none disabled:cursor-not-allowed disabled:text-muted-foreground disabled:no-underline"

/** JIN-167: the published legal pages on the landing site. They open in a new tab so a half-filled form is kept. */
export const TERMS_URL = "https://echo9.net/terms.html"
export const PRIVACY_URL = "https://echo9.net/privacy.html"

/** A link to a landing-site legal page: new tab, with the sr-only hint, in the 44 px auth link style. */
export function LegalLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener" className={authLinkClass}>
      {children}
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  )
}

/**
 * JIN-181 (M4): inputs and buttons inside the auth card are 44 px tall on every pointer. Scoped
 * to the auth `<main>` so the dense admin UI keeps the global 36 px defaults.
 */
export const AUTH_TOUCH_TARGETS = "[&_[data-slot=input]]:h-11 [&_[data-slot=button]]:h-11"

export function AuthLayout({
  title,
  description,
  icon: Icon,
  children,
  footer,
  className,
  backLink = false,
}: {
  title: ReactNode
  description?: ReactNode
  icon?: LucideIcon
  children: ReactNode
  footer?: ReactNode
  className?: string
  /** Show "← echo9.net" above the lockup. Only the public login and signup pages opt in. */
  backLink?: boolean
}) {
  return (
    <div className="flex min-h-svh flex-col bg-sidebar px-4 py-10 sm:py-16">
      <div className={cn("mx-auto flex w-full max-w-sm flex-1 flex-col", className)}>
        {backLink && (
          <a
            href="https://echo9.net"
            aria-label="Back to echo9.net"
            className="-ml-1.5 mb-3 inline-flex min-h-11 items-center gap-1.5 self-start rounded-md px-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-sidebar focus-visible:outline-none"
          >
            <span aria-hidden>←</span>
            echo9.net
          </a>
        )}
        <div className="mb-8 flex items-center gap-2.5">
          <BrandMark />
          <span className="text-lg leading-tight font-bold tracking-[-0.02em]">
            9host <span className="font-normal text-muted-foreground">by Echo9</span>
          </span>
        </div>
        <main className={cn("rounded-lg border bg-card p-6 shadow-raised sm:p-7", AUTH_TOUCH_TARGETS)}>
          {Icon && (
            <span className="mb-4 flex size-9 items-center justify-center rounded-md bg-brand-muted text-primary">
              <Icon className="size-5" aria-hidden />
            </span>
          )}
          <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
          {description && <p className="mt-1.5 text-sm text-muted-foreground">{description}</p>}
          <div className="mt-6">{children}</div>
        </main>
        {footer && <div className="mt-6 space-y-2 text-center text-sm text-muted-foreground">{footer}</div>}
      </div>
    </div>
  )
}

export function FullScreenLoading({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex min-h-svh items-center justify-center gap-3 bg-sidebar text-sm text-muted-foreground">
      <span className="size-4 animate-spin rounded-full border-2 border-muted-foreground/30 border-t-primary" aria-hidden />
      {label}
    </div>
  )
}
