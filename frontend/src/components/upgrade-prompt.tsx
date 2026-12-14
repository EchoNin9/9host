/**
 * UpgradePrompt: shown when a feature is locked by tier.
 * Links to billing/checkout for upgrade.
 */

import { Link } from "react-router-dom"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import type { FeatureKey } from "@/lib/feature-flags"
import { isBillingEnabled, requiredTierFor } from "@/lib/feature-flags"
import { FEATURE_LABELS } from "@/lib/feature-labels"
import { useTierFacts } from "@/hooks/use-tier"


export interface UpgradePromptProps {
  /** Feature that is locked */
  feature?: FeatureKey
  /** Optional custom title */
  title?: string
  /** Optional custom description */
  description?: string
}

/**
 * Renders a card prompting the user to upgrade, with a link to billing/checkout.
 */
export function UpgradePrompt({
  feature,
  title,
  description,
}: UpgradePromptProps) {
  // Required tier from GET /api/tenant (JIN-168), falling back to the client table.
  const facts = useTierFacts()
  if (!isBillingEnabled()) {
    return null
  }

  const tier = feature ? requiredTierFor(feature, facts) : "pro"
  const labels = feature ? FEATURE_LABELS[feature] : null
  const displayTitle = title ?? labels?.title ?? "Upgrade required"
  const displayDesc =
    description ?? labels?.description ?? `Upgrade to ${tier} to unlock this feature.`

  return (
    <Card>
      <CardHeader>
        <CardTitle>{displayTitle}</CardTitle>
        <CardDescription>{displayDesc}</CardDescription>
      </CardHeader>
      <CardContent>
        <Button asChild variant="outline">
          <Link to="../settings">Upgrade plan</Link>
        </Button>
      </CardContent>
    </Card>
  )
}
