/**
 * Compatibility layer over `apiClient` (lib/api-client.ts).
 *
 * Tenant-scoped functions take a `TenantApi` (from `useTenantScope().api`), which
 * carries X-Tenant-Slug and, only for superadmin impersonation, X-Impersonate-Tenant.
 * Platform/admin functions use the unscoped `apiClient`.
 */

import type { BlockDoc, BlockLink } from "@/editor/block-env"
import type { NavPreviewEntry } from "@/editor/site-nav"
import type { PageSeo } from "@/lib/page-manager"
import {
  apiClient,
  readSiteToken,
  writeSiteToken,
  type ApiResult,
  type RequestOptions,
  type TenantApi,
  type Transport,
} from "@/lib/api-client"

export {
  apiClient,
  getToken,
  getAuthMode,
  SITE_TOKEN_KEY,
  COGNITO_TOKEN_KEY,
  type ApiResult,
  type AuthMode,
  type TenantApi,
} from "@/lib/api-client"

/** Data on success, null on any failure. `token: null` short-circuits without a request. */
async function call<T>(
  t: Transport,
  path: string,
  token: string | null,
  opts: Omit<RequestOptions, "token"> = {}
): Promise<T | null> {
  const r = await t.request<T>(path, { ...opts, token })
  return r.ok ? (r.data ?? null) : null
}

/** True when the request succeeded (used for DELETE/PUT without a body we care about). */
async function succeeded(
  t: Transport,
  path: string,
  token: string | null,
  opts: Omit<RequestOptions, "token"> = {}
): Promise<boolean> {
  return (await t.request(path, { ...opts, token })).ok
}

/** Call that surfaces the backend `error` message by throwing. */
async function callOrThrow<T>(
  t: Transport,
  path: string,
  token: string | null,
  opts: Omit<RequestOptions, "token"> = {}
): Promise<T> {
  const r = await t.request<T>(path, { ...opts, token })
  if (!r.ok) throw new Error(r.error)
  return r.data
}

const enc = encodeURIComponent

// -----------------------------------------------------------------------------
// Auth (site login / TUSER)
// -----------------------------------------------------------------------------

/** Storage key for site user display (username or display_name). */
export const SITE_USER_DISPLAY_KEY = "9host-site-user-display"

/** Site login response from POST /api/auth/site-login */
export interface SiteLoginResponse {
  token: string
  tenant_slug: string
  role: string
  username?: string
  display_name?: string
}

/** Check if user is authenticated via site login (non-Cognito). */
export function isSiteUser(): boolean {
  return !!readSiteToken()
}

/** Store the site-login session (switches auth mode to TUSER). */
export function setSiteSession(token: string, display: string | null): void {
  writeSiteToken(token)
  try {
    if (display) localStorage.setItem(SITE_USER_DISPLAY_KEY, display)
  } catch {
    // ignore
  }
}

/** Clear site token and user display (call on sign out for site users, and on Cognito sign-in). */
export function clearSiteToken(): void {
  writeSiteToken(null)
  try {
    localStorage.removeItem(SITE_USER_DISPLAY_KEY)
  } catch {
    // ignore
  }
}

/** Get site user display string (display_name or username). Returns null if not a site user. */
export function getSiteUserDisplay(): string | null {
  if (!isSiteUser()) return null
  try {
    return localStorage.getItem(SITE_USER_DISPLAY_KEY)
  } catch {
    return null
  }
}

export type SiteLoginResult =
  | { ok: true; data: SiteLoginResponse }
  | { ok: false; error: string; status?: number }

/** Site login — authenticate non-Cognito tenant user. status 503 = service unavailable. */
export async function siteLogin(
  body: { username: string; password: string; site: string }
): Promise<SiteLoginResult> {
  const r = await apiClient.request<SiteLoginResponse>("/api/auth/site-login", {
    method: "POST",
    body,
    anonymous: true,
  })
  if (r.ok) return { ok: true, data: r.data }
  if (r.status === 0) return { ok: false, error: r.error, status: 0 }
  if (r.status === 503) return { ok: false, error: "Service unavailable", status: 503 }
  return { ok: false, error: "Invalid username, password, or site", status: r.status }
}

// -----------------------------------------------------------------------------
// Platform / superadmin
// -----------------------------------------------------------------------------

export interface Tenant {
  slug: string
  name: string
  role: string
}

export interface TenantsResponse {
  tenants: Tenant[]
}

/** Admin tenant (from GET /api/admin/tenants) — no role, includes tier */
export interface AdminTenant {
  slug: string
  name: string
  tier: string
}

export interface AdminTenantsResponse {
  tenants: AdminTenant[]
}

export interface FetchAllTenantsResult {
  tenants: AdminTenant[]
  isSuperadmin: boolean
}

export interface AdminStats {
  total_users: number
  total_tenants: number
  total_cognito_users: number
  total_tenant_users: number
}

export interface AdminUserItem {
  type: "cognito" | "tenant_user"
  sub?: string
  username?: string
  email?: string | null
  name?: string
  display_name?: string
  /** Tenant role; "superadmin" for platform admins; null for orphaned users. */
  role: string | null
  /** True for members of the Cognito superadmin group (platform admins). */
  is_superadmin?: boolean
}

export interface AdminUsersResponse {
  /** Platform admins (Cognito superadmin group); absent on older APIs. */
  platform_admins?: AdminUserItem[]
  users_by_tenant: Record<string, AdminUserItem[]>
  orphaned: AdminUserItem[]
  /** JIN-269: one entry per Cognito account with all its tenant memberships; absent on older APIs. */
  accounts?: AdminAccount[]
  /** JIN-269: tenant-local site logins (TUSER); absent on older APIs. */
  site_logins?: AdminSiteLogin[]
}

export interface AdminMembership {
  tenant_slug: string
  tenant_name?: string
  role: string
  /** False when the membership row points at a tenant that no longer exists. */
  tenant_exists?: boolean
}

