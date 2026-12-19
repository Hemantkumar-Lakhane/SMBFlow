"""
core/reporting/templates/email_summarizer.py
============================================
Dedicated Phase 4 report template for Email Summarizer (`email_summarizer`).
All strings/summaries rely strictly on pre-redacted NormalizedExecutionReport data.
"""

from __future__ import annotations

import os
from typing import Any

from core.reporting.rendering.base import safe_http_url
from core.reporting.sanitizer import sanitize_text
from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent, ReportSection
from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.helpers import (
    build_specialized_report,
    coerce_item_dicts,
    collect_domain_sources,
    extract_first,
    extract_list,
)


def _format_category_label(raw_category: Any) -> str:
    text = sanitize_text(str(raw_category or "").strip(), max_len=80) or "Other"
    if "_" in text and " " not in text:
        return text.replace("_", " ").title()
    return text


def _build_top_categories_preview(
    sources: list[dict[str, Any]],
    category_counts: Any,
    *,
    limit: int = 3,
) -> tuple[list[dict[str, Any]], int]:
    """
    Build up to `limit` (2-3) top email categories sorted by email count descending,
    using pre-redacted DTO sources without inventing counts or subjects.
    """
    samples_list = extract_list(sources, ("category_samples", "top_categories"))
    pre_grouped: dict[str, dict[str, Any]] = {}
    for entry in samples_list:
        if not isinstance(entry, dict) or "_truncated_items" in entry:
            continue
        label = _format_category_label(entry.get("category") or entry.get("name"))
        raw_cnt = entry.get("count", entry.get("emails_count", 0))
        try:
            cnt = int(raw_cnt)
        except (TypeError, ValueError):
            cnt = 0
        if cnt <= 0:
            continue
        raw_subs = entry.get("sample_subjects") or entry.get("samples") or []
        subs = [
            s
            for s in (sanitize_text(x, max_len=140) for x in (raw_subs if isinstance(raw_subs, list) else []))
            if s
        ][:2]
        pre_grouped[label] = {"category": label, "count": cnt, "samples": subs}

    if isinstance(category_counts, dict):
        for k, v in category_counts.items():
            if str(k).startswith("_"):
                continue
            try:
                cnt = int(v)
            except (TypeError, ValueError):
                continue
            if cnt <= 0:
                continue
            label = _format_category_label(k)
            if label not in pre_grouped:
                pre_grouped[label] = {"category": label, "count": cnt, "samples": []}

    if not pre_grouped:
        email_items = extract_list(
            sources,
            ("per_email_analysis", "categorized_emails", "emails", "urgent_threads"),
        )
        samples_by_cat: dict[str, list[str]] = {}
        derived_counts: dict[str, int] = {}
        for item in email_items:
            if not isinstance(item, dict) or "_truncated_items" in item:
                continue
            raw_cat = item.get("category")
            if not raw_cat:
                continue
            label = _format_category_label(raw_cat)
            derived_counts[label] = derived_counts.get(label, 0) + 1
            subj = sanitize_text(item.get("subject"), max_len=140)
            if subj:
                bucket = samples_by_cat.setdefault(label, [])
                if subj not in bucket and len(bucket) < 2:
                    bucket.append(subj)

        for label, cnt in derived_counts.items():
            if cnt > 0:
                pre_grouped[label] = {
                    "category": label,
                    "count": cnt,
                    "samples": samples_by_cat.get(label, []),
                }

    ranked = sorted(pre_grouped.values(), key=lambda c: (-int(c["count"]), str(c["category"]).lower()))
    return ranked[:limit], len(ranked)


def _build_workflow_view_more_url(instance_id: str) -> str | None:
    raw_base = (
        os.getenv("AER_FRONTEND_URL")
        or os.getenv("FRONTEND_URL")
        or os.getenv("PUBLIC_APP_URL")
        or "http://localhost:5173"
    )
    safe_base = safe_http_url(raw_base)
    if not safe_base or not instance_id:
        return None
    clean_base = safe_base.rstrip("/")
    return f"{clean_base}/workflows/email_summarizer?run_id={instance_id}"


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

        top_categories, total_categories = _build_top_categories_preview(sources, category_counts, limit=3)
        view_more_url = _build_workflow_view_more_url(report.metadata.instance_id)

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

        category_fields: dict[str, Any] = {"total_categories": total_categories}
        if view_more_url:
            category_fields["view_all_url"] = view_more_url
        categories_section = ReportSection(
            id="email_categories_preview",
            title="Categorized Mail Summary (Top Categories)",
            kind="table",
            summary=(
                f"Showing top {len(top_categories)} of {total_categories} email categories. Open the workflow to see all categorized mails."
                if top_categories
                else "No email category breakdown persisted."
            ),
            fields=category_fields,
            items=[
                {
                    "category": c["category"],
                    "emails_count": c["count"],
                    "sample_subjects": "; ".join(c["samples"][:2]) if c["samples"] else "—",
                }
                for c in top_categories
            ],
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

        sections: list[ReportSection] = [
            triage_section,
            categories_section,
            urgent_section,
            extracted_section,
        ]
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

        extra_meta: dict[str, Any] = {
            "top_categories": top_categories,
            "total_categories": total_categories,
        }
        if view_more_url:
            extra_meta["view_more_url"] = view_more_url

        return build_specialized_report(
            self,
            report,
            sections,
            extra_metadata=extra_meta,
            extra_snapshot={
                "emails_processed": emails_processed,
                "urgent_threads_count": len(urgent_threads),
                "drafted_replies_count": len(drafted_replies),
                "top_categories": top_categories,
                "total_categories": total_categories,
                "view_more_url": view_more_url,
            },
            include_trailing_sections=False,
        )
