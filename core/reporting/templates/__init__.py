"""
core/reporting/templates/__init__.py
====================================
Report template interfaces and generic fallback implementation.
"""

from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.email_summarizer import EmailSummarizerReportTemplate
from core.reporting.templates.football_agent_os import FootballAgentOSReportTemplate
from core.reporting.templates.generic import GenericReportTemplate
from core.reporting.templates.legal_personal_injury import LegalPersonalInjuryReportTemplate
from core.reporting.templates.meeting_intelligence import MeetingIntelligenceReportTemplate
from core.reporting.templates.product_launch import ProductLaunchReportTemplate
from core.reporting.templates.vertical_templates import (
    ALL_VERTICAL_TEMPLATES,
    BaseVerticalReportTemplate,
    FinanceVerticalReportTemplate,
    HealthcareVerticalReportTemplate,
    RealEstateVerticalReportTemplate,
    RetailVerticalReportTemplate,
    SaaSVerticalReportTemplate,
)

__all__ = [
    "ALL_VERTICAL_TEMPLATES",
    "BaseReportTemplate",
    "BaseVerticalReportTemplate",
    "EmailSummarizerReportTemplate",
    "FinanceVerticalReportTemplate",
    "FootballAgentOSReportTemplate",
    "GenericReportTemplate",
    "HealthcareVerticalReportTemplate",
    "LegalPersonalInjuryReportTemplate",
    "MeetingIntelligenceReportTemplate",
    "ProductLaunchReportTemplate",
    "RealEstateVerticalReportTemplate",
    "RetailVerticalReportTemplate",
    "SaaSVerticalReportTemplate",
]
