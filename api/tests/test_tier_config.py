"""JIN-168: billing-off grant of custom_domains + media_gallery, tier defaults, domain cap."""

import pytest

import billing_handler
import tier_config as tc

TIERS = ("FREE", "PRO", "BUSINESS", "VIP")


@pytest.mark.parametrize("value, enabled", [
    (None, False), ("", False), ("false", False), ("0", False), ("no", False), ("on", False),
    ("true", True), ("TRUE", True), ("True", True), ("1", True), ("yes", True), ("YES", True),
])
def test_billing_enabled_rule_matches_billing_handler(monkeypatch, value, enabled):
    if value is not None:
        monkeypatch.setenv("BILLING_ENABLED", value)
    assert tc.billing_enabled() is enabled
    assert billing_handler.is_billing_enabled() is enabled


@pytest.mark.parametrize("tier", TIERS)
def test_billing_off_grants_domains_and_gallery_to_every_tier(tier):
    assert tc.tier_has_feature(tier, "custom_domains") is True
    assert tc.tier_has_module(tier, "media_gallery") is True


@pytest.mark.parametrize("tier, pro_plus", [("FREE", False), ("PRO", True), ("BUSINESS", True), ("VIP", True)])
def test_billing_on_keeps_tier_rules(billing_on, tier, pro_plus):
    assert tc.tier_has_feature(tier, "custom_domains") is pro_plus
    assert tc.tier_has_module(tier, "media_gallery") is pro_plus


@pytest.mark.parametrize("billing", [None, "true"])
@pytest.mark.parametrize("tier, pro_plus", [("FREE", False), ("PRO", True), ("BUSINESS", True), ("VIP", True)])
def test_advanced_analytics_stays_pro_plus(monkeypatch, billing, tier, pro_plus):
    if billing:
        monkeypatch.setenv("BILLING_ENABLED", billing)
    assert tc.tier_has_feature(tier, "advanced_analytics") is pro_plus
    assert tc.required_tier("advanced_analytics") == "PRO"


@pytest.mark.parametrize("billing", [None, "true"])
def test_free_content_modules_and_unknown_keys_unchanged(monkeypatch, billing):
    if billing:
        monkeypatch.setenv("BILLING_ENABLED", billing)
    for key in ("updates_blog", "events_shows", "branding"):
        assert tc.tier_has_module("FREE", key) is True
    assert tc.tier_has_feature("FREE", "media_gallery") is False  # not a feature key
    assert tc.tier_has_module("PRO", "custom_domains") is False  # not a module key
    assert tc.tier_has_feature("VIP", "nope") is False


def test_required_tiers_and_defaults_billing_off():
    assert tc.required_tiers() == {
        "custom_domains": "FREE", "advanced_analytics": "PRO", "updates_blog": "FREE",
        "events_shows": "FREE", "media_gallery": "FREE", "branding": "FREE",
    }
    assert tc.tier_defaults("FREE") == {
        "custom_domains": True, "advanced_analytics": False, "updates_blog": True,
        "events_shows": True, "media_gallery": True, "branding": True,
    }
    assert tc.module_tier_required("media_gallery") == "FREE"


def test_required_tiers_and_defaults_billing_on(billing_on):
    assert tc.required_tiers()["custom_domains"] == "PRO"
    assert tc.required_tiers()["media_gallery"] == "PRO"
    assert tc.tier_defaults("FREE")["custom_domains"] is False
    assert tc.tier_defaults("FREE")["media_gallery"] is False
    assert all(tc.tier_defaults("VIP").values())
    assert tc.module_tier_required("media_gallery") == "PRO"


def test_free_quotas_unchanged():
    mb = 1024 * 1024
    assert tc.max_sites("FREE") == 3
    assert tc.storage_quota_bytes("FREE") == 100 * mb
    assert tc.upload_limit_bytes("FREE") == 10 * mb


def test_max_domains():
    assert tc.MAX_DOMAINS == {"FREE": 3, "PRO": 10, "BUSINESS": 50, "VIP": None}
    assert tc.max_domains("free") == 3
    assert tc.max_domains("VIP") is None
    assert tc.max_domains("") == 3
    assert tc.max_domains("bogus") == 3
