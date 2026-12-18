/**
 * JIN-265: the Overview "Plan usage" line, built only from `GET /api/tenant` (`limits` + `usage`).
 * The server counts sites/domains and owns the tier caps, so nothing here mirrors the tier table.
 */

import type { TenantMetadata } from "@/lib/api"

const UNITS = ["B", "KB", "MB", "GB", "TB"] as const

/**
 * Bytes in base 1024 (matching the backend's MB/GB): whole numbers up to MB, one decimal from GB
 * up with a trailing ".0" dropped. 0 → "0 B", 120 MiB → "120 MB", 1 GiB → "1 GB", 1.5 GiB → "1.5 GB".
 */
export function formatBytes(bytes: number): string {
  let n = Number.isFinite(bytes) && bytes > 0 ? bytes : 0
  let i = 0
  while (n >= 1024 && i < UNITS.length - 1) {
    n /= 1024
    i++
  }
  const round = (v: number, unit: number) => Number(v.toFixed(unit >= 3 ? 1 : 0))
  let value = round(n, i)
  if (value >= 1024 && i < UNITS.length - 1) {
    // 1023.6 MB rounds up to 1024 MB: show it as 1 GB instead.
    i++
    value = round(value / 1024, i)
  }
  return `${value} ${UNITS[i]}`
}

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many)

function countPart(used: number, limit: number | null, one: string, many: string): string {
  // "(unlimited)", not "· unlimited": " · " already separates the parts (JIN-289 review).
  if (limit === null) return `${used} ${plural(used, one, many)} (unlimited)`
  return `${used} of ${limit} ${plural(limit, one, many)}`
}

/**
 * The card's parts ("2 of 10 sites", "1 of 10 domains", "120 MB of 1 GB"; a null limit reads
 * "2 sites (unlimited)"), or null when the API is too old to send `limits`/`usage` (the card is
 * then hidden). Domains appear only when the tenant has `custom_domains`. Over-limit counts
 * (after a downgrade) are shown as-is.
 */
export function planUsageParts(tenant: TenantMetadata | null | undefined): string[] | null {
  const limits = tenant?.limits
  const usage = tenant?.usage
  if (!limits || !usage) return null
  const parts = [countPart(usage.sites, limits.max_sites, "site", "sites")]
  if (tenant?.resolved_features?.custom_domains) {
    parts.push(countPart(usage.domains, limits.max_domains, "domain", "domains"))
  }
  const used = formatBytes(usage.storage_bytes)
  parts.push(
    limits.storage_quota_bytes === null ? `${used} (unlimited)` : `${used} of ${formatBytes(limits.storage_quota_bytes)}`
  )
  return parts
}
