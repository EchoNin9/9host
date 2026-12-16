"use client"

import { useCallback, useEffect, useState } from "react"
import { getAuthMode, getToken } from "@/lib/api"
import { fetchAllTenants, type AdminTenant } from "@/lib/api"

export interface UseAdminTenantsResult {
  tenants: AdminTenant[]
  loading: boolean
  error: string | null
  isSuperadmin: boolean
  refetch: () => Promise<void>
}

/**
 * True when the Cognito access token carries the `superadmin` group (case-insensitive):
 * the same claim on the same token the backend checks (`api/request_context.py`).
 * TUSER site sessions and signed-out users never qualify.
 */
export async function hasSuperadminClaim(): Promise<boolean> {
  if (getAuthMode() === "tuser") return false
  try {
    const { fetchAuthSession } = await import("aws-amplify/auth")
    const session = await fetchAuthSession()
    const groups = session.tokens?.accessToken?.payload?.["cognito:groups"]
    return Array.isArray(groups) && groups.some((g) => String(g).toLowerCase() === "superadmin")
  } catch {
    return false
  }
}

/**
 * Fetches all tenants from /api/admin/tenants (superadmin only).
 * The request is only sent when the token claims the superadmin group, so ordinary
 * users never get a 403 in the console (JIN-185). A 403 is still handled:
 * tenants=[], isSuperadmin=false.
 */
export function useAdminTenants(): UseAdminTenantsResult {
  const [tenants, setTenants] = useState<AdminTenant[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [isSuperadmin, setIsSuperadmin] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const token = (await hasSuperadminClaim()) ? await getToken() : null
      if (!token) {
        setTenants([])
        setIsSuperadmin(false)
        return
      }
      const { tenants: list, isSuperadmin: ok } = await fetchAllTenants(token)
      setTenants(list)
      setIsSuperadmin(ok)
    } catch (e) {
      setTenants([])
      setIsSuperadmin(false)
      setError(e instanceof Error ? e.message : "Failed to load tenants")
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  return { tenants, loading, error, isSuperadmin, refetch: load }
}