export interface AdminAccount {
  sub: string
  email: string
  name: string
  is_superadmin: boolean
  memberships: AdminMembership[]
  orphaned: boolean
}

export interface AdminSiteLogin {
  tenant_slug: string
  username: string
  display_name: string
  role: string
}

/** PUT /api/admin/users/{sub}/memberships body (JIN-269). Unmentioned memberships are left alone. */
export interface AdminMembershipChanges {
  set: { tenant_slug: string; role: string }[]
  remove: string[]
  name?: string
  allow_no_admin?: boolean
}

export type SaveMembershipsResult =
  | { ok: true; memberships: { tenant_slug: string; role: string }[] }
  /** code "admin_guard" (409): the change removes a tenant's last admin or its owner; retry with allow_no_admin. */
  | { ok: false; status: number; error: string; code?: string }

/** Admin tenant detail (from GET /api/admin/tenants/{slug}) */
export interface AdminTenantDetail {
  slug: string
  name: string
  tier: string
  owner_sub?: string | null
  owner_email?: string | null
  module_overrides?: Record<string, boolean>
  /** JIN-168: {TIER: {module key: default}} with the server's billing rule applied. */
  tier_defaults_by_tier?: Record<string, Record<string, boolean>>
  created_at?: string
  updated_at?: string
}

/** GET /api/admin/edge-kvs — live CloudFront KVS routing + custom domain health (superadmin). */
export interface EdgeKvsEntry {
  hostname: string
  tenant: string
  site_id: string
}

export interface EdgeDomainHealth {
  domain: string
  tenant_slug: string
  site_id: string
  status: string
  cf_status?: string | null
  ssl_status?: string | null
}

export interface EdgeKvsResponse {
  entries: EdgeKvsEntry[]
  domains: EdgeDomainHealth[]
}

export const fetchAdminUsers = (accessToken: string | null) =>
  call<AdminUsersResponse>(apiClient, "/api/admin/users", accessToken)

/** Fetch the platform users list; the error message on failure (JIN-269: no silent "no users"). */
export async function loadAdminUsers(
  accessToken: string | null
): Promise<{ ok: true; data: AdminUsersResponse } | { ok: false; error: string }> {
  const r = await apiClient.request<AdminUsersResponse>("/api/admin/users", { token: accessToken })
  return r.ok ? { ok: true, data: r.data } : { ok: false, error: r.error }
}

/** Superadmin: set/remove a Cognito user's tenant memberships in one atomic request (JIN-269). */
export async function saveAdminUserMemberships(
  accessToken: string | null,
  sub: string,
  body: AdminMembershipChanges
): Promise<SaveMembershipsResult> {
  const r = await apiClient.request<{ memberships: { tenant_slug: string; role: string }[] }>(
    `/api/admin/users/${enc(sub)}/memberships`,
    { token: accessToken, method: "PUT", body }
  )
  if (r.ok) return { ok: true, memberships: r.data?.memberships ?? [] }
  return { ok: false, status: r.status, error: r.error, code: r.code }
}

/** Read-only preview of deleting a Cognito user (JIN-269). */
export interface DeleteCheck {
  sub: string
  is_self: boolean
  cognito_exists: boolean
  is_superadmin: boolean
  memberships: { tenant_slug: string; role: string }[]
  owned_tenants: string[]
  violations: { tenant_slug: string; reason: "last_admin" | "owner" }[]
}

export async function fetchDeleteCheck(
  accessToken: string | null,
  sub: string
): Promise<{ ok: true; data: DeleteCheck } | { ok: false; error: string }> {
  const r = await apiClient.request<DeleteCheck>(`/api/admin/users/${enc(sub)}/delete-check`, { token: accessToken })
  return r.ok ? { ok: true, data: r.data } : { ok: false, error: r.error }
}

/** Superadmin: delete a Cognito user now (callers defer this behind the Undo window). */
export async function deleteAdminUser(
  accessToken: string | null,
  sub: string,
  flags: { allowNoAdmin?: boolean; confirmSuperadmin?: boolean } = {}
): Promise<{ ok: boolean; error?: string }> {
  const q = new URLSearchParams()
  if (flags.allowNoAdmin) q.set("allow_no_admin", "1")
  if (flags.confirmSuperadmin) q.set("confirm_superadmin", "1")
  const qs = q.toString()
  const r = await apiClient.request(`/api/admin/users/${enc(sub)}${qs ? `?${qs}` : ""}`, {
    token: accessToken,
    method: "DELETE",
  })
  return r.ok ? { ok: true } : { ok: false, error: r.error }
}

/** Superadmin: delete a tenant's site login (TUSER) now. */
export async function deleteAdminSiteLogin(
  accessToken: string | null,
  tenantSlug: string,
  username: string
): Promise<{ ok: boolean; error?: string }> {
  const r = await apiClient.request(`/api/admin/tenants/${enc(tenantSlug)}/tusers/${enc(username)}`, {
    token: accessToken,
    method: "DELETE",
  })
  return r.ok ? { ok: true } : { ok: false, error: r.error }
}

export const fetchAdminStats = (accessToken: string | null) =>
  call<AdminStats>(apiClient, "/api/admin/stats", accessToken)

/** Fetch all tenants (superadmin only). Any failure (incl. 403) → not superadmin. */
export async function fetchAllTenants(
  accessToken: string | null
): Promise<FetchAllTenantsResult> {
  const data = await call<AdminTenantsResponse>(apiClient, "/api/admin/tenants", accessToken)
  return data ? { tenants: data.tenants ?? [], isSuperadmin: true } : { tenants: [], isSuperadmin: false }
}

/** Superadmin-only edge routing table + domains health. Returns the error message on failure. */
export async function fetchEdgeKvs(
  accessToken: string | null
): Promise<{ ok: true; data: EdgeKvsResponse } | { ok: false; error: string }> {
  const r = await apiClient.request<EdgeKvsResponse>("/api/admin/edge-kvs", { token: accessToken })
  if (!r.ok) return { ok: false, error: r.error }
  return { ok: true, data: { entries: r.data?.entries ?? [], domains: r.data?.domains ?? [] } }
}

