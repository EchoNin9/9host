/** Display helpers shared by tenant and console views (T-30). */

import type { Site } from "@/lib/api"

export function tierLabel(tier?: string | null): string {
  const t = (tier ?? "free").toLowerCase()
  if (t === "vip") return "VIP"
  return t.charAt(0).toUpperCase() + t.slice(1)
}

/** Public URL of a site on the platform subdomain, or null when it has no slug yet. */
export function siteLiveUrl(site: Pick<Site, "slug">): string | null {
  return site.slug ? `https://${site.slug}.echo9.net` : null
}

/** "business-generic" → "Business generic": a readable stand-in when a template has no catalogue name. */
export function humanizeSlug(slug: string): string {
  const words = slug.replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim()
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : slug
}

/**
 * Template display name: the catalogue `name` when `/api/templates` lists it, otherwise the
 * humanised slug (tenant forks, deprecated and above-tier templates are not in that list).
 */
export function templateDisplayName(slug: string, names: ReadonlyMap<string, string>): string {
  return names.get(slug) || humanizeSlug(slug)
}
