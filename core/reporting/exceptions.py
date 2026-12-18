"""
core/reporting/exceptions.py
============================
Domain exceptions for the Automated Execution Reporting (AER) core subsystem.
"""

from __future__ import annotations


class ReportingError(Exception):
    """Base exception for all AER reporting errors."""


class WorkflowInstanceNotFoundError(ReportingError):
    """Raised when the requested WorkflowInstance does not exist or ID is invalid."""


class InvalidExecutionStateError(ReportingError):
    """Raised when a workflow execution is not in a reportable terminal state."""


class TemplateNotFoundError(ReportingError):
    """Raised when a requested report template is not registered."""


class ReportPersistenceError(ReportingError):
    """Raised when persisting an ExecutionReport fails (e.g. missing Migration 009 schema)."""


class TenantAccessError(ReportingError):
    """Raised when organization scope is missing, invalid, or mismatches the target workflow/report."""


class ReportNotFoundError(ReportingError):
    """Raised when a requested ExecutionReport or stored artifact does not exist."""


class ReportRenderingError(ReportingError):
    """Raised when report document rendering fails across all requested formats."""


class ReportRenderingOwnershipError(ReportRenderingError):
    """Raised when a worker cannot acquire or loses atomic rendering ownership/lease."""


class ReportStorageError(ReportingError):
    """Raised when storing or reading a report artifact fails safely."""


class ReportStorageSecurityError(ReportStorageError):
    """Raised on path traversal, confinement escape, or cross-tenant storage violation."""


class ReportDeliveryError(ReportingError):
    """Raised when report email delivery configuration or execution fails."""


class ReportDeliveryOwnershipError(ReportDeliveryError):
    """Raised when a delivery worker fails to acquire or loses job ownership."""
