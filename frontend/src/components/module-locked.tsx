/**
 * FeatureGate fallback for a module that is off for this tenant. When the tier grants the module
 * (tier_defaults from GET /api/tenant, JIN-168) it was switched off, so it points at Modules. When the
 * tier does not grant it: with billing enabled it is the UpgradePrompt; with billing disabled it names
 * the required tier, with no pricing or upgrade CTA (BillingFeatureFlag).
 */

import { Link } from "react-router-dom"
import { Lock } from "lucide-react"

import { Button } from "@/components/ui/button"
import { EmptyState } from "@/components/page"
import { UpgradePrompt } from "@/components/upgrade-prompt"
import { FEATURE_LABELS } from "@/lib/feature-labels"
import { useTenantScope } from "@/context/tenant-scope-context"
import { isBillingEnabled, requiredTierFor, tierGrants, type FeatureKey } from "@/lib/feature-flags"
import { useTier, useTierFacts } from "@/hooks/use-tier"
import { useTenantRole } from "@/hooks/use-tenant-role"

export function ModuleLocked({ feature }: { feature: FeatureKey }) {
  const { basePath, embedded } = useTenantScope()
  const { canEdit } = useTenantRole()
  const tier = useTier()
  const facts = useTierFacts()
  // The tier grants it, so the module was switched off: no upgrade CTA, point at Modules.
  const tierAllows = tierGrants(tier, feature, facts)
  if (isBillingEnabled() && !tierAllows) return <UpgradePrompt feature={feature} />
  const title = FEATURE_LABELS[feature].title
  // Tier facts come from GET /api/tenant (JIN-168); the client table is only a fallback.
  const required = requiredTierFor(feature, facts)
  // Tier-locked modules can't be switched on by the tenant (PATCH /api/tenant rejects them).
  const requiredLabel = required.charAt(0).toUpperCase() + required.slice(1)
  return (
    <EmptyState
      icon={Lock}
      title={`${title} is not enabled`}
      description={
        tierAllows
          ? `Turn on ${title} in ${embedded ? "the tenant settings" : "Modules"} to use it on this tenant.`
          : `${title} is part of the ${requiredLabel} tier. Ask a platform admin to change this tenant's plan.`
      }
      action={
        canEdit &&
        (tierAllows || embedded) && (
          <Button asChild variant="outline" size="sm">
            <Link to={embedded ? basePath : `${basePath}/modules`}>{embedded ? "Open tenant settings" : "Open Modules"}</Link>
          </Button>
        )
      }
    />
  )
}
