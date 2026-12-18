"""
core/reporting/template_registry.py
===================================
Maps canonical workflow keys to report template implementations, falling back
to GenericReportTemplate for workflows without dedicated templates.
"""

from __future__ import annotations

import re
from typing import Union

from core.reporting.exceptions import TemplateNotFoundError
from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.generic import GenericReportTemplate

TemplateSpec = Union[BaseReportTemplate, type[BaseReportTemplate]]

SAFE_WORKFLOW_KEY_RE = re.compile(r"^[a-z0-9_-]+$")
UNSAFE_FALLBACK_KEY = "invalid_workflow_key"

_DISPLAY_ALIASES: dict[str, str] = {
    "meeting intelligence & follow-up": "meeting_intelligence_followup",
    "meeting intelligence and follow-up": "meeting_intelligence_followup",
    "product launch sprint": "product_launch_sprint",
    "product launch campaign sprint": "product_launch_sprint",
    "email summarizer": "email_summarizer",
    "executive email digest & triage": "email_summarizer",
    "enterprise inbox triage & autonomous sla sentinel": "email_summarizer",
    "football agent ai operating system": "football_agent_os",
    "football_intelligence": "football_agent_os",
    "football_agent": "football_agent_os",
    "football_scouting": "football_agent_os",
    "personal injury legal ops suite": "legal_personal_injury",
    "personal injury legal ops & settlement suite": "legal_personal_injury",
}


def _resolve_alias_candidate(workflow_key: str | None) -> str:
    raw = (workflow_key or "").strip().lower()
    if not raw:
        return "unknown_workflow"

    if raw in _DISPLAY_ALIASES:
        return _DISPLAY_ALIASES[raw]

    try:
        from core.workflow_manifest import _DEPRECATED_OR_DUPLICATE_KEYS

        alias_entry = _DEPRECATED_OR_DUPLICATE_KEYS.get(raw)
        if alias_entry and alias_entry.get("canonical_key"):
            return str(alias_entry["canonical_key"]).strip().lower()
    except Exception:
        pass

    return raw.replace(" ", "_")


def is_safe_workflow_key(workflow_key: str | None) -> bool:
    """
    Validate that a workflow key matches ^[a-z0-9_-]+$ and contains no path
    separators, traversal sequences, colons, or null bytes.
    """
    if not workflow_key or not isinstance(workflow_key, str):
        return False
    key = workflow_key.strip().lower()
    if not key or ".." in key or "/" in key or "\\" in key or ":" in key or "\x00" in key:
        return False
    if key.startswith("/") or key.startswith("\\"):
        return False
    return bool(SAFE_WORKFLOW_KEY_RE.fullmatch(key))


def validate_workflow_key(workflow_key: str | None) -> str:
    """
    Normalize known aliases and strictly validate against ^[a-z0-9_-]+$.
    Raises ValueError on unsafe or path-traversal keys.
    """
    candidate = _resolve_alias_candidate(workflow_key)
    if not is_safe_workflow_key(candidate):
        raise ValueError(f"Unsafe or invalid workflow key: {workflow_key!r}")
    return candidate


def normalize_workflow_key(workflow_key: str | None) -> str:
    """
    Normalize raw workflow keys or aliases into canonical keys while safely
    rejecting unsafe/traversal characters without filesystem access.
    """
    candidate = _resolve_alias_candidate(workflow_key)
    if is_safe_workflow_key(candidate):
        return candidate
    return UNSAFE_FALLBACK_KEY


class TemplateRegistry:
    """Registry resolving canonical workflow keys to BaseReportTemplate instances."""

    def __init__(self, fallback_template: BaseReportTemplate | None = None) -> None:
        self._templates: dict[str, BaseReportTemplate] = {}
        self._fallback: BaseReportTemplate = fallback_template or GenericReportTemplate()

    @property
    def fallback_template(self) -> BaseReportTemplate:
        return self._fallback

    def register(self, workflow_key: str, template: TemplateSpec) -> None:
        """Register a workflow-specific template for a validated canonical workflow key."""
        canonical = validate_workflow_key(workflow_key)
        instance = template() if isinstance(template, type) else template
        if not isinstance(instance, BaseReportTemplate):
            raise TypeError("Registered template must inherit from BaseReportTemplate")
        self._templates[canonical] = instance

    def resolve(self, workflow_key: str | None, *, strict: bool = False) -> BaseReportTemplate:
        """
        Resolve a template by workflow key (or alias). Invalid/traversal or unknown
        keys safely resolve to GenericReportTemplate unless strict=True.
        """
        try:
            canonical = validate_workflow_key(workflow_key)
        except ValueError as exc:
            if strict:
                raise TemplateNotFoundError(str(exc)) from exc
            return self._fallback

        if canonical in self._templates:
            return self._templates[canonical]
        if strict:
            raise TemplateNotFoundError(f"No dedicated report template registered for '{canonical}'")
        return self._fallback

    def has_template(self, workflow_key: str | None) -> bool:
        try:
            canonical = validate_workflow_key(workflow_key)
        except ValueError:
            return False
        return canonical in self._templates

    def list_registered_keys(self) -> list[str]:
        return sorted(self._templates.keys())


def create_default_registry() -> TemplateRegistry:
    """
    Create the default AER TemplateRegistry populated with Phase 4 flagship
    and industry-vertical templates, retaining GenericReportTemplate as fallback.
    """
    from core.reporting.templates import (
        ALL_VERTICAL_TEMPLATES,
        EmailSummarizerReportTemplate,
        FootballAgentOSReportTemplate,
        LegalPersonalInjuryReportTemplate,
        MeetingIntelligenceReportTemplate,
        ProductLaunchReportTemplate,
    )

    registry = TemplateRegistry()

    flagship_classes = (
        MeetingIntelligenceReportTemplate,
        ProductLaunchReportTemplate,
        EmailSummarizerReportTemplate,
        FootballAgentOSReportTemplate,
        LegalPersonalInjuryReportTemplate,
    )
    for cls in flagship_classes:
        instance = cls()
        for key in instance.supported_workflow_keys:
            registry.register(key, instance)

    for vcls in ALL_VERTICAL_TEMPLATES:
        v_instance = vcls()
        for key in v_instance.supported_workflow_keys:
            registry.register(key, v_instance)

    return registry
