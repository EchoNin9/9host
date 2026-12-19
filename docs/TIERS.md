# 9host Feature Tiers

| Tier | Custom Domains | Gallery page | Advanced Analytics | Max custom domains | Payment | Assignable by |
|------|----------------|--------------|--------------------|--------------------|---------|---------------|
| Free | ✅ billing off / ❌ billing on | ✅ billing off / ❌ billing on | ❌ | 3 | — | superadmin |
| Pro | ✅ | ✅ | ✅ | 10 | Stripe | superadmin, checkout |
| Business | ✅ | ✅ | ✅ (+ more) | 50 | Stripe | superadmin, checkout |
| VIP | ✅ | ✅ | ✅ (+ more) | unlimited | — | superadmin only |

## Billing-off grant (JIN-168)

Owner decision, 13 Dec 2026: while billing is off, every account, FREE included, gets custom domains and the gallery page.

- **Billing off** means the API's `BILLING_ENABLED` is not `true`/`1`/`yes` (case-insensitive); prod sets none. One rule, `tier_config.billing_enabled()`, used by both the tier logic and `billing_handler.is_billing_enabled`.
- While billing is off, `tier_has_feature(tier, "custom_domains")` and `tier_has_module(tier, "media_gallery")` are true for every tier (`BILLING_OFF_GRANTS`). With billing on, the table above applies unchanged (Pro+).
- Not granted: `advanced_analytics` stays Pro+. FREE quotas are unchanged (3 sites, 100 MB media, 10 MB per file).
- `module_overrides` still win over the tier default, so an explicit `false` keeps a module off. A superadmin `false` override is not a durable kill switch: the tenant can switch the module back on (`PATCH /api/tenant`) whenever the tier default grants it. For custom-domain abuse, remove the tenant's domains instead.
- **Domain cap** (billing on or off): `MAX_DOMAINS` = FREE 3, PRO 10, BUSINESS 50, VIP unlimited, counting the tenant's pending and active domain rows.
- The API tells the frontend what the tier grants: `GET`/`PATCH /api/tenant` return `tier_defaults` and `required_tier` (see `docs/API.md`). The frontend does not mirror the billing rule; `VITE_ENABLE_BILLING` only controls billing UI.
- **Terms first:** switching billing on (`BILLING_ENABLED`) requires an owner-approved update to the Terms of Service (`landing/terms.html`) published first. The current Terms describe a free service only and promise that paid-plan terms come before any charge (JIN-167). The Privacy Policy also states that no payment information is collected, so it needs the same update.
- Rollback is a revert of the change on `develop`, never `BILLING_ENABLED=true` (that also opens the Stripe checkout and portal endpoints).
- Deferred to billing launch: FREE tenants that hold custom domains and a gallery when billing is switched on keep serving their domains (KVS mappings stay), but the domains API returns 403 to them, so they cannot even delete one.

## VIP Tier

VIP = Business features, no payment. Friends & family use case.

- **Features:** Same as Business (custom domains, advanced analytics, etc.)
- **Assignment:** Only superadmin can assign VIP via create tenant or administer tenant
- **Billing:** VIP excluded from Stripe. Never show checkout/portal for VIP tenants
- **Visibility:** Non-VIP users do not see VIP tier exists (frontend hides it outside superadmin)

## Extensibility

Backend uses `api/tier_config.py`:

- `VALID_TIERS` — all valid tier values
- `TIER_FEATURE_RANK` — rank for tier comparison (higher = more features)
- `PAYABLE_TIERS` — tiers that can be purchased via Stripe (excludes VIP)
- `tier_rank(tier)` — numeric rank for comparison
- `tier_has_feature(tier, feature)` / `tier_has_module(tier, key)` — check if tier grants a feature / content module (billing rule applied)
- `billing_enabled()` — the `BILLING_ENABLED` rule; `BILLING_OFF_GRANTS` — keys every tier gets while billing is off
- `required_tier(key)` / `required_tiers()` and `tier_defaults(tier)` — what `GET /api/tenant` returns as `required_tier` / `tier_defaults`
- `MAX_SITES` / `max_sites(tier)`, `MAX_DOMAINS` / `max_domains(tier)`, `STORAGE_QUOTA_BYTES` / `storage_quota_bytes(tier)` — per-tenant caps (FREE 3 / 3 / 100 MB, PRO 10 / 10 / 1 GB, BUSINESS 50 / 50 / 5 GB, VIP unlimited / unlimited / 20 GB). `GET /api/tenant` returns them as `limits`, next to the server-side `usage` counts (JIN-265), which the Overview "Plan usage" card shows. The frontend never hard-codes the caps.
- `is_valid_tier(tier)` — validation
- `is_payable_tier(tier)` — whether tier is Stripe-purchasable