/** Create tenant (superadmin only). Body: slug (max 60 chars), name, tier. */
export const createAdminTenant = (
  accessToken: string | null,
  body: { slug: string; name: string; tier?: string }
) => call<AdminTenantDetail>(apiClient, "/api/admin/tenants", accessToken, { method: "POST", body })

export const fetchAdminTenant = (accessToken: string | null, slug: string) =>
  call<AdminTenantDetail>(apiClient, `/api/admin/tenants/${enc(slug)}`, accessToken)

/** DELETE tenant (superadmin only). Cascade-deletes all sub-resources. */
export const deleteAdminTenant = (accessToken: string | null, slug: string) =>
  succeeded(apiClient, `/api/admin/tenants/${enc(slug)}`, accessToken, { method: "DELETE" })

/** Admin settings: update tenant tier, name, module_overrides, owner_sub */
export const putAdminTenantSettings = (
  accessToken: string | null,
  tenantSlug: string,
  body: {
    tier?: string
    name?: string
    module_overrides?: Record<string, boolean>
    owner_sub?: string | null
  }
) =>
  call<AdminTenantDetail>(apiClient, `/api/admin/tenants/${enc(tenantSlug)}/settings`, accessToken, {
    method: "PUT",
    body,
  })

// -----------------------------------------------------------------------------
// Tenants for the current user
// -----------------------------------------------------------------------------

/** Self-serve tenant creation response (Task 4.1) */
export interface CreateTenantResponse {
  slug: string
  name: string
  tier: string
  owner_sub?: string
  created_at?: string
  updated_at?: string
}

export async function fetchTenants(accessToken: string | null): Promise<Tenant[]> {
  return (await call<TenantsResponse>(apiClient, "/api/tenants", accessToken))?.tenants ?? []
}

/** Create tenant (self-serve, Cognito, tier FREE) with error details. */
export async function createTenantWithError(
  accessToken: string | null,
  body: { slug: string; name?: string }
): Promise<{ ok: true; data: CreateTenantResponse } | { ok: false; error: string; status?: number }> {
  const r = await apiClient.request<CreateTenantResponse>("/api/tenants", {
    method: "POST",
    body,
    token: accessToken,
  })
  return r.ok ? { ok: true, data: r.data } : { ok: false, error: r.error, status: r.status }
}

// -----------------------------------------------------------------------------
// Tenant metadata (GET /api/tenant)
// -----------------------------------------------------------------------------

/** Resolved features from GET /api/tenant (tier + module_overrides) */
export type ResolvedFeatures = Record<string, boolean>

export interface TenantMetadata {
  tenant_slug: string
  name: string
  tier: string
  owner_sub: string | null
  module_overrides?: Record<string, boolean>
  resolved_features?: ResolvedFeatures
  /** JIN-168: what the tier grants per module key with no override (server billing rule applied). */
  tier_defaults?: Record<string, boolean>
  /** JIN-168: minimum tier per module key ("FREE" | "PRO" | "BUSINESS"), server billing rule applied. */
  required_tier?: Record<string, string>
  /** Media storage used, in bytes (same value as `usage.storage_bytes`). */
  storage_used_bytes?: number
  /** JIN-265: plan caps from the server tier config; null = unlimited. Absent on older APIs. */
  limits?: { max_sites: number | null; max_domains: number | null; storage_quota_bytes: number | null }
  /** JIN-265: server-side counts the caps are enforced on (domains = pending + active rows). */
  usage?: { sites: number; domains: number; storage_bytes: number }
  created_at?: string
  updated_at?: string
}

export const fetchTenant = (api: TenantApi, accessToken: string | null) =>
  call<TenantMetadata>(api, "/api/tenant", accessToken)

/** PATCH tenant module_overrides (admin/manager only). Task 2.22. */
export const patchTenantModuleOverrides = (
  api: TenantApi,
  accessToken: string | null,
  module_overrides: Record<string, boolean>
) => call<TenantMetadata>(api, "/api/tenant", accessToken, { method: "PATCH", body: { module_overrides } })

/** Transfer tenant owner. Requires current user to be owner. */
export async function putTransferOwner(
  api: TenantApi,
  accessToken: string | null,
  newOwnerSub: string
): Promise<boolean> {
  if (!newOwnerSub) return false
  return succeeded(api, "/api/tenant", accessToken, { method: "PUT", body: { owner_sub: newOwnerSub } })
}

// -----------------------------------------------------------------------------
// Tenant users, TUSERs, roles
// -----------------------------------------------------------------------------

export interface TenantUser {
  sub: string
  email: string
  name: string
  role: string
  created_at?: string
  updated_at?: string
  type?: string
}

export interface TenantUsersResponse {
  users: TenantUser[]
}

export const MODULE_KEYS = ["sites", "domains", "analytics", "settings", "users"] as const

export type ModulePermissions = Record<(typeof MODULE_KEYS)[number], boolean>

/** Non-Cognito tenant user (TUSER) */
export interface TenantTUser {
  username: string
  display_name: string
  role: string
  created_at?: string
  updated_at?: string
}

/** Custom role for tenant */
export interface TenantRole {
  name: string
  permissions: Record<string, boolean>
  created_at?: string
  updated_at?: string
}

export async function fetchTenantUsers(api: TenantApi, accessToken: string | null): Promise<TenantUser[]> {
  return (await call<TenantUsersResponse>(api, "/api/tenant/users", accessToken))?.users ?? []
}

export async function fetchUserPermissions(
  api: TenantApi,
  accessToken: string | null,
  userSub: string
): Promise<ModulePermissions | null> {
  const path = `/api/tenant/users/${enc(userSub)}/permissions`
  return (await call<{ permissions: ModulePermissions }>(api, path, accessToken))?.permissions ?? null
}

