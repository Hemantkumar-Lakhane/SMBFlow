"""
core/reporting/templates/product_launch.py
==========================================
Dedicated Phase 4 report template for Product Launch Sprint (`product_launch_sprint`).

Strictly preserves status semantics: pending, escalated, draft, and scheduled items
are never reported as completed/published.
"""

from __future__ import annotations

from typing import Any

from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent, ReportSection
from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.helpers import (
    build_specialized_report,
    coerce_item_dicts,
    collect_domain_sources,
    extract_dict,
    extract_first,
    extract_list,
)

_PENDING_ITEM_STATES = frozenset(
    {"pending", "pending_approval", "pending_generation", "escalated", "draft", "queued", "scheduled", "unresolved"}
)


def _is_pending_status(status: Any) -> bool:
    return str(status or "").strip().lower() in _PENDING_ITEM_STATES


class ProductLaunchReportTemplate(BaseReportTemplate):
    """Workflow-specific structured report template for Product Launch Sprint."""

    template_id: str = "product_launch"
    supported_workflow_keys: tuple[str, ...] = ("product_launch_sprint",)

    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        sources = collect_domain_sources(report)

        brief_dict = extract_dict(sources, ("brief", "campaign_brief", "brief_data"))
        brief_sources = [brief_dict] + sources if brief_dict else sources

        product_name = extract_first(brief_sources, ("productName", "product_name"))
        target_audience = extract_first(brief_sources, ("targetAudience", "target_audience"))
        value_prop = extract_first(brief_sources, ("coreValueProp", "core_value_prop", "primaryBenefit", "positioning_brief", "shortDescription"))
        cta = extract_first(brief_sources, ("desiredCta", "cta"))
        platforms = extract_list(brief_sources, ("platforms", "channels"))
        launch_date = extract_first(brief_sources, ("launchDate", "launch_date"))

        brief_fields: dict[str, Any] = {}
        if product_name is not None:
            brief_fields["product_name"] = product_name
        if target_audience is not None:
            brief_fields["target_audience"] = target_audience
        if value_prop is not None:
            brief_fields["positioning_or_value_prop"] = value_prop
        if cta is not None:
            brief_fields["desired_cta"] = cta
        if platforms:
            brief_fields["target_platforms"] = platforms
        if launch_date is not None:
            brief_fields["launch_date"] = launch_date

        brief_section = ReportSection(
            id="campaign_brief",
            title="Campaign & Product Brief",
            kind="key_value",
            summary=(
                f"Campaign brief for {product_name}."
                if product_name
                else "No structured campaign brief details persisted."
            ),
            fields=brief_fields,
        )

        social_posts = coerce_item_dicts(
            extract_list(sources, ("social_posts", "channel_copy", "captions", "posts")),
            fallback_key="copy",
        )
        email_seq = coerce_item_dicts(
            extract_list(sources, ("email_sequence", "outreach_emails")),
            fallback_key="email",
        )
        content_items: list[dict[str, Any]] = [
            {"content_type": "social_post", **p} for p in social_posts
        ] + [
            {"content_type": "email_sequence", **e} for e in email_seq
        ]
        copy_section = ReportSection(
            id="channel_copy_and_content",
            title="Channel Copy & Generated Content",
            kind="table",
            summary=(
                f"{len(social_posts)} social post(s), {len(email_seq)} email sequence item(s)."
                if content_items
                else "No channel-specific copy persisted."
            ),
            items=content_items,
        )

        visuals = coerce_item_dicts(
            extract_list(sources, ("visual_prompts", "visual_concepts", "core_visuals", "visual_assets")),
            fallback_key="visual_prompt",
        )
        creative_dir = extract_first(sources, ("creative_direction", "visual_direction"))
        sections: list[ReportSection] = [brief_section, copy_section]

        if visuals or creative_dir is not None:
            visual_fields: dict[str, Any] = {}
            if creative_dir is not None:
                visual_fields["creative_direction"] = creative_dir
            sections.append(
                ReportSection(
                    id="visual_prompts_and_creative",
                    title="Visual Prompts & Creative Direction",
                    kind="list",
                    summary=f"{len(visuals)} visual asset prompt(s) recorded." if visuals else "Creative direction recorded.",
                    fields=visual_fields,
                    items=visuals,
                )
            )

        # Schedule & Approvals: strictly distinguish completed vs pending/escalated
        schedule_raw = extract_first(sources, ("schedule", "campaign_schedule", "schedule_entries"))
        schedule_items = coerce_item_dicts(schedule_raw, fallback_key="slot") if isinstance(schedule_raw, list) else []

        pending_items: list[dict[str, Any]] = []
        completed_items: list[dict[str, Any]] = []

        for item in content_items + visuals + schedule_items:
            if "_truncated_items" in item:
                continue
            st = item.get("status")
            if _is_pending_status(st):
                pending_items.append({"item": item.get("platform") or item.get("visual_id") or "asset", "status": st})
            elif str(st or "").strip().lower() in ("published", "approved", "completed", "sent", "ready"):
                completed_items.append({"item": item.get("platform") or item.get("visual_id") or "asset", "status": st})

        for appr in report.approvals:
            entry = {
                "approval_id": appr.approval_id,
                "review_type": appr.review_type,
                "status": appr.status,
                "reason": appr.reason,
                "decided_by": appr.decided_by,
            }
            if _is_pending_status(appr.status):
                pending_items.append(entry)
            elif appr.status.strip().lower() in ("approved", "resolved"):
                completed_items.append(entry)
            else:
                pending_items.append(entry)

        workflow_is_unresolved = report.metadata.execution_status in ("escalated", "paused", "pending_a2a", "stopped", "failed")
        schedule_section = ReportSection(
            id="schedule_and_approvals",
            title="Campaign Schedule & Approval Status",
            kind="metrics",
            summary=(
                f"Workflow status: {report.metadata.execution_status}. "
                f"Completed/approved items: {len(completed_items)}; "
                f"Pending/unresolved items: {len(pending_items)}."
            ),
            fields={
                "workflow_execution_status": report.metadata.execution_status,
                "has_unresolved_items": bool(pending_items) or workflow_is_unresolved,
                "completed_count": len(completed_items),
                "pending_or_unresolved_count": len(pending_items),
                "completed_items": completed_items,
                "pending_or_unresolved_items": pending_items,
                "schedule_type": extract_first(brief_sources, ("scheduleType", "schedule_type")),
                "start_date": extract_first(brief_sources, ("startDate", "start_date")),
            },
            items=schedule_items,
        )
        sections.append(schedule_section)

        return build_specialized_report(
            self,
            report,
            sections,
            extra_snapshot={
                "completed_items_count": len(completed_items),
                "pending_or_unresolved_count": len(pending_items),
            },
        )
