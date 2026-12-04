"""
api/routers/connections.py
===========================
First-Class Tool Connections API router.
Manages tool integration lifecycle: Connect, Disconnect, Test Connection, Configuration, Capabilities.
Enforces multi-tenant isolation and secure MultiFernet credential vault encryption.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import os
import re
import socket
import urllib.parse
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps.auth import TokenData, require_authenticated_user
from api.dependencies import get_db
from core.database import get_raw_session
from core.redis_cache import cache as redis_cache
from core.redis_pubsub import pubsub as redis_pubsub
from integrations.key_vault import encrypt_credentials, decrypt_credentials, mask_credentials
from integrations.google_mcp import GoogleMCPClient, GOOGLE_MCP_ENDPOINTS
from integrations.connectors import (
    GmailConnector, GoogleWorkspaceConnector, HubSpotConnector, SlackConnector, StripeConnector, GenericRESTConnector
)
from integrations.connection_previews import (
    build_gmail_preview,
    build_calendar_preview,
    build_drive_family_preview,
    build_meet_preview,
    build_tasks_preview,
    build_contacts_preview,
    build_youtube_preview,
    build_analytics_preview,
    build_workspace_preview,
    verify_api_key_with_preview,
)

log = structlog.get_logger()
router = APIRouter(prefix="/api/v1/connections", tags=["Tool Connections"])

AVAILABLE_CONNECTORS = [
    # ── Google Workspace ──────────────────────────────────────────────────────
    {
        "tool_name": "google_workspace",
        "display_name": "Google Workspace (All Apps)",
        "category": "Google Workspace",
        "description": "Connect Gmail, Calendar, Drive, Docs, Sheets, Slides, Meet, Tasks, Contacts, and Forms in one click.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["gmail.googleapis.com", "docs.googleapis.com", "sheets.googleapis.com", "slides.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.modify",
            "https://www.googleapis.com/auth/calendar.events",
            "https://www.googleapis.com/auth/calendar.readonly",
            "https://www.googleapis.com/auth/drive.file",
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/documents",
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/presentations",
            "https://www.googleapis.com/auth/meetings.space.readonly",
            "https://www.googleapis.com/auth/tasks",
            "https://www.googleapis.com/auth/contacts.readonly",
            "https://www.googleapis.com/auth/forms.responses.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Authorize all Google Workspace tools in a single sign-in",
            "Read Gmail, schedule Calendar events, and update Docs/Sheets automatically",
            "Keep one permanent Google session across all workflows",
        ],
        "required_fields": [],
        "config_fields": ["default_folder_id", "default_calendar_id"],
        "capabilities": [
            {"id": "google.workspace_all", "name": "Full Google Workspace Access", "desc": "Connects Gmail, Calendar, Drive, Docs, Sheets, Slides, Meet, Tasks, Contacts, and Forms", "risk": "medium"},
        ],
    },
    {
        "tool_name": "gmail",
        "display_name": "Gmail",
        "category": "Google Workspace",
        "description": "Search, read, draft, and send emails in Gmail.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["gmail.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.modify",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Triage inbound customer emails and summarize action items",
            "Draft AI-generated follow-up replies for human approval",
            "Extract invoice or lead details from incoming threads",
        ],
        "required_fields": [],
        "config_fields": ["sender_alias", "sender_name", "queue_for_approval"],
        "capabilities": [
            {"id": "gmail.read_inbox", "name": "Read Inbox", "desc": "Read incoming inquiries and emails", "risk": "low"},
            {"id": "gmail.search_messages", "name": "Search Messages", "desc": "Search email threads and history", "risk": "low"},
            {"id": "gmail.create_draft", "name": "Create Drafts", "desc": "Prepare email drafts for review", "risk": "low"},
            {"id": "gmail.send_message", "name": "Send Messages", "desc": "Send outbound emails (Requires Approval)", "risk": "high", "requires_hitl": True},
        ],
    },
    {
        "tool_name": "google_calendar",
        "display_name": "Google Calendar",
        "category": "Google Workspace",
        "description": "Check availability, schedule events, and manage reminders.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/calendar.events",
            "https://www.googleapis.com/auth/calendar.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Find open slots and book qualified sales demo calls",
            "Schedule patient or client appointment reminders",
            "Sync launch sprint milestones to team calendars",
        ],
        "required_fields": [],
        "config_fields": ["default_calendar_id"],
        "capabilities": [
            {"id": "calendar.read", "name": "Read Availability", "desc": "Check busy/free slots and upcoming events", "risk": "low"},
            {"id": "calendar.create", "name": "Schedule Events", "desc": "Create and update calendar events", "risk": "medium"},
        ],
    },
    {
        "tool_name": "google_drive",
        "display_name": "Google Drive",
        "category": "Google Workspace",
        "description": "Search, upload, download, and share files.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/drive.file",
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Index intake documents and contracts for workflow extraction",
            "Archive generated reports and case briefs in shared folders",
            "Retrieve client assets for campaign orchestration",
        ],
        "required_fields": [],
        "config_fields": ["default_folder_id"],
        "capabilities": [
            {"id": "drive.read", "name": "Read Drive Files", "desc": "Search and download files from Google Drive", "risk": "low"},
            {"id": "drive.write", "name": "Upload Files", "desc": "Save generated reports and assets to Drive", "risk": "low"},
        ],
    },
    {
        "tool_name": "google_docs",
        "display_name": "Google Docs",
        "category": "Google Workspace",
        "description": "Read, draft, and edit docs.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["docs.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/documents",
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Summarize this case brief and list open action items",
            "Draft an investor or partnership update from weekly metrics",
            "Generate a structured SOP or onboarding guide in Docs",
        ],
        "required_fields": [],
        "config_fields": [],
        "capabilities": [
            {"id": "docs.read", "name": "Read Documents", "desc": "Extract text and structure from Google Docs", "risk": "low"},
            {"id": "docs.write", "name": "Create & Edit Docs", "desc": "Draft and update Google Docs", "risk": "medium"},
        ],
    },
    {
        "tool_name": "google_sheets",
        "display_name": "Google Sheets",
        "category": "Google Workspace",
        "description": "Read, write, and format spreadsheets.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["sheets.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Log qualified leads and deal scores into a tracking sheet",
            "Read expense rows and flag policy anomalies",
            "Update inventory health and churn risk tables automatically",
        ],
        "required_fields": [],
        "config_fields": ["default_spreadsheet_id"],
        "capabilities": [
            {"id": "sheets.read", "name": "Read Spreadsheets", "desc": "Read rows and ranges from Google Sheets", "risk": "low"},
            {"id": "sheets.write", "name": "Update Spreadsheets", "desc": "Append and update spreadsheet rows", "risk": "medium"},
        ],
    },
    {
        "tool_name": "google_slides",
        "display_name": "Google Slides",
        "category": "Google Workspace",
        "description": "Read, edit, and export presentations.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["slides.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/presentations",
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Repurpose customer case studies into sales pitch decks",
            "Update quarterly board slides with live pipeline metrics",
            "Extract talking points and notes from existing decks",
        ],
        "required_fields": [],
        "config_fields": [],
        "capabilities": [
            {"id": "slides.read", "name": "Read Presentations", "desc": "Read slide text and speaker notes", "risk": "low"},
            {"id": "slides.write", "name": "Edit Presentations", "desc": "Create and update presentation slides", "risk": "medium"},
        ],
    },
    {
        "tool_name": "google_meet",
        "display_name": "Google Meet",
        "category": "Google Workspace",
        "description": "Capture meeting spaces, transcripts, and follow-up summaries.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["meet.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/meetings.space.readonly",
            "https://www.googleapis.com/auth/calendar.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Capture meeting transcripts and extract action items",
            "Generate follow-up emails after client discovery calls",
            "Sync meeting intelligence directly to CRM deals",
        ],
        "required_fields": [],
        "config_fields": [],
        "capabilities": [
            {"id": "meet.read", "name": "Read Meeting Spaces", "desc": "Access Google Meet conference records", "risk": "low"},
            {"id": "meet.transcript.read", "name": "Read Transcripts", "desc": "Fetch meeting transcripts and recordings", "risk": "low"},
        ],
    },
    {
        "tool_name": "google_tasks",
        "display_name": "Google Tasks",
        "category": "Google Workspace",
        "description": "Create, track, and complete follow-up tasks and checklists.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["tasks.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/tasks",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Convert email action items into tracked Google Tasks",
            "Assign follow-up reminders after client onboarding calls",
            "Sync daily SLA checklists with workspace owners",
        ],
        "required_fields": [],
        "config_fields": [],
        "capabilities": [
            {"id": "tasks.read", "name": "Read Tasks", "desc": "List task lists and pending action items", "risk": "low"},
            {"id": "tasks.write", "name": "Manage Tasks", "desc": "Create and complete tasks", "risk": "low"},
        ],
    },
    {
        "tool_name": "google_contacts",
        "display_name": "Google Contacts",
        "category": "Google Workspace",
        "description": "Look up client contacts, emails, and organization details.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["people.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/contacts.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Enrich inbound leads with existing Google Contacts context",
            "Resolve recipient names and phone numbers before outreach",
            "Check stakeholder details for account-based campaigns",
        ],
        "required_fields": [],
        "config_fields": [],
        "capabilities": [
            {"id": "contacts.read", "name": "Read Contacts", "desc": "Search and read Google Contacts directory", "risk": "low"},
        ],
    },
    {
        "tool_name": "google_forms",
        "display_name": "Google Forms",
        "category": "Google Workspace",
        "description": "Read intake forms, surveys, and client questionnaire responses.",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["forms.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/forms.responses.readonly",
            "https://www.googleapis.com/auth/forms.body.readonly",
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Triage new patient or client intake form submissions",
            "Extract structured answers from onboarding questionnaires",
            "Route qualified survey leads to sales workflows",
        ],
        "required_fields": [],
        "config_fields": [],
        "capabilities": [
            {"id": "forms.read", "name": "Read Forms & Responses", "desc": "Fetch form structure and submissions", "risk": "low"},
        ],
    },
    {
        "tool_name": "youtube",
        "display_name": "YouTube",
        "category": "Google Workspace",
        "description": "Read channel videos and stats, and upload or schedule campaign videos (connect separately from Workspace).",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/youtube.readonly",
            "https://www.googleapis.com/auth/yt-analytics.readonly",
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Repurpose YouTube videos into social and blog campaigns",
            "Monitor channel growth metrics for weekly founder briefs",
            "Note: Google restricts combining YouTube and Drive scopes in one sign-in",
        ],
        "required_fields": [],
        "config_fields": [],
        "capabilities": [
            {"id": "youtube.read", "name": "Read Channel & Videos", "desc": "Fetch channel stats and uploaded videos", "risk": "low"},
            {"id": "youtube.upload", "name": "Upload & Schedule Videos", "desc": "Upload campaign videos and set a YouTube publish time", "risk": "medium"},
        ],
    },
    {
        "tool_name": "google_analytics",
        "display_name": "Google Analytics",
        "category": "Google Workspace",
        "description": "Pull GA4 website traffic and conversions (connect separately).",
        "auth_type": "oauth2",
        "oauth_provider": "google",
        "domains": ["analyticsadmin.googleapis.com", "analyticsdata.googleapis.com", "www.googleapis.com"],
        "oauth_scopes": [
            "https://www.googleapis.com/auth/analytics.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
        "examples": [
            "Include live GA4 traffic and conversion trends in founder briefs",
            "Track landing page performance for launch campaigns",
            "Detect sudden traffic drops or funnel anomalies",
        ],
        "required_fields": [],
        "config_fields": ["property_id"],
        "capabilities": [
            {"id": "analytics.read", "name": "Read GA4 Reports", "desc": "Query GA4 properties and traffic metrics", "risk": "low"},
        ],
    },

    # ── AI & Models (API Keys) ────────────────────────────────────────────────
    {
        "tool_name": "gemini",
        "display_name": "Gemini API",
        "category": "AI & Models",
        "description": "Run reasoning, extraction, and multimodal workflows with Google Gemini.",
        "auth_type": "api_key",
        "domains": ["generativelanguage.googleapis.com"],
        "examples": [
            "Power multi-agent consensus and workflow reasoning",
            "Extract structured JSON from invoices and intake forms",
            "Draft personalized outreach and executive briefs",
        ],
        "required_fields": ["api_key"],
        "config_fields": ["default_model"],
        "capabilities": [
            {"id": "llm.generate", "name": "Text & Multimodal Generation", "desc": "Run Gemini models across workflow nodes", "risk": "low"},
        ],
    },
    {
        "tool_name": "openai",
        "display_name": "OpenAI",
        "category": "AI & Models",
        "description": "Power GPT-4o agents, structured extraction, and embeddings.",
        "auth_type": "api_key",
        "domains": ["api.openai.com"],
        "examples": [
            "Run GPT-4o reasoning and tool-calling workflow steps",
            "Generate semantic embeddings for knowledge retrieval",
            "Verify and cross-check agent outputs in consensus mode",
        ],
        "required_fields": ["api_key"],
        "config_fields": ["default_model"],
        "capabilities": [
            {"id": "llm.generate", "name": "GPT Inference", "desc": "Execute OpenAI chat and embedding models", "risk": "low"},
        ],
    },
    {
        "tool_name": "anthropic",
        "display_name": "Anthropic Claude",
        "category": "AI & Models",
        "description": "Use Claude models for deep analysis, compliance, and synthesis.",
        "auth_type": "api_key",
        "domains": ["api.anthropic.com"],
        "examples": [
            "Analyze legal briefs and compliance policies with high accuracy",
            "Draft nuanced customer communication and executive summaries",
            "Perform long-context document review and verification",
        ],
        "required_fields": ["api_key"],
        "config_fields": ["default_model"],
        "capabilities": [
            {"id": "llm.generate", "name": "Claude Inference", "desc": "Execute Anthropic Claude models", "risk": "low"},
        ],
    },
    {
        "tool_name": "groq",
        "display_name": "Groq",
        "category": "AI & Models",
        "description": "Ultra-fast LPU inference for real-time classification and triage.",
        "auth_type": "api_key",
        "domains": ["api.groq.com"],
        "examples": [
            "Classify incoming support tickets in milliseconds",
            "Route high-volume lead signals with low latency",
            "Run fast pre-screening checks before heavy reasoning",
        ],
        "required_fields": ["api_key"],
        "config_fields": ["default_model"],
        "capabilities": [
            {"id": "llm.generate", "name": "Fast Inference", "desc": "Execute Groq-hosted models", "risk": "low"},
        ],
    },

    # ── Messaging & Collaboration ─────────────────────────────────────────────
    {
        "tool_name": "slack",
        "display_name": "Slack",
        "category": "Messaging & Collaboration",
        "description": "Post real-time alerts, escalation approvals, and channel updates.",
        "auth_type": "bot_token",
        "domains": ["slack.com"],
        "examples": [
            "Send urgent churn or SLA escalation alerts to #ops-alerts",
            "Post human-in-the-loop approval requests to team channels",
            "Read channel threads to trigger automated triage workflows",
        ],
        "required_fields": ["bot_token"],
        "config_fields": ["cs_alerts_channel", "sales_channel"],
        "capabilities": [
            {"id": "slack.post_message", "name": "Post Messages", "desc": "Post notifications to Slack channels", "risk": "low"},
            {"id": "slack.post_alert", "name": "Post Risk Escalations", "desc": "Send urgent escalation alerts to team", "risk": "medium"},
            {"id": "slack.read_history", "name": "Read Channel History", "desc": "Monitor channel inquiries and replies", "risk": "low"},
        ],
    },
    {
        "tool_name": "telegram",
        "display_name": "Telegram",
        "category": "Messaging & Collaboration",
        "description": "Run autonomous customer support and alert bots on Telegram.",
        "auth_type": "bot_token",
        "domains": ["api.telegram.org"],
        "examples": [
            "Deliver instant workflow completion alerts to founders",
            "Handle inbound customer questions via Telegram bot",
            "Send daily growth and revenue digest messages",
        ],
        "required_fields": ["bot_token"],
        "config_fields": ["default_chat_id"],
        "capabilities": [
            {"id": "telegram.send_message", "name": "Send Bot Messages", "desc": "Send notifications via Telegram Bot API", "risk": "low"},
        ],
    },

    # ── CRM, Billing & Operations ─────────────────────────────────────────────
    {
        "tool_name": "hubspot",
        "display_name": "HubSpot CRM",
        "category": "CRM, Billing & Operations",
        "description": "Sync customer accounts, lead contacts, and pipeline deals.",
        "auth_type": "api_key",
        "domains": ["api.hubapi.com"],
        "examples": [
            "Enrich inbound leads and create qualified HubSpot contacts",
            "Update deal stages automatically after demo calls",
            "Monitor pipeline velocity and flag stalled accounts",
        ],
        "required_fields": ["api_key"],
        "config_fields": ["pipeline_id"],
        "capabilities": [
            {"id": "hubspot.read_contacts", "name": "Read Contacts & Deals", "desc": "Fetch CRM contacts and pipeline status", "risk": "low"},
            {"id": "hubspot.create_contact", "name": "Create Leads/Contacts", "desc": "Add new leads to HubSpot CRM", "risk": "low"},
            {"id": "hubspot.update_deal", "name": "Update Pipeline Deals", "desc": "Update deal stages and values", "risk": "medium"},
        ],
    },
    {
        "tool_name": "stripe",
        "display_name": "Stripe",
        "category": "CRM, Billing & Operations",
        "description": "Retrieve subscription status, invoice data, and billing events.",
        "auth_type": "api_key",
        "domains": ["api.stripe.com"],
        "examples": [
            "Check customer ARR and subscription health before outreach",
            "Identify overdue invoices and trigger billing follow-ups",
            "Feed live revenue metrics into weekly founder briefs",
        ],
        "required_fields": ["secret_key"],
        "config_fields": [],
        "capabilities": [
            {"id": "stripe.read_customers", "name": "Read Customer Accounts", "desc": "Access customer payment profiles", "risk": "low"},
            {"id": "stripe.read_subscriptions", "name": "Read Subscriptions", "desc": "Check subscription tiers and status", "risk": "low"},
            {"id": "stripe.read_invoices", "name": "Read Billing Invoices", "desc": "Retrieve invoice histories and payments", "risk": "low"},
        ],
    },
    {
        "tool_name": "recall_ai",
        "display_name": "Recall.ai",
        "category": "CRM, Billing & Operations",
        "description": "Join live Meet, Zoom, and Teams calls to capture transcripts.",
        "auth_type": "api_key",
        "domains": ["us-west-2.recall.ai"],
        "examples": [
            "Dispatch a meeting bot to record and transcribe live calls",
            "Generate structured meeting summaries and next steps",
            "Trigger post-call follow-up workflows automatically",
        ],
        "required_fields": ["api_key"],
        "config_fields": ["region"],
        "capabilities": [
            {"id": "recall.bot_join", "name": "Dispatch Meeting Bot", "desc": "Send transcription bot to live meetings", "risk": "medium"},
        ],
    },
    {
        "tool_name": "serper",
        "display_name": "Serper Search",
        "category": "CRM, Billing & Operations",
        "description": "Real-time Google Search grounding for research and enrichment.",
        "auth_type": "api_key",
        "domains": ["google.serper.dev"],
        "examples": [
            "Research prospect companies and recent news before outreach",
            "Verify market pricing and competitor updates in real time",
            "Ground AI research agents with live web search results",
        ],
        "required_fields": ["api_key"],
        "config_fields": [],
        "capabilities": [
            {"id": "search.web", "name": "Web Search", "desc": "Run real-time Google Search queries", "risk": "low"},
        ],
    },
    {
        "tool_name": "rest_api",
        "display_name": "Custom REST API",
        "category": "CRM, Billing & Operations",
        "description": "Connect internal webhooks and custom business REST endpoints.",
        "auth_type": "api_key",
        "domains": [],
        "examples": [
            "Push workflow outputs to internal ERP or webhook endpoints",
            "Query proprietary customer or inventory databases via REST",
            "Trigger external automations with signed API requests",
        ],
        "required_fields": ["base_url", "api_key"],
        "config_fields": ["auth_header", "auth_prefix"],
        "capabilities": [
            {"id": "rest.get_resource", "name": "GET Resource Endpoints", "desc": "Query custom REST endpoints", "risk": "low"},
            {"id": "rest.post_resource", "name": "POST Resource Endpoints", "desc": "Write data to custom REST endpoints", "risk": "medium"},
        ],
    },
]


GOOGLE_TOOL_SCOPES = {
    "gmail": [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.modify",
    ],
    "google_calendar": [
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/calendar.readonly",
    ],
    "google_drive": [
        "https://www.googleapis.com/auth/drive.file",
        "https://www.googleapis.com/auth/drive.readonly",
    ],
    "google_docs": [
        "https://www.googleapis.com/auth/documents",
        "https://www.googleapis.com/auth/drive.readonly",
    ],
    "google_sheets": [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive.readonly",
    ],
    "google_slides": [
        "https://www.googleapis.com/auth/presentations",
        "https://www.googleapis.com/auth/drive.readonly",
    ],
    "google_meet": [
        "https://www.googleapis.com/auth/meetings.space.readonly",
        "https://www.googleapis.com/auth/calendar.readonly",
    ],
    "google_tasks": [
        "https://www.googleapis.com/auth/tasks",
    ],
    "google_contacts": [
        "https://www.googleapis.com/auth/contacts.readonly",
    ],
    "google_forms": [
        "https://www.googleapis.com/auth/forms.responses.readonly",
        "https://www.googleapis.com/auth/forms.body.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    ],
    "youtube": [
        "https://www.googleapis.com/auth/youtube.readonly",
        "https://www.googleapis.com/auth/yt-analytics.readonly",
        "https://www.googleapis.com/auth/youtube.upload",
    ],
    "google_analytics": [
        "https://www.googleapis.com/auth/analytics.readonly",
    ],
    "google_workspace": [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.modify",
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/calendar.readonly",
        "https://www.googleapis.com/auth/drive.file",
        "https://www.googleapis.com/auth/drive.readonly",
        "https://www.googleapis.com/auth/documents",
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/presentations",
        "https://www.googleapis.com/auth/meetings.space.readonly",
        "https://www.googleapis.com/auth/tasks",
        "https://www.googleapis.com/auth/contacts.readonly",
        "https://www.googleapis.com/auth/forms.responses.readonly",
    ],
}


class ConnectToolRequest(BaseModel):
    tool_name: str
    display_name: Optional[str] = None
    credentials: dict = Field(default_factory=dict)
    config: dict = Field(default_factory=dict)


class UpdateToolRequest(BaseModel):
    display_name: Optional[str] = None
    credentials: Optional[dict] = None
    config: Optional[dict] = None


class GoogleOAuthExchangeRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=2048)
    redirect_uri: str = Field(..., min_length=8, max_length=512)
    tool_name: Optional[str] = None
    state: Optional[str] = None


WORKSPACE_SUBTOOLS: dict[str, str] = {
    "gmail": "gmail",
    "google_calendar": "calendar",
    "google_drive": "drive",
    "google_docs": "documents",
    "google_sheets": "spreadsheets",
    "google_slides": "presentations",
    "google_meet": "meetings",
    "google_tasks": "tasks",
    "google_contacts": "contacts",
    "google_forms": "forms",
}

GOOGLE_REQUIRED_SCOPE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "gmail": ("auth/gmail.", "mail.google.com"),
    "google_calendar": ("auth/calendar",),
    "google_drive": ("auth/drive",),
    "google_docs": ("auth/documents",),
    "google_sheets": ("auth/spreadsheets",),
    "google_slides": ("auth/presentations",),
    "google_meet": ("auth/meetings", "auth/calendar"),
    "google_tasks": ("auth/tasks",),
    "google_contacts": ("auth/contacts",),
    "google_forms": ("auth/forms",),
    "youtube": ("auth/youtube",),
    "google_analytics": ("auth/analytics",),
}


def _normalize_google_scopes(raw_scopes: Any) -> list[str]:
    if isinstance(raw_scopes, (list, tuple, set)):
        return [str(s).strip() for s in raw_scopes if str(s).strip()]
    return [s.strip() for s in str(raw_scopes or "").split() if s.strip()]


def _matched_workspace_apps(raw_scopes: Any) -> list[str]:
    scopes_str = " ".join(_normalize_google_scopes(raw_scopes)).lower()
    if not scopes_str:
        return []
    return [wt for wt, kw in WORKSPACE_SUBTOOLS.items() if kw in scopes_str]


def _has_required_google_scopes(tool_name: str, raw_scopes: Any) -> bool:
    t = (tool_name or "").lower().strip()
    scopes = _normalize_google_scopes(raw_scopes)
    if not scopes:
        # If scopes string wasn't cached, do not fail statically — rely on live API verification
        return True
    if t == "google_workspace":
        return len(_matched_workspace_apps(scopes)) > 0
    keywords = GOOGLE_REQUIRED_SCOPE_KEYWORDS.get(t)
    if not keywords:
        return True
    scopes_str = " ".join(scopes).lower()
    return any(k in scopes_str for k in keywords)


CONNECTIONS_CACHE_PREFIX = "cache:connections:v5:"
CONNECTIONS_CACHE_TTL = 300        # 5 minutes in Redis; updated write-through by WS sweep
HEALTH_FRESH_TTL_SECONDS = 300     # Treat live checks < 5 min old as fresh (SWR)
_active_org_sweeps: dict[str, asyncio.Task] = {}


async def _invalidate_connections_cache(org_id: str) -> None:
    for prefix in (
        "cache:connections:",
        "cache:connections:v2:",
        "cache:connections:v3:",
        "cache:connections:v4:",
        CONNECTIONS_CACHE_PREFIX,
    ):
        await redis_cache.delete(f"{prefix}{org_id}")


def _format_exc(exc: Exception) -> str:
    msg = str(exc).strip()
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


def _is_permanent_auth_failure(msg: str) -> bool:
    low = (msg or "").lower()
    permanent_markers = (
        "expired or revoked",
        "invalid",
        "rejected",
        "missing required google permissions",
        "no google workspace app permissions",
        "permission denied",
        "insufficient",
        "disabled in your google cloud project",
        "unauthorized",
        "forbidden",
        "failed to decrypt",
        "missing ",
    )
    return any(m in low for m in permanent_markers)


def _is_health_fresh(conn: Any, ttl_seconds: int = HEALTH_FRESH_TTL_SECONDS) -> bool:
    ts = getattr(conn, "last_tested_at", None)
    if not ts:
        return False
    aware_ts = ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    age = (datetime.now(timezone.utc) - aware_ts).total_seconds()
    return age < ttl_seconds


def _serialize_connection_item(
    conn: Any,
    auth_info: dict[str, Any],
    checking: bool = False,
    effective_status: Optional[str] = None,
) -> dict[str, Any]:
    catalog_item = next((item for item in AVAILABLE_CONNECTORS if item["tool_name"] == conn.tool_name), None)
    capabilities = catalog_item.get("capabilities", []) if catalog_item else []
    safe_config = {
        k: v for k, v in (conn.config or {}).items()
        if k not in ("connected_email", "sender_alias") or v != "workspace@isolate.ai"
    }
    if auth_info.get("account_email"):
        safe_config["connected_email"] = auth_info["account_email"]

    st = effective_status or auth_info.get("effective_status") or conn.status or "connected"
    if checking and st != "error":
        health_state = "checking"
    elif st == "connected":
        health_state = "verified"
    else:
        health_state = st

    return {
        "id": str(conn.id),
        "tool_name": conn.tool_name,
        "display_name": conn.display_name or conn.tool_name.title(),
        "status": st,
        "health_state": "checking" if checking else health_state,
        "checking": bool(checking),
        "auth_verified": st == "connected" and not checking,
        "account_email": auth_info.get("account_email"),
        "has_refresh_token": auth_info.get("has_refresh_token", False),
        "granted_scopes": auth_info.get("granted_scopes", []),
        "config": safe_config,
        "capabilities": capabilities,
        "last_tested_at": conn.last_tested_at.isoformat() if conn.last_tested_at else None,
        "created_at": conn.created_at.isoformat() if conn.created_at else None,
    }

ALLOWED_RECALL_REGIONS = {"us-west-2", "us-east-1", "eu-central-1", "ap-northeast-1"}
OAUTH_STATE_TTL_SECONDS = 900


def _get_oauth_hmac_key() -> bytes:
    key = os.getenv("SECRET_KEY") or os.getenv("VAULT_ENCRYPTION_KEY")
    if not key:
        raise HTTPException(status_code=500, detail="Server OAuth signing key is not configured.")
    return key.encode("utf-8")


def _sign_oauth_state(org_id: str, user_id: str, tool_name: str) -> str:
    import base64
    import json
    import time

    payload = {
        "org_id": org_id,
        "user_id": user_id,
        "tool_name": tool_name,
        "ts": int(time.time()),
        "nonce": uuid.uuid4().hex[:16],
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("utf-8")
    sig = hmac.new(_get_oauth_hmac_key(), b64.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


async def _verify_oauth_state(state: str, expected_org_id: str, expected_user_id: str) -> dict[str, Any]:
    import base64
    import json
    import time

    if not state or "." not in state:
        raise HTTPException(status_code=400, detail="Invalid or missing OAuth state parameter.")

    b64, sig = state.rsplit(".", 1)
    expected_sig = hmac.new(_get_oauth_hmac_key(), b64.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        log.warning("OAuth state HMAC verification failed")
        raise HTTPException(status_code=400, detail="OAuth state signature mismatch.")

    try:
        padded = b64 + "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Malformed OAuth state payload.")

    ts = int(payload.get("ts") or 0)
    if time.time() - ts > OAUTH_STATE_TTL_SECONDS:
        raise HTTPException(status_code=400, detail="OAuth session expired. Please try connecting again.")

    if str(payload.get("org_id") or "") != str(expected_org_id or ""):
        raise HTTPException(status_code=403, detail="OAuth state organization mismatch.")

    if expected_user_id and payload.get("user_id") and str(payload.get("user_id")) != str(expected_user_id):
        raise HTTPException(status_code=403, detail="OAuth state user mismatch.")

    # Replay protection: reject reused nonces
    nonce = payload.get("nonce")
    if not nonce:
        raise HTTPException(status_code=400, detail="Missing OAuth state nonce.")
    nonce_key = f"oauth:used_nonce:{nonce}"
    if await redis_cache.get(nonce_key):
        raise HTTPException(status_code=400, detail="OAuth state has already been used.")
    await redis_cache.set(nonce_key, "1", ttl=OAUTH_STATE_TTL_SECONDS)

    return payload


def _validate_redirect_uri(redirect_uri: str) -> str:
    """Ensure redirect_uri points strictly to an allowlisted frontend origin and integration path."""
    parsed = urllib.parse.urlparse(redirect_uri or "")
    origin = f"{parsed.scheme}://{parsed.netloc}".lower()
    allowed_origins = {
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://smb-flow.vercel.app",
    }
    extra = os.getenv("ALLOWED_OAUTH_REDIRECT_ORIGINS", "")
    for item in extra.split(","):
        if item.strip():
            allowed_origins.add(item.strip().rstrip("/").lower())

    is_allowed_vercel = parsed.netloc.lower().endswith(".vercel.app") and parsed.scheme in ("https", "http")

    allowed_paths = {"/integrations", "/setup/connections", "/settings/integrations"}
    if (origin not in allowed_origins and not is_allowed_vercel) or parsed.path.rstrip("/") not in allowed_paths:
        raise HTTPException(
            status_code=400,
            detail=f"Disallowed OAuth redirect_uri '{redirect_uri}'. Must target an authorized app origin.",
        )
    return redirect_uri


def _validate_safe_external_url(url: str) -> str:
    """Block SSRF attempts targeting loopback, link-local (169.254.x.x), or RFC1918 private networks."""
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme != "https":
        raise HTTPException(status_code=400, detail="Custom REST endpoints must use HTTPS.")
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "metadata.google.internal"}:
        raise HTTPException(status_code=400, detail="Private or loopback hostnames are not allowed.")

    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise HTTPException(status_code=400, detail=f"Could not resolve external hostname '{host}'.")

    for info in infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise HTTPException(
                status_code=400,
                detail="Access to private, loopback, or link-local IP addresses is blocked.",
            )
    return url.rstrip("/")


def _sanitize_google_error(service_label: str, status_code: int, body_text: str) -> str:
    """Convert raw Google API errors into clean, safe messages without leaking internal payloads."""
    low = (body_text or "").lower()
    if status_code == 401 or "invalid_token" in low:
        return f"{service_label} token expired or revoked. Please reconnect."
    if status_code == 403 and ("has not been used in project" in low or "is disabled" in low):
        return f"{service_label} service is unavailable. Please verify account access or reconnect."
    if status_code == 403 and ("insufficient" in low or "scope" in low):
        return f"Missing permissions for {service_label}. Reconnect to grant access."
    if status_code == 403:
        return f"{service_label} access denied (403)."
    return f"{service_label} check failed (HTTP {status_code})."


async def _verify_google_tool(tool_name: str, access_token: str, include_preview: bool = True) -> tuple[bool, str, dict]:
    """Run a live API verification call + structured read preview for a specific Google Workspace tool."""
    import httpx

    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=15) as client:
        if tool_name == "gmail":
            r = await client.get("https://gmail.googleapis.com/gmail/v1/users/me/profile", headers=headers)
            if r.status_code != 200:
                return False, _sanitize_google_error("Gmail", r.status_code, r.text), {}
            data = r.json()
            details = await build_gmail_preview(client, headers, data, include_preview=include_preview)
            return True, f"Verified Gmail ({data.get('emailAddress', 'connected')})", details

        elif tool_name == "google_calendar":
            r = await client.get("https://www.googleapis.com/calendar/v3/users/me/calendarList?maxResults=5", headers=headers)
            if r.status_code != 200:
                return False, _sanitize_google_error("Google Calendar", r.status_code, r.text), {}
            items = r.json().get("items", [])
            details = await build_calendar_preview(client, headers, items, include_preview=include_preview)
            return True, f"Verified Google Calendar ({len(items)} calendar(s) accessible)", details

        elif tool_name in ("google_drive", "google_docs", "google_sheets", "google_slides", "google_forms"):
            r = await client.get("https://www.googleapis.com/drive/v3/about?fields=user(emailAddress,displayName),storageQuota", headers=headers)
            if r.status_code != 200:
                return False, _sanitize_google_error(tool_name.replace("_", " ").title(), r.status_code, r.text), {}
            about_data = r.json()
            u = about_data.get("user", {})
            details = await build_drive_family_preview(client, headers, tool_name, about_data, include_preview=include_preview)
            return True, f"Verified {tool_name.replace('_', ' ').title()} ({u.get('emailAddress', 'connected')})", details

        elif tool_name == "google_meet":
            r = await client.get("https://www.googleapis.com/calendar/v3/users/me/calendarList?maxResults=1", headers=headers)
            if r.status_code == 200:
                details = await build_meet_preview(client, headers, include_preview=include_preview)
                return True, "Verified Google Meet & Calendar access", details
            ti = await client.get(f"https://oauth2.googleapis.com/tokeninfo?access_token={access_token}")
            if ti.status_code == 200:
                ti_scopes = _normalize_google_scopes(ti.json().get("scope", ""))
                if _has_required_google_scopes("google_meet", ti_scopes):
                    return True, "Verified Google Meet OAuth", {
                        "external_url": "https://meet.google.com",
                        "external_label": "Open Meet",
                        "preview": {"view_type": "meet", "metrics": [{"label": "Video Provider", "value": "Google Meet"}], "items": []},
                    }
                return False, "Google Meet permissions were not granted on this token. Click Reconnect to authorize Google Meet.", {}
            return False, _sanitize_google_error("Google Meet", r.status_code, r.text), {}

        elif tool_name == "google_tasks":
            r = await client.get("https://tasks.googleapis.com/tasks/v1/users/@me/lists?maxResults=5", headers=headers)
            if r.status_code != 200:
                return False, _sanitize_google_error("Google Tasks", r.status_code, r.text), {}
            lists = r.json().get("items", [])
            details = await build_tasks_preview(client, headers, lists, include_preview=include_preview)
            return True, f"Verified Google Tasks ({len(lists)} list(s))", details

        elif tool_name == "google_contacts":
            r = await client.get(
                "https://people.googleapis.com/v1/people/me/connections",
                params={"personFields": "names,emailAddresses,phoneNumbers,organizations", "pageSize": 5},
                headers=headers,
            )
            if r.status_code != 200:
                return False, _sanitize_google_error("Google Contacts", r.status_code, r.text), {}
            conns = r.json().get("connections", [])
            details = await build_contacts_preview(conns)
            return True, f"Verified Google Contacts ({len(conns)} contact(s) loaded)", details

        elif tool_name == "youtube":
            r = await client.get(
                "https://www.googleapis.com/youtube/v3/channels",
                params={"part": "snippet,statistics,contentDetails", "mine": "true"},
                headers=headers,
            )
            if r.status_code != 200:
                return False, _sanitize_google_error("YouTube", r.status_code, r.text), {}
            items = r.json().get("items", [])
            details = await build_youtube_preview(client, headers, items, include_preview=include_preview)
            return True, f"Verified YouTube ({len(items)} channel(s))", details

        elif tool_name == "google_analytics":
            r = await client.get("https://analyticsadmin.googleapis.com/v1beta/accountSummaries?pageSize=5", headers=headers)
            if r.status_code != 200:
                return False, _sanitize_google_error("Google Analytics", r.status_code, r.text), {}
            summaries = r.json().get("accountSummaries", [])
            details = await build_analytics_preview(client, headers, summaries, include_preview=include_preview)
            return True, f"Verified Google Analytics ({len(summaries)} account(s))", details

        elif tool_name == "google_workspace":
            # Verify actual granted Google Workspace API scopes on Google's tokeninfo endpoint
            # (never treat login-only openid/userinfo tokens as connected Google Workspace).
            ti = await client.get(f"https://oauth2.googleapis.com/tokeninfo?access_token={access_token}")
            if ti.status_code != 200:
                return False, "Google Workspace OAuth session expired or invalid. Please reconnect.", {}
            ti_data = ti.json()
            granted = _normalize_google_scopes(ti_data.get("scope", ""))
            matched_apps = _matched_workspace_apps(granted)
            if not matched_apps:
                return (
                    False,
                    "No Google Workspace app permissions granted (login-only session). Click Reconnect to authorize Gmail, Calendar, Drive, Docs, Sheets & Meet.",
                    {"email": ti_data.get("email"), "matched_apps": []},
                )

            email = ti_data.get("email")
            if not email:
                ui = await client.get("https://www.googleapis.com/oauth2/v2/userinfo", headers=headers)
                if ui.status_code == 200:
                    email = ui.json().get("email")

            subtool_labels = [
                (item["tool_name"], item["display_name"])
                for item in AVAILABLE_CONNECTORS
                if item["tool_name"] in WORKSPACE_SUBTOOLS
            ]
            details = await build_workspace_preview(
                client, headers, email, matched_apps, subtool_labels, include_preview=include_preview
            )
            app_count = len(matched_apps)
            total_apps = len(WORKSPACE_SUBTOOLS)
            summary = f"Verified Google Workspace ({app_count}/{total_apps} apps"
            if email:
                summary += f" · {email}"
            summary += ")"
            return True, summary, {
                "email": email,
                "matched_apps": matched_apps,
                "matched_count": app_count,
                "total_apps": total_apps,
                **details,
            }

        else:
            r = await client.get("https://www.googleapis.com/oauth2/v2/userinfo", headers=headers)
            if r.status_code == 200:
                return True, f"Verified Google Account ({r.json().get('email', '')})", r.json()
            return False, f"Google UserInfo returned {r.status_code}", {}


async def _verify_api_key_tool(tool_name: str, creds: dict, config: dict) -> tuple[bool, str, dict]:
    """Run a live API verification call for API-key and bot-token tools."""
    t = (tool_name or "").lower()
    if t == "recall_ai":
        key = (creds.get("api_key") or "").strip()
        if not key:
            return False, "Missing Recall.ai API key", {}
        region = (config.get("region") or "us-west-2").strip().lower()
        if region not in ALLOWED_RECALL_REGIONS:
            return False, f"Invalid Recall.ai region '{region}'. Allowed: {', '.join(sorted(ALLOWED_RECALL_REGIONS))}", {}

    safe_url = None
    if t not in ("gemini", "openai", "anthropic", "groq", "telegram", "serper", "recall_ai", "slack", "hubspot", "stripe"):
        base_url = (creds.get("base_url") or config.get("base_url") or "").strip()
        safe_url = _validate_safe_external_url(base_url)

    return await verify_api_key_with_preview(t, creds, config, safe_external_url=safe_url)


@router.get("/oauth/google/authorize")
async def get_google_oauth_authorize_url(
    redirect_uri: Optional[str] = "http://localhost:5173/integrations",
    tool_name: Optional[str] = "gmail",
    scopes: Optional[str] = None,
    current_user: TokenData = Depends(require_authenticated_user),
):
    """Generate Google OAuth authorization URL with HMAC-signed CSRF state and strict redirect allowlist."""
    from dotenv import load_dotenv

    load_dotenv(override=True)
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    if not client_id:
        raise HTTPException(
            status_code=400,
            detail="GOOGLE_CLIENT_ID is not configured on the server. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to SMBFlow/.env."
        )

    validated_redirect = _validate_redirect_uri(redirect_uri or "http://localhost:5173/integrations")
    target_tool = (tool_name or "gmail").lower().strip()
    scope_mapping = {
        "email": GOOGLE_TOOL_SCOPES["gmail"],
        "gmail": GOOGLE_TOOL_SCOPES["gmail"],
        "calendar": GOOGLE_TOOL_SCOPES["google_calendar"],
        "google_calendar": GOOGLE_TOOL_SCOPES["google_calendar"],
        "drive": GOOGLE_TOOL_SCOPES["google_drive"],
        "google_drive": GOOGLE_TOOL_SCOPES["google_drive"],
        "docs": GOOGLE_TOOL_SCOPES["google_docs"],
        "google_docs": GOOGLE_TOOL_SCOPES["google_docs"],
        "sheets": GOOGLE_TOOL_SCOPES["google_sheets"],
        "google_sheets": GOOGLE_TOOL_SCOPES["google_sheets"],
        "slides": GOOGLE_TOOL_SCOPES["google_slides"],
        "google_slides": GOOGLE_TOOL_SCOPES["google_slides"],
        "meet": GOOGLE_TOOL_SCOPES["google_meet"],
        "google_meet": GOOGLE_TOOL_SCOPES["google_meet"],
        "tasks": GOOGLE_TOOL_SCOPES["google_tasks"],
        "google_tasks": GOOGLE_TOOL_SCOPES["google_tasks"],
        "contacts": GOOGLE_TOOL_SCOPES["google_contacts"],
        "google_contacts": GOOGLE_TOOL_SCOPES["google_contacts"],
        "forms": GOOGLE_TOOL_SCOPES["google_forms"],
        "google_forms": GOOGLE_TOOL_SCOPES["google_forms"],
        "youtube": GOOGLE_TOOL_SCOPES["youtube"],
        "analytics": GOOGLE_TOOL_SCOPES["google_analytics"],
        "google_analytics": GOOGLE_TOOL_SCOPES["google_analytics"],
        "google_workspace": GOOGLE_TOOL_SCOPES["google_workspace"],
    }

    if target_tool not in scope_mapping:
        raise HTTPException(status_code=400, detail=f"Unsupported Google integration '{target_tool}'.")

    resolved_scopes = {
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/userinfo.profile",
        "openid",
    }

    if scopes:
        requested_list = [s.strip() for s in scopes.split(",") if s.strip()]
        for req in requested_list:
            low = req.lower()
            if low in scope_mapping:
                resolved_scopes.update(scope_mapping[low])
            elif req.startswith("https://www.googleapis.com/auth/"):
                resolved_scopes.add(req)
    else:
        resolved_scopes.update(scope_mapping[target_tool])

    org_id = str(current_user.organization_id or current_user.tenant_id or "")
    user_id = str(current_user.user_id or "")
    state_data = _sign_oauth_state(org_id=org_id, user_id=user_id, tool_name=target_tool)

    params = {
        "client_id": client_id,
        "redirect_uri": validated_redirect,
        "response_type": "code",
        "scope": " ".join(sorted(resolved_scopes)),
        "access_type": "offline",
        "prompt": "consent",
        "state": state_data,
    }
    url = f"https://accounts.google.com/o/oauth2/v2/auth?{urllib.parse.urlencode(params)}"
    return {"url": url, "redirect_uri": validated_redirect, "tool_name": target_tool, "scopes": sorted(resolved_scopes)}


@router.post("/oauth/google/exchange")
async def exchange_google_oauth_code(
    body: GoogleOAuthExchangeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_authenticated_user),
):
    """Verify HMAC state, exchange Google OAuth code using server-only secrets, and encrypt tokens in vault."""
    import asyncio
    import time
    import httpx
    from sqlalchemy import select
    from db.models.core import ToolConnection

    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        raise HTTPException(status_code=400, detail="Missing organization context")
    org_uuid = uuid.UUID(org_id)

    validated_redirect = _validate_redirect_uri(body.redirect_uri)
    state_payload = await _verify_oauth_state(
        state=body.state or "",
        expected_org_id=str(org_id),
        expected_user_id=str(current_user.user_id or ""),
    )
    target_tool = (state_payload.get("tool_name") or body.tool_name or "gmail").lower().strip()
    if target_tool not in GOOGLE_TOOL_SCOPES:
        target_tool = "gmail"

    from dotenv import load_dotenv
    load_dotenv(override=True)
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise HTTPException(
            status_code=400,
            detail="Google Client ID and Client Secret are required on the server."
        )

    # 1. Exchange code with Google using strictly server-side credentials
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            token_resp = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": body.code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": validated_redirect,
                    "grant_type": "authorization_code",
                }
            )
            if token_resp.status_code != 200:
                err_text = token_resp.text
                log.error("Google token exchange failed", status=token_resp.status_code, error=err_text)
                raise HTTPException(status_code=400, detail=f"Google OAuth exchange failed: {err_text}")

            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            refresh_token = token_data.get("refresh_token")
            expires_in = token_data.get("expires_in", 3600)
            token_type = token_data.get("token_type", "Bearer")
            granted_scopes = token_data.get("scope", "")

            if not access_token:
                raise HTTPException(status_code=400, detail="No access_token returned by Google.")

            # 2. Query real Google user profile & identity (never fall back to login/fake email)
            connected_email = None
            user_display_name = None
            avatar_url = None
            userinfo_resp = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"}
            )
            if userinfo_resp.status_code == 200:
                uinfo = userinfo_resp.json()
                connected_email = uinfo.get("email")
                user_display_name = uinfo.get("name")
                avatar_url = uinfo.get("picture")

            if not connected_email:
                profile_resp = await client.get(
                    "https://gmail.googleapis.com/gmail/v1/users/me/profile",
                    headers={"Authorization": f"Bearer {access_token}"}
                )
                if profile_resp.status_code == 200:
                    connected_email = profile_resp.json().get("emailAddress")

            if not connected_email:
                raise HTTPException(
                    status_code=400,
                    detail="Google OAuth succeeded but did not return a verified email address."
                )
    except HTTPException:
        raise
    except Exception as e:
        log.error("Google token exchange exception", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to connect to Google OAuth service: {str(e)}")

    # 3. Preserve existing refresh_token if Google omitted it on re-consent
    if not refresh_token:
        prev_stmt = select(ToolConnection).where(
            ToolConnection.organization_id == org_uuid,
            ToolConnection.tool_name == target_tool,
        )
        prev_res = await db.execute(prev_stmt)
        prev_conn = prev_res.scalar_one_or_none()
        if prev_conn and prev_conn.encrypted_credentials:
            try:
                prev_creds = decrypt_credentials(prev_conn.encrypted_credentials)
                refresh_token = prev_creds.get("refresh_token")
            except Exception:
                pass

    # Construct credentials (secrets stay encrypted in MultiFernet Vault, never returned in response)
    creds = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_at": time.time() + expires_in,
        "token_type": token_type,
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": granted_scopes,
    }

    config_data = {
        "connected_email": connected_email,
        "sender_alias": connected_email,
        "sender_name": user_display_name,
        "avatar_url": avatar_url,
        "queue_for_approval": True,
        "granted_scopes": granted_scopes,
    }

    # 4. Run live verification for the target Google tool
    is_healthy, verify_msg, verify_details = await _verify_google_tool(target_tool, access_token)
    encrypted = encrypt_credentials(creds)
    catalog_meta = next((item for item in AVAILABLE_CONNECTORS if item["tool_name"] == target_tool), None)
    display_name = catalog_meta["display_name"] if catalog_meta else target_tool.replace("_", " ").title()

    async def _upsert_conn(t_name: str, d_name: str, sub_healthy: bool, sub_msg: str):
        stmt = select(ToolConnection).where(
            ToolConnection.organization_id == org_uuid,
            ToolConnection.tool_name == t_name,
        )
        res = await db.execute(stmt)
        existing = res.scalar_one_or_none()
        if existing:
            existing.status = "connected" if sub_healthy else "error"
            existing.display_name = d_name
            existing.encrypted_credentials = encrypted
            existing.last_tested_at = datetime.utcnow()
            existing.config = {**(existing.config or {}), **config_data, "last_verify_message": sub_msg}
            return existing
        obj = ToolConnection(
            id=uuid.uuid4(),
            organization_id=org_uuid,
            tool_name=t_name,
            display_name=d_name,
            status="connected" if sub_healthy else "error",
            encrypted_credentials=encrypted,
            config={**config_data, "last_verify_message": sub_msg},
            last_tested_at=datetime.utcnow(),
        )
        db.add(obj)
        return obj

    conn_obj = await _upsert_conn(target_tool, display_name, is_healthy, verify_msg)

    # Sync all granted Workspace sub-tools with real per-tool API verification
    if target_tool == "google_workspace":
        config_data["revoked_subtools"] = []
        if conn_obj.config is not None:
            conn_obj.config = {**(conn_obj.config or {}), "revoked_subtools": []}
        granted_tools = _matched_workspace_apps(granted_scopes)
        if not granted_tools:
            is_healthy = False
            verify_msg = "No Google Workspace app permissions were approved. Please check all requested Google Workspace boxes when signing in."
            conn_obj.status = "error"
            conn_obj.config = {**(conn_obj.config or {}), "last_verify_message": verify_msg}
        else:
            sub_results = await asyncio.gather(
                *[_verify_google_tool(wt, access_token, include_preview=False) for wt in granted_tools],
                return_exceptions=True,
            )
            for wt, s_res in zip(granted_tools, sub_results):
                wt_meta = next((item for item in AVAILABLE_CONNECTORS if item["tool_name"] == wt), None)
                d_name = wt_meta["display_name"] if wt_meta else wt.replace("_", " ").title()
                if isinstance(s_res, Exception):
                    await _upsert_conn(wt, d_name, False, f"{d_name} verification error.")
                else:
                    s_ok, s_msg, _ = s_res
                    await _upsert_conn(wt, d_name, s_ok, s_msg)
    elif target_tool not in ("youtube", "google_analytics") and len(_matched_workspace_apps(granted_scopes)) >= 6:
        await _upsert_conn("google_workspace", "Google Workspace (All Apps)", is_healthy, verify_msg)

    await db.commit()
    await db.refresh(conn_obj)
    await _invalidate_connections_cache(org_id)
    await redis_pubsub.publish("connection_status_changed", {"tenant_id": org_id, "organization_id": org_id, "tool_name": target_tool, "status": conn_obj.status})

    return {
        "id": str(conn_obj.id),
        "tool_name": target_tool,
        "display_name": conn_obj.display_name,
        "status": conn_obj.status,
        "config": conn_obj.config,
        "connected_email": connected_email,
        "verified": is_healthy,
        "details": verify_details,
        "message": verify_msg or f"Successfully connected {display_name} ({connected_email})",
    }


@router.get("/available")
async def list_available_connectors(current_user: TokenData = Depends(require_authenticated_user)):
    """List all supported platform tool connectors."""
    return AVAILABLE_CONNECTORS


def _inspect_connection_auth(conn: Any) -> dict[str, Any]:
    """
    Verify whether a ToolConnection row holds real, non-sandbox credentials.
    Returns effective status, real account_email (never fake/fallback), and auth metadata.
    """
    import time

    cfg = dict(conn.config or {})
    tool_name = (conn.tool_name or "").lower()
    is_google = tool_name in GOOGLE_TOOL_SCOPES

    if not conn.encrypted_credentials:
        return {
            "is_real": False,
            "effective_status": "not_connected",
            "account_email": None,
            "has_refresh_token": False,
            "granted_scopes": [],
        }

    try:
        creds = decrypt_credentials(conn.encrypted_credentials)
    except Exception:
        return {
            "is_real": False,
            "effective_status": "error",
            "account_email": None,
            "has_refresh_token": False,
            "granted_scopes": [],
        }

    if not isinstance(creds, dict):
        return {
            "is_real": False,
            "effective_status": "not_connected",
            "account_email": None,
            "has_refresh_token": False,
            "granted_scopes": [],
        }

    # Reject seeded sandbox or placeholder sessions
    if creds.get("sandbox") or creds.get("type") == "sandbox" or creds.get("auth") == "oauth_session":
        return {
            "is_real": False,
            "effective_status": "not_connected",
            "account_email": None,
            "has_refresh_token": False,
            "granted_scopes": [],
        }

    if is_google:
        has_access = bool(creds.get("access_token"))
        has_refresh = bool(creds.get("refresh_token"))
        if not (has_access or has_refresh):
            return {
                "is_real": False,
                "effective_status": "not_connected",
                "account_email": None,
                "has_refresh_token": False,
                "granted_scopes": [],
            }
        expires_at = float(creds.get("expires_at") or 0)
        is_expired_no_refresh = expires_at > 0 and time.time() >= expires_at and not has_refresh
        raw_scopes = creds.get("scope") or cfg.get("granted_scopes") or ""
        scopes_list = _normalize_google_scopes(raw_scopes)
        raw_email = cfg.get("connected_email")
        # Never surface seeded placeholder email
        account_email = raw_email if (raw_email and raw_email != "workspace@isolate.ai") else None
        has_req_scopes = _has_required_google_scopes(tool_name, scopes_list)
        if not has_req_scopes:
            effective = "error"
        elif is_expired_no_refresh:
            effective = "reauth_required"
        else:
            effective = conn.status if conn.status in ("connected", "error") else "connected"
        return {
            "is_real": True,
            "effective_status": effective,
            "account_email": account_email,
            "has_refresh_token": has_refresh,
            "has_required_scopes": has_req_scopes,
            "granted_scopes": scopes_list,
        }

    # API key / Bot token tools
    has_secret = any(bool(str(creds.get(k) or "").strip()) for k in ("api_key", "bot_token", "secret_key", "token"))
    if not has_secret:
        return {
            "is_real": False,
            "effective_status": "not_connected",
            "account_email": None,
            "has_refresh_token": False,
            "granted_scopes": [],
        }

    return {
        "is_real": True,
        "effective_status": conn.status if conn.status in ("connected", "error") else "connected",
        "account_email": None,
        "has_refresh_token": False,
        "granted_scopes": [],
    }


async def _run_live_health_check(
    conn: Any,
    token_cache: Optional[dict[str, tuple[bool, dict]]] = None,
    email_cache: Optional[dict[str, str]] = None,
) -> tuple[bool, str, dict[str, Any], Optional[dict], bool]:
    """
    Execute a resilient health check for a ToolConnection row with token/userinfo coalescing
    and 1-shot retry for transient network glitches.
    Returns: (is_healthy, message, details, updated_credentials_or_none, is_transient)
    """
    import httpx

    try:
        creds = decrypt_credentials(conn.encrypted_credentials) if conn.encrypted_credentials else {}
    except Exception:
        return False, "Failed to decrypt stored credentials.", {}, None, False

    tool_name = (conn.tool_name or "").lower()
    updated_creds = None

    try:
        if tool_name in GOOGLE_TOOL_SCOPES:
            stored_scopes = _normalize_google_scopes(creds.get("scope") or (conn.config or {}).get("granted_scopes"))
            if stored_scopes and not _has_required_google_scopes(tool_name, stored_scopes):
                return (
                    False,
                    f"Missing required Google permissions for {conn.display_name or tool_name}. Click Reconnect to authorize.",
                    {},
                    None,
                    False,
                )

            token_sig = hashlib.sha256(
                (creds.get("refresh_token") or creds.get("access_token") or str(conn.id)).encode("utf-8")
            ).hexdigest()[:16]

            # Token Coalescing: refresh shared Workspace OAuth token at most ONCE per org sweep
            if token_cache is not None and token_sig in token_cache:
                token_ok, cached_creds = token_cache[token_sig]
                if not token_ok:
                    return False, "Google OAuth token expired or revoked. Please reconnect.", {}, None, False
                if cached_creds != creds:
                    creds = cached_creds
                    updated_creds = cached_creds
            else:
                gw = GoogleWorkspaceConnector(credentials=creds, config=conn.config or {})
                try:
                    token_ok = await asyncio.wait_for(gw._ensure_valid_token(), timeout=12.0)
                    if token_cache is not None:
                        token_cache[token_sig] = (bool(token_ok), dict(gw.credentials))
                    if not token_ok:
                        return False, "Google OAuth token expired or revoked. Please reconnect.", {}, None, False
                    if gw.credentials != creds:
                        updated_creds = gw.credentials
                        creds = gw.credentials
                finally:
                    await gw.close()

            access_tok = creds.get("access_token", "")
            ok, msg, details = False, "", {}
            for attempt in range(2):
                try:
                    ok, msg, details = await asyncio.wait_for(
                        _verify_google_tool(tool_name, access_tok, include_preview=False),
                        timeout=10.0,
                    )
                    if ok or _is_permanent_auth_failure(msg):
                        break
                except (asyncio.TimeoutError, httpx.TimeoutException, httpx.ConnectError) as net_err:
                    msg = f"Connection check timed out ({_format_exc(net_err)})."
                if attempt == 0:
                    await asyncio.sleep(0.4)

            if ok:
                tok_key = hashlib.sha256(access_tok.encode("utf-8")).hexdigest()[:16]
                if details.get("email"):
                    if email_cache is not None:
                        email_cache[tok_key] = details["email"]
                elif email_cache is not None and tok_key in email_cache:
                    details["email"] = email_cache[tok_key]
                else:
                    try:
                        async with httpx.AsyncClient(timeout=5) as client:
                            ui = await client.get(
                                "https://www.googleapis.com/oauth2/v2/userinfo",
                                headers={"Authorization": f"Bearer {access_tok}"},
                            )
                            if ui.status_code == 200 and ui.json().get("email"):
                                details["email"] = ui.json()["email"]
                                if email_cache is not None:
                                    email_cache[tok_key] = details["email"]
                    except Exception:
                        pass
            is_transient = not ok and not _is_permanent_auth_failure(msg)
            return ok, msg, details, updated_creds, is_transient
        else:
            ok, msg, details = await asyncio.wait_for(
                _verify_api_key_tool(tool_name, creds, conn.config or {}),
                timeout=8.0,
            )
            is_transient = not ok and not _is_permanent_auth_failure(msg)
            return ok, msg, details, None, is_transient
    except (asyncio.TimeoutError, httpx.TimeoutException, httpx.ConnectError) as net_err:
        return False, f"Health check timed out for {conn.tool_name} ({type(net_err).__name__}).", {}, updated_creds, True
    except Exception as e:
        err_str = _format_exc(e)
        return False, f"Health check error: {err_str}", {}, updated_creds, not _is_permanent_auth_failure(err_str)


def _materialize_workspace_subtools(
    db: AsyncSession,
    org_id: str,
    connections: list[Any],
) -> tuple[list[tuple[Any, dict[str, Any]]], bool]:
    """Inspect real credentials locally and sync any unrevoked Workspace sub-tools."""
    real_items: list[tuple[Any, dict[str, Any]]] = []
    real_by_tool: dict[str, tuple[Any, dict[str, Any]]] = {}
    for conn in connections:
        auth_info = _inspect_connection_auth(conn)
        if auth_info["is_real"]:
            real_items.append((conn, auth_info))
            real_by_tool[conn.tool_name] = (conn, auth_info)

    dirty = False
    gw_entry = real_by_tool.get("google_workspace")
    if gw_entry:
        gw_conn, gw_info = gw_entry
        gw_matched = _matched_workspace_apps(gw_info.get("granted_scopes") or [])
        revoked = set((gw_conn.config or {}).get("revoked_subtools") or [])
        if gw_matched and gw_info.get("has_required_scopes", True):
            for wt in gw_matched:
                if wt in revoked:
                    continue
                if wt not in real_by_tool:
                    wt_meta = next((item for item in AVAILABLE_CONNECTORS if item["tool_name"] == wt), None)
                    d_name = wt_meta["display_name"] if wt_meta else wt.replace("_", " ").title()
                    new_conn = ToolConnection(
                        id=uuid.uuid4(),
                        organization_id=uuid.UUID(org_id),
                        tool_name=wt,
                        display_name=d_name,
                        status="connected",
                        encrypted_credentials=gw_conn.encrypted_credentials,
                        config=dict(gw_conn.config or {}),
                        last_tested_at=gw_conn.last_tested_at or datetime.utcnow(),
                    )
                    db.add(new_conn)
                    new_info = _inspect_connection_auth(new_conn)
                    real_items.append((new_conn, new_info))
                    real_by_tool[wt] = (new_conn, new_info)
                    dirty = True
                else:
                    ex_conn, ex_info = real_by_tool[wt]
                    if not ex_info.get("has_refresh_token") or ex_info.get("effective_status") != "connected":
                        ex_conn.encrypted_credentials = gw_conn.encrypted_credentials
                        ex_conn.config = {**(ex_conn.config or {}), **(gw_conn.config or {})}
                        real_by_tool[wt] = (ex_conn, _inspect_connection_auth(ex_conn))
                        dirty = True

    return real_items, dirty


async def _run_org_health_sweep(org_id: str, force: bool = False) -> None:
    """
    Singleflight background health check worker with bounded concurrency,
    token coalescing, transient failure resilience, write-through Redis cache,
    and real-time WebSocket push (`connections_synced`).
    """
    from sqlalchemy import select
    from db.models.core import ToolConnection

    lock_key = f"lock:conn_sweep:{org_id}"
    got_lock = False
    r_client = getattr(redis_cache, "_redis", None)
    try:
        if r_client and getattr(redis_cache, "available", False):
            got_lock = bool(await r_client.set(lock_key, "1", ex=45, nx=True))
    except Exception:
        pass

    try:
        session = await get_raw_session()
        async with session:
            stmt = select(ToolConnection).where(ToolConnection.organization_id == uuid.UUID(org_id))
            connections = (await session.execute(stmt)).scalars().all()
            real_items, dirty = _materialize_workspace_subtools(session, org_id, connections)

            to_probe: list[tuple[Any, dict[str, Any]]] = []
            for conn, auth_info in real_items:
                if force or not _is_health_fresh(conn):
                    to_probe.append((conn, auth_info))

            sem = asyncio.Semaphore(4)
            token_cache: dict[str, tuple[bool, dict]] = {}
            email_cache: dict[str, str] = {}

            async def _bounded_probe(c: Any):
                async with sem:
                    return await _run_live_health_check(c, token_cache=token_cache, email_cache=email_cache)

            if to_probe:
                results = await asyncio.gather(
                    *[_bounded_probe(c) for c, _ in to_probe],
                    return_exceptions=True,
                )
                for (conn, auth_info), res in zip(to_probe, results):
                    if isinstance(res, Exception):
                        ok, msg, details, updated_creds, is_transient = (
                            False,
                            f"Health check error: {_format_exc(res)}",
                            {},
                            None,
                            True,
                        )
                    else:
                        ok, msg, details, updated_creds, is_transient = res

                    cfg = dict(conn.config or {})
                    if ok:
                        new_status = "connected"
                        cfg["transient_fail_count"] = 0
                    elif is_transient and conn.status == "connected" and auth_info.get("has_refresh_token"):
                        # Transient network blip: do not flap an active connected integration to Reconnect
                        streak = int(cfg.get("transient_fail_count") or 0) + 1
                        cfg["transient_fail_count"] = streak
                        new_status = "error" if streak >= 3 else "connected"
                    else:
                        new_status = "error"

                    cfg["last_verify_message"] = msg
                    if details.get("email"):
                        cfg["connected_email"] = details["email"]
                        cfg["sender_alias"] = details["email"]
                        auth_info["account_email"] = details["email"]

                    conn.status = new_status
                    conn.last_tested_at = datetime.utcnow()
                    conn.config = cfg
                    if updated_creds is not None:
                        conn.encrypted_credentials = encrypt_credentials(updated_creds)
                    dirty = True

            if dirty:
                await session.commit()

            output = [
                _serialize_connection_item(
                    conn,
                    auth_info,
                    checking=False,
                    effective_status="connected" if conn.status == "connected" else "error",
                )
                for conn, auth_info in real_items
            ]

            await redis_cache.set(f"{CONNECTIONS_CACHE_PREFIX}{org_id}", output, ttl=CONNECTIONS_CACHE_TTL)
            await redis_pubsub.publish(
                "connections_synced",
                {
                    "tenant_id": org_id,
                    "organization_id": org_id,
                    "connections": output,
                    "checked_at": datetime.utcnow().isoformat(),
                },
            )
    except Exception as sweep_err:
        log.warning("Background connection sweep failed", org_id=org_id, error=_format_exc(sweep_err))
    finally:
        _active_org_sweeps.pop(org_id, None)
        if got_lock and r_client:
            try:
                await r_client.delete(lock_key)
            except Exception:
                pass


def _schedule_org_health_sweep(org_id: str, force: bool = False) -> bool:
    """Coalesce concurrent refresh requests per org into one background health sweep."""
    existing = _active_org_sweeps.get(org_id)
    if existing and not existing.done():
        return False
    task = asyncio.create_task(_run_org_health_sweep(org_id, force=force))
    _active_org_sweeps[org_id] = task
    return True


@router.get("")
async def list_organization_connections(
    refresh: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_authenticated_user),
):
    """
    Return organization tool connections immediately (Stale-While-Revalidate + Singleflight):
    - Fast Redis / DB read with zero blocking external API calls on page load.
    - Stale integrations show `checking: true` while one coalesced background sweep verifies them
      and pushes updates over WebSocket (`connections_synced`).
    """
    from sqlalchemy import select
    from db.models.core import ToolConnection

    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        return []

    cache_key = f"{CONNECTIONS_CACHE_PREFIX}{org_id}"
    if not refresh:
        cached = await redis_cache.get(cache_key)
        if cached is not None:
            return cached

    stmt = select(ToolConnection).where(ToolConnection.organization_id == uuid.UUID(org_id))
    connections = (await db.execute(stmt)).scalars().all()
    real_items, dirty = _materialize_workspace_subtools(db, org_id, connections)
    if dirty:
        await db.commit()

    needs_sweep = False
    output = []
    for conn, auth_info in real_items:
        has_req_scopes = auth_info.get("has_required_scopes", True)
        if not has_req_scopes:
            eff_status = "error"
            is_checking = False
        elif auth_info.get("effective_status") == "reauth_required":
            eff_status = "error"
            is_checking = False
        else:
            eff_status = conn.status if conn.status in ("connected", "error") else "connected"
            is_stale = refresh or not _is_health_fresh(conn)
            # Only flag checking=True if user explicitly triggered refresh; periodic verification is silent
            is_checking = bool(refresh)
            if is_stale:
                needs_sweep = True

        output.append(_serialize_connection_item(conn, auth_info, checking=is_checking, effective_status=eff_status))

    if needs_sweep:
        _schedule_org_health_sweep(org_id, force=refresh)
        if refresh:
            await redis_pubsub.publish(
                "connections_checking",
                {"tenant_id": org_id, "organization_id": org_id, "checking": True},
            )
    else:
        await redis_cache.set(cache_key, output, ttl=CONNECTIONS_CACHE_TTL)

    return output


@router.get("/{connection_id}")
async def get_tool_connection(
    connection_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_authenticated_user),
):
    """Get connection details by ID enforcing organization ownership."""
    from sqlalchemy import select
    from db.models.core import ToolConnection

    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        raise HTTPException(status_code=400, detail="Missing organization context")

    try:
        conn_uuid = uuid.UUID(connection_id)
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid connection or organization ID")

    stmt = select(ToolConnection).where(
        ToolConnection.id == conn_uuid,
        ToolConnection.organization_id == org_uuid
    )
    result = await db.execute(stmt)
    conn = result.scalar_one_or_none()

    if not conn:
        raise HTTPException(status_code=404, detail="Tool connection not found")

    catalog_item = next((item for item in AVAILABLE_CONNECTORS if item["tool_name"] == conn.tool_name), None)
    capabilities = catalog_item.get("capabilities", []) if catalog_item else []

    return {
        "id": str(conn.id),
        "tool_name": conn.tool_name,
        "display_name": conn.display_name or conn.tool_name.title(),
        "status": conn.status,
        "config": conn.config or {},
        "capabilities": capabilities,
        "last_tested_at": conn.last_tested_at.isoformat() if conn.last_tested_at else None,
        "created_at": conn.created_at.isoformat() if conn.created_at else None,
    }


@router.post("")
async def connect_tool(
    body: ConnectToolRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_authenticated_user),
):
    """Connect a tool and store encrypted credentials in MultiFernet Vault."""
    from sqlalchemy import select
    from db.models.core import ToolConnection

    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        raise HTTPException(status_code=400, detail="Missing Organization ID")

    try:
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid Organization ID format")

    # Validate tool_name against catalog allowlist
    if not any(item["tool_name"] == body.tool_name for item in AVAILABLE_CONNECTORS):
        raise HTTPException(status_code=400, detail=f"Unsupported integration '{body.tool_name}'.")

    # Reject sandbox / empty credentials — require real authentication
    if not body.credentials or body.credentials.get("sandbox") or body.credentials.get("type") == "sandbox":
        raise HTTPException(
            status_code=400,
            detail="Real credentials are required. Sandbox or placeholder connections are not permitted.",
        )

    config_data = dict(body.config or {})
    if body.tool_name == "rest_api":
        raw_base = (body.credentials.get("base_url") or config_data.get("base_url") or "").strip()
        config_data["base_url"] = _validate_safe_external_url(raw_base)
    encrypted = encrypt_credentials(body.credentials)

    # Determine initial connection health status via live verification
    if body.tool_name in GOOGLE_TOOL_SCOPES:
        if not body.credentials.get("access_token"):
            raise HTTPException(status_code=400, detail="Please connect via Google OAuth.")
        is_healthy, verify_msg, _ = await _verify_google_tool(body.tool_name, body.credentials["access_token"])
        if not is_healthy:
            raise HTTPException(status_code=400, detail=verify_msg)
    else:
        is_healthy, verify_msg, _ = await _verify_api_key_tool(body.tool_name, body.credentials, config_data)
        if not is_healthy:
            raise HTTPException(status_code=400, detail=verify_msg)
    conn_status = "connected"
    config_data["last_verify_message"] = verify_msg

    stmt = select(ToolConnection).where(
        ToolConnection.organization_id == org_uuid,
        ToolConnection.tool_name == body.tool_name
    )
    result = await db.execute(stmt)
    existing = result.scalar_one_or_none()

    if existing:
        existing.status = conn_status
        if encrypted:
            existing.encrypted_credentials = encrypted
        existing.last_tested_at = datetime.utcnow()
        existing.config = {**(existing.config or {}), **config_data}
        await db.commit()
        await db.refresh(existing)
        conn_obj = existing
    else:
        conn_obj = ToolConnection(
            id=uuid.uuid4(),
            organization_id=org_uuid,
            tool_name=body.tool_name,
            display_name=body.display_name or body.tool_name.title(),
            status=conn_status,
            encrypted_credentials=encrypted,
            config=config_data,
            last_tested_at=datetime.utcnow(),
        )
        db.add(conn_obj)
        await db.commit()
        await db.refresh(conn_obj)

    await redis_cache.delete(f"cache:connections:{org_id}")
    await redis_cache.delete(f"cache:connections:v2:{org_id}")
    await redis_cache.delete(f"cache:connections:v3:{org_id}")
    await redis_cache.delete(f"cache:connections:v4:{org_id}")

    return {
        "id": str(conn_obj.id),
        "tool_name": conn_obj.tool_name,
        "display_name": conn_obj.display_name,
        "status": conn_obj.status,
        "config": conn_obj.config,
        "message": f"Successfully processed connection for {conn_obj.display_name}",
    }


@router.patch("/{connection_id}")
async def update_tool_connection(
    connection_id: str,
    body: UpdateToolRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_authenticated_user),
):
    """Update connection configuration or credentials enforcing organization ownership."""
    from sqlalchemy import select
    from db.models.core import ToolConnection

    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        raise HTTPException(status_code=400, detail="Missing organization context")

    try:
        conn_uuid = uuid.UUID(connection_id)
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid ID format")

    stmt = select(ToolConnection).where(
        ToolConnection.id == conn_uuid,
        ToolConnection.organization_id == org_uuid
    )
    result = await db.execute(stmt)
    conn = result.scalar_one_or_none()

    if not conn:
        raise HTTPException(status_code=404, detail="Tool connection not found")

    if body.display_name is not None:
        conn.display_name = body.display_name
    if body.config is not None:
        conn.config = {**(conn.config or {}), **body.config}
    if body.credentials is not None and len(body.credentials) > 0:
        conn.encrypted_credentials = encrypt_credentials(body.credentials)

    await db.commit()
    await db.refresh(conn)
    await redis_cache.delete(f"cache:connections:{org_id}")
    await redis_cache.delete(f"cache:connections:v2:{org_id}")
    await redis_cache.delete(f"cache:connections:v3:{org_id}")
    await redis_cache.delete(f"cache:connections:v4:{org_id}")

    return {
        "id": str(conn.id),
        "tool_name": conn.tool_name,
        "display_name": conn.display_name,
        "status": conn.status,
        "config": conn.config,
        "message": "Connection configuration updated successfully",
    }


@router.post("/{connection_id}/test")
async def test_tool_connection(
    connection_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_authenticated_user),
):
    """Run health test against connected tool enforcing organization ownership."""
    from sqlalchemy import select
    from db.models.core import ToolConnection

    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        raise HTTPException(status_code=400, detail="Missing organization context")

    try:
        conn_uuid = uuid.UUID(connection_id)
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid ID format")

    stmt = select(ToolConnection).where(
        ToolConnection.id == conn_uuid,
        ToolConnection.organization_id == org_uuid
    )
    result = await db.execute(stmt)
    conn = result.scalar_one_or_none()

    if not conn:
        raise HTTPException(status_code=404, detail="Tool connection not found")

    # Decrypt credentials for backend-only health check execution
    creds = {}
    if conn.encrypted_credentials:
        try:
            creds = decrypt_credentials(conn.encrypted_credentials)
        except Exception as e:
            log.error("Failed to decrypt credentials for connection test", conn_id=connection_id, error=str(e))
            conn.status = "error"
            conn.last_tested_at = datetime.utcnow()
            await db.commit()
            return {
                "id": str(conn.id),
                "tool_name": conn.tool_name,
                "status": "error",
                "success": False,
                "message": "Failed to decrypt credentials",
                "tested_at": conn.last_tested_at.isoformat(),
            }

    # Reject sandbox / placeholder credentials immediately
    if not creds or creds.get("sandbox") or creds.get("type") == "sandbox" or creds.get("auth") == "oauth_session":
        conn.status = "not_connected"
        conn.last_tested_at = datetime.utcnow()
        await db.commit()
        await redis_cache.delete(f"cache:connections:{org_id}")
        await redis_cache.delete(f"cache:connections:v2:{org_id}")
        await redis_cache.delete(f"cache:connections:v3:{org_id}")
        return {
            "id": str(conn.id),
            "tool_name": conn.tool_name,
            "status": "not_connected",
            "success": False,
            "message": "No real OAuth token or API key found. Please authenticate.",
            "tested_at": conn.last_tested_at.isoformat(),
        }

    # Execute live health check for the specific integration
    is_healthy = False
    verify_msg = "Health check failed"
    verify_details: dict[str, Any] = {}
    try:
        tool_name = (conn.tool_name or "").lower()
        if tool_name in GOOGLE_TOOL_SCOPES:
            # Refresh token if expired before testing
            gw = GoogleWorkspaceConnector(credentials=creds, config=conn.config or {})
            if await gw._ensure_valid_token():
                if gw.credentials != creds:
                    conn.encrypted_credentials = encrypt_credentials(gw.credentials)
                    creds = gw.credentials
                is_healthy, verify_msg, verify_details = await _verify_google_tool(
                    tool_name, creds.get("access_token", "")
                )
                # Probe Google's official managed MCP server for this tool
                if is_healthy and tool_name in GOOGLE_MCP_ENDPOINTS:
                    mcp_info = await GoogleMCPClient(tool_name, creds.get("access_token", "")).probe()
                    verify_details = {**verify_details, **mcp_info}
                # Ensure real Google account email is populated from userinfo
                if is_healthy:
                    import httpx
                    async with httpx.AsyncClient(timeout=10) as client:
                        ui = await client.get(
                            "https://www.googleapis.com/oauth2/v2/userinfo",
                            headers={"Authorization": f"Bearer {creds.get('access_token', '')}"},
                        )
                        if ui.status_code == 200 and ui.json().get("email"):
                            real_email = ui.json()["email"]
                            conn.config = {**(conn.config or {}), "connected_email": real_email, "sender_alias": real_email}
            else:
                is_healthy = False
                verify_msg = "Google OAuth token expired or revoked. Please reconnect."
            await gw.close()
        else:
            is_healthy, verify_msg, verify_details = await _verify_api_key_tool(
                tool_name, creds, conn.config or {}
            )
    except Exception as e:
        err_msg = _format_exc(e)
        log.warning("Health check execution error", tool_name=conn.tool_name, error=err_msg)
        is_healthy = False
        verify_msg = f"Health check error: {err_msg}"

    conn.status = "connected" if is_healthy else "error"
    conn.last_tested_at = datetime.utcnow()
    conn.config = {**(conn.config or {}), "last_verify_message": verify_msg, "transient_fail_count": 0 if is_healthy else (conn.config or {}).get("transient_fail_count", 0)}
    await db.commit()
    await _invalidate_connections_cache(org_id)
    await redis_pubsub.publish("connection_status_changed", {"tenant_id": org_id, "organization_id": org_id, "tool_name": conn.tool_name, "status": conn.status})

    return {
        "id": str(conn.id),
        "tool_name": conn.tool_name,
        "status": conn.status,
        "success": is_healthy,
        "message": verify_msg,
        "details": verify_details,
        "tested_at": conn.last_tested_at.isoformat(),
    }


@router.delete("/{connection_id}")
async def disconnect_tool(
    connection_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_authenticated_user),
):
    """Disconnect and delete stored credentials for a tool enforcing tenant isolation."""
    from sqlalchemy import select, delete
    from db.models.core import ToolConnection

    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        raise HTTPException(status_code=400, detail="Missing organization context")

    try:
        conn_uuid = uuid.UUID(connection_id)
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid ID format")

    stmt = select(ToolConnection).where(
        ToolConnection.id == conn_uuid,
        ToolConnection.organization_id == org_uuid
    )
    result = await db.execute(stmt)
    conn = result.scalar_one_or_none()

    if not conn:
        raise HTTPException(status_code=404, detail="Tool connection not found")

    tool_name = conn.tool_name
    del_stmt = delete(ToolConnection).where(ToolConnection.id == conn_uuid)
    await db.execute(del_stmt)

    # Record explicit disconnect of a Workspace sub-tool so list consistency sync won't auto-recreate it
    if tool_name in WORKSPACE_SUBTOOLS:
        gw_stmt = select(ToolConnection).where(
            ToolConnection.organization_id == org_uuid,
            ToolConnection.tool_name == "google_workspace",
        )
        gw_conn = (await db.execute(gw_stmt)).scalar_one_or_none()
        if gw_conn:
            cfg = dict(gw_conn.config or {})
            revoked = set(cfg.get("revoked_subtools") or [])
            revoked.add(tool_name)
            cfg["revoked_subtools"] = sorted(revoked)
            gw_conn.config = cfg

    await db.commit()
    await _invalidate_connections_cache(org_id)
    await redis_pubsub.publish("connection_status_changed", {"tenant_id": org_id, "organization_id": org_id, "tool_name": tool_name, "status": "disconnected"})

    return {"message": "Tool disconnected successfully", "id": connection_id}


class MCPCallRequest(BaseModel):
    method: str = Field(default="tools/list", pattern="^(tools/list|tools/call)$")
    tool: Optional[str] = None
    arguments: dict = Field(default_factory=dict)


@router.post("/{connection_id}/mcp-call")
async def call_google_mcp_endpoint(
    connection_id: str,
    body: MCPCallRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_authenticated_user),
):
    """Execute or discover tools via Google's official managed remote MCP server for an authorized connection."""
    from sqlalchemy import select
    from db.models.core import ToolConnection

    org_id = current_user.organization_id or current_user.tenant_id
    if not org_id:
        raise HTTPException(status_code=400, detail="Missing organization context")

    try:
        conn_uuid = uuid.UUID(connection_id)
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid ID format")

    stmt = select(ToolConnection).where(
        ToolConnection.id == conn_uuid,
        ToolConnection.organization_id == org_uuid,
    )
    conn = (await db.execute(stmt)).scalar_one_or_none()
    if not conn:
        raise HTTPException(status_code=404, detail="Tool connection not found")

    tool_name = (conn.tool_name or "").lower()
    if tool_name not in GOOGLE_MCP_ENDPOINTS:
        raise HTTPException(status_code=400, detail=f"No Google MCP server registered for '{tool_name}'.")

    creds = decrypt_credentials(conn.encrypted_credentials)
    gw = GoogleWorkspaceConnector(credentials=creds, config=conn.config or {})
    try:
        if not await gw._ensure_valid_token():
            raise HTTPException(status_code=401, detail="Google OAuth token expired or revoked. Please reconnect.")
        if gw.credentials != creds:
            conn.encrypted_credentials = encrypt_credentials(gw.credentials)
            await db.commit()
            creds = gw.credentials
    finally:
        await gw.close()

    mcp = GoogleMCPClient(tool_name, creds.get("access_token", ""))
    try:
        if body.method == "tools/list":
            tools = await mcp.list_tools()
            return {"tool_name": tool_name, "endpoint": mcp.endpoint, "tools": tools}
        if not body.tool:
            raise HTTPException(status_code=400, detail="Missing 'tool' name for tools/call.")
        result = await mcp.call_tool(body.tool, body.arguments)
        return {"tool_name": tool_name, "endpoint": mcp.endpoint, "result": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Google MCP call failed: {str(e)[:180]}")


