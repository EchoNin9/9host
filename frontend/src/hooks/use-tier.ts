import { useContext } from "react";
import { TierContext } from "@/contexts/tier-context";
import { hasFeature as hasFeatureUtil, type FeatureKey, type FeatureTier, type TierFacts } from "@/lib/feature-flags";

export function useTier(): FeatureTier {
  const ctx = useContext(TierContext);
  return ctx?.tier ?? "free";
}

/** Tier plus whether it is still loading (display code shows a skeleton until it is known). */
export function useTierState(): { tier: FeatureTier; loading: boolean } {
  const ctx = useContext(TierContext);
  return { tier: ctx?.tier ?? "free", loading: !!ctx?.loading };
}

/** Tier facts from GET /api/tenant (JIN-168): tier_defaults + required_tier, when the API sent them. */
export function useTierFacts(): TierFacts {
  const ctx = useContext(TierContext);
  return { tier_defaults: ctx?.tier_defaults, required_tier: ctx?.required_tier };
}

/**
 * Check if the current tier has access to a feature.
 * Uses resolved_features when present (Task 2.18), then the API's tier_defaults (JIN-168);
 * otherwise the client tier table.
 */
export function useFeatureGate(feature: FeatureKey): boolean {
  const ctx = useContext(TierContext);
  return useFeatureGateInternal(ctx, feature);
}

export function useFeatureGateInternal(
  ctx: {
    tier?: FeatureTier;
    resolved_features?: Record<string, boolean>;
    tier_defaults?: Record<string, boolean>;
  } | null,
  feature: FeatureKey
): boolean {
  if (ctx?.resolved_features && feature in ctx.resolved_features) {
    return Boolean(ctx.resolved_features[feature]);
  }
  if (ctx?.tier_defaults && feature in ctx.tier_defaults) {
    return Boolean(ctx.tier_defaults[feature]);
  }
  const tier = (ctx?.tier ?? "free") as FeatureTier;
  return hasFeatureUtil(tier, feature);
}