export async function updateUserPermissions(
  api: TenantApi,
  accessToken: string | null,
  userSub: string,
  permissions: Partial<ModulePermissions>
): Promise<ModulePermissions | null> {
  const path = `/api/tenant/users/${enc(userSub)}/permissions`
  const data = await call<{ permissions: ModulePermissions }>(api, path, accessToken, {
    method: "PUT",
    body: { permissions },
  })
  return data?.permissions ?? null
}

export async function fetchTenantTUsers(api: TenantApi, accessToken: string | null): Promise<TenantTUser[]> {
  return (await call<{ users: TenantTUser[] }>(api, "/api/tenant/tusers", accessToken))?.users ?? []
}

export async function createTenantTUser(
  api: TenantApi,
  accessToken: string | null,
  body: { username: string; password: string; display_name?: string; role: string }
): Promise<TenantTUser | null> {
  const data = await call<{ user: TenantTUser }>(api, "/api/tenant/tusers", accessToken, { method: "POST", body })
  return data?.user ?? null
}

export async function updateTenantTUser(
  api: TenantApi,
  accessToken: string | null,
  username: string,
  body: { role?: string; display_name?: string; password?: string }
): Promise<TenantTUser | null> {
  const data = await call<{ user: TenantTUser }>(api, `/api/tenant/tusers/${enc(username)}`, accessToken, {
    method: "PUT",
    body,
  })
  return data?.user ?? null
}

export const deleteTenantTUser = (api: TenantApi, accessToken: string | null, username: string) =>
  succeeded(api, `/api/tenant/tusers/${enc(username)}`, accessToken, { method: "DELETE" })

export async function fetchTenantRoles(api: TenantApi, accessToken: string | null): Promise<TenantRole[]> {
  return (await call<{ roles: TenantRole[] }>(api, "/api/tenant/roles", accessToken))?.roles ?? []
}

export async function createTenantRole(
  api: TenantApi,
  accessToken: string | null,
  body: { name: string; permissions: Record<string, boolean> }
): Promise<TenantRole | null> {
  const data = await call<{ role: TenantRole }>(api, "/api/tenant/roles", accessToken, { method: "POST", body })
  return data?.role ?? null
}

export async function updateTenantRole(
  api: TenantApi,
  accessToken: string | null,
  roleName: string,
  body: { permissions: Record<string, boolean> }
): Promise<TenantRole | null> {
  const data = await call<{ role: TenantRole }>(api, `/api/tenant/roles/${enc(roleName)}`, accessToken, {
    method: "PUT",
    body,
  })
  return data?.role ?? null
}

/** Delete custom role (admin/manager only). Fails if users are assigned. */
export const deleteTenantRole = (api: TenantApi, accessToken: string | null, roleName: string) =>
  succeeded(api, `/api/tenant/roles/${enc(roleName)}`, accessToken, { method: "DELETE" })

// -----------------------------------------------------------------------------
// Analytics (Pro+ tier)
// -----------------------------------------------------------------------------

export interface AnalyticsDataPoint {
  date: string
  count: number
}

export interface TopPage {
  path: string
  views: number
}

export interface AnalyticsResponse {
  period: string
  page_views_over_time: AnalyticsDataPoint[]
  total_page_views: number
  unique_visitors: number
  top_pages: TopPage[]
  placeholder?: boolean
}

export const fetchAnalytics = (api: TenantApi, accessToken: string | null) =>
  call<AnalyticsResponse>(api, "/api/tenant/analytics", accessToken)

// -----------------------------------------------------------------------------
// Sites
// -----------------------------------------------------------------------------

export interface SiteBranding {
  logo_s3_key?: string
  primary_color?: string
  font_family?: string
}

export interface Site {
  /** T-32a: pinned template version; update available when the template publishes a newer one */
  template_version?: number | null
  template_update_available?: boolean
  id: string
  name: string
  slug: string
  status: string
  template_id?: string
  /**
   * T-46b: read-only Python renderer the site compiles with (resolved like publish: tenant fork,
   * data-only, deprecated and above-tier templates included). Only on single-site responses;
   * absent when the site has no template. Ignored by the API if sent.
   */
  base_renderer?: string | null
  /**
   * T-52: `allowed_blocks` of the site's pinned template version (block -> true | tier), read-only,
   * single-site responses only. The page editor's block picker offers these; when the API does not
   * send it, the picker falls back to the V1 blocks.
   */
  allowed_blocks?: Record<string, true | string> | null
  /** Page editor for this site (ADR-0003 §4); absent = "richtext". */
  editor?: "blocks" | "richtext"
  branding?: SiteBranding
  /** Site style (ADR-0004 §1.2); only on single-site responses (GET/PUT/POST /api/tenant/sites/{id}). */
  style?: Record<string, unknown>
  /** T-43 sparse per-site header / footer overrides and T-48 menu; single-site responses, only when set. */
  header?: Record<string, unknown> | null
  footer?: Record<string, unknown> | null
  nav?: Record<string, unknown> | null
  /** T-56 page manager, single-site responses, only when set: stored page paths in order, and the home page. */
  page_order?: string[] | null
  home_page?: string | null
  published_at?: string | null
  published_version?: number | null
  /** JIN-193: the version a rollback serves; null once the site is published again. */
  rolled_back_to?: number | null
  created_at: string
  updated_at: string
}

export interface SitesResponse {
  sites: Site[]
}

export interface SiteResponse {
  site: Site
}

export async function fetchSites(api: TenantApi, accessToken: string | null): Promise<Site[]> {
  return (await call<SitesResponse>(api, "/api/tenant/sites", accessToken))?.sites ?? []
}

/** One site with its detail fields (style, chrome); null on any error. */
export async function fetchSite(api: TenantApi, accessToken: string | null, siteId: string): Promise<Site | null> {
  return (await call<SiteResponse>(api, `/api/tenant/sites/${enc(siteId)}`, accessToken))?.site ?? null
}

