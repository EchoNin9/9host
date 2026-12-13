"""
Tier configuration for 9host (Task 1.82).

Centralizes tier definitions for extensibility. VIP = Business features, no payment.
Only superadmin assigns VIP. VIP excluded from billing/Stripe.

Billing-off grant (JIN-168): while billing is off (``BILLING_ENABLED`` not ``true``/``1``/``yes``),
every tier, FREE included, gets ``custom_domains`` and ``media_gallery`` by default
(``BILLING_OFF_GRANTS``). With billing on, the tier table below applies unchanged.
``advanced_analytics`` and the FREE quotas are not part of the grant. A tenant's
``module_overrides`` still win over the tier default (an explicit ``false`` keeps the module off).
A superadmin ``false`` override is not a durable kill switch: the tenant can switch a module back
on whenever the tier default grants it. For abuse, remove the tenant's domains instead.
"""

import os

# All valid tiers
VALID_TIERS = ("FREE", "PRO", "BUSINESS", "VIP")

# Tiers that can be purchased via Stripe (VIP excluded)
PAYABLE_TIERS = ("PRO", "BUSINESS")

# Feature rank: FREE=0, PRO=1, BUSINESS=2, VIP=2 (same as Business)
TIER_FEATURE_RANK = {
    "FREE": 0,
    "PRO": 1,
    "BUSINESS": 2,
    "VIP": 2,
}


def tier_rank(tier: str) -> int:
    """Tier rank for comparison. FREE=0, PRO=1, BUSINESS=2, VIP=2."""
    t = (tier or "FREE").upper()
    return TIER_FEATURE_RANK.get(t, 0)


# Feature keys aligned with frontend feature-flags.ts
FEATURE_KEYS = ("custom_domains", "advanced_analytics")

# Content module keys (Task 1.94): updates/blog, events_shows, media_gallery, branding
CONTENT_MODULE_KEYS = ("updates_blog", "events_shows", "media_gallery", "branding")

# All module keys (features + content modules) for resolved_features
ALL_MODULE_KEYS = FEATURE_KEYS + CONTENT_MODULE_KEYS

# Minimum tier for features while billing is on (Pro+).
FEATURE_TIER = {
    "custom_domains": "PRO",
    "advanced_analytics": "PRO",
}

# Minimum tier for content modules while billing is on. FREE=0, PRO=1, BUSINESS=2
CONTENT_MODULE_TIER = {
    "updates_blog": "FREE",
    "events_shows": "FREE",
    "media_gallery": "PRO",
    "branding": "FREE",
}

# JIN-168: keys every tier gets by default while billing is off.
BILLING_OFF_GRANTS = frozenset({"custom_domains", "media_gallery"})


def billing_enabled() -> bool:
    """True when ``BILLING_ENABLED`` is ``true``/``1``/``yes`` (case-insensitive).

    Single source for the billing switch: ``billing_handler.is_billing_enabled`` delegates here.
    Read on every call so tests and scripts see the current environment.
    """
    return os.environ.get("BILLING_ENABLED", "").lower() in ("true", "1", "yes")


def billing_state_line() -> str:
    """One line for ops scripts that resolve features off-Lambda (JIN-168): the billing state they
    resolved from the operator's shell, which decides whether FREE sites keep their gallery."""
    if billing_enabled():
        return "BILLING_ENABLED: on (tier rules apply; FREE gets no custom_domains / media_gallery)"
    return "BILLING_ENABLED: off (custom_domains + media_gallery granted to every tier)"


def required_tier(key: str) -> str:
    """Minimum tier that grants ``key`` by default (FREE, PRO or BUSINESS), billing rule applied."""
    if key in BILLING_OFF_GRANTS and not billing_enabled():
        return "FREE"
    if key in FEATURE_TIER:
        return FEATURE_TIER[key]
    return CONTENT_MODULE_TIER.get(key, "FREE")


