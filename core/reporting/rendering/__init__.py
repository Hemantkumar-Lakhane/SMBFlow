"""
core/reporting/rendering/__init__.py
====================================
Document rendering package for SMBFlow AER (PDF, HTML, TXT, optional DOCX).
"""

from core.reporting.rendering.base import (
    BaseDocumentRenderer,
    DEFAULT_RENDER_FORMATS,
    FORMAT_CONTENT_TYPES,
    FormatRenderOutput,
    IntegrityVerificationResult,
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
from core.reporting.rendering.renderer_service import RenderingService
from core.reporting.rendering.txt_renderer import TXTReportRenderer

__all__ = [
    "BaseDocumentRenderer",
    "DEFAULT_RENDER_FORMATS",
    "DOCXReportRenderer",
    "FORMAT_CONTENT_TYPES",
    "FormatRenderOutput",
    "HTMLReportRenderer",
    "IntegrityVerificationResult",
    "PDFReportRenderer",
    "RenderExecutionResult",
    "RenderedFormat",
    "RenderingService",
    "RenderingStatus",
    "SUPPORTED_RENDER_FORMATS",
    "StoredArtifactMeta",
    "TXTReportRenderer",
    "sanitize_error_message",
]
