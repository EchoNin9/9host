/**
 * FeatureFlag utility for tier-based feature gating.
 * Tiers: Free, Pro, Business, VIP (Task 2.83).
 * Pro unlocks: Custom Domains, Advanced Analytics.
 * Business: same + future features.
 * VIP: Business features, no payment. Superadmin only. Never shown in billing/upgrade.
 */

/**
 * Billing feature flag (Task T-05 / US-06).
 * Controls whether billing UI, upgrade prompts, and pricing links are shown.
 * Defaults to false in MVP.
 */
export const BILLING_ENABLED = import.meta.env.VITE_ENABLE_BILLING === "true";

export function isBillingEnabled(): boolean {
  return import.meta.env.VITE_ENABLE_BILLING === "true";
}

/** Block (Puck) editor kill switch (ADR-0003). Defaults to false; read at render so tests can stub it. */
export function isBlockEditorEnabled(): boolean {
  return import.meta.env.VITE_ENABLE_BLOCK_EDITOR === "true";
}

export type FeatureTier = "free" | "pro" | "business" | "vip";

/** Feature keys aligned with saas-architecture.mdc (Task 2.89: + content modules) */
export type FeatureKey =
  | "custom_domains"
  | "advanced_analytics"
  | "updates_blog"
  | "events_shows"
  | "media_gallery"
  | "branding";

/** All module keys for tenant-modules grid */
export const ALL_MODULE_KEYS: FeatureKey[] = [
  "custom_domains",
  "advanced_analytics",
  "updates_blog",
  "events_shows",
  "media_gallery",
  "branding",
];

/** Tiers that can be purchased via Stripe. VIP excluded (Task 1.82). */
export const PAYABLE_TIERS = ["pro", "business"] as const;

const TIER_ORDER: FeatureTier[] = ["free", "pro", "business", "vip"];

/** VIP has same feature rank as business (Task 2.83). */
function tierRank(tier: FeatureTier): number {
  if (tier === "vip") return 2; // same as business
  const i = TIER_ORDER.indexOf(tier);
  return i >= 0 ? i : -1;
}

function tierMeetsOrExceeds(tier: FeatureTier, required: FeatureTier): boolean {
  return tierRank(tier) >= tierRank(required);
}

/** Minimum tier required for each feature (Task 2.89: WEB_HOSTING_PLAN Module Reference) */
const FEATURE_TIERS: Record<FeatureKey, FeatureTier> = {
  custom_domains: "pro",
  advanced_analytics: "pro",
  updates_blog: "free",
  events_shows: "free",
  media_gallery: "pro",
  branding: "free",
};

/**
 * Check if a feature is enabled for the given tier.
 */
export function hasFeature(tier: FeatureTier, feature: FeatureKey): boolean {
  const required = FEATURE_TIERS[feature];
  return required ? tierMeetsOrExceeds(tier, required) : false;
}

/**
 * Get the minimum tier required for a feature from the client table. Prefer requiredTierFor with
 * the tenant API's required_tier: the client table does not know the server's billing rule.
 */
export function getRequiredTier(feature: FeatureKey): FeatureTier {
  return FEATURE_TIERS[feature] ?? "free";
}

/**
 * Tier facts from GET /api/tenant (JIN-168). The server computes both with its billing rule
 * applied (while billing is off, custom_domains and media_gallery are granted to every tier), so
 * the client never mirrors that rule. The client table above is only a fallback for an API that
 * does not send them.
 */
export interface TierFacts {
  /** What the tenant's tier grants per key with no module override. */
  tier_defaults?: Record<string, boolean>;
  /** Minimum tier per key: "FREE" | "PRO" | "BUSINESS". */
  required_tier?: Record<string, string>;
}

/** Minimum tier for a feature: the API's required_tier, else the client table. */
export function requiredTierFor(feature: FeatureKey, facts?: TierFacts | null): FeatureTier {
  const fromApi = facts?.required_tier?.[feature];
  if (typeof fromApi === "string") {
    const t = fromApi.toLowerCase() as FeatureTier;
    if (TIER_ORDER.includes(t)) return t;
  }
  return getRequiredTier(feature);
}

/** Whether the tier grants a feature by default: the API's tier_defaults, else the client table. */
export function tierGrants(tier: FeatureTier, feature: FeatureKey, facts?: TierFacts | null): boolean {
  const fromApi = facts?.tier_defaults?.[feature];
  if (typeof fromApi === "boolean") return fromApi;
  return tier === "vip" || hasFeature(tier, feature);
}
