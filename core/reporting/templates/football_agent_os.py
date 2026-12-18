"""
core/reporting/templates/football_agent_os.py
=============================================
Dedicated Phase 4 report template for Football Agent AI Operating System
(`football_agent_os`). Never manufactures player stats or tactical conclusions.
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


class FootballAgentOSReportTemplate(BaseReportTemplate):
    """Workflow-specific structured report template for Football Agent OS."""

    template_id: str = "football_agent_os"
    supported_workflow_keys: tuple[str, ...] = ("football_agent_os",)

    def render(self, report: NormalizedExecutionReport) -> RenderedReportContent:
        sources = collect_domain_sources(report)

        profile = extract_dict(sources, ("player_profile", "player", "player_details"))
        profile_sources = [profile] + sources if profile else sources

        player_name = extract_first(profile_sources, ("playerName", "player_name", "name"))
        position = extract_first(profile_sources, ("position", "tactical_position"))
        contract_status = extract_first(profile_sources, ("contractSalary", "contract_status", "valuation"))
        target_markets = extract_first(profile_sources, ("targetMarkets", "target_markets", "target_leagues"))
        scouting_notes = extract_first(profile_sources, ("scoutingNotes", "scouting_notes", "attributes"))

        profile_fields: dict[str, Any] = {}
        if profile:
            profile_fields.update(profile)
        if player_name is not None:
            profile_fields["player_name"] = player_name
        if position is not None:
            profile_fields["position"] = position
        if contract_status is not None:
            profile_fields["contract_and_valuation"] = contract_status
        if target_markets is not None:
            profile_fields["target_markets"] = target_markets
        if scouting_notes is not None:
            profile_fields["scouting_notes"] = scouting_notes

        player_section = ReportSection(
            id="player_profile",
            title="Player Profile & Contract Attributes",
            kind="key_value",
            summary=(
                f"Player profile for {player_name}."
                if player_name
                else "No player profile details persisted."
            ),
            fields=profile_fields,
        )

        club_matches = coerce_item_dicts(
            extract_list(sources, ("club_matches", "tactical_matches", "matched_clubs")),
            fallback_key="club",
        )
        tactical_section = ReportSection(
            id="club_tactical_matches",
            title="Club & Tactical Match Analysis",
            kind="table",
            summary=(
                f"{len(club_matches)} club match(es) recorded."
                if club_matches
                else "No club or tactical matches persisted."
            ),
            items=club_matches,
        )

        findings = coerce_item_dicts(
            extract_list(sources, ("key_findings", "recommendations", "scouting_findings", "compliance_notes")),
            fallback_key="finding",
        )
        rec_summary = extract_first(sources, ("recommendation", "tactical_summary", "valuation_rationale"))
        findings_fields: dict[str, Any] = {}
        if rec_summary is not None:
            findings_fields["recommendation_summary"] = rec_summary

        findings_section = ReportSection(
            id="findings_and_recommendations",
            title="Key Findings & Recommendations",
            kind="list",
            summary=(
                str(rec_summary)
                if rec_summary
                else (
                    f"{len(findings)} scouting finding(s) recorded."
                    if findings
                    else "No findings or recommendations persisted."
                )
            ),
            fields=findings_fields,
            items=findings,
        )

        sections: list[ReportSection] = [player_section, tactical_section, findings_section]

        dossier = extract_first(sources, ("scouting_dossier", "dossier", "executive_dossier"))
        whatsapp_pitch = extract_first(sources, ("whatsapp_pitch", "director_pitch", "pitch_message"))
        if dossier is not None or whatsapp_pitch is not None:
            pitch_fields: dict[str, Any] = {}
            if dossier is not None:
                pitch_fields["scouting_dossier"] = dossier
            if whatsapp_pitch is not None:
                pitch_fields["whatsapp_pitch"] = whatsapp_pitch
            sections.append(
                ReportSection(
                    id="scouting_dossier_and_pitch",
                    title="Scouting Dossier & Sporting Director Pitch",
                    kind="narrative",
                    summary="Generated dossier/pitch artifacts included.",
                    fields=pitch_fields,
                )
            )

        return build_specialized_report(
            self,
            report,
            sections,
            extra_snapshot={
                "player_name": player_name,
                "club_matches_count": len(club_matches),
                "has_dossier": dossier is not None,
            },
        )
