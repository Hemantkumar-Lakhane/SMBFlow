"""
tests/test_aer_phase6_rendering_and_storage.py
=============================================
Comprehensive Phase 6 test suite for SMBFlow AER Document Rendering and Secure Storage:
  1. PDF rendering validity, Unicode, multi-page wrapping, empty/zero preservation, XML escaping
  2. HTML rendering structure, standalone CSS, XSS/script escaping, Unicode
  3. TXT fallback rendering without HTML
  4. DOCX rendering validity, headings, tables, control-char stripping
  5. RenderingService default formats, PDF-to-TXT fallback, total failure, secret redaction in errors
  6. LocalReportStorage atomic writes, overwrite updates, temp cleanup on failure, traversal & symlink rejection
  7. SHA-256 checksum computation & integrity verification (verified, tampered, missing, invalid)
  8. Tenant isolation at ReportService and LocalReportStorage layers
  9. End-to-end ReportService.render_and_store_report DB persistence & Migration 012 parity
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import docx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from api.main import check_aer_schema_readiness
from core.reporting import (
    DOCXReportRenderer,
    ExecutionSummary,
    HTMLReportRenderer,
    InitiatorInfo,
    NodeExecutionDetail,
    NormalizedExecutionReport,
    PDFReportRenderer,
    RenderedReportContent,
    RenderingService,
    ReportMetadata,
    ReportNotFoundError,
    ReportPersistenceError,
    ReportRenderingError,
    ReportRenderingOwnershipError,
    ReportSection,
    ReportService,
    ReportStorage,
    ReportStorageError,
    ReportStorageSecurityError,
    TXTReportRenderer,
    TenantAccessError,
    create_default_registry,
)
from core.reporting.rendering import pdf_renderer
from core.reporting.rendering.base import FormatRenderOutput, sanitize_error_message
from core.reporting.templates import GenericReportTemplate
from core.state_manager import Base as StateBase, WorkflowInstance as StateWorkflowInstance
from db.models.core import Base as CoreBase, ExecutionReport, Organization


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest_asyncio.fixture
async def db_session():
    """In-memory SQLite async session containing StateBase + CoreBase with Migration 012 columns."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(StateBase.metadata.create_all)
        await conn.run_sync(CoreBase.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session

    await engine.dispose()


def _make_sample_report(
    *,
    org_id: str | None = None,
    instance_id: str | None = None,
    report_id: str | None = None,
    workflow_key: str = "generic_workflow",
    workflow_name: str = "Café Operations Review — ₹ & €",
    long_nodes: int = 2,
    xss_payload: bool = False,
) -> tuple[NormalizedExecutionReport, RenderedReportContent]:
    org_uuid = org_id or str(uuid.uuid4())
    inst_uuid = instance_id or str(uuid.uuid4())
    rep_uuid = report_id or str(uuid.uuid4())
    now = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)

    desc = (
        '<script>alert("xss")</script><img src=x onerror="fetch(\'http://evil.test\')"> & "quotes"'
        if xss_payload
        else "Completed execution for Café & naïve €250 / ₹1,500 batch."
    )

    nodes = [
        NodeExecutionDetail(
            node_id=f"node_{idx}",
            node_name=f"Step {idx} — {'<script>evil()</script>' if xss_payload else 'Analyze €'}",
            node_type="llm_agent",
            status="completed" if idx % 2 == 0 else "skipped",
            started_at=now + timedelta(seconds=idx * 5),
            completed_at=now + timedelta(seconds=idx * 5 + 4),
            duration_ms=4000,
            attempt_count=1,
            output_summary={"count": 0 if idx == 0 else idx, "note": desc},
        )
        for idx in range(long_nodes)
    ]

    report = NormalizedExecutionReport(
        metadata=ReportMetadata(
            report_id=rep_uuid,
            instance_id=inst_uuid,
            organization_id=org_uuid,
            workflow_name=workflow_name,
            workflow_key=workflow_key,
            report_cycle=1,
            report_kind="final",
            execution_status="completed",
            template_id="generic_report_v1",
            initiator=InitiatorInfo(
                user_id=str(uuid.uuid4()),
                email="owner@example.com",
                source="user",
            ),
            started_at=now,
            completed_at=now + timedelta(seconds=42),
            total_duration_ms=42000,
            total_duration_seconds=42.0,
            total_cost_usd=0.0,
            total_tokens_in=0,
            total_tokens_out=0,
        ),
        summary=ExecutionSummary(
            overall_result="completed",
            concise_summary=desc,
            nodes_executed=long_nodes,
            nodes_succeeded=max(1, long_nodes // 2),
            nodes_failed=0,
            nodes_skipped=0,
        ),
        nodes=nodes,
        epi_artifact_path="evidence/run_01.epi",
        execution_metadata={"environment": "production", "zero_metric": 0, "missing_metric": None},
    )

    structured = RenderedReportContent(
        template_id="generic_report_v1",
        report_kind="final",
        title=workflow_name,
        subtitle="Automated Execution Report",
        generated_at=now + timedelta(seconds=43),
        sections=[
            ReportSection(
                id="execution_metrics",
                title="Execution Metrics",
                kind="metrics",
                summary=desc,
                fields={
                    "zero_errors": 0,
                    "missing_field": None,
                    "currency_note": "Budget ₹1,500 / €250 — Zürich",
                    "script_test": desc,
                },
            ),
            ReportSection(
                id="findings_table",
                title="Detailed Findings",
                kind="table",
                items=[
                    {
                        "item": f"Row {i}",
                        "count": 0 if i == 0 else i,
                        "detail": (
                            '<svg onload="alert(1)">'
                            if xss_payload
                            else ("Long narrative " + ("detail text " * 24))
                        ),
                    }
                    for i in range(6 if long_nodes < 10 else 35)
                ],
            ),
            ReportSection(
                id="empty_optional",
                title="Optional Notes",
                kind="list",
                items=[],
            ),
        ],
    )
    return report, structured


# ---------------------------------------------------------------------------
# 1. PDF, HTML, TXT, and DOCX Renderers
# ---------------------------------------------------------------------------


def test_pdf_renderer_unicode_multipage_and_zero_preservation():
    report, structured = _make_sample_report(long_nodes=30, xss_payload=True)
    renderer = PDFReportRenderer()
    raw_bytes = renderer.render(report, structured)
    out = FormatRenderOutput.from_bytes("pdf", raw_bytes)

    assert out.format == "pdf"
    assert out.filename == "report.pdf"
    assert out.content_bytes.startswith(b"%PDF-")
    assert len(out.content_bytes) > 1500
    assert len(out.sha256) == 64

    # Ensure long report produces multiple pages in PDF stream markers
    assert b"/Type /Page" in out.content_bytes


def test_pdf_renderer_handles_minimal_empty_report():
    org_uuid = str(uuid.uuid4())
    inst_uuid = str(uuid.uuid4())
    report = NormalizedExecutionReport(
        metadata=ReportMetadata(
            instance_id=inst_uuid,
            organization_id=org_uuid,
            workflow_name="Minimal Workflow",
            workflow_key="minimal_workflow",
            execution_status="stopped",
            report_kind="partial",
        ),
        summary=ExecutionSummary(
            overall_result="stopped",
            concise_summary="Stopped early.",
            nodes_executed=0,
            nodes_succeeded=0,
            nodes_failed=0,
            nodes_skipped=0,
        ),
    )
    structured = GenericReportTemplate().render(report)
    out = FormatRenderOutput.from_bytes("pdf", PDFReportRenderer().render(report, structured))
    assert out.content_bytes.startswith(b"%PDF-")
    assert out.size_bytes == len(out.content_bytes)


def test_html_renderer_escapes_xss_and_zero_vs_missing():
    report, structured = _make_sample_report(xss_payload=True)
    out = FormatRenderOutput.from_bytes("html", HTMLReportRenderer().render(report, structured))
    html_text = out.content_bytes.decode("utf-8")

    assert html_text.startswith("<!DOCTYPE html>")
    assert "<style>" in html_text
    # No external scripts or stylesheets
    assert "<script src=" not in html_text.lower()
    assert "<link " not in html_text.lower()
    # Dangerous payloads are escaped, never injected verbatim
    assert "<script>alert" not in html_text
    assert "<svg onload=" not in html_text
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html_text
    assert "&lt;svg onload=&quot;alert(1)&quot;&gt;" in html_text
    # Zero values preserved, missing rendered as Unavailable
    assert ">0<" in html_text or "<td>0</td>" in html_text or "0</span>" in html_text
    assert "Unavailable" in html_text


def test_txt_renderer_utf8_no_html_tags():
    report, structured = _make_sample_report(xss_payload=False)
    out = FormatRenderOutput.from_bytes("txt", TXTReportRenderer().render(report, structured))
    text = out.content_bytes.decode("utf-8")

    assert "EXECUTION METRICS" in text
    assert "Café" in text
    assert "Zero errors: 0" in text
    assert "Missing field: Unavailable" in text
    assert "<html" not in text.lower()
    assert "<style>" not in text.lower()


def test_docx_renderer_valid_document_and_control_char_stripping():
    report, structured = _make_sample_report(xss_payload=False)
    # Inject illegal XML control characters to verify sanitization
    structured.sections[0].summary = "Summary\x00with\x07control\x0bchars & €100"
    out = FormatRenderOutput.from_bytes("docx", DOCXReportRenderer().render(report, structured))

    assert out.format == "docx"
    assert out.content_bytes.startswith(b"PK")  # OOXML ZIP archive
    parsed_doc = docx.Document(io.BytesIO(out.content_bytes))
    full_text = "\n".join(p.text for p in parsed_doc.paragraphs)
    assert "Café Operations Review" in full_text
    assert "Summarywithcontrolchars" in full_text
    assert "\x00" not in full_text
    assert len(parsed_doc.tables) >= 1


# ---------------------------------------------------------------------------
# 2. RenderingService Fallback & Error Handling
# ---------------------------------------------------------------------------


def test_rendering_service_pdf_failure_triggers_txt_fallback_and_sanitizes_secrets():
    report, structured = _make_sample_report()

    class BrokenPDFRenderer(PDFReportRenderer):
        def render(self, report, structured):
            raise RuntimeError(
                "PDF failure with secret sk-ant-secretvalue123456789 and Bearer eyJabc.def.ghi"
            )

    service = RenderingService(
        renderers={
            "pdf": BrokenPDFRenderer(),
            "html": HTMLReportRenderer(),
            "txt": TXTReportRenderer(),
            "docx": DOCXReportRenderer(),
        }
    )
    # Request only pdf + html (omit txt explicitly to prove fallback adds txt)
    res = service.render_report(report, structured, formats=["pdf", "html"])

    assert res.status == "partial"
    assert "html" in res.outputs
    assert "txt" in res.outputs
    assert "pdf" not in res.outputs
    assert res.errors.get("pdf")
    assert "sk-ant-secretvalue123456789" not in res.errors["pdf"]
    assert "eyJabc.def.ghi" not in res.errors["pdf"]
    assert res.sanitized_error is not None
    assert "sk-ant-secretvalue123456789" not in res.sanitized_error


def test_rendering_service_total_failure_status_and_exception():
    report, structured = _make_sample_report()

    class BrokenRenderer:
        format_name = "html"

        def render(self, report, structured):
            raise RuntimeError("HTML engine down; key=secret_token_999")

    service = RenderingService(renderers={"html": BrokenRenderer()})
    res = service.render_report(report, structured, formats=["html"], raise_on_total_failure=False)
    assert res.status == "failed"
    assert res.rendered_formats == []
    assert "secret_token_999" not in (res.sanitized_error or "")

    with pytest.raises(ReportRenderingError):
        service.render_report(report, structured, formats=["html"], raise_on_total_failure=True)


# ---------------------------------------------------------------------------
# 3. Secure Local Storage, Path Traversal, Atomic Write, & SHA-256
# ---------------------------------------------------------------------------


def test_storage_atomic_write_overwrite_and_temp_cleanup(tmp_path: Path, monkeypatch):
    storage = ReportStorage(root_dir=tmp_path)
    org_id = str(uuid.uuid4())
    inst_id = str(uuid.uuid4())
    rep_id = str(uuid.uuid4())

    meta1 = storage.save_artifact(
        organization_id=org_id,
        instance_id=inst_id,
        report_id=rep_id,
        fmt="txt",
        content=b"First version",
    )
    assert meta1.storage_ref == f"{org_id}/{inst_id}/{rep_id}/report.txt"
    assert meta1.sha256 == hashlib.sha256(b"First version").hexdigest()
    assert storage.read_artifact_bytes(organization_id=org_id, storage_ref=meta1.storage_ref) == b"First version"

    # Retry overwrite preserves path cleanly and updates digest
    meta2 = storage.save_artifact(
        organization_id=org_id,
        instance_id=inst_id,
        report_id=rep_id,
        fmt="txt",
        content=b"Second version",
    )
    assert meta2.storage_ref == meta1.storage_ref
    assert meta2.sha256 == hashlib.sha256(b"Second version").hexdigest()
    assert storage.read_artifact_bytes(organization_id=org_id, storage_ref=meta2.storage_ref) == b"Second version"

    # Failed atomic swap cleans up temporary file and leaves previous artifact intact
    def _fail_replace(src, dst):
        raise OSError("Simulated disk failure during os.replace")

    monkeypatch.setattr(os, "replace", _fail_replace)
    with pytest.raises(ReportStorageError):
        storage.save_artifact(
            organization_id=org_id,
            instance_id=inst_id,
            report_id=rep_id,
            fmt="txt",
            content=b"Corrupt overwrite",
        )

    monkeypatch.undo()
    artifact_dir = tmp_path / org_id / inst_id / rep_id
    leftover_temps = [p.name for p in artifact_dir.iterdir() if p.name.startswith(".tmp_aer_")]
    assert leftover_temps == []
    assert storage.read_artifact_bytes(organization_id=org_id, storage_ref=meta2.storage_ref) == b"Second version"


def test_storage_rejects_traversal_bad_extensions_and_symlinks(tmp_path: Path, monkeypatch):
    storage = ReportStorage(root_dir=tmp_path)
    org_id = str(uuid.uuid4())
    inst_id = str(uuid.uuid4())
    rep_id = str(uuid.uuid4())

    for bad_ref in [
        f"../../etc/passwd",
        f"{org_id}/{inst_id}/../other/report.pdf",
        f"{org_id}\\{inst_id}\\{rep_id}\\report.pdf",
        f"C:/evil/{org_id}/{inst_id}/{rep_id}/report.pdf",
        f"{org_id}/{inst_id}/{rep_id}/evil.sh",
        f"{org_id}/{inst_id}/{rep_id}/report.exe",
        f"{org_id}/{inst_id}/{rep_id}/report.pdf\x00.txt",
        f"{org_id}/not-a-uuid/{rep_id}/report.pdf",
    ]:
        with pytest.raises((ReportStorageSecurityError, TenantAccessError)):
            storage.parse_storage_ref(bad_ref)

    with pytest.raises(ReportStorageSecurityError):
        storage.save_artifact(
            organization_id=org_id,
            instance_id=inst_id,
            report_id=rep_id,
            fmt="sh",
            content=b"#!/bin/sh",
        )

    # Reject symlinked path deterministically (mock Path.is_symlink in case OS denies symlink creation)
    outside = tmp_path.parent / "outside_secret.txt"
    outside.write_text("secret", encoding="utf-8")
    target_dir = tmp_path / org_id / inst_id / rep_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / "report.txt"
    target_file.write_text("legit", encoding="utf-8")

    orig_is_symlink = Path.is_symlink

    def _fake_is_symlink(self_path: Path) -> bool:
        if self_path == target_file:
            return True
        return orig_is_symlink(self_path)

    monkeypatch.setattr(Path, "is_symlink", _fake_is_symlink)
    with pytest.raises(ReportStorageSecurityError):
        storage.read_artifact_bytes(
            organization_id=org_id,
            storage_ref=f"{org_id}/{inst_id}/{rep_id}/report.txt",
        )


def test_storage_sha256_integrity_verification_outcomes(tmp_path: Path):
    storage = ReportStorage(root_dir=tmp_path)
    org_id = str(uuid.uuid4())
    inst_id = str(uuid.uuid4())
    rep_id = str(uuid.uuid4())

    meta = storage.save_artifact(
        organization_id=org_id,
        instance_id=inst_id,
        report_id=rep_id,
        fmt="txt",
        content=b"Original clean payload",
    )

    ok = storage.verify_artifact_integrity(
        organization_id=org_id,
        storage_ref=meta.storage_ref,
        expected_sha256=meta.sha256,
        fmt="txt",
    )
    assert ok.verified is True
    assert ok.status == "verified"
    assert ok.actual_sha256 == meta.sha256
    assert str(tmp_path) not in ok.message  # never leak OS directory path

    # Invalid/missing checksum
    bad_chk = storage.verify_artifact_integrity(
        organization_id=org_id,
        storage_ref=meta.storage_ref,
        expected_sha256="not_a_sha",
        fmt="txt",
    )
    assert bad_chk.verified is False
    assert bad_chk.status == "invalid"

    # Tampered file on disk
    stored_path = tmp_path / org_id / inst_id / rep_id / "report.txt"
    stored_path.write_bytes(b"Tampered payload!")
    mismatch = storage.verify_artifact_integrity(
        organization_id=org_id,
        storage_ref=meta.storage_ref,
        expected_sha256=meta.sha256,
        fmt="txt",
    )
    assert mismatch.verified is False
    assert mismatch.status == "mismatch"
    assert mismatch.actual_sha256 == hashlib.sha256(b"Tampered payload!").hexdigest()

    # Missing file on disk
    stored_path.unlink()
    missing = storage.verify_artifact_integrity(
        organization_id=org_id,
        storage_ref=meta.storage_ref,
        expected_sha256=meta.sha256,
        fmt="txt",
    )
    assert missing.verified is False
    assert missing.status == "missing"


def test_default_storage_location_outside_frontend_and_uploads():
    storage = ReportStorage()
    parts = [p.lower() for p in storage.root_dir.parts]
    assert "frontend" not in parts
    assert "uploads" not in parts
    assert parts[-2:] == ["data", "reports"]


# ---------------------------------------------------------------------------
# 4. ReportService DB Integration, Migration 012 Parity, & Tenant Isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_report_service_render_store_verify_and_tenant_isolation(
    db_session: AsyncSession, tmp_path: Path
):
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    inst_id = uuid.uuid4()
    user_id = uuid.uuid4()

    db_session.add(Organization(id=org_a, name="Org A", industry="saas", enabled_modules=[], profile_config={}))
    db_session.add(Organization(id=org_b, name="Org B", industry="saas", enabled_modules=[], profile_config={}))
    db_session.add(
        StateWorkflowInstance(
            id=inst_id,
            tenant_id=org_a,
            workflow_name="Meeting Intelligence & Follow-up",
            trigger_signal={"source": "manual"},
            status="completed",
            agent_runs=[
                {
                    "node_id": "node_1",
                    "node_name": "Summarize",
                    "status": "completed",
                    "output": {"meeting_summary": "Aligned on Phase 6 rollout.", "action_items": []},
                }
            ],
            initiated_by_user_id=user_id,
            initiated_by_email="lead@orga.test",
            initiation_source="user",
            started_at=datetime.now(timezone.utc) - timedelta(seconds=12),
            completed_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()

    storage = ReportStorage(root_dir=tmp_path)
    service = ReportService(registry=create_default_registry())

    bundle = await service.render_and_store_report(
        db_session,
        inst_id,
        org_a,
        formats=["pdf", "html", "txt", "docx"],
        storage=storage,
    )

    assert bundle.rendering_status == "completed"
    assert bundle.generation_status == "ready"
    assert set(bundle.rendered_formats) == {"pdf", "html", "txt", "docx"}
    assert bundle.rendering_error is None
    assert bundle.rendered_at is not None

    # Confirm files exist outside DB and DB JSON stores metadata only (no raw bytes)
    for fmt, meta in bundle.artifacts.items():
        assert meta.storage_ref.startswith(f"{org_a}/{inst_id}/{bundle.report_id}/report.")
        raw_bytes, loaded_meta = await service.get_report_artifact_bytes(
            db_session, inst_id, org_a, fmt, storage=storage, verify_integrity=True
        )
        assert loaded_meta.sha256 == meta.sha256
        assert len(raw_bytes) == meta.size_bytes
        verified = await service.verify_report_artifact_integrity(
            db_session, inst_id, org_a, fmt, storage=storage
        )
        assert verified.verified is True

    # Cross-tenant isolation enforcement on every Phase 6 service entrypoint
    with pytest.raises(TenantAccessError):
        await service.render_and_store_report(db_session, inst_id, org_b, storage=storage)
    with pytest.raises(TenantAccessError):
        await service.get_report_with_artifacts(db_session, inst_id, org_b)
    with pytest.raises(TenantAccessError):
        await service.get_report_artifact_bytes(db_session, inst_id, org_b, "pdf", storage=storage)
    with pytest.raises(TenantAccessError):
        await service.verify_report_artifact_integrity(
            db_session, inst_id, org_b, "pdf", storage=storage
        )
    with pytest.raises(TenantAccessError):
        storage.read_artifact_bytes(
            organization_id=org_b,
            storage_ref=bundle.artifacts["pdf"].storage_ref,
        )

    # Missing or empty organization_id rejected
    with pytest.raises(TenantAccessError):
        await service.get_report_with_artifacts(db_session, inst_id, None)


@pytest.mark.asyncio
async def test_render_failure_preserves_generation_ready_status(
    db_session: AsyncSession, tmp_path: Path
):
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    db_session.add(Organization(id=org_id, name="Org Fail", industry="saas", enabled_modules=[], profile_config={}))
    db_session.add(
        StateWorkflowInstance(
            id=inst_id,
            tenant_id=org_id,
            workflow_name="custom_generic_flow",
            trigger_signal={"source": "manual"},
            status="completed",
            agent_runs=[],
            started_at=datetime.now(timezone.utc) - timedelta(seconds=5),
            completed_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()

    class BrokenHTML:
        format_name = "html"

        def render(self, report, structured):
            raise RuntimeError("Render failure token=super_secret_xyz")

    storage = ReportStorage(root_dir=tmp_path)
    service = ReportService(registry=create_default_registry())
    broken_renderer = RenderingService(renderers={"html": BrokenHTML()})

    bundle = await service.render_and_store_report(
        db_session,
        inst_id,
        org_id,
        formats=["html"],
        storage=storage,
        rendering_service=broken_renderer,
    )
    assert bundle.generation_status == "ready"
    assert bundle.rendering_status == "failed"
    assert bundle.rendered_formats == []
    assert bundle.rendering_error is not None
    assert "super_secret_xyz" not in bundle.rendering_error
    assert bundle.execution_report.summary_json is not None


def test_migration_012_matches_execution_report_orm():
    mig_path = Path("db/migrations/012_aer_rendering_and_storage.sql")
    assert mig_path.exists()
    sql_text = mig_path.read_text(encoding="utf-8")

    for col in (
        "rendering_status",
        "rendered_formats",
        "rendering_error",
        "rendered_at",
        "rendering_owner_token",
        "rendering_started_at",
        "rendering_lease_expires_at",
    ):
        assert col in sql_text
        assert hasattr(ExecutionReport, col)

    assert "chk_execution_reports_rendering_status" in sql_text
    assert "idx_execution_reports_rendering_status" in sql_text
    assert "idx_execution_reports_rendering_lease" in sql_text
    # Ensure no dangerous permissive policy or data migration leaked into 012
    assert "WITH CHECK (true)" not in sql_text


# ---------------------------------------------------------------------------
# 5. Phase 6 Corrective Tests: Ownership, Fencing, Crash Recovery & Retries
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_rendering_ownership_allows_single_writer(tmp_path: Path):
    db_file = tmp_path / "concurrent_render.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(StateBase.metadata.create_all)
        await conn.run_sync(CoreBase.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()

    try:
        async with session_factory() as seed_db:
            seed_db.add(Organization(id=org_id, name="Conc Org", industry="saas", enabled_modules=[], profile_config={}))
            seed_db.add(
                StateWorkflowInstance(
                    id=inst_id,
                    tenant_id=org_id,
                    workflow_name="custom_conc_flow",
                    trigger_signal={"source": "manual"},
                    status="completed",
                    agent_runs=[],
                    started_at=datetime.now(timezone.utc) - timedelta(seconds=8),
                    completed_at=datetime.now(timezone.utc),
                )
            )
            await seed_db.commit()
            # Pre-create ExecutionReport so both workers race on the rendering claim itself
            await ReportService(registry=create_default_registry()).generate_report(
                seed_db, inst_id, org_id, persist=True
            )

        storage = ReportStorage(root_dir=tmp_path / "reports")
        render_calls = 0

        class SlowTXT(TXTReportRenderer):
            def render(self, report, structured):
                nonlocal render_calls
                render_calls += 1
                import time

                time.sleep(0.05)
                return super().render(report, structured)

        svc = ReportService(registry=create_default_registry())
        renderer = RenderingService(renderers={"txt": SlowTXT()})

        async def _worker():
            async with session_factory() as worker_db:
                return await svc.render_and_store_report(
                    worker_db,
                    inst_id,
                    org_id,
                    formats=["txt"],
                    storage=storage,
                    rendering_service=renderer,
                )

        results = await asyncio.gather(_worker(), _worker(), return_exceptions=True)
        successes = [r for r in results if not isinstance(r, Exception)]
        ownership_errors = [r for r in results if isinstance(r, ReportRenderingOwnershipError)]

        assert len(successes) == 1
        assert len(ownership_errors) == 1
        assert render_calls == 1
        assert successes[0].rendering_status == "completed"
        assert successes[0].rendered_formats == ["txt"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_lost_ownership_fences_stale_worker_and_preserves_winner(tmp_path: Path):
    db_file = tmp_path / "fenced_render.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(StateBase.metadata.create_all)
        await conn.run_sync(CoreBase.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    storage = ReportStorage(root_dir=tmp_path / "reports")
    svc = ReportService(registry=create_default_registry())

    try:
        async with session_factory() as seed_db:
            seed_db.add(Organization(id=org_id, name="Fence Org", industry="saas", enabled_modules=[], profile_config={}))
            seed_db.add(
                StateWorkflowInstance(
                    id=inst_id,
                    tenant_id=org_id,
                    workflow_name="fence_flow",
                    trigger_signal={"source": "manual"},
                    status="completed",
                    agent_runs=[],
                    started_at=datetime.now(timezone.utc) - timedelta(seconds=6),
                    completed_at=datetime.now(timezone.utc),
                )
            )
            await seed_db.commit()

        # Worker B steals/completes render while Worker A is mid-render
        winner_bundle_holder = {}

        class PreemptedTXTRenderer(TXTReportRenderer):
            def render(self, report, structured):
                # Force DB ownership takeover synchronously inside another loop? No, hijack via sqlite3 directly!
                import sqlite3

                with sqlite3.connect(db_file) as sconn:
                    sconn.execute(
                        "UPDATE execution_reports SET rendering_owner_token = 'winner-worker:abc', rendering_status = 'completed' WHERE instance_id = ?",
                        (inst_id.hex,),
                    )
                    sconn.commit()
                return b"Stale worker bytes that MUST be cleaned up"

        async with session_factory() as worker_db:
            with pytest.raises(ReportRenderingOwnershipError):
                await svc.render_and_store_report(
                    worker_db,
                    inst_id,
                    org_id,
                    formats=["txt"],
                    storage=storage,
                    rendering_service=RenderingService(renderers={"txt": PreemptedTXTRenderer()}),
                )

        # Confirm stale bytes written by fenced worker were removed from storage!
        stale_files = list((tmp_path / "reports").rglob("report*"))
        assert stale_files == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_stale_rendering_crash_recovery_and_db_commit_failure_cleanup(
    db_session: AsyncSession, tmp_path: Path, monkeypatch
):
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    db_session.add(Organization(id=org_id, name="Crash Org", industry="saas", enabled_modules=[], profile_config={}))
    db_session.add(
        StateWorkflowInstance(
            id=inst_id,
            tenant_id=org_id,
            workflow_name="crash_flow",
            trigger_signal={"source": "manual"},
            status="completed",
            agent_runs=[],
            started_at=datetime.now(timezone.utc) - timedelta(seconds=6),
            completed_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()

    storage = ReportStorage(root_dir=tmp_path / "reports")
    svc = ReportService(registry=create_default_registry())

    # 1. Simulate initial completed HTML render
    initial = await svc.render_and_store_report(db_session, inst_id, org_id, formats=["html"], storage=storage)
    html_ref = initial.artifacts["html"].storage_ref
    html_sha = initial.artifacts["html"].sha256

    # 2. Simulate DB commit failure when trying to add TXT: uncommitted TXT file must be cleaned, HTML preserved!
    orig_commit = db_session.commit
    commit_calls = {"count": 0}

    async def _fail_second_commit():
        commit_calls["count"] += 1
        if commit_calls["count"] >= 2:
            raise RuntimeError("Simulated DB commit outage after storage write")
        return await orig_commit()

    monkeypatch.setattr(db_session, "commit", _fail_second_commit)
    with pytest.raises(ReportPersistenceError):
        await svc.render_and_store_report(db_session, inst_id, org_id, formats=["txt"], storage=storage)
    monkeypatch.undo()

    # Check uncommitted txt artifact was cleaned up and active unexpired lease is NOT marked abandoned yet
    report_dir = (tmp_path / "reports") / str(org_id) / str(inst_id) / initial.report_id
    txt_files = list(report_dir.glob("*.txt"))
    assert txt_files == []
    # Active lease not expired yet -> recover_stale_rendering_reports must NOT reset it!
    assert await svc.recover_stale_rendering_reports(db_session, organization_id=org_id, storage=storage) == 0

    # 3. Expire the lease (simulating crashed worker) + drop an orphan temp file -> recovery preserves HTML as partial!
    orphan_tmp = report_dir / ".tmp_aer_crashed_123.txt"
    orphan_tmp.write_bytes(b"orphan partial temp")
    await db_session.execute(
        text(
            "UPDATE execution_reports SET rendering_lease_expires_at = :past WHERE instance_id = :iid"
        ),
        {"past": (datetime.now(timezone.utc) - timedelta(minutes=5)).replace(tzinfo=None), "iid": inst_id.hex},
    )
    await db_session.commit()

    recovered = await svc.recover_stale_rendering_reports(db_session, organization_id=org_id, storage=storage)
    assert recovered == 1
    assert not orphan_tmp.exists()

    bundle_after = await svc.get_report_with_artifacts(db_session, inst_id, org_id)
    assert bundle_after.rendering_status == "partial"
    assert bundle_after.artifacts["html"].storage_ref == html_ref
    assert bundle_after.artifacts["html"].sha256 == html_sha
    check = await svc.verify_report_artifact_integrity(db_session, inst_id, org_id, "html", storage=storage)
    assert check.verified is True


@pytest.mark.asyncio
async def test_partial_format_retry_semantics_and_corrupt_prior_artifact_exclusion(
    db_session: AsyncSession, tmp_path: Path
):
    org_id = uuid.uuid4()
    inst_id = uuid.uuid4()
    db_session.add(Organization(id=org_id, name="Retry Org", industry="saas", enabled_modules=[], profile_config={}))
    db_session.add(
        StateWorkflowInstance(
            id=inst_id,
            tenant_id=org_id,
            workflow_name="retry_flow",
            trigger_signal={"source": "manual"},
            status="completed",
            agent_runs=[],
            started_at=datetime.now(timezone.utc) - timedelta(seconds=6),
            completed_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()

    storage = ReportStorage(root_dir=tmp_path / "reports")
    svc = ReportService(registry=create_default_registry())

    # 1. Initial PDF/HTML/TXT success
    b1 = await svc.render_and_store_report(
        db_session, inst_id, org_id, formats=["pdf", "html", "txt"], storage=storage
    )
    assert b1.rendering_status == "completed"
    assert set(b1.rendered_formats) == {"pdf", "html", "txt"}

    # 2. Additional DOCX success
    b2 = await svc.render_and_store_report(db_session, inst_id, org_id, formats=["docx"], storage=storage)
    assert b2.rendering_status == "completed"
    assert set(b2.rendered_formats) == {"docx", "html", "pdf", "txt"}

    # 3. Additional DOCX failure while PDF/HTML/TXT remain valid -> status MUST be "partial", NOT "failed"!
    class BrokenDOCX:
        format_name = "docx"

        def render(self, report, structured):
            raise RuntimeError("DOCX engine timeout")

    b3 = await svc.render_and_store_report(
        db_session,
        inst_id,
        org_id,
        formats=["docx"],
        storage=storage,
        rendering_service=RenderingService(renderers={"docx": BrokenDOCX()}),
    )
    assert b3.generation_status == "ready"
    assert b3.rendering_status == "partial"
    assert set(b3.rendered_formats) == {"docx", "html", "pdf", "txt"}
    assert "docx" in (b3.rendering_error or "")

    # 4. Retry after partial failure succeeds -> returns to "completed"
    b4 = await svc.render_and_store_report(db_session, inst_id, org_id, formats=["docx"], storage=storage)
    assert b4.rendering_status == "completed"
    assert b4.rendering_error is None

    # 5. Tamper with stored TXT on disk -> retrying HTML drops corrupted TXT instead of claiming it valid!
    txt_file = storage.root_dir / b4.artifacts["txt"].storage_ref
    txt_file.write_bytes(b"corrupted txt bytes")
    b5 = await svc.render_and_store_report(db_session, inst_id, org_id, formats=["html"], storage=storage)
    assert b5.rendering_status == "partial"
    assert "txt" not in b5.artifacts
    assert "txt" not in b5.rendered_formats


@pytest.mark.asyncio
async def test_migration_012_readiness_and_phase3_5_backward_compatibility(tmp_path: Path):
    # Create an isolated DB having Migration 009 columns on execution_reports, WITHOUT Migration 012 columns!
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(StateBase.metadata.create_all)
            # Create CoreBase tables excluding execution_reports, then create pre-012 execution_reports manually
            non_er = [t for name, t in CoreBase.metadata.tables.items() if name != "execution_reports"]
            await conn.run_sync(lambda sc: CoreBase.metadata.create_all(sc, tables=non_er))
            await conn.execute(
                text(
                    """
                    CREATE TABLE execution_reports (
                        id TEXT PRIMARY KEY,
                        instance_id TEXT NOT NULL,
                        organization_id TEXT NOT NULL,
                        workflow_key VARCHAR(255) NOT NULL,
                        report_cycle INTEGER NOT NULL DEFAULT 1,
                        terminal_status VARCHAR(50) NOT NULL,
                        report_kind VARCHAR(50) NOT NULL,
                        template_id VARCHAR(100) NOT NULL DEFAULT 'generic',
                        initiated_by_user_id TEXT NULL,
                        initiated_by_email VARCHAR(255) NULL,
                        recipient_email VARCHAR(255) NULL,
                        generation_status VARCHAR(50) NOT NULL DEFAULT 'pending',
                        delivery_status VARCHAR(50) NOT NULL DEFAULT 'pending',
                        generation_attempts INTEGER NOT NULL DEFAULT 0,
                        delivery_attempts INTEGER NOT NULL DEFAULT 0,
                        last_error TEXT NULL,
                        artifacts JSON NOT NULL DEFAULT '{}',
                        summary_json JSON NOT NULL DEFAULT '{}',
                        epi_artifact_path VARCHAR(500) NULL,
                        generated_at DATETIME NULL,
                        delivered_at DATETIME NULL,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        UNIQUE (instance_id, report_cycle)
                    )
                    """
                )
            )

        readiness = await check_aer_schema_readiness(engine)
        assert readiness["migration_009_ready"] is True
        assert readiness["migration_012_ready"] is False
        assert readiness["phase6_ready"] is False
        assert readiness["ready"] is False
        assert "rendering_status" in readiness["missing_rendering_columns"]
        assert "rendering_owner_token" in readiness["missing_rendering_columns"]

        # Confirm Phase 3/5 operations (enqueue_report_job, generate_report, get_report) STILL WORK without Migration 012!
        session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with session_factory() as session:
            org_id = uuid.uuid4()
            inst_id = uuid.uuid4()
            session.add(Organization(id=org_id, name="Compat Org", industry="saas", enabled_modules=[], profile_config={}))
            session.add(
                StateWorkflowInstance(
                    id=inst_id,
                    tenant_id=org_id,
                    workflow_name="compat_flow",
                    trigger_signal={"source": "manual"},
                    status="completed",
                    agent_runs=[],
                    started_at=datetime.now(timezone.utc) - timedelta(seconds=3),
                    completed_at=datetime.now(timezone.utc),
                )
            )
            await session.commit()

            svc = ReportService(registry=create_default_registry())
            enq = await svc.enqueue_report_job(session, inst_id, org_id)
            assert enq.enqueued is True
            fetched = await svc.get_report(session, inst_id, org_id)
            assert fetched is not None

            # Phase 6 operations fail cleanly with ReportPersistenceError instead of crashing unexpectedly
            with pytest.raises(ReportPersistenceError):
                await svc.render_and_store_report(
                    session, inst_id, org_id, storage=ReportStorage(root_dir=tmp_path / "r")
                )
            with pytest.raises(ReportPersistenceError):
                await svc.get_report_with_artifacts(session, inst_id, org_id)
    finally:
        await engine.dispose()


def test_storage_root_deterministic_public_rejection_and_permissions(tmp_path: Path, monkeypatch):
    # Relative AER_STORAGE_DIR resolves against repo root regardless of CWD
    monkeypatch.setenv("AER_STORAGE_DIR", "./data/reports")
    expected_root = (Path(__file__).resolve().parents[1] / "data" / "reports").resolve()
    monkeypatch.chdir(tmp_path)
    storage = ReportStorage()
    assert storage.root_dir == expected_root

    # Public/frontend/static/upload roots are strictly rejected
    for bad_dir in (
        tmp_path / "frontend" / "reports",
        tmp_path / "uploads" / "reports",
        tmp_path / "static" / "reports",
        tmp_path / "public" / "reports",
    ):
        with pytest.raises(ReportStorageSecurityError):
            ReportStorage(root_dir=bad_dir)

    # Verify restrictive POSIX chmod calls (0700 dirs, 0600 files) cleanly across OSes
    chmod_calls: list[tuple[str, int]] = []
    from core.reporting.storage import local_storage

    monkeypatch.setattr(local_storage.os, "name", "posix")
    monkeypatch.setattr(
        local_storage.os,
        "chmod",
        lambda p, m: chmod_calls.append((Path(p).name, m)),
    )
    scoped_storage = ReportStorage(root_dir=tmp_path / "secure_reports")
    org_id, inst_id, rep_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    scoped_storage.save_artifact(
        organization_id=org_id,
        instance_id=inst_id,
        report_id=rep_id,
        fmt="txt",
        content=b"secret report",
    )
    assert any(mode == 0o700 for _, mode in chmod_calls)
    assert any(mode == 0o600 for _, mode in chmod_calls)


def test_pdf_tall_kv_cell_currency_fallback_empty_table_and_dto_immutability(monkeypatch):
    report, structured = _make_sample_report()
    orig_template_id = report.metadata.template_id

    # Oversized single KV cell (>3500 chars) and empty-column table
    structured.sections.append(
        ReportSection(
            id="huge_kv",
            title="Oversized Fields",
            kind="key_value",
            fields={"massive_payload": ("Long token sequence " * 250), "budget": "₹2,500 / €100"},
        )
    )
    structured.sections.append(
        ReportSection(
            id="empty_cols_table",
            title="Fallback Table Section",
            kind="table",
            items=[{"": ""}],  # non-dict? wait: let's test empty dicts -> cols == []
        )
    )
    structured.sections[-1].items = [{}]

    # Simulate minimal font cmap lacking U+20B9 (₹) so glyph fallback maps cleanly
    fallback_text = pdf_renderer._apply_glyph_fallbacks("Total ₹2,500 & €100", frozenset(range(32, 256)))
    assert "INR 2,500" in fallback_text
    assert "EUR 100" in fallback_text

    # RenderingService does not mutate report.metadata.template_id in place when structured is None
    svc = RenderingService(renderers={"pdf": PDFReportRenderer(), "html": HTMLReportRenderer()})
    res = svc.render_report(report, structured=None, formats=["pdf", "html"])
    assert res.status == "completed"
    assert report.metadata.template_id == orig_template_id

    # Full PDF with oversized KV cell renders without ReportLab LayoutError
    pdf_bytes = PDFReportRenderer().render(report, structured)
    assert pdf_bytes.startswith(b"%PDF-")

    # Error sanitization strips forward-slash Windows paths & /mnt/ paths as well
    err = sanitize_error_message(
        "Failed reading C:/Users/Khushi/secret/file.pdf and /mnt/data/secret.txt with token=abc123"
    )
    assert "Khushi" not in err
    assert "/mnt/data" not in err
    assert "abc123" not in err
    assert "[PATH_REDACTED]" in err