def tier_has_feature(tier: str, feature: str) -> bool:
    """Check if tier grants feature by default: Pro+ with billing on; ``custom_domains`` for
    every tier while billing is off (JIN-168)."""
    if feature not in FEATURE_KEYS:
        return False
    return tier_rank(tier) >= tier_rank(required_tier(feature))


def module_tier_required(module_key: str) -> str:
    """Minimum tier for content module (billing rule applied). Returns FREE, PRO, or BUSINESS."""
    return required_tier(module_key)


def tier_has_module(tier: str, module_key: str) -> bool:
    """Check if tier grants content module by default (``media_gallery`` for every tier while
    billing is off, JIN-168)."""
    if module_key not in CONTENT_MODULE_KEYS:
        return False
    return tier_rank(tier) >= tier_rank(required_tier(module_key))


def tier_default(tier: str, key: str) -> bool:
    """What ``tier`` grants for any module key (feature or content module), ignoring overrides."""
    return tier_has_feature(tier, key) if key in FEATURE_KEYS else tier_has_module(tier, key)


def tier_defaults(tier: str) -> dict[str, bool]:
    """``{key: bool}`` for every key in ALL_MODULE_KEYS: the tier default, billing rule applied."""
    return {k: tier_default(tier, k) for k in ALL_MODULE_KEYS}


def required_tiers() -> dict[str, str]:
    """``{key: "FREE"|"PRO"|"BUSINESS"}`` for every key in ALL_MODULE_KEYS, billing rule applied."""
    return {k: required_tier(k) for k in ALL_MODULE_KEYS}


def is_valid_tier(tier: str) -> bool:
    """Check if tier is valid."""
    return (tier or "").upper() in VALID_TIERS


def is_payable_tier(tier: str) -> bool:
    """Check if tier can be purchased via Stripe (VIP is not payable)."""
    return (tier or "").upper() in PAYABLE_TIERS


def tiers_with_pro_features() -> tuple[str, ...]:
    """Tiers that have Pro+ features with billing on (custom domains, advanced analytics)."""
    return ("PRO", "BUSINESS", "VIP")


# Per-tier upload limits (bytes) — Task 1.88. MVP: 10 MB per file for all tiers.
UPLOAD_LIMIT_BYTES = {
    "FREE": 10 * 1024 * 1024,      # 10 MB
    "PRO": 10 * 1024 * 1024,       # 10 MB
    "BUSINESS": 10 * 1024 * 1024,  # 10 MB
    "VIP": 10 * 1024 * 1024,       # 10 MB
}


def upload_limit_bytes(tier: str) -> int:
    """Max bytes per single upload for tier. Used for pre-signed POST content-length-range."""
    t = (tier or "FREE").upper()
    return UPLOAD_LIMIT_BYTES.get(t, 10 * 1024 * 1024)


# SEC-09: cumulative media storage per tenant, reserved when an upload URL is issued.
_MB = 1024 * 1024
STORAGE_QUOTA_BYTES = {"FREE": 100 * _MB, "PRO": 1024 * _MB, "BUSINESS": 5 * 1024 * _MB, "VIP": 20 * 1024 * _MB}


def storage_quota_bytes(tier: str) -> int:
    return STORAGE_QUOTA_BYTES.get((tier or "FREE").upper(), STORAGE_QUOTA_BYTES["FREE"])


# SEC-11: sites per tenant by tier (None = unlimited).
MAX_SITES = {"FREE": 3, "PRO": 10, "BUSINESS": 50, "VIP": None}


def max_sites(tier: str) -> int | None:
    return MAX_SITES.get((tier or "FREE").upper(), MAX_SITES["FREE"])


# JIN-168: custom domains per tenant by tier (None = unlimited). Counts pending and active
# rows. Applies whether billing is on or off.
MAX_DOMAINS = {"FREE": 3, "PRO": 10, "BUSINESS": 50, "VIP": None}


def max_domains(tier: str) -> int | None:
    return MAX_DOMAINS.get((tier or "FREE").upper(), MAX_DOMAINS["FREE"])
