"""T-59: a tenant can't read or write another tenant's style, nav, header/footer, page order, home
page or per-page SEO by changing IDs or the ``X-Tenant-Slug`` header.

Through the real Lambda handler (moto-backed table). ``acme`` owns the site; ``globex`` is a second
tenant whose admin ``g-1`` tries every new settings surface two ways: with its own tenant header and
acme's site id (resolves under TENANT#globex, so 404), and with acme's tenant header (not a member, 403).
"""

import pytest

from tenant_store import DynamoDBTenantStore
from tests.test_handlers_integration import api, call, cognito, create_site, owner, rsa_key  # noqa: F401

SETTINGS = {
    "style": {"primary": "#ff0000", "button": "outline"},
    "nav": {"auto_add": False, "items": [{"label": "pwn", "link": {"kind": "external", "path": "",
                                                                  "url": "https://evil.example", "new_tab": False}}]},
    "header": {"layout": "minimal"},
    "footer": {"text": "pwned"},
    "page_order": ["about"],
    "home_page": "about",
}


@pytest.fixture
def acme_site(api):
    site_id = create_site(api)
    code, body = call("POST", f"/api/tenant/sites/{site_id}/pages", owner(api), body={"path": "about", "title": "About"})
    assert code == 201, body
    DynamoDBTenantStore(api.table).put_member("globex", {"sub": "g-1", "role": "admin"})
    api.table.put_item(Item={"pk": "TENANT#globex", "sk": "TENANT", "tier": "PRO", "name": "Globex"})
    return site_id


def _acme_state(api, site_id):
    _, site = call("GET", f"/api/tenant/sites/{site_id}", owner(api))
    _, page = call("GET", f"/api/tenant/sites/{site_id}/pages/about", owner(api))
    return site["site"], page["page"]


@pytest.mark.parametrize("field", sorted(SETTINGS))
@pytest.mark.parametrize("tenant,expected", [("globex", 404), ("acme", 403)])
def test_other_tenant_cannot_write_site_settings(api, acme_site, field, tenant, expected):
    before = _acme_state(api, acme_site)
    code, _ = call("PUT", f"/api/tenant/sites/{acme_site}", cognito(api.key, "g-1"), tenant=tenant,
                   body={field: SETTINGS[field]})
    assert code == expected
    assert _acme_state(api, acme_site) == before


@pytest.mark.parametrize("tenant,expected", [("globex", 404), ("acme", 403)])
def test_other_tenant_cannot_write_page_seo(api, acme_site, tenant, expected):
    before = _acme_state(api, acme_site)
    code, _ = call("PUT", f"/api/tenant/sites/{acme_site}/pages/about", cognito(api.key, "g-1"), tenant=tenant,
                   body={"seo": {"title": "pwned", "noindex": True}})
    assert code == expected
    assert _acme_state(api, acme_site) == before


@pytest.mark.parametrize("path", ["", "/pages/about", "/chrome-preview"])
@pytest.mark.parametrize("tenant,expected", [("globex", 404), ("acme", 403)])
def test_other_tenant_cannot_read_site_settings_or_pages(api, acme_site, path, tenant, expected):
    method = "POST" if path == "/chrome-preview" else "GET"
    code, body = call(method, f"/api/tenant/sites/{acme_site}{path}", cognito(api.key, "g-1"), tenant=tenant,
                      body={} if method == "POST" else None)
    assert code == expected, body
    assert "About" not in str(body)


def test_owner_can_still_write_every_surface(api, acme_site):
    """Control: the same bodies succeed for the owning tenant, so the 403/404s above are isolation."""
    for field, value in SETTINGS.items():
        if field == "nav":
            value = {**value, "items": [{"label": "ok", "link": {"kind": "home", "path": "", "url": "", "new_tab": False}}]}
        code, body = call("PUT", f"/api/tenant/sites/{acme_site}", owner(api), body={field: value})
        assert code == 200, (field, body)
    code, body = call("PUT", f"/api/tenant/sites/{acme_site}/pages/about", owner(api), body={"seo": {"title": "Ok"}})
    assert code == 200, body
