"""
core/reporting/rendering/renderer_service.py
============================================
Coordinates multi-format document rendering (PDF primary, HTML preview, TXT
fallback, optional DOCX) from normalized report DTOs, including PDF-to-TXT
fallback and optional integration with secure ReportStorage.
"""

from __future__ import annotations

import uuid
from typing import Iterable, Optional

import structlog

from core.reporting.exceptions import ReportRenderingError, TenantAccessError
from core.reporting.rendering.base import (
    BaseDocumentRenderer,
    DEFAULT_RENDER_FORMATS,
    FormatRenderOutput,
    RenderExecutionResult,
    RenderedFormat,
    RenderingStatus,
    SUPPORTED_RENDER_FORMATS,
    StoredArtifactMeta,
    sanitize_error_message,
)
from core.reporting.rendering.docx_renderer import DOCXReportRenderer
from core.reporting.rendering.html_renderer import HTMLReportRenderer
from core.reporting.rendering.pdf_renderer import PDFReportRenderer
from core.reporting.rendering.txt_renderer import TXTReportRenderer
from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent
from core.reporting.template_registry import TemplateRegistry, create_default_registry
from db.models.core import utcnow

log = structlog.get_logger()


class RenderingService:
    """
    Renders NormalizedExecutionReport + RenderedReportContent into requested binary/text
    formats without querying workflow tables or touching SMTP delivery.
    """

    def __init__(
        self,
        *,
        registry: Optional[TemplateRegistry] = None,
        renderers: Optional[dict[str, BaseDocumentRenderer]] = None,
    ) -> None:
        self.registry = registry or create_default_registry()
        self.renderers: dict[str, BaseDocumentRenderer] = renderers or {
            "pdf": PDFReportRenderer(),
            "html": HTMLReportRenderer(),
            "txt": TXTReportRenderer(),
            "docx": DOCXReportRenderer(),
        }

    @staticmethod
    def _validate_inputs(report: NormalizedExecutionReport) -> tuple[str, str]:
        if not isinstance(report, NormalizedExecutionReport):
            raise ValueError("report must be a NormalizedExecutionReport instance.")
        try:
            org_uuid = str(uuid.UUID(str(report.metadata.organization_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise TenantAccessError("Normalized report must carry a valid organization_id UUID.") from exc
        try:
            inst_uuid = str(uuid.UUID(str(report.metadata.instance_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Normalized report must carry a valid instance_id UUID.") from exc
        return org_uuid, inst_uuid

    @staticmethod
    def _normalize_formats(formats: Optional[Iterable[str]]) -> list[RenderedFormat]:
        raw = list(formats) if formats is not None else list(DEFAULT_RENDER_FORMATS)
        if not raw:
            raise ValueError("At least one render format must be requested.")
        cleaned: list[RenderedFormat] = []
        seen: set[str] = set()
        for fmt in raw:
            key = str(fmt or "").strip().lower()
            if key not in SUPPORTED_RENDER_FORMATS:
                raise ValueError(
                    f"Unsupported report render format '{fmt}'. Allowed: {SUPPORTED_RENDER_FORMATS}."
                )
            if key not in seen:
                seen.add(key)
                cleaned.append(key)  # type: ignore[arg-type]
        return cleaned

    def render_report(
        self,
        report: NormalizedExecutionReport,
        structured: Optional[RenderedReportContent] = None,
        *,
        formats: Optional[Iterable[str]] = None,
        storage: Optional[Any] = None,
        report_id: Optional[str] = None,
        version_id: Optional[str] = None,
        raise_on_total_failure: bool = False,
    ) -> RenderExecutionResult:
        """
        Render requested output formats from the sanitized normalized DTO.

        - Never mutates caller's NormalizedExecutionReport in place.
        - Attempts PDF first if requested.
        - Automatically attempts TXT fallback whenever PDF fails (even if TXT
          was omitted from `formats`).
        - Optionally persists artifacts atomically using `storage` (`ReportStorage`),
          writing immutable versioned paths when `version_id` is supplied.
        - Never exposes raw secrets or internal OS filesystem paths in errors.
        """
        org_uuid, inst_uuid = self._validate_inputs(report)
        requested = self._normalize_formats(formats)

        if structured is None:
            template = self.registry.resolve(report.metadata.workflow_key)
            structured = template.render(report)

        effective_report_id = report_id or report.metadata.report_id or inst_uuid

        # Ensure primary PDF is attempted first if included
        ordered_targets: list[RenderedFormat] = []
        if "pdf" in requested:
            ordered_targets.append("pdf")
        for fmt in requested:
            if fmt != "pdf":
                ordered_targets.append(fmt)

        outputs: dict[str, FormatRenderOutput] = {}
        artifacts: dict[str, StoredArtifactMeta] = {}
        errors: dict[str, str] = {}

        def _attempt_format(fmt_name: RenderedFormat) -> None:
            renderer = self.renderers.get(fmt_name)
            if renderer is None:
                errors[fmt_name] = f"No renderer configured for format '{fmt_name}'."
                return
            try:
                raw_bytes = renderer.render(report, structured)
                out_obj = FormatRenderOutput.from_bytes(fmt_name, raw_bytes)
                if storage is not None:
                    save_kwargs: dict[str, Any] = {
                        "organization_id": org_uuid,
                        "instance_id": inst_uuid,
                        "report_id": effective_report_id,
                        "fmt": fmt_name,
                        "content": out_obj.content_bytes,
                        "expected_sha256": out_obj.sha256,
                    }
                    if version_id is not None:
                        save_kwargs["version_id"] = version_id
                    meta_obj = storage.save_artifact(**save_kwargs)
                    artifacts[fmt_name] = meta_obj
                outputs[fmt_name] = out_obj
            except Exception as exc:
                safe_err = sanitize_error_message(exc)
                errors[fmt_name] = safe_err
                log.warning(
                    "AER format render/store failed",
                    format=fmt_name,
                    organization_id=org_uuid,
                    instance_id=inst_uuid,
                    error=safe_err,
                )

        for fmt_item in ordered_targets:
            _attempt_format(fmt_item)

        # Automatic TXT fallback when PDF fails and TXT was not yet produced cleanly
        if "pdf" in errors and "txt" not in outputs and "txt" not in errors:
            _attempt_format("txt")

        rendered_formats = list(outputs.keys())
        if not rendered_formats:
            status: RenderingStatus = "failed"
        elif errors:
            status = "partial"
        else:
            status = "completed"

        sanitized_summary_error = (
            "; ".join(f"{k}: {v}" for k, v in errors.items())
            if errors
            else None
        )
        rendered_at = utcnow() if rendered_formats else None

        if status == "failed" and raise_on_total_failure:
            raise ReportRenderingError(
                f"All requested report rendering formats failed: {sanitized_summary_error}"
            )

        return RenderExecutionResult(
            status=status,
            report_id=effective_report_id,
            instance_id=inst_uuid,
            organization_id=org_uuid,
            workflow_key=report.metadata.workflow_key,
            template_id=structured.template_id,
            requested_formats=list(requested),
            rendered_formats=rendered_formats,
            outputs=outputs,
            artifacts=artifacts,
            errors=errors,
            sanitized_error=sanitized_summary_error,
            rendered_at=rendered_at,
        )
