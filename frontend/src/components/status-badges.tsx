/** Domain-specific badges so every view says "published", "pending" or a tier the same way. */

import { Loader2 } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import type { Domain, Site } from "@/lib/api"
import { tierLabel } from "@/lib/site-format"

/** `loading`: the tier is not known yet, so show a badge-sized skeleton rather than "Free" (T-58). */
export function TierBadge({ tier, loading, className }: { tier?: string | null; loading?: boolean; className?: string }) {
  if (loading) {
    return (
      <span role="status" className={cn("inline-flex", className)}>
        <Skeleton aria-hidden className="h-5 w-10 rounded-full" />
        <span className="sr-only">Loading plan</span>
      </span>
    )
  }
  const t = (tier ?? "free").toLowerCase()
  return (
    <Badge mono tone={t === "free" ? "neutral" : "brand"} className={className}>
      {tierLabel(t)}
    </Badge>
  )
}

export function SiteStatusBadge({ site }: { site: Pick<Site, "status" | "published_version"> }) {
  if (site.status === "published") {
    return (
      <Badge tone="success" dot>
        Live{site.published_version != null ? ` · v${site.published_version}` : ""}
      </Badge>
    )
  }
  return (
    <Badge tone="neutral" dot>
      Draft
    </Badge>
  )
}

export function DomainStatusBadge({ status }: { status: Domain["status"] }) {
  if (status === "ACTIVE") {
    return (
      <Badge tone="success" dot>
        Active
      </Badge>
    )
  }
  return (
    <Badge tone="warning">
      <Loader2 className="animate-spin" aria-hidden />
      Pending validation
    </Badge>
  )
}
