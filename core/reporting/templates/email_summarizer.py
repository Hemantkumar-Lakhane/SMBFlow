"""
core/reporting/templates/email_summarizer.py
============================================
Dedicated Phase 4 report template for Email Summarizer (`email_summarizer`).
All strings/summaries rely strictly on pre-redacted NormalizedExecutionReport data.
"""

from __future__ import annotations

from typing import Any

from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent, ReportSection
from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.helpers import (
    build_specialized_report,
    coerce_item_dicts,
    collect_domain_sources,
    extract_first,
    extract_list,
)


class EmailSummarizerReportTemplate(BaseReportTemplate):
    """Workflow-specific structured report template for Email Summarizer."""

    template_id: str = "email_summarizer"
    supported_workflow_keys: tuple[str, ...] = ("email_summarizer",)

    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        sources = collect_domain_sources(report)

        emails_processed = extract_first(sources, ("emails_processed", "total_emails", "processed_count", "message_count"))
        high_priority_count = extract_first(sources, ("high_priority_count", "urgent_count"))
        category_counts = extract_first(sources, ("category_counts", "categories_breakdown"))
        triage_summary_text = extract_first(sources, ("summary", "digest_summary", "executive_summary"))

        urgent_threads = coerce_item_dicts(
            extract_list(sources, ("urgent_threads", "high_priority_emails", "urgent_emails", "escalations")),
            fallback_key="thread",
        )
        extracted_info = coerce_item_dicts(
            extract_list(sources, ("digests", "action_items", "extracted_information", "key_findings")),
            fallback_key="item",
        )
        drafted_replies = coerce_item_dicts(
            extract_list(sources, ("drafted_replies", "drafts", "proposed_responses", "humanized_drafts")),
            fallback_key="draft",
        )

        # Include pending/decided email response approvals without fabricating extra replies
        for appr in report.approvals:
            if "email" in appr.review_type.lower() or "reply" in appr.review_type.lower():
                drafted_replies.append(
                    {
                        "approval_id": appr.approval_id,
                        "status": appr.status,
                        "review_type": appr.review_type,
                        "reason": appr.reason,
                        "details": appr.decision_summary,
                    }
                )

        triage_fields: dict[str, Any] = {}
        if emails_processed is not None:
            triage_fields["emails_processed"] = emails_processed
        if high_priority_count is not None:
            triage_fields["high_priority_count"] = high_priority_count
        elif urgent_threads:
            triage_fields["high_priority_count"] = len(urgent_threads)
        if isinstance(category_counts, dict) and category_counts:
            triage_fields["category_counts"] = category_counts
        if report.execution_metadata.get("trigger_source") is not None:
            triage_fields["trigger_source"] = report.execution_metadata["trigger_source"]

        triage_section = ReportSection(
            id="email_triage_summary",
            title="Email Triage Summary & Statistics",
            kind="metrics",
            summary=str(triage_summary_text) if triage_summary_text else (
                f"Emails processed: {emails_processed}"
                if emails_processed is not None
                else "No triage summary statistics persisted."
            ),
            fields=triage_fields,
        )

        urgent_section = ReportSection(
            id="urgent_threads",
            title="Urgent & High-Priority Threads",
            kind="table",
            summary=(
                f"{len(urgent_threads)} urgent thread(s) identified."
                if urgent_threads
                else "No urgent threads identified."
            ),
            items=urgent_threads,
        )

        extracted_section = ReportSection(
            id="extracted_information",
            title="Extracted Information & Digests",
            kind="list",
            summary=(
                f"{len(extracted_info)} extracted item(s) recorded."
                if extracted_info
                else "No extracted items persisted."
            ),
            items=extracted_info,
        )

        sections: list[ReportSection] = [triage_section, urgent_section, extracted_section]
        if drafted_replies:
            sections.append(
                ReportSection(
                    id="drafted_replies",
                    title="Drafted Replies",
                    kind="list",
                    summary=f"{len(drafted_replies)} drafted reply(ies) staged.",
                    items=drafted_replies,
                )
            )

        return build_specialized_report(
            self,
            report,
            sections,
            extra_snapshot={
                "emails_processed": emails_processed,
                "urgent_threads_count": len(urgent_threads),
                "drafted_replies_count": len(drafted_replies),
            },
        )
