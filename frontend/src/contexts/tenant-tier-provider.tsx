"use client"

import { type ReactNode } from "react"
import { TierProvider } from "@/contexts/tier-provider"
import { useTenantMetadata } from "@/hooks/use-tenant-metadata"

/**
 * Fetches tenant metadata and provides tier + resolved_features to TierContext (Task 2.18).
 * When in tenant context, FeatureGate uses resolved_features from GET /api/tenant; tier_defaults
 * and required_tier (JIN-168) drive lock and tier labels, so the client never mirrors billing.
 */
export function TenantTierProvider({ children }: { children: ReactNode }) {
  const { tenant, loading } = useTenantMetadata()

  const tier = (tenant?.tier?.toLowerCase() ?? "free") as "free" | "pro" | "business" | "vip"
  const resolved_features = tenant?.resolved_features

  return (
    <TierProvider
      tier={tier}
      resolved_features={resolved_features}
      tier_defaults={tenant?.tier_defaults}
      required_tier={tenant?.required_tier}
      loading={loading}
    >
      {children}
    </TierProvider>
  )
}