/** One site as an ApiResult, so callers can tell "not found" (404) from any other failure. */
export function fetchSiteResult(api: TenantApi, accessToken: string | null, siteId: string): Promise<ApiResult<SiteResponse>> {
  return api.request<SiteResponse>(`/api/tenant/sites/${enc(siteId)}`, { token: accessToken })
}

export async function createSite(
  api: TenantApi,
  accessToken: string | null,
  body: { name: string; slug?: string; status?: string; template_id?: string | null }
): Promise<Site | null> {
  const payload = { ...body }
  if (payload.template_id === null) delete payload.template_id
  const data = await call<SiteResponse>(api, "/api/tenant/sites", accessToken, { method: "POST", body: payload })
  return data?.site ?? null
}

export async function updateSite(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  body: {
    name?: string
    slug?: string
    status?: string
    template_id?: string | null
    branding?: SiteBranding | null
    /** Site style (ADR-0004 §1.1): replaces the whole object; null removes it. */
    style?: Record<string, string> | null
  }
): Promise<Site | null> {
  const data = await call<SiteResponse>(api, `/api/tenant/sites/${enc(siteId)}`, accessToken, {
    method: "PUT",
    body,
  })
  return data?.site ?? null
}

/** Body of a header / footer / menu save or preview (ADR-0004 §3.1, §4): an object replaces, null inherits. */
export interface SiteChromeBody {
  header?: object | null
  footer?: object | null
  nav?: object | null
}

/** PUT only the header / footer / nav keys given. The result keeps the API's `{error, path}` on a 400. */
export async function saveSiteChrome(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  body: SiteChromeBody
): Promise<ApiResult<SiteResponse>> {
  return api.request<SiteResponse>(`/api/tenant/sites/${enc(siteId)}`, { method: "PUT", body, token: accessToken })
}

/** POST .../chrome-preview: Python-rendered header and footer for unsaved settings. Nothing is stored. */
export interface ChromePreviewResponse {
  header_html: string
  footer_html: string
  nav: NavPreviewEntry[]
}

export async function fetchChromePreview(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  body: SiteChromeBody
): Promise<ApiResult<ChromePreviewResponse>> {
  return api.request<ChromePreviewResponse>(`/api/tenant/sites/${enc(siteId)}/chrome-preview`, {
    method: "POST",
    body,
    token: accessToken,
  })
}

export const deleteSite = (api: TenantApi, accessToken: string | null, siteId: string) =>
  succeeded(api, `/api/tenant/sites/${enc(siteId)}`, accessToken, { method: "DELETE" })

/** GET /api/validate-slug?slug={slug}&exclude_site_id={id} (Task 1.77). */
export interface ValidateSlugResponse {
  available: boolean
  slug: string
}

export async function validateSlug(
  api: TenantApi,
  accessToken: string | null,
  slug: string,
  excludeSiteId?: string | null
): Promise<ValidateSlugResponse | null> {
  if (!slug?.trim()) return null
  const params = new URLSearchParams({ slug: slug.trim().toLowerCase() })
  if (excludeSiteId) params.set("exclude_site_id", excludeSiteId)
  return call<ValidateSlugResponse>(api, `/api/validate-slug?${params}`, accessToken)
}

/** Site preview (Task 1.79). GET /api/tenant/sites/{id}/preview?template={slug} */
export interface SitePreviewData {
  id: string
  name: string
  slug: string
  status: string
  template_slug?: string
  template_name?: string
  components?: {
    pages?: string[]
    sections?: Record<string, string[]>
    defaults?: Record<string, string>
  }
}

export async function fetchSitePreview(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  templateSlug?: string | null
): Promise<SitePreviewData | null> {
  const qs = templateSlug ? `?${new URLSearchParams({ template: templateSlug })}` : ""
  const path = `/api/tenant/sites/${enc(siteId)}/preview${qs}`
  return (await call<{ preview: SitePreviewData }>(api, path, accessToken))?.preview ?? null
}

/** Draft preview token response (Task 1.117). */
export interface DraftTokenResponse {
  token: string
  preview_url: string
  expires_in: number
}

/** Draft preview token; call fetchDraftPublish first so the preview is current. */
export const fetchDraftToken = (api: TenantApi, accessToken: string | null, siteId: string) =>
  call<DraftTokenResponse>(api, `/api/tenant/sites/${enc(siteId)}/draft-token`, accessToken)

/** Render current content to the draft/ prefix. */
export async function fetchDraftPublish(
  api: TenantApi,
  accessToken: string | null,
  siteId: string
): Promise<{ files_count: number } | null> {
  const path = `/api/tenant/sites/${enc(siteId)}/draft-publish`
  const data = await call<{ draft: { files_count: number } }>(api, path, accessToken, { method: "POST" })
  return data?.draft ?? null
}

/** Publish site (Task 1.96). Admin/manager only. Throws with the backend error message. */
export async function publishSite(
  api: TenantApi,
  accessToken: string | null,
  siteId: string
): Promise<{ version: number; published_at: string; files_count: number; is_default: boolean } | null> {
  const data = await callOrThrow<{
    publish: { version: number; published_at: string; files_count: number; is_default: boolean }
  }>(api, `/api/tenant/sites/${enc(siteId)}/publish`, accessToken, { method: "POST" })
  return data?.publish ?? null
}

/** Roll the live site back to published v{N} (Task 1.96b). Admin/manager only. Throws with the backend error. */
export async function rollbackSite(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  version: number
): Promise<{ version: number; rolled_back_at: string }> {
  const path = `/api/tenant/sites/${enc(siteId)}/rollback?${new URLSearchParams({ version: String(version) })}`
  const data = await callOrThrow<{ rollback: { version: number; rolled_back_at: string } }>(api, path, accessToken, {
    method: "POST",
  })
  return data.rollback
}

