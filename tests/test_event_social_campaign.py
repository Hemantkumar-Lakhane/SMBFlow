"""Focused tests for Event-to-Social Campaign, org company_description, and video formats."""

import pytest
from pydantic import ValidationError

from api.main import OrgProfileUpdate, app
from api.routers.event_social_campaign import (
    ALLOWED_PLATFORMS,
    CompanyEvent,
    RunRequest,
    SettingsRequest,
)
from core.video_generator import FORMATS as VIDEO_FORMATS
from core.workflow_manifest import _PRIMARY_MANIFESTS


def test_event_social_campaign_registered_in_manifest_and_app():
    assert "event_social_campaign" in _PRIMARY_MANIFESTS
    manifest = _PRIMARY_MANIFESTS["event_social_campaign"]
    assert manifest["implementation_status"] == "implemented"
    assert manifest["scope"] == "GLOBAL"

    openapi_paths = set(app.openapi().get("paths", {}).keys())
    assert any(p.startswith("/api/v1/workflows/event-social-campaign") for p in openapi_paths)


def test_company_event_date_validation():
    ev_full = CompanyEvent(name="Product Day", date="2026-12-25")
    assert ev_full.date == "2026-12-25"

    ev_annual = CompanyEvent(name="Founder Day", date="08-15")
    assert ev_annual.date == "08-15"

    with pytest.raises(ValidationError):
        CompanyEvent(name="Bad Date", date="25-12-2026")

    with pytest.raises(ValidationError):
        CompanyEvent(name="Invalid Month", date="13-40")


def test_run_request_and_settings_defaults():
    req = RunRequest()
    assert req.horizon_days == 7
    assert set(req.platforms).issubset(ALLOWED_PLATFORMS)

    settings = SettingsRequest()
    assert settings.region == "India"
    assert settings.calendar_id == "primary"


def test_org_profile_update_supports_company_description():
    payload = OrgProfileUpdate(company_description="B2B AI operations platform")
    assert payload.company_description == "B2B AI operations platform"


def test_video_generator_formats_defined():
    assert {"short", "square", "long"}.issubset(VIDEO_FORMATS.keys())
    assert VIDEO_FORMATS["short"]["width"] == 1080
    assert VIDEO_FORMATS["short"]["height"] == 1920
    assert VIDEO_FORMATS["long"]["width"] == 1920
    assert VIDEO_FORMATS["long"]["height"] == 1080
