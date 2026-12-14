/** Centered single-card layout for sign-in, sign-up, confirmation and tenant picking (T-30). */

import type { ReactNode } from "react"
import type { LucideIcon } from "lucide-react"

import { BrandMark } from "@/components/app-shell"
import { cn } from "@/lib/utils"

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
            className="-ml-1.5 mb-5 inline-flex min-h-8 items-center gap-1.5 self-start rounded-md px-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-sidebar focus-visible:outline-none"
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
        <main className="rounded-lg border bg-card p-6 shadow-raised sm:p-7">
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