// -----------------------------------------------------------------------------
// Custom domains — Cloudflare for SaaS (Pro+ tier)
// -----------------------------------------------------------------------------

/** DNS record the tenant must add for Cloudflare hostname ownership / SSL validation. */
export interface DomainValidationRecord {
  type: "TXT"
  name: string
  value: string
  purpose: "ownership" | "ssl"
}

export type DomainStatus = "PENDING_VALIDATION" | "ACTIVE"

export interface Domain {
  domain: string
  site_id: string
  status: DomainStatus
  /** Always "proxy.echonin9.com" */
  cname_target?: string
  cf_hostname_id?: string
  cf_status?: string
  ssl_status?: string
  validation_records?: DomainValidationRecord[]
  verification_errors?: string[]
  /** www.<domain>, when the domain was added with www or had it added later (JIN-272); absent on
   * apex-only domains, which use one Cloudflare hostname */
  www_domain?: string
  www_status?: DomainStatus
  /** Always "proxy.echonin9.com" (kept by the backend for compatibility) */
  verification_cname_target?: string
  created_at?: string
  updated_at?: string
}

/** Still provisioning: apex not active yet, or its www twin isn't. */
export const isDomainPending = (d: Domain) =>
  d.status?.toUpperCase() === "PENDING_VALIDATION" || (!!d.www_domain && d.www_status !== "ACTIVE")

export interface DomainsResponse {
  domains: Domain[]
}

export interface ActivateDomainResponse {
  domain: Domain
  validation_records: DomainValidationRecord[]
  message: string
}

export async function fetchDomains(api: TenantApi, accessToken: string | null): Promise<Domain[]> {
  return (await call<DomainsResponse>(api, "/api/tenant/domains", accessToken))?.domains ?? []
}

export interface CreateDomainBody {
  domain: string
  site_id: string
  /** Also serve www.<domain> (a second Cloudflare hostname). The API treats a missing field as true,
   * so the SPA always sends it (JIN-272). A `www.` domain forces it on server-side. */
  include_www: boolean
}

/** Add a custom domain (201 {domain, message}). Throws with the backend `error` on failure. */
export async function createDomain(
  api: TenantApi,
  accessToken: string | null,
  body: CreateDomainBody
): Promise<Domain> {
  const data = await callOrThrow<{ domain: Domain; message?: string }>(api, "/api/tenant/domains", accessToken, {
    method: "POST",
    body,
  })
  return data.domain
}

export const deleteDomain = (api: TenantApi, accessToken: string | null, domain: string) =>
  succeeded(api, `/api/tenant/domains/${enc(domain)}`, accessToken, { method: "DELETE" })

/** Re-check Cloudflare hostname status. Throws with the backend `error` on failure. */
export const activateDomain = (api: TenantApi, accessToken: string | null, domain: string) =>
  callOrThrow<ActivateDomainResponse>(api, `/api/tenant/domains/${enc(domain)}/activate`, accessToken, {
    method: "POST",
  })

/** Add www.<domain> to a domain set up without it (JIN-272). Throws with the backend `error` on failure. */
export const enableDomainWww = (api: TenantApi, accessToken: string | null, domain: string) =>
  callOrThrow<{ domain: Domain; message: string }>(api, `/api/tenant/domains/${enc(domain)}/www`, accessToken, {
    method: "POST",
  })

// -----------------------------------------------------------------------------
// Billing (Stripe Checkout + Customer Portal) — Task 3.1
// -----------------------------------------------------------------------------

export interface BillingCheckoutResponse {
  url: string
  session_id: string
}

export interface BillingPortalResponse {
  url: string
}

export type BillingCheckoutResult =
  | { ok: true; url: string; session_id: string }
  | { ok: false; error: string }

export async function createBillingCheckout(
  api: TenantApi,
  accessToken: string | null,
  body: { tier: "pro" | "business"; success_url: string; cancel_url: string }
): Promise<BillingCheckoutResult> {
  const r = await api.request<BillingCheckoutResponse>("/api/tenant/billing/checkout", {
    method: "POST",
    body,
    token: accessToken,
  })
  if (r.ok && r.data?.url) return { ok: true, url: r.data.url, session_id: r.data.session_id }
  return { ok: false, error: r.ok ? "Failed to start checkout." : r.error }
}

export type BillingPortalResult =
  | { ok: true; url: string }
  | { ok: false; error: string }

export async function createBillingPortal(
  api: TenantApi,
  accessToken: string | null,
  body: { return_url: string }
): Promise<BillingPortalResult> {
  const r = await api.request<BillingPortalResponse>("/api/tenant/billing/portal", {
    method: "POST",
    body,
    token: accessToken,
  })
  if (r.ok && r.data?.url) return { ok: true, url: r.data.url }
  return { ok: false, error: r.ok ? "Failed to open billing portal." : r.error }
}

// -----------------------------------------------------------------------------
// Templates
// -----------------------------------------------------------------------------

export interface Template {
  slug: string
  name: string
  description: string
  tier_required: string
  components: Record<string, unknown>
  created_at?: string
  updated_at?: string
  /** T-32a: Python renderer supplying chrome + CSS (data-only templates reuse one) */
  base_renderer?: string
  published_version?: number | null
}

export interface TemplatesResponse {
  templates: Template[]
}

export async function fetchTemplates(api: TenantApi, accessToken: string | null): Promise<Template[]> {
  return (await call<TemplatesResponse>(api, "/api/templates", accessToken))?.templates ?? []
}

export interface AdminTemplate {
  slug: string
  name: string
  description: string
  tier_required: string
  base_renderer?: string | null
  latest_version: number
  published_version?: number | null
  deprecated: boolean
  components?: Record<string, unknown>
  created_at?: string
  updated_at?: string
  /** GET /api/admin/templates/{slug} only. */
  versions?: { version: number; created_at?: string; published: boolean }[]
}

export interface TemplateHeader {
  show_logo?: boolean
  nav_style?: string
}
export interface TemplateFooter {
  text?: string
  links?: { label: string; link: BlockLink | null }[]
}

