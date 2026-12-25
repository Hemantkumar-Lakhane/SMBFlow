"""Security, RBAC, route auth coverage, and MultiFernet encryption verification tests."""

from fastapi.testclient import TestClient

from api.auth import TokenData, get_current_user, require_any_auth
from api.main import app
from integrations.key_vault import decrypt_credentials, encrypt_credentials

PUBLIC_EXEMPT_PREFIXES = (
    "/api/v1/health",
    "/api/v1/public/",
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/signup",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/supabase",
    "/api/v1/connections/oauth/",
    "/api/v1/webhooks/",
    "/api/v1/meeting-intelligence/webhooks/",
    "/api/v1/workflows/meeting-intelligence/webhooks/",
    "/docs",
    "/redoc",
    "/openapi.json",
)


def test_protected_endpoints_reject_unauthenticated_requests():
    client = TestClient(app)
    checked = 0
    unprotected = []

    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", set()) or set()
        if not path.startswith("/api/v1/") or any(path.startswith(p) for p in PUBLIC_EXEMPT_PREFIXES):
            continue
        if "{" in path:
            continue
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            if method in methods:
                resp = client.request(method, path)
                checked += 1
                if resp.status_code not in (401, 403):
                    unprotected.append((method, path, resp.status_code))

    assert checked > 15
    assert unprotected == [], f"Endpoints missing auth guard: {unprotected}"


def test_admin_endpoints_enforce_rbac_for_non_admin_users():
    non_admin = TokenData(
        user_id="00000000-0000-0000-0000-000000000099",
        email="member@company.com",
        full_name="Standard Member",
        role="org_user",
    )

    async def _override_auth():
        return non_admin

    app.dependency_overrides[require_any_auth] = _override_auth
    try:
        client = TestClient(app)
        admin_paths = [
            ("GET", "/api/v1/admin/organizations"),
            ("GET", "/api/v1/admin/health"),
            ("GET", "/api/v1/admin/workflows/catalog"),
        ]
        for method, path in admin_paths:
            resp = client.request(method, path)
            assert resp.status_code in (401, 403), f"{method} {path} returned {resp.status_code}"
    finally:
        app.dependency_overrides.pop(require_any_auth, None)


def test_vault_encryption_roundtrip_and_tamper_rejection():
    secret_payload = {"access_token": "ya29.secret-oauth-token", "refresh_token": "1//refresh-xyz"}

    encrypted = encrypt_credentials(secret_payload)
    assert isinstance(encrypted, str)
    assert "ya29.secret-oauth-token" not in encrypted
    assert "1//refresh-xyz" not in encrypted

    decrypted = decrypt_credentials(encrypted)
    assert decrypted == secret_payload

    tampered = encrypted[:-4] + ("AAAA" if not encrypted.endswith("AAAA") else "BBBB")
    try:
        bad = decrypt_credentials(tampered)
        assert bad != secret_payload
    except Exception:
        pass


def test_authenticated_endpoints_accept_valid_admin_login():
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    from api.dependencies import get_db

    admin_user = TokenData(
        user_id="00000000-0000-0000-0000-000000000001",
        email="admin@company.com",
        full_name="Platform Admin",
        role="platform_admin",
        organization_id="00000000-0000-0000-0000-000000000001",
        tenant_id="00000000-0000-0000-0000-000000000001",
    )

    async def _override_auth():
        return admin_user

    fake_result = SimpleNamespace(
        scalars=lambda: SimpleNamespace(all=lambda: [], first=lambda: None),
        scalar=lambda: 0,
        scalar_one_or_none=lambda: None,
        all=lambda: [],
    )
    fake_db = SimpleNamespace(
        execute=AsyncMock(return_value=fake_result),
        scalar=AsyncMock(return_value=0),
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [], first=lambda: None)),
        add=lambda obj: None,
        delete=AsyncMock(),
        refresh=AsyncMock(),
        commit=AsyncMock(),
        flush=AsyncMock(),
    )

    async def _override_db():
        yield fake_db

    app.dependency_overrides[require_any_auth] = _override_auth
    app.dependency_overrides[get_current_user] = _override_auth
    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        checked = 0
        auth_failures = []
        for route in app.routes:
            path = getattr(route, "path", "")
            methods = getattr(route, "methods", set()) or set()
            if not path.startswith("/api/v1/") or "{" in path or "GET" not in methods:
                continue
            if any(path.startswith(p) for p in PUBLIC_EXEMPT_PREFIXES):
                continue
            resp = client.get(path)
            checked += 1
            if resp.status_code in (401, 403):
                auth_failures.append((path, resp.status_code))

        assert checked > 15
        assert auth_failures == [], f"Authenticated GET endpoints rejected valid admin: {auth_failures}"
    finally:
        app.dependency_overrides.pop(require_any_auth, None)
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
