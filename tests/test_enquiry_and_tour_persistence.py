"""Tests for public demo enquiry + SMTP auto-reply and DB-persisted onboarding tour status."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from api.auth import TokenData, require_any_auth
from api.main import app, get_db


def test_public_enquiry_validation_and_dispatch():
    client = TestClient(app)

    bad_name = client.post(
        "/api/v1/public/enquiry",
        json={"name": "  ", "email": "alex@company.com"},
    )
    assert bad_name.status_code == 400

    bad_email = client.post(
        "/api/v1/public/enquiry",
        json={"name": "Alex", "email": "not-an-email"},
    )
    assert bad_email.status_code == 400

    with (
        patch("api.mailer.send_enquiry_auto_reply", return_value=True) as mock_reply,
        patch("api.mailer.send_enquiry_notification", return_value=True) as mock_notify,
    ):
        resp = client.post(
            "/api/v1/public/enquiry",
            json={
                "name": "Alex Sharma",
                "email": "alex@company.com",
                "phone": "+91 72767 41762",
                "topic": "Request Live Demo",
                "message": "Interested in Gmail + Product Launch",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["auto_reply_sent"] is True
        mock_reply.assert_called_once()
        mock_notify.assert_called_once()


def test_tour_status_get_and_post_persistence():
    fake_user = TokenData(
        user_id="00000000-0000-0000-0000-000000000001",
        email="owner@company.com",
        full_name="Owner User",
        role="org_admin",
    )
    fake_org_user = SimpleNamespace(onboarding_tour_status=None)
    fake_db = SimpleNamespace(commit=AsyncMock())

    async def _override_auth():
        return fake_user

    async def _override_db():
        yield fake_db

    app.dependency_overrides[require_any_auth] = _override_auth
    app.dependency_overrides[get_db] = _override_db

    try:
        client = TestClient(app)
        with patch(
            "api.crud.ensure_user_organization_provisioned",
            new=AsyncMock(return_value=(fake_org_user, None)),
        ):
            r_get_initial = client.get("/api/v1/auth/tour-status")
            assert r_get_initial.status_code == 200
            assert r_get_initial.json() == {"status": None}

            r_bad = client.post("/api/v1/auth/tour-status", json={"status": "invalid"})
            assert r_bad.status_code == 400

            r_post = client.post("/api/v1/auth/tour-status", json={"status": "completed"})
            assert r_post.status_code == 200
            assert r_post.json() == {"ok": True, "status": "completed"}
            assert fake_org_user.onboarding_tour_status == "completed"
            fake_db.commit.assert_awaited_once()

            r_get_after = client.get("/api/v1/auth/tour-status")
            assert r_get_after.status_code == 200
            assert r_get_after.json() == {"status": "completed"}
    finally:
        app.dependency_overrides.pop(require_any_auth, None)
        app.dependency_overrides.pop(get_db, None)
