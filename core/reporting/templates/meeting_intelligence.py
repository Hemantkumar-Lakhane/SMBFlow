"""
core/reporting/templates/meeting_intelligence.py
==================================================
Dedicated Phase 4 report template for Meeting Intelligence & Follow-up
(`meeting_intelligence_followup`).
"""

from __future__ import annotations

from typing import Any

from core.reporting.schemas import NormalizedExecutionReport, RenderedReportContent, ReportSection
from core.reporting.templates.base import BaseReportTemplate
from core.reporting.templates.helpers import (
    build_specialized_report,
    coerce_item_dicts,
    collect_domain_sources,
    extract_list,
    extract_first,
)


def _split_commitments(sources: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Separate commitments strictly from persisted attribution fields without
    inventing missing owners, deadlines, or party direction.
    """
    ours = coerce_item_dicts(extract_list(sources, ("our_commitments", "internal_commitments")), fallback_key="commitment")
    contact = coerce_item_dicts(extract_list(sources, ("contact_commitments", "external_commitments")), fallback_key="commitment")
    unassigned: list[dict[str, Any]] = []

    if ours or contact:
        return ours, contact, unassigned

    combined = extract_list(sources, ("commitments", "explicit_commitments"))
    for raw in combined:
        if isinstance(raw, dict):
            if "_truncated_items" in raw:
                unassigned.append(dict(raw))
                continue
            item = dict(raw)
            owner_type = str(item.get("owner_type") or item.get("party") or "").strip().lower()
            direction = str(item.get("action_type") or item.get("direction") or "").strip().lower()
            if owner_type in ("internal", "ours", "us", "self") or direction == "our_commitment":
                ours.append(item)
            elif owner_type in ("contact", "external", "client", "them") or direction == "contact_commitment":
                contact.append(item)
            else:
                unassigned.append(item)
        elif raw is not None:
            unassigned.append({"commitment": str(raw)})

    return ours, contact, unassigned


class MeetingIntelligenceReportTemplate(BaseReportTemplate):
    """Workflow-specific structured report template for Meeting Intelligence & Follow-up."""

    template_id: str = "meeting_intelligence"
    supported_workflow_keys: tuple[str, ...] = ("meeting_intelligence_followup",)

    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        sources = collect_domain_sources(report)

        meeting_title = extract_first(sources, ("meeting_title", "conversation_title", "title"))
        meeting_date = extract_first(sources, ("meeting_date", "conversation_date", "source_date"))
        raw_participants = extract_list(sources, ("participants", "people", "attendees"))
        participants: list[Any] = []
        for entry in raw_participants:
            if isinstance(entry, dict) and entry.get("name"):
                participants.append(str(entry["name"]).strip())
            elif entry is not None:
                participants.append(entry)
        exec_summary = extract_first(sources, ("summary", "executive_summary", "meeting_summary"))
        discussion_points = extract_list(sources, ("key_discussion_points", "discussion_points", "decisions", "highlights"))

        summary_fields: dict[str, Any] = {}
        if meeting_title is not None:
            summary_fields["meeting_title"] = meeting_title
        if meeting_date is not None:
            summary_fields["meeting_date"] = meeting_date
        if participants:
            summary_fields["participants"] = participants
        if exec_summary is not None:
            summary_fields["executive_summary"] = exec_summary

        summary_section = ReportSection(
            id="meeting_summary_and_points",
            title="Meeting Summary & Key Discussion Points",
            kind="narrative",
            summary=str(exec_summary) if exec_summary else "No structured meeting summary persisted.",
            fields=summary_fields,
            items=coerce_item_dicts(discussion_points, fallback_key="point"),
        )

        ours_cmts, contact_cmts, unattributed_cmts = _split_commitments(sources)
        commitment_items: list[dict[str, Any]] = []
        for entry in ours_cmts:
            commitment_items.append({"party": "Ours", **entry})
        for entry in contact_cmts:
            commitment_items.append({"party": "Contact", **entry})
        for entry in unattributed_cmts:
            commitment_items.append({"party": "Unattributed", **entry})

        commitments_section = ReportSection(
            id="commitments_ours_vs_contact",
            title="Commitments (Ours vs Contact)",
            kind="table",
            summary=(
                f"Ours: {len(ours_cmts)} | Contact: {len(contact_cmts)}"
                + (f" | Unattributed: {len(unattributed_cmts)}" if unattributed_cmts else "")
                if commitment_items
                else "No explicit commitments persisted for this meeting."
            ),
            fields={
                "our_commitments_count": len(ours_cmts),
                "contact_commitments_count": len(contact_cmts),
                "unattributed_commitments_count": len(unattributed_cmts),
                "our_commitments": ours_cmts,
                "contact_commitments": contact_cmts,
            },
            items=commitment_items,
        )

        raw_actions = extract_list(sources, ("suggested_actions", "suggested_followups", "action_items", "ai_suggestions"))
        action_items = coerce_item_dicts(raw_actions, fallback_key="action")
        actions_section = ReportSection(
            id="action_items",
            title="Action Items, Owners & Deadlines",
            kind="table",
            summary=(
                f"{len(action_items)} action item(s) recorded."
                if action_items
                else "No action items recorded."
            ),
            items=action_items,
        )

        sections: list[ReportSection] = [
            summary_section,
            commitments_section,
            actions_section,
        ]

        draft_msg = extract_first(sources, ("followup_email", "email_draft", "draft_followup", "email_draft_body", "draft_message"))
        draft_approvals = [
            a for a in report.approvals
            if "followup" in a.review_type.lower() or "email" in a.review_type.lower()
        ]
        if draft_msg is not None or draft_approvals:
            draft_fields: dict[str, Any] = {}
            if draft_msg is not None:
                draft_fields["draft_content"] = draft_msg
            if draft_approvals:
                latest_draft_appr = draft_approvals[-1]
                draft_fields["approval_status"] = latest_draft_appr.status
                draft_fields["approval_id"] = latest_draft_appr.approval_id
                if latest_draft_appr.decision_summary:
                    draft_fields["draft_details"] = latest_draft_appr.decision_summary
            sections.append(
                ReportSection(
                    id="followup_draft",
                    title="Draft Follow-up Communication",
                    kind="narrative",
                    summary=(
                        f"Follow-up draft staged (approval status: {draft_fields.get('approval_status', 'available')})."
                    ),
                    fields=draft_fields,
                )
            )

        return build_specialized_report(
            self,
            report,
            sections,
            extra_snapshot={
                "our_commitments_count": len(ours_cmts),
                "contact_commitments_count": len(contact_cmts),
                "action_items_count": len(action_items),
            },
            include_trailing_sections=False,
        )