/** Versioned template data (immutable once created). */
export interface TemplateVersionData {
  tokens: Record<string, string>
  allowed_blocks: Record<string, true | string>
  page_presets: Record<string, BlockDoc>
  header: TemplateHeader
  footer: TemplateFooter
}
export interface TemplateVersion extends TemplateVersionData {
  version: number
  schema?: number
  created_at?: string
}

export interface AdminTemplatesResponse {
  templates: AdminTemplate[]
}

const adminTemplatePath = (slug: string, rest = "") => `/api/admin/templates/${enc(slug)}${rest}`

export const fetchAdminTemplates = () => apiClient.request<AdminTemplatesResponse>("/api/admin/templates")

export const fetchAdminTemplate = (slug: string) => apiClient.request<AdminTemplate>(adminTemplatePath(slug))

export const createAdminTemplate = (body: {
  slug: string
  name: string
  description?: string
  tier_required?: string
  base_renderer?: string
}) => apiClient.request<AdminTemplate>("/api/admin/templates", { method: "POST", body })

export const updateAdminTemplate = (
  slug: string,
  body: { name?: string; description?: string; tier_required?: string; base_renderer?: string; deprecated?: boolean }
) => apiClient.request<AdminTemplate>(adminTemplatePath(slug), { method: "PUT", body })

/** 409 {error, sites} while any site uses the template. */
export const deleteAdminTemplate = (slug: string) =>
  apiClient.request<void>(adminTemplatePath(slug), { method: "DELETE" })

export const fetchTemplateVersion = (slug: string, version: number) =>
  apiClient.request<TemplateVersion>(adminTemplatePath(slug, `/versions/${version}`))

/** New immutable version V{latest+1}; omitted fields are copied from the latest. 400 {error, path}. */
export const createTemplateVersion = (slug: string, body: Partial<TemplateVersionData>) =>
  apiClient.request<TemplateVersion>(adminTemplatePath(slug, "/versions"), { method: "POST", body })

export const publishTemplateVersion = (slug: string, version: number) =>
  apiClient.request<AdminTemplate>(adminTemplatePath(slug, "/publish"), { method: "POST", body: { version } })

export const previewTemplate = (slug: string, body: { version?: number; preset?: string }) =>
  apiClient.request<{ html: string; version: number | null; preset: string }>(adminTemplatePath(slug, "/preview"), {
    method: "POST",
    body,
  })

export const upgradeTemplateSites = (slug: string, version: number) =>
  apiClient.request<{ version: number; updated: number; sites: { tenant_slug: string; site_id: string }[] }>(
    adminTemplatePath(slug, "/upgrade-sites"),
    { method: "POST", body: { version } }
  )

// -----------------------------------------------------------------------------
// Content API (pages, posts, events, media) — Task 1.95
// -----------------------------------------------------------------------------

export interface ContentPost {
  id: string
  slug: string
  title: string
  body: string
  status: string
  published_at?: string | null
  created_at: string
  updated_at: string
}

export interface ContentEvent {
  id: string
  title: string
  event_date: string
  venue: string
  location: string
  status: string
  published_at?: string | null
  created_at: string
  updated_at: string
}

export interface ContentMedia {
  id: string
  s3_key: string
  caption: string
  sort_order?: number | null
  /** JIN-550: false leaves the item out of /gallery/ and Gallery `source: all` (default true). */
  in_gallery?: boolean
  status: string
  published_at?: string | null
  created_at: string
  updated_at: string
}

export interface ContentPage {
  path: string
  title: string
  body: string
  /** Block document (ADR-0003 §1); only on single-page GET/POST/PUT responses. */
  doc?: BlockDoc
  status: string
  /** T-56 per-page SEO, only when set. */
  seo?: PageSeo
  /** T-56: a demoted `_home`'s URL path, only when set. */
  public_path?: string
  published_at?: string | null
  created_at: string
  updated_at: string
}

const contentPath = (siteId: string, rest: string) => `/api/tenant/sites/${enc(siteId)}/${rest}`

// --- Pages ---

export async function fetchContentPages(api: TenantApi, accessToken: string | null, siteId: string): Promise<ContentPage[]> {
  return (await call<{ pages: ContentPage[] }>(api, contentPath(siteId, "pages"), accessToken))?.pages ?? []
}

export async function createContentPage(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  body: { path: string; title: string; body?: string; status?: string }
): Promise<ContentPage | null> {
  const data = await call<{ page: ContentPage }>(api, contentPath(siteId, "pages"), accessToken, { method: "POST", body })
  return data?.page ?? null
}

export async function updateContentPage(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  pagePath: string,
  body: { title?: string; body?: string; status?: string }
): Promise<ContentPage | null> {
  const path = contentPath(siteId, `pages/${enc(pagePath)}`)
  return (await call<{ page: ContentPage }>(api, path, accessToken, { method: "PUT", body }))?.page ?? null
}

/** GET one page (includes `doc`). */
export const fetchContentPage = (api: TenantApi, siteId: string, pagePath: string) =>
  api.request<{ page: ContentPage }>(contentPath(siteId, `pages/${enc(pagePath)}`))

/**
 * Save a block page: PUT an existing page or POST a new one. 400s carry the doc `path`.
 * `ifUpdatedAt` (T-55) is the page's `updated_at` as this editor last saw it: the API refuses
 * the PUT with 409 `code: "conflict"` when someone else saved in between.
 */
export const saveContentPageDoc = (
  api: TenantApi,
  siteId: string,
  pagePath: string,
  body: { title?: string; status?: string; doc: BlockDoc },
  isNew: boolean,
  ifUpdatedAt?: string | null
) =>
  isNew
    ? api.request<{ page: ContentPage }>(contentPath(siteId, "pages"), {
        method: "POST",
        body: { path: pagePath, ...body },
      })
    : api.request<{ page: ContentPage }>(contentPath(siteId, `pages/${enc(pagePath)}`), {
        method: "PUT",
        body: ifUpdatedAt ? { ...body, if_updated_at: ifUpdatedAt } : body,
      })

/** True for the API's "someone else saved this page first" refusal (T-55). */
export const isSaveConflict = (r: { ok: boolean; status: number; code?: string }) =>
  !r.ok && r.status === 409 && r.code === "conflict"

/** Switch a site between the block and rich-text page editors. */
export const setSiteEditor = (api: TenantApi, siteId: string, editor: "blocks" | "richtext") =>
  api.request<SiteResponse>(`/api/tenant/sites/${enc(siteId)}`, { method: "PATCH", body: { editor } })

/** T-56: PUT the page order and/or home page (site PUT; an omitted key is left alone, null removes it). */
export const saveSitePages = (
  api: TenantApi,
  siteId: string,
  body: { page_order?: string[] | null; home_page?: string | null }
) => api.request<SiteResponse>(`/api/tenant/sites/${enc(siteId)}`, { method: "PUT", body })

/** T-56: PUT a page's `seo` only (an object replaces it, null removes it). 400s carry `path`. */
export const savePageSeo = (api: TenantApi, siteId: string, pagePath: string, seo: PageSeo | null) =>
  api.request<{ page: ContentPage }>(contentPath(siteId, `pages/${enc(pagePath)}`), { method: "PUT", body: { seo } })

export const deleteContentPage = (api: TenantApi, accessToken: string | null, siteId: string, pagePath: string) =>
  succeeded(api, contentPath(siteId, `pages/${enc(pagePath)}`), accessToken, { method: "DELETE" })

// --- Posts ---

export async function fetchContentPosts(api: TenantApi, accessToken: string | null, siteId: string): Promise<ContentPost[]> {
  return (await call<{ posts: ContentPost[] }>(api, contentPath(siteId, "posts"), accessToken))?.posts ?? []
}

export async function createContentPost(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  body: { slug?: string; title?: string; body?: string; status?: string }
): Promise<ContentPost | null> {
  const data = await call<{ post: ContentPost }>(api, contentPath(siteId, "posts"), accessToken, { method: "POST", body })
  return data?.post ?? null
}

export async function updateContentPost(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  postId: string,
  body: { slug?: string; title?: string; body?: string; status?: string }
): Promise<ContentPost | null> {
  const path = contentPath(siteId, `posts/${enc(postId)}`)
  return (await call<{ post: ContentPost }>(api, path, accessToken, { method: "PUT", body }))?.post ?? null
}

export const deleteContentPost = (api: TenantApi, accessToken: string | null, siteId: string, postId: string) =>
  succeeded(api, contentPath(siteId, `posts/${enc(postId)}`), accessToken, { method: "DELETE" })

// --- Events ---

export async function fetchContentEvents(api: TenantApi, accessToken: string | null, siteId: string): Promise<ContentEvent[]> {
  return (await call<{ events: ContentEvent[] }>(api, contentPath(siteId, "events"), accessToken))?.events ?? []
}

export async function createContentEvent(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  body: { title?: string; event_date?: string; venue?: string; location?: string; status?: string }
): Promise<ContentEvent | null> {
  const data = await call<{ event: ContentEvent }>(api, contentPath(siteId, "events"), accessToken, { method: "POST", body })
  return data?.event ?? null
}

export async function updateContentEvent(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  eventId: string,
  body: { title?: string; event_date?: string; venue?: string; location?: string; status?: string }
): Promise<ContentEvent | null> {
  const path = contentPath(siteId, `events/${enc(eventId)}`)
  return (await call<{ event: ContentEvent }>(api, path, accessToken, { method: "PUT", body }))?.event ?? null
}

export const deleteContentEvent = (api: TenantApi, accessToken: string | null, siteId: string, eventId: string) =>
  succeeded(api, contentPath(siteId, `events/${enc(eventId)}`), accessToken, { method: "DELETE" })

// --- Media ---

export async function fetchContentMedia(api: TenantApi, accessToken: string | null, siteId: string): Promise<ContentMedia[]> {
  return (await call<{ media: ContentMedia[] }>(api, contentPath(siteId, "media"), accessToken))?.media ?? []
}

export async function createContentMedia(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  body: { s3_key: string; caption?: string; sort_order?: number; status?: string }
): Promise<ContentMedia | null> {
  const data = await call<{ media: ContentMedia }>(api, contentPath(siteId, "media"), accessToken, { method: "POST", body })
  return data?.media ?? null
}

export async function updateContentMedia(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  mediaId: string,
  body: { caption?: string; sort_order?: number; status?: string; in_gallery?: boolean }
): Promise<ContentMedia | null> {
  const path = contentPath(siteId, `media/${enc(mediaId)}`)
  return (await call<{ media: ContentMedia }>(api, path, accessToken, { method: "PUT", body }))?.media ?? null
}

export const deleteContentMedia = (api: TenantApi, accessToken: string | null, siteId: string, mediaId: string) =>
  succeeded(api, contentPath(siteId, `media/${enc(mediaId)}`), accessToken, { method: "DELETE" })

/** Presigned POST for uploads (Task 1.89). Body: content_length, filename. */
export interface UploadUrlResponse {
  url: string
  method: string
  fields: Record<string, string>
  key: string
}

/** Presigned URL for media display. GET /api/tenant/sites/{id}/media/{id}/url */
export async function fetchMediaPresignedUrl(
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  mediaId: string
): Promise<string | null> {
  const path = contentPath(siteId, `media/${enc(mediaId)}/url`)
  return (await call<{ url: string }>(api, path, accessToken))?.url ?? null
}

export const fetchUploadUrl = (
  api: TenantApi,
  accessToken: string | null,
  siteId: string,
  body: { content_length: number; filename: string }
) => call<UploadUrlResponse>(api, contentPath(siteId, "upload-url"), accessToken, { method: "POST", body })
