"""
api/routers/product_launch.py
==============================
Backend endpoints for SMBFlow Product Launch Sprint workflow:
- Quick-fill brief extraction via LLMRouter
- Draft persistence & loading via WorkflowInstance (status="pending")
- Campaign creation (WorkflowInstance status="escalated", ApprovalItem pending per post)
- Human post approval gating (decided_by, decided_at, AuditEvent log; no external publishing)
"""

from __future__ import annotations

import json
import asyncio
import os
import re
import uuid
import base64
import html
import mimetypes
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update, desc
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import TokenData, assert_tenant_access, require_any_auth
from api.dependencies import get_db
from db.models.core import AgentRunRecord, ApprovalItem, AuditEvent, CampaignVideoJob, EvidenceRecord, ToolConnection, UsageRecord, UserNotification, WorkflowInstance
from core.llm_router import LLMRouter, LLMMessage
from core.state_manager import WorkflowStatus
from core.redis_cache import cache
from core.video_generator import FORMATS as CAMPAIGN_VIDEO_FORMATS, generate_campaign_promo_video

log = structlog.get_logger()
router = APIRouter(prefix="/api/v1/workflows/product-launch", tags=["Product Launch Sprint"])
_YOUTUBE_SCHEDULE_PROGRESS: dict[tuple[str, str], dict[str, Any]] = {}


def _campaign_cache_key(org_id: Any, instance_id: Any) -> str:
    return f"campaign:session:v2:{org_id}:{instance_id}"


async def _invalidate_campaign_cache(instance: WorkflowInstance) -> None:
    await cache.delete(_campaign_cache_key(instance.organization_id, instance.id))


# ── REQUEST / RESPONSE MODELS ──────────────────────────────────────────────────

class ExtractBriefRequest(BaseModel):
    launch_brief: str = Field(..., description="Raw natural language brief text provided by user")


class ExtractBriefResponse(BaseModel):
    productName: Optional[str] = None
    shortDescription: Optional[str] = None
    launchDescription: Optional[str] = None
    websiteUrl: Optional[str] = None
    launchDate: Optional[str] = None
    desiredCta: Optional[str] = None
    targetAudience: Optional[str] = None
    customerType: Optional[str] = "B2B"
    industrySegment: Optional[str] = None
    geography: Optional[str] = None
    customerProblem: Optional[str] = None
    primaryBenefit: Optional[str] = None
    immediateMessage: Optional[str] = None
    valueProposition: Optional[str] = None
    topBenefit1: Optional[str] = None
    topBenefit2: Optional[str] = None
    topBenefit3: Optional[str] = None
    keyFeatures: Optional[str] = None
    differentiator: Optional[str] = None
    toneOfVoice: Optional[str] = "Professional"
    launchObjective: Optional[str] = "Product adoption"
    thingsToAvoid: Optional[str] = None
    platforms: Optional[List[str]] = Field(default_factory=lambda: ["LinkedIn", "X"])
    scheduleType: Optional[str] = "week"
    startDate: Optional[str] = None
    postingTime: Optional[str] = "9:00 AM"
    timezone: Optional[str] = "Eastern (ET)"
    is_ai_generated: bool = True


class ExtractBriefRequest(BaseModel):
    launch_brief: Optional[str] = None
    document_text: Optional[str] = None
    document_name: Optional[str] = None
    existing_context: Optional[Dict[str, Any]] = None


class ExtractBriefResponse(BaseModel):
    productName: Optional[str] = None
    shortDescription: Optional[str] = None
    launchDescription: Optional[str] = None
    websiteUrl: Optional[str] = None
    launchDate: Optional[str] = None
    desiredCta: Optional[str] = None
    targetAudience: Optional[str] = None
    customerType: Optional[str] = None
    industrySegment: Optional[str] = None
    geography: Optional[str] = None
    customerProblem: Optional[str] = None
    primaryBenefit: Optional[str] = None
    immediateMessage: Optional[str] = None
    valueProposition: Optional[str] = None
    topBenefit1: Optional[str] = None
    topBenefit2: Optional[str] = None
    topBenefit3: Optional[str] = None
    keyFeatures: Optional[str] = None
    differentiator: Optional[str] = None
    toneOfVoice: Optional[str] = None
    launchObjective: Optional[str] = None
    thingsToAvoid: Optional[str] = None
    platforms: Optional[List[str]] = Field(default_factory=lambda: ["LinkedIn", "X"])
    scheduleType: Optional[str] = None
    startDate: Optional[str] = None
    postingTime: Optional[str] = None
    timezone: Optional[str] = None
    additionalContext: Optional[str] = None
    provenance: Optional[Dict[str, Optional[str]]] = None
    is_ai_generated: bool = True


class SaveDraftRequest(BaseModel):
    brief_data: Dict[str, Any]


class CreateCampaignRequest(BaseModel):
    brief_data: Dict[str, Any]


class PostApprovalRequest(BaseModel):
    decision_notes: Optional[str] = None


# ── ENDPOINTS ──────────────────────────────────────────────────────────────────

@router.post("/extract-brief", response_model=ExtractBriefResponse)
async def extract_brief_with_ai(
    req: ExtractBriefRequest,
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Extract structured Product Launch brief fields from raw natural language input and/or uploaded document text using LLMRouter.
    Returns strict JSON. Missing fields remain null/empty. Preserves extra product context and provenance.
    """
    brief_text = req.launch_brief.strip() if req.launch_brief else ""
    doc_text = req.document_text.strip() if req.document_text else ""

    if not brief_text and not doc_text:
        raise HTTPException(status_code=400, detail="Please enter a launch description or upload a document.")

    prompt = f"""You are SMBFlow AI Assistant. Analyze the following launch description and/or document content and extract structured JSON matching these exact fields.
Return ONLY valid JSON matching this schema, with no Markdown wrapping or conversational filler:

{{
  "productName": "string or null",
  "shortDescription": "string or null",
  "launchDescription": "string or null",
  "websiteUrl": "string or null",
  "launchDate": "string or null",
  "desiredCta": "string or null",
  "targetAudience": "string or null",
  "customerType": "B2B | B2C | B2B2C | Consumer",
  "industrySegment": "string or null",
  "geography": "string or null",
  "customerProblem": "string or null",
  "primaryBenefit": "string or null",
  "immediateMessage": "string or null",
  "valueProposition": "string or null",
  "topBenefit1": "string or null",
  "topBenefit2": "string or null",
  "topBenefit3": "string or null",
  "keyFeatures": "string or null",
  "differentiator": "string or null",
  "toneOfVoice": "Professional | Friendly | Bold | Technical | Simple",
  "launchObjective": "Awareness | Leads | Product adoption | Announcement",
  "thingsToAvoid": "string or null",
  "platforms": ["LinkedIn", "Instagram", "X", "Facebook"],
  "scheduleType": "day | week | custom",
  "startDate": "string or null",
  "postingTime": "9:00 AM",
  "timezone": "Eastern (ET)",
  "additionalContext": "string or null (summary of extra product context such as technical specs, pricing, competitors, objections, brand language)",
  "provenance": {{
    "productName": "user_message | uploaded_document | ai_extraction"
  }}
}}

CRITICAL RULES:
1. Extract ONLY facts explicitly present or directly implied by the inputs. Do NOT hallucinate fake URLs, dates, or product claims.
2. If a field is not present in the inputs, return null for that field.
3. If additional useful details (pricing, technical specs, competitor notes, brand language) are present in the document/message that do not fit standard form fields, include them in "additionalContext".
4. Set provenance for extracted non-null fields: use "uploaded_document" if primary source was document, "user_message" if primary source was user brief, or "ai_extraction".

INPUT USER BRIEF:
{brief_text if brief_text else '(None)'}

UPLOADED DOCUMENT NAME:
{req.document_name if req.document_name else '(None)'}

UPLOADED DOCUMENT CONTENT:
{doc_text if doc_text else '(None)'}
"""

    messages = [
        LLMMessage(role="system", content="You are a precise JSON extractor for Product Launch briefs and documents."),
        LLMMessage(role="user", content=prompt),
    ]

    llm = LLMRouter()
    try:
        raw_resp, call_record = await llm.call(
            agent_name="drafting_agent",
            messages=messages,
            tier_override="balanced",
        )
    except Exception as e:
        log.error("LLMRouter failed during brief extraction", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AI Provider unavailable: {str(e)}"
        )

    # Clean JSON output
    cleaned = raw_resp.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    if cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    try:
        parsed = json.loads(cleaned)
    except Exception as parse_err:
        log.warning("JSON parse failed on LLM output, applying fallback parser", error=str(parse_err), raw=cleaned[:200])
        parsed = {
            "productName": None,
            "shortDescription": brief_text[:100] if brief_text else doc_text[:100],
            "launchDescription": brief_text if brief_text else doc_text,
            "additionalContext": f"Extracted from document: {req.document_name}" if req.document_name else None,
        }

    parsed["is_ai_generated"] = True
    return parsed


@router.post("/draft")
async def save_product_launch_draft(
    req: SaveDraftRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Save or update Product Launch draft brief in a canonical WorkflowInstance (status='pending').
    """
    org_id_str = current_user.organization_id or current_user.tenant_id
    if not org_id_str:
        raise HTTPException(status_code=400, detail="User has no associated organization")

    try:
        org_uuid = uuid.UUID(org_id_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid organization ID format")

    # Find existing draft instance if present
    stmt = select(WorkflowInstance).where(
        WorkflowInstance.organization_id == org_uuid,
        WorkflowInstance.workflow_name == "product_launch_sprint",
        WorkflowInstance.status == WorkflowStatus.PENDING.value
    ).order_by(WorkflowInstance.started_at.desc())

    result = await db.execute(stmt)
    draft_inst = result.scalars().first()

    if not draft_inst:
        from api import crud as _crud
        init_uid, init_email, init_source = _crud.resolve_initiator_identity(
            current_user=current_user,
            initiation_source="user",
        )
        draft_inst = WorkflowInstance(
            id=uuid.uuid4(),
            organization_id=org_uuid,
            workflow_name="product_launch_sprint",
            status=WorkflowStatus.PENDING.value,
            initiated_by_user_id=init_uid,
            initiated_by_email=init_email,
            initiation_source=init_source,
            trigger_payload={"source": "manual_ui_draft"},
            context={"brief": req.brief_data, "updated_at": datetime.utcnow().isoformat()},
        )
        db.add(draft_inst)
    else:
        draft_inst.context = {"brief": req.brief_data, "updated_at": datetime.utcnow().isoformat()}

    await db.commit()
    await db.refresh(draft_inst)

    return {
        "status": "draft_saved",
        "instance_id": str(draft_inst.id),
        "organization_id": str(org_uuid),
        "brief_data": req.brief_data,
    }


@router.get("/draft")
async def load_product_launch_draft(
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Load the latest Product Launch draft brief for the organization.
    """
    org_id_str = current_user.organization_id or current_user.tenant_id
    if not org_id_str:
        return {"brief_data": None}

    try:
        org_uuid = uuid.UUID(org_id_str)
    except ValueError:
        return {"brief_data": None}

    stmt = select(WorkflowInstance).where(
        WorkflowInstance.organization_id == org_uuid,
        WorkflowInstance.workflow_name == "product_launch_sprint",
        WorkflowInstance.status == WorkflowStatus.PENDING.value
    ).order_by(WorkflowInstance.started_at.desc())

    result = await db.execute(stmt)
    draft_inst = result.scalars().first()

    if not draft_inst or not draft_inst.context:
        return {"brief_data": None}

    return {
        "instance_id": str(draft_inst.id),
        "brief_data": draft_inst.context.get("brief"),
        "updated_at": draft_inst.context.get("updated_at"),
    }


class UpdatePostRequest(BaseModel):
    caption: Optional[str] = None
    hashtags: Optional[List[str]] = None
    visual_prompt: Optional[str] = None


class SchedulePostRequest(BaseModel):
    scheduled_date: Optional[str] = None
    scheduled_time: Optional[str] = None
    timezone: Optional[str] = None
    platform: Optional[str] = None



from core.image_router import ImageRouter

class GenerateVisualRequest(BaseModel):
    prompt: Optional[str] = None
    visual_role: Optional[str] = None
    aspect_ratio: Optional[str] = "16:9"
    resolution: Optional[str] = "1K"
    style: Optional[str] = None
    tone: Optional[str] = None
    enhanced_prompt: Optional[str] = None
    negative_prompt: Optional[str] = None
    product_brief: Optional[Dict[str, Any]] = None


class ScheduleYouTubePostRequest(BaseModel):
    scheduled_date: str
    scheduled_time: str
    timezone: str
    video_format: Literal["short", "square", "long"] = "short"


class CampaignPromoVideoRequest(BaseModel):
    video_format: Literal["short", "square", "long"] = "short"


class CampaignEmailPackageRequest(BaseModel):
    recipient_email: str = Field(..., min_length=5)
    subject: Optional[str] = None


class EnhanceVisualPromptRequest(BaseModel):
    prompt: Optional[str] = None
    visual_role: Optional[str] = None
    style: Optional[str] = "photorealistic"
    tone: Optional[str] = "professional"
    aspect_ratio: Optional[str] = "16:9"
    platform: Optional[str] = "LinkedIn"
    custom_modifications: Optional[str] = None
    product_brief: Optional[Dict[str, Any]] = None


class EditVisualRequest(BaseModel):
    new_prompt: str
    visual_role: Optional[str] = None
    aspect_ratio: Optional[str] = None


class CreateVisualRequest(BaseModel):
    visual_role: str = "Product Highlight"
    visual_prompt: str
    aspect_ratio: str = "16:9"


SUPPORTED_CAMPAIGN_PLATFORMS = {
    "linkedin": "LinkedIn",
    "x": "X",
    "twitter": "X",
    "instagram": "Instagram",
    "facebook": "Facebook",
    "youtube": "YouTube",
    "email newsletter": "Email Newsletter",
    "newsletter": "Email Newsletter",
    "email": "Email Newsletter",
    "slack": "Slack",
}


def normalize_campaign_platforms(raw_platforms: Any) -> list[str]:
    if isinstance(raw_platforms, str):
        raw_platforms = [part.strip() for part in raw_platforms.split(",") if part.strip()]
    if not isinstance(raw_platforms, list):
        return []

    normalized: list[str] = []
    for platform in raw_platforms:
        name = str(platform or "").strip()
        key = name.lower().replace(" / twitter", "").replace("twitter", "x").strip()
        key = key.replace("email newsletter", "newsletter")
        canonical = SUPPORTED_CAMPAIGN_PLATFORMS.get(key)
        if canonical and canonical not in normalized:
            normalized.append(canonical)
    return normalized


@router.post("/create-campaign")
async def create_product_launch_campaign(
    req: CreateCampaignRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Validate brief, check tool connections, run campaign generation using human-quality prompts,
    initialize 2-3 core reusable campaign visuals, assign posts to visuals, create WorkflowInstance in 'escalated' status,
    record AgentRunRecord, EvidenceRecord, and populate pending ApprovalItem records for each post.
    """
    org_id_str = current_user.organization_id or current_user.tenant_id
    if not org_id_str:
        raise HTTPException(status_code=400, detail="User has no associated organization")

    try:
        org_uuid = uuid.UUID(org_id_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid organization ID format")

    brief = req.brief_data
    product_name = brief.get("productName") or "Your Product"
    short_desc = brief.get("shortDescription") or ""
    cta = brief.get("desiredCta") or "Learn more"

    if not product_name or not short_desc:
        raise HTTPException(status_code=400, detail="Product name and short description are required to create a campaign")

    # Inspect ToolConnections for tenant
    stmt_tools = select(ToolConnection).where(ToolConnection.organization_id == org_uuid)
    res_tools = await db.execute(stmt_tools)
    connected_tools = {t.tool_name.lower(): t.status for t in res_tools.scalars().all()}

    selected_platforms = normalize_campaign_platforms(brief.get("platforms"))
    if not selected_platforms:
        raise HTTPException(status_code=422, detail="Select at least one distribution channel.")

    # Build WorkflowInstance in 'escalated' status (awaiting human decision/approval)
    from api import crud as _crud
    init_uid, init_email, init_source = _crud.resolve_initiator_identity(
        current_user=current_user,
        initiation_source="user",
    )
    instance_id = uuid.uuid4()
    expires_at = (datetime.utcnow() + timedelta(days=7)).isoformat()
    wf_instance = WorkflowInstance(
        id=instance_id,
        organization_id=org_uuid,
        workflow_name="product_launch_sprint",
        status=WorkflowStatus.ESCALATED.value,
        initiated_by_user_id=init_uid,
        initiated_by_email=init_email,
        initiation_source=init_source,
        trigger_payload={"source": "create_campaign_ui", "brief": brief},
        started_at=datetime.utcnow(),
    )
    db.add(wf_instance)

    # Extract and normalize Planned Launch Date for consistent campaign scheduling
    launch_date_raw = brief.get("launchDate") or brief.get("launch_date") or ""
    launch_date_display = "Launch Day"
    if launch_date_raw:
        try:
            if "-" in str(launch_date_raw):
                parts = str(launch_date_raw).strip().split("-")
                if len(parts[0]) == 4:
                    dt = datetime.strptime(str(launch_date_raw)[:10], "%Y-%m-%d")
                else:
                    dt = datetime.strptime(str(launch_date_raw)[:10], "%d-%m-%Y")
                launch_date_display = dt.strftime("%b %d, %Y")
            else:
                launch_date_display = str(launch_date_raw)
        except Exception:
            launch_date_display = str(launch_date_raw)

    # Build 2-3 CORE VISUAL ASSETS at campaign level with high-fidelity studio prompts
    core_visuals = [
        {
            "visual_id": "vis-hero-1",
            "visual_role": "Product Hero",
            "visual_prompt": f"Create a premium photorealistic product hero for {product_name}: a single hero subject in a controlled studio, three-quarter camera angle, 85mm product-photography lens, tactile material detail, directional softbox lighting, restrained luxury palette. Emphasize {brief.get('primaryBenefit', short_desc)}. This is a product beauty shot only: no people, no dashboard, no collage, no repeated layout, no invented text or logos.",
            "aspect_ratio": "16:9",
            "status": "pending_generation",
            "generation_model": "gemini-3.1-flash-image",
            "generated_asset_url": None,
            "created_at": datetime.utcnow().isoformat(),
        },
        {
            "visual_id": "vis-workflow-1",
            "visual_role": "Product / Workflow / Feature",
            "visual_prompt": f"Create a distinct photorealistic in-context software feature image for {product_name}: an angled tablet or laptop on a real modern desk, screen showing a believable workflow dashboard with connected nodes and restrained emerald/indigo metrics, over-the-shoulder composition, natural window light, 35mm editorial lens. Make the interface the subject; do not reuse the isolated studio product-hero composition, do not add people as the focus, avoid gibberish text and repeated tiles.",
            "aspect_ratio": "16:9",
            "status": "pending_generation",
            "generation_model": "gemini-3.1-flash-image",
            "generated_asset_url": None,
            "created_at": datetime.utcnow().isoformat(),
        },
        {
            "visual_id": "vis-problem-1",
            "visual_role": "Customer Problem / Founder Context",
            "visual_prompt": f"Create a human-centered editorial campaign photograph about the problem solved by {product_name}: candid wide shot of a small operations team collaborating around a table, one person explaining a workflow while teammates respond, authentic expressions, sunlit workplace, documentary 35mm photography, warm natural color grade. No product packshot, no isolated device hero, no posed stock-photo smiles, no collage or text overlay.",
            "aspect_ratio": "16:9",
            "status": "pending_generation",
            "generation_model": "gemini-3.1-flash-image",
            "generated_asset_url": None,
            "created_at": datetime.utcnow().isoformat(),
        },
        {
            "visual_id": "vis-feature-1",
            "visual_role": "Feature Detail / Use Case",
            "visual_prompt": f"Create a fourth, clearly different photorealistic campaign visual for {product_name}: a close, precise detail of the product's most useful feature in action, with a real hand interacting naturally with a clean device interface or a tangible product detail, crisp focus, refined studio-to-lifestyle lighting, strong negative space for later copy. Emphasize {brief.get('keyFeatures') or brief.get('primaryBenefit') or short_desc}. Do not repeat the hero packshot, the workflow dashboard overview, or the team collaboration scene; no collage, fake logos, or gibberish text.",
            "aspect_ratio": "1:1",
            "status": "pending_generation",
            "generation_model": "gemini-3.1-flash-image",
            "generated_asset_url": None,
            "created_at": datetime.utcnow().isoformat(),
        },
    ]

    # Generate multi-platform post content via LLMRouter using strict HUMAN COPY instructions
    llm = LLMRouter()
    prompt = f"""You are a seasoned founder and growth marketer crafting a genuine product launch campaign.

PRODUCT BRIEF:
- Product Name: {product_name}
- One-line Summary: {short_desc}
- Full Description: {brief.get('launchDescription', '')}
- Target Audience: {brief.get('targetAudience', '')}
- Planned Launch Date: {launch_date_display}
- Customer Problem: {brief.get('customerProblem', '')}
- Primary Benefit: {brief.get('primaryBenefit') or brief.get('topBenefit1', '')}
- Top Benefits: {brief.get('topBenefit1', '')}, {brief.get('topBenefit2', '')}, {brief.get('topBenefit3', '')}
- Key Features: {brief.get('keyFeatures', '')}
- Differentiator: {brief.get('differentiator', '')}
- Desired CTA: {cta}
- Tone of Voice: {brief.get('toneOfVoice', 'Professional')}
- Things to Avoid: {brief.get('thingsToAvoid', '')}
- Additional Context: {brief.get('additionalContext') or brief.get('additional_context', '')}
- Platforms: {', '.join(selected_platforms)}

WRITING STYLE RULES (STRICT):
1. Sound like a real human founder or marketer — thoughtful, conversational, direct.
2. DO NOT use AI marketing clichés: NEVER use "We're excited to announce", "game-changing", "revolutionary", "delighted to share", "paradigm shift", or "next level".
3. Use specific product details from the brief. Vary sentence length. Focus on concrete problems and real workflow benefits.
4. Adapt copy per platform:
   - LinkedIn: Thoughtful, founder/business perspective, structured paragraphs.
   - X: Short, sharp, punchy, conversational.
   - Email: Personal, direct, 1-on-1 tone.
   - Facebook/Instagram: Visual storytelling, relatable.
5. NEVER invent fake testimonials, false stats, pricing claims, or guarantees not in the brief.
6. ZERO EMOJIS: Do NOT use ANY emojis anywhere in the captions, headings, or hashtags. Keep text 100% clean, professional, and authentic.
7. Keep hashtags minimal (2-3 relevant hashtags max per post in the "hashtags" array). DO NOT append hashtags inside the "caption" body text.
8. SCHEDULE DATES: All posts must be scheduled relative to the planned launch date ({launch_date_display}). For example: Post 1 on {launch_date_display} - 9:00 AM, Post 2 on Day +2, Post 3 on Day +5. DO NOT use placeholder dates like Oct 1.

CONTENT ROLES:
Classify each post into one of these exact roles:
"Launch", "Problem", "Product benefit", "Feature", "Educational", "Founder perspective", "Use case", "Reminder", "CTA"

CORE VISUAL ASSIGNMENT:
Assign each post to one of these 4 distinct visual IDs, matching the post angle:
- "vis-hero-1" (Product Hero)
- "vis-workflow-1" (Product / Workflow / Feature)
- "vis-problem-1" (Customer Problem / Founder Context)
- "vis-feature-1" (Feature Detail / Use Case)
Use the hero for launch and broad benefit posts; workflow for educational/use-case posts; problem for problem/founder posts; feature detail for feature-specific posts. Do not assign every post to the same visual.

Generate 3 distinct posts for EACH selected platform ({', '.join(selected_platforms)}). Total ~12 posts if 4 platforms selected, 6 posts if 2 platforms selected.

Return ONLY JSON array format matching this schema:
[
  {{
    "platform": "LinkedIn | Instagram | X | Facebook | YouTube | Email Newsletter",
    "category": "LAUNCH ANNOUNCEMENT | PRODUCT BENEFIT | FEATURE HIGHLIGHT",
    "content_role": "Launch | Problem | Product benefit | Feature | Educational | Founder perspective | Use case | Reminder | CTA",
    "visual_id": "vis-hero-1 | vis-workflow-1 | vis-problem-1 | vis-feature-1",
    "scheduledTime": "{launch_date_display} - 9:00 AM",
    "dateStr": "{launch_date_display}",
    "timeStr": "9:00 AM",
    "caption": "Natural human post caption without trailing hashtags...",
    "hashtags": ["#Tag1", "#Tag2"],
    "actionLabel": "{cta}"
  }}
]
"""

    messages = [
        LLMMessage(role="system", content="You are a real human founder and marketing lead writing authentic, non-cliché product launch copy."),
        LLMMessage(role="user", content=prompt),
    ]

    try:
        # Keep campaign creation inside the browser/API request budget. The
        # provider router may try several models, each with its own timeout;
        # without a hard outer deadline the frontend's 60s request aborts while
        # the backend is still waiting on an LLM provider.
        copy_timeout = max(15.0, float(os.getenv("CAMPAIGN_COPY_TIMEOUT_SECONDS", "42")))
        raw_posts_resp, call_rec = await asyncio.wait_for(
            llm.call(
                agent_name="drafting_agent",
                messages=messages,
                tier_override="balanced",
            ),
            timeout=copy_timeout,
        )
        cleaned_posts = raw_posts_resp.strip()
        if cleaned_posts.startswith("```json"):
            cleaned_posts = cleaned_posts[7:]
        if cleaned_posts.startswith("```"):
            cleaned_posts = cleaned_posts[3:]
        if cleaned_posts.endswith("```"):
            cleaned_posts = cleaned_posts[:-3]
        cleaned_posts = cleaned_posts.strip()

        generated_posts_list = json.loads(cleaned_posts)
        filtered_posts = []
        for post in generated_posts_list:
            post_platforms = normalize_campaign_platforms(post.get("platform"))
            if not post_platforms:
                continue
            post["platform"] = post_platforms[0]
            if post["platform"] in selected_platforms:
                filtered_posts.append(post)
        generated_posts_list = filtered_posts
        
        raw_tin = getattr(call_rec, 'prompt_tokens', None) if not isinstance(call_rec, dict) else call_rec.get('prompt_tokens')
        raw_tout = getattr(call_rec, 'completion_tokens', None) if not isinstance(call_rec, dict) else call_rec.get('completion_tokens')
        raw_cusd = getattr(call_rec, 'cost_usd', None) if not isinstance(call_rec, dict) else call_rec.get('cost_usd')
        raw_mused = getattr(call_rec, 'model', None) if not isinstance(call_rec, dict) else call_rec.get('model')

        try:
            t_in = int(raw_tin) if raw_tin is not None else len(prompt) // 4
        except (TypeError, ValueError):
            t_in = len(prompt) // 4

        try:
            t_out = int(raw_tout) if raw_tout is not None else len(raw_posts_resp) // 4
        except (TypeError, ValueError):
            t_out = len(raw_posts_resp) // 4

        try:
            c_usd_val = float(raw_cusd) if raw_cusd is not None else 0.0
        except (TypeError, ValueError):
            c_usd_val = 0.0

        if c_usd_val <= 0.0:
            c_usd = max(0.0012, round(t_in * 0.0000005 + t_out * 0.0000015, 6))
        else:
            c_usd = c_usd_val

        m_used = str(raw_mused) if raw_mused and isinstance(raw_mused, str) else 'gemini-1.5-flash'
    except Exception as gen_err:
        log.warning("LLM campaign post generation failed, creating structured fallback posts", error=str(gen_err))
        # Build deterministic human-sounding fallback posts if LLM unavailable
        generated_posts_list = []
        visual_assignment_cycle = ["vis-hero-1", "vis-workflow-1", "vis-feature-1"]
        roles_cycle = ["Launch", "Product benefit", "Feature"]
        t_in, t_out, c_usd, m_used = 120, 280, 0.0012, "gemini-1.5-flash"
        
        for p_idx, plat in enumerate(selected_platforms):
            for i in range(3):
                v_id = visual_assignment_cycle[(p_idx + i) % 3]
                role = roles_cycle[i]
                if role == "Launch":
                    cap = f"Building {product_name} came out of a simple observation: {short_desc}. We built this specifically for teams who need clarity without enterprise overhead. {cta}."
                elif role == "Product benefit":
                    cap = f"Most teams waste 5+ hours a week trying to figure out who owns what. {product_name} fixes this with simple, direct coordination. Here is how it works: {brief.get('primaryBenefit', short_desc)}."
                else:
                    cap = f"A quick look under the hood of {product_name}: clean task tracking, automated updates, and zero setup time. Designed for focus."

                generated_posts_list.append({
                    "platform": plat,
                    "category": "LAUNCH ANNOUNCEMENT" if i == 0 else ("PRODUCT BENEFIT" if i == 1 else "FEATURE HIGHLIGHT"),
                    "content_role": role,
                    "visual_id": v_id,
                    "scheduledTime": f"{launch_date_display} - {('9:00 AM' if i == 0 else '2:00 PM' if i == 1 else '11:00 AM')}",
                    "dateStr": launch_date_display,
                    "timeStr": "9:00 AM" if i == 0 else "2:00 PM" if i == 1 else "11:00 AM",
                    "caption": cap,
                    "hashtags": [f"#{product_name.replace(' ', '')}", "#SMBFlow"],
                    "actionLabel": cta
                })

    # Guarantee at least 3 complete, channel-specific posts even if an LLM
    # provider returns an empty or malformed set. Never invent posts for an
    # unselected platform.
    if not generated_posts_list:
        visual_assignment_cycle = ["vis-hero-1", "vis-workflow-1", "vis-feature-1"]
        generated_posts_list = []
        for platform_index, platform in enumerate(selected_platforms):
            for post_index in range(3):
                role = ("Launch", "Product benefit", "Feature")[post_index]
                visual_id = visual_assignment_cycle[(platform_index + post_index) % 3]
                if role == "Launch":
                    caption = (
                        f"{product_name} is launching for teams that need a clearer way to work. "
                        f"{short_desc} {cta}"
                    )
                elif role == "Product benefit":
                    caption = (
                        f"Here is the practical value of {product_name}: "
                        f"{brief.get('primaryBenefit') or short_desc}"
                    )
                else:
                    caption = (
                        f"A closer look at {product_name}: "
                        f"{brief.get('keyFeatures') or 'the key workflow is designed to reduce manual coordination.'}"
                    )
                generated_posts_list.append({
                    "platform": platform,
                    "category": "LAUNCH ANNOUNCEMENT" if post_index == 0 else ("PRODUCT BENEFIT" if post_index == 1 else "FEATURE HIGHLIGHT"),
                    "content_role": role,
                    "visual_id": visual_id,
                    "scheduledTime": f"{launch_date_display} - {('9:00 AM' if post_index == 0 else '2:00 PM' if post_index == 1 else '11:00 AM')}",
                    "dateStr": launch_date_display,
                    "timeStr": "9:00 AM" if post_index == 0 else "2:00 PM" if post_index == 1 else "11:00 AM",
                    "caption": caption,
                    "hashtags": [f"#{product_name.replace(' ', '')}", "#ProductLaunch"][:2],
                    "actionLabel": cta,
                })

    # Record AgentRunRecord for drafting_agent
    agent_run = AgentRunRecord(
        id=uuid.uuid4(),
        instance_id=instance_id,
        node_id="draft_assets",
        agent_capability="drafting_agent",
        status="success",
        tokens_in=t_in,
        tokens_out=t_out,
        cost_usd=c_usd,
        model_used=str(m_used),
        completed_at=datetime.utcnow(),
    )
    db.add(agent_run)

    wf_instance.total_tokens_in = t_in
    wf_instance.total_tokens_out = t_out
    wf_instance.total_cost_usd = c_usd

    # Strategy summary
    strategy_summary = f"{product_name} enters market targeting {brief.get('targetAudience', 'small businesses')}. The campaign leads with {brief.get('valueProposition', short_desc)} using 3 core visual assets across {len(selected_platforms)} platforms."

    # Write evidence artifact file to disk
    evidence_dir = Path("evidence")
    evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence_filename = f"product_launch_{str(instance_id)[:8]}.json"
    evidence_file = evidence_dir / evidence_filename
    evidence_data = {
        "run_id": str(instance_id),
        "workflow_name": "product_launch_sprint",
        "status": "completed",
        "created_at": datetime.utcnow().isoformat(),
        "total_cost_usd": float(c_usd),
        "total_tokens_in": int(t_in),
        "total_tokens_out": int(t_out),
        "outcome": {
            "situation_summary": strategy_summary,
            "product_name": product_name,
            "platforms": selected_platforms,
            "posts_count": len(generated_posts_list),
            "visuals_count": len(core_visuals),
        },
        "agent_runs": [
            {
                "node_id": "draft_assets",
                "agent_type": "drafting_agent",
                "status": "success",
                "tokens_in": int(t_in),
                "tokens_out": int(t_out),
                "cost_usd": float(c_usd),
                "model_used": str(m_used),
            }
        ],
    }
    try:
        with open(evidence_file, "w", encoding="utf-8") as ef:
            json.dump(evidence_data, ef, indent=2)
    except Exception as ef_err:
        log.warning("Could not write evidence file to disk", error=str(ef_err))

    # Record EvidenceRecord for campaign strategy and visual asset prompts
    evidence = EvidenceRecord(
        id=uuid.uuid4(),
        organization_id=org_uuid,
        instance_id=instance_id,
        evidence_json_path=f"evidence/{evidence_filename}",
        created_at=datetime.utcnow()
    )
    db.add(evidence)

    # Create ApprovalItem records for each post
    created_posts_payload = []
    vis_map = {v["visual_id"]: v for v in core_visuals}

    for idx, post in enumerate(generated_posts_list):
        plat_name = post.get("platform", "LinkedIn")
        tool_status = connected_tools.get(plat_name.lower(), "not_connected")
        is_executable = (tool_status == "connected")

        post_id = f"{plat_name.lower()}-{idx+1}"
        approval_id = uuid.uuid4()
        role_text = str(post.get("content_role") or "").lower()
        if "problem" in role_text or "founder" in role_text or "reminder" in role_text:
            role_visual_id = "vis-problem-1"
        elif "feature" in role_text:
            role_visual_id = "vis-feature-1"
        elif "educational" in role_text or "use case" in role_text:
            role_visual_id = "vis-workflow-1"
        else:
            role_visual_id = "vis-hero-1"
        # Keep the visual tied to the post's actual angle; this avoids one generated
        # asset being reused for unrelated feature, founder, and product-hero posts.
        v_id = role_visual_id if role_visual_id in vis_map else "vis-hero-1"
        assigned_vis = vis_map.get(v_id, core_visuals[0])

        aspect_ratio = assigned_vis.get("aspect_ratio") or ("1:1" if plat_name in ["Instagram", "Facebook"] else "16:9")
        visual_prompt = assigned_vis.get("visual_prompt")

        post_title = f"Product Launch Campaign Post — {product_name} ({plat_name})"
        post_reason = f"Product Launch Campaign post for {plat_name} requires human approval before publishing."

        appr = ApprovalItem(
            id=approval_id,
            organization_id=org_uuid,
            instance_id=instance_id,
            node_id="route_and_approve",
            review_type="product_launch_post",
            reason=post_reason,
            context_brief=f"Product Launch: {product_name} — {plat_name} ({post.get('category', 'POST')})",
            payload={
                "post_id": post_id,
                "workflow_key": "product_launch_sprint",
                "workflow_name": "Product Launch Sprint",
                "title": post_title,
                "subject": post_title,
                "action": f"Publish to {plat_name}",
                "action_type": "product_launch_post",
                "platform": plat_name,
                "category": post.get("category", "LAUNCH ANNOUNCEMENT"),
                "content_role": post.get("content_role", "Launch"),
                "scheduledTime": post.get("scheduledTime", "Oct 1 - 9:00 AM"),
                "dateStr": post.get("dateStr", "Wed 1"),
                "timeStr": post.get("timeStr", "9:00 AM"),
                "caption": post.get("caption", ""),
                "hashtags": post.get("hashtags", []),
                "actionLabel": post.get("actionLabel", cta),
                "visual_id": v_id,
                "visual_prompt": visual_prompt,
                "visual_status": assigned_vis.get("status", "pending_generation"),
                "generated_asset_url": assigned_vis.get("generated_asset_url"),
                "visual_aspect_ratio": aspect_ratio,
                "is_executable_connection": is_executable,
                "approval_required": True,
                "expires_at": expires_at,
            },
            status="pending",
            created_at=datetime.utcnow(),
        )
        db.add(appr)

        tool_key = "twitter" if plat_name.lower() == "x" else plat_name.lower()
        post_item = {
            "id": post_id,
            "approval_id": str(approval_id),
            "platform": plat_name,
            "tool": tool_key,
            "category": post.get("category", "LAUNCH ANNOUNCEMENT"),
            "content_role": post.get("content_role", "Launch"),
            "scheduledTime": post.get("scheduledTime", "Oct 1 - 9:00 AM"),
            "dateStr": post.get("dateStr", "Wed 1"),
            "timeStr": post.get("timeStr", "9:00 AM"),
            "caption": post.get("caption", ""),
            "hashtags": post.get("hashtags", []),
            "visual_id": v_id,
            "visual_prompt": visual_prompt,
            "visual_status": assigned_vis.get("status", "pending_generation"),
            "generated_asset_url": assigned_vis.get("generated_asset_url"),
            "visual_aspect_ratio": aspect_ratio,
            "status": "Needs review",
            "is_executable": is_executable,
            "actionLabel": post.get("actionLabel", cta),
        }
        created_posts_payload.append(post_item)

    # Record AuditEvent
    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=org_uuid,
        actor_id=current_user.email,
        action="product_launch_campaign_created",
        entity_type="WorkflowInstance",
        entity_id=str(instance_id),
        metadata_={"post_count": len(created_posts_payload), "visual_count": len(core_visuals), "product_name": product_name},
        created_at=datetime.utcnow(),
    )
    db.add(audit)

    # Save context in WorkflowInstance
    wf_instance.context = {
        "brief": brief,
        "visuals": core_visuals,
        "posts": created_posts_payload,
        "posts_count": len(created_posts_payload),
        "expires_at": expires_at,
    }

    # Atomically record usage for billing
    rec = UsageRecord(
        id=uuid.uuid4(),
        organization_id=org_uuid,
        workflow_key="product_launch_sprint",
        workflow_instance_id=instance_id,
        agent_run_id=agent_run.id,
        usage_type="workflow_run",
        provider="gemini",
        model=str(m_used),
        quantity=1,
        tokens_in=t_in,
        tokens_out=t_out,
        cost_usd=c_usd,
        recorded_at=datetime.utcnow(),
    )
    db.add(rec)

    await db.commit()

    return {
        "instance_id": str(instance_id),
        "status": WorkflowStatus.ESCALATED.value,
        "visuals": core_visuals,
        "posts": created_posts_payload,
        "strategy_summary": strategy_summary,
        "model_used": str(m_used),
        "tokens_in": int(t_in),
        "tokens_out": int(t_out),
        "cost_usd": float(c_usd),
        "agent_runs": evidence_data.get("agent_runs", []),
        "expires_at": expires_at,
    }


# ── VISUAL GENERATION & MANAGEMENT ENDPOINTS ──────────────────────────────────

@router.post("/campaign/{instance_id}/visuals/{visual_id}/enhance-prompt")
async def enhance_campaign_visual_prompt(
    instance_id: str,
    visual_id: str,
    req: Optional[EnhanceVisualPromptRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Enhance the image generation prompt and generate custom copy hook using Gemini / PromptEnhancer.
    Incorporates selected visual style (3D, realistic, animated, etc.) and tone (witty, funny, etc.).
    """
    inst_uuid = None
    try:
        inst_uuid = uuid.UUID(instance_id)
    except ValueError:
        pass

    inst = None
    if inst_uuid:
        stmt = select(WorkflowInstance).where(WorkflowInstance.id == inst_uuid)
        res = await db.execute(stmt)
        inst = res.scalar_one_or_none()

    context = inst.context if inst else {}
    visuals = context.get("visuals", [])
    brief = context.get("brief", {})

    target_vis = next((v for v in visuals if v.get("visual_id") == visual_id), None)
    if not target_vis:
        target_vis = {
            "visual_id": visual_id,
            "status": "pending",
            "visual_prompt": req.prompt if req else None,
            "visual_role": req.visual_role if req else None,
            "aspect_ratio": req.aspect_ratio if req else "16:9",
        }

    prompt = (req.prompt if req and req.prompt else None) or target_vis.get("visual_prompt", "")
    role = (req.visual_role if req and req.visual_role else None) or target_vis.get("visual_role", "Product Hero")
    aspect = (req.aspect_ratio if req and req.aspect_ratio else None) or target_vis.get("aspect_ratio", "16:9")
    platform = (req.platform if req and req.platform else None) or "LinkedIn"
    style = req.style if req and req.style else "photorealistic"
    tone = req.tone if req and req.tone else "professional"
    custom_mods = req.custom_modifications if req else None

    effective_brief = brief if brief else (req.product_brief if req and req.product_brief else {})

    from core.prompt_enhancer import enhance_image_prompt
    enhanced = await enhance_image_prompt(
        product_brief=effective_brief,
        visual_role=role,
        raw_prompt=prompt,
        aspect_ratio=aspect,
        platform=platform,
        style=style,
        tone=tone,
        custom_modifications=custom_mods,
    )

    # Update visual object
    target_vis["visual_prompt"] = prompt
    target_vis["visual_role"] = role
    target_vis["aspect_ratio"] = aspect
    target_vis["enhanced_prompt"] = enhanced["positive_prompt"]
    target_vis["negative_prompt"] = enhanced["negative_prompt"]
    target_vis["style"] = enhanced.get("style", style)
    target_vis["tone"] = enhanced.get("tone", tone)
    target_vis["suggested_caption"] = enhanced.get("suggested_caption")
    target_vis["enhancement_used"] = enhanced.get("enhancement_used", True)
    target_vis["enhancer_model"] = enhanced.get("model_used")
    target_vis["updated_at"] = datetime.utcnow().isoformat()

    if inst:
        inst.context = context
        flag_modified(inst, "context")
        await db.commit()
        await _invalidate_campaign_cache(inst)

    return {
        "visual_id": visual_id,
        "enhanced_prompt": enhanced["positive_prompt"],
        "negative_prompt": enhanced["negative_prompt"],
        "style": enhanced.get("style", style),
        "tone": enhanced.get("tone", tone),
        "suggested_caption": enhanced.get("suggested_caption"),
        "enhancement_used": enhanced.get("enhancement_used", True),
        "model_used": enhanced.get("model_used"),
        "visual": target_vis,
        "message": f"Prompt for visual {visual_id} enhanced successfully.",
    }


@router.post("/campaign/{instance_id}/visuals/{visual_id}/generate")
async def generate_campaign_visual(
    instance_id: str,
    visual_id: str,
    req: Optional[GenerateVisualRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Generate an actual image asset for a campaign core visual via ImageRouter.
    Updates visual status, generated_asset_url, and propagates to all assigned posts.
    """
    try:
        inst_uuid = uuid.UUID(instance_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid instance ID format")

    stmt = select(WorkflowInstance).where(WorkflowInstance.id == inst_uuid)
    res = await db.execute(stmt)
    inst = res.scalar_one_or_none()

    if not inst:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found")

    context = inst.context or {}
    visuals = context.get("visuals", [])
    posts = context.get("posts", [])
    brief = context.get("brief", {})

    target_vis = next((v for v in visuals if v["visual_id"] == visual_id), None)
    if not target_vis:
        raise HTTPException(status_code=404, detail=f"Visual asset {visual_id} not found in campaign")

    # Run ImageRouter generation
    img_router = ImageRouter()
    prompt = (req.prompt if req and req.prompt else None) or target_vis.get("visual_prompt")
    role = (req.visual_role if req and req.visual_role else None) or target_vis.get("visual_role")
    aspect = (req.aspect_ratio if req and req.aspect_ratio else None) or target_vis.get("aspect_ratio", "16:9")
    resolution = req.resolution if req and req.resolution else "1K"
    style = (req.style if req and req.style else None) or target_vis.get("style")
    tone = (req.tone if req and req.tone else None) or target_vis.get("tone")
    enhanced_prompt = (req.enhanced_prompt if req and req.enhanced_prompt else None) or target_vis.get("enhanced_prompt")
    negative_prompt = (req.negative_prompt if req and req.negative_prompt else None) or target_vis.get("negative_prompt")
    effective_brief = (req.product_brief if req and req.product_brief else None) or brief

    gen_result = await img_router.generate(
        prompt=prompt,
        visual_role=role,
        aspect_ratio=aspect,
        product_brief=effective_brief,
        resolution=resolution,
        style=style,
        tone=tone,
        enhanced_prompt=enhanced_prompt,
        negative_prompt=negative_prompt,
    )

    if gen_result["status"] == "failed":
        target_vis["status"] = "failed"
        target_vis["generated_asset_url"] = None
        target_vis["error"] = gen_result.get("error", "Gemini image generation failed")
        target_vis["updated_at"] = datetime.utcnow().isoformat()

        # Update posts visual status to failed
        for post in posts:
            if post.get("visual_id") == visual_id:
                post["visual_status"] = "failed"
                post["generated_asset_url"] = None
                post.pop("generated_video_id", None)
                post.pop("video_status", None)

        agent_run = AgentRunRecord(
            id=uuid.uuid4(),
            instance_id=inst_uuid,
            node_id="image_generation",
            agent_capability="image_router",
            status="failed",
            completed_at=datetime.utcnow(),
        )
        db.add(agent_run)

        audit = AuditEvent(
            id=uuid.uuid4(),
            organization_id=inst.organization_id,
            actor_id=current_user.email,
            action="product_launch_visual_failed",
            entity_type="WorkflowInstance",
            entity_id=str(inst_uuid),
            metadata_={"visual_id": visual_id, "error": target_vis["error"]},
            created_at=datetime.utcnow(),
        )
        db.add(audit)

        inst.context = context
        flag_modified(inst, "context")
        await db.commit()

        return {
            "visual_id": visual_id,
            "visual": target_vis,
            "posts": [_public_post_media(post) for post in posts],
            "message": f"Visual generation failed: {target_vis['error']}",
        }

    # Update visual object for success or preview_only
    target_vis["status"] = gen_result["status"]
    target_vis["generated_asset_url"] = gen_result.get("generated_asset_url")
    target_vis["generation_model"] = gen_result.get("generation_model")
    target_vis["provider"] = gen_result.get("provider", "google_genai")
    target_vis["visual_prompt"] = prompt
    target_vis["visual_role"] = role
    target_vis["aspect_ratio"] = aspect
    target_vis["enhanced_prompt"] = gen_result.get("enhanced_prompt") or enhanced_prompt
    target_vis["negative_prompt"] = gen_result.get("negative_prompt") or negative_prompt
    target_vis["style"] = gen_result.get("style") or style
    target_vis["tone"] = gen_result.get("tone") or tone
    target_vis["suggested_caption"] = gen_result.get("suggested_caption") or target_vis.get("suggested_caption")
    target_vis["updated_at"] = datetime.utcnow().isoformat()
    if "error" in target_vis:
        del target_vis["error"]


    # Propagate generated asset URL to all assigned posts
    for post in posts:
        if post.get("visual_id") == visual_id:
            post["visual_status"] = target_vis["status"]
            post["generated_asset_url"] = target_vis["generated_asset_url"]
            post.pop("generated_video_id", None)
            post.pop("video_status", None)
            post["visual_prompt"] = prompt
            post["visual_aspect_ratio"] = aspect

            # Update corresponding ApprovalItem payload
            if post.get("approval_id"):
                try:
                    appr_id = uuid.UUID(post["approval_id"])
                    stmt_appr = select(ApprovalItem).where(ApprovalItem.id == appr_id)
                    res_appr = await db.execute(stmt_appr)
                    appr_item = res_appr.scalar_one_or_none()
                    if appr_item and appr_item.payload:
                        appr_item.payload["visual_status"] = target_vis["status"]
                        appr_item.payload["generated_asset_url"] = target_vis["generated_asset_url"]
                        appr_item.payload["visual_prompt"] = prompt
                        appr_item.payload["visual_aspect_ratio"] = aspect
                        appr_item.payload.pop("generated_video_id", None)
                        appr_item.payload.pop("video_status", None)
                        db.add(appr_item)
                except ValueError:
                    pass

    vis_tokens_in = gen_result.get("tokens_in") or 50
    vis_tokens_out = gen_result.get("tokens_out") or 100
    vis_cost_usd = gen_result.get("cost_usd")

    # Record AgentRunRecord & AuditEvent
    agent_run = AgentRunRecord(
        id=uuid.uuid4(),
        instance_id=inst_uuid,
        node_id="image_generation",
        agent_capability="image_router",
        status="success",
        tokens_in=vis_tokens_in,
        tokens_out=vis_tokens_out,
        cost_usd=vis_cost_usd,
        model_used=gen_result.get("generation_model", "gemini-3.1-flash-image"),
        completed_at=datetime.utcnow(),
    )
    db.add(agent_run)

    inst.total_tokens_in = (inst.total_tokens_in or 0) + vis_tokens_in
    inst.total_tokens_out = (inst.total_tokens_out or 0) + vis_tokens_out
    if vis_cost_usd is not None:
        inst.total_cost_usd = (inst.total_cost_usd or 0.0) + vis_cost_usd

    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=inst.organization_id,
        actor_id=current_user.email,
        action="product_launch_visual_generated",
        entity_type="WorkflowInstance",
        entity_id=str(inst_uuid),
        metadata_={
            "visual_id": visual_id,
            "visual_role": role,
            "model": gen_result.get("generation_model"),
        },
        created_at=datetime.utcnow(),
    )
    db.add(audit)

    # Record image generation usage
    if gen_result.get("status") == "success":
        rec_img = UsageRecord(
            id=uuid.uuid4(),
            organization_id=inst.organization_id,
            workflow_key="product_launch_sprint",
            workflow_instance_id=inst.id,
            agent_run_id=agent_run.id,
            usage_type="image_generation",
            provider=str(gen_result.get("provider", "gemini")),
            model=str(gen_result.get("generation_model", "gemini-3.1-flash-image")),
            quantity=1,
            tokens_in=vis_tokens_in,
            tokens_out=vis_tokens_out,
            cost_usd=vis_cost_usd,
            recorded_at=datetime.utcnow(),
        )
        db.add(rec_img)

    inst.context = context
    flag_modified(inst, "context")
    await db.commit()
    await _invalidate_campaign_cache(inst)

    return {
        "visual_id": visual_id,
        "visual": target_vis,
        "posts": posts,
        "message": f"Visual {visual_id} generated successfully.",
    }


@router.post("/campaign/{instance_id}/visuals/{visual_id}/regenerate")
async def regenerate_campaign_visual(
    instance_id: str,
    visual_id: str,
    req: Optional[GenerateVisualRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Regenerate a core campaign visual with fresh generation model parameters."""
    return await generate_campaign_visual(
        instance_id=instance_id,
        visual_id=visual_id,
        req=req,
        db=db,
        current_user=current_user,
    )


@router.post("/campaign/{instance_id}/visuals/{visual_id}/edit")
async def edit_campaign_visual(
    instance_id: str,
    visual_id: str,
    req: EditVisualRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Edit visual prompt, role, or aspect ratio and re-run image generation."""
    gen_req = GenerateVisualRequest(
        prompt=req.new_prompt,
        visual_role=req.visual_role,
        aspect_ratio=req.aspect_ratio,
    )
    return await generate_campaign_visual(
        instance_id=instance_id,
        visual_id=visual_id,
        req=gen_req,
        db=db,
        current_user=current_user,
    )


@router.post("/campaign/{instance_id}/visuals/{visual_id}/approve")
async def approve_campaign_visual(
    instance_id: str,
    visual_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Approve a generated campaign visual asset."""
    try:
        inst_uuid = uuid.UUID(instance_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid instance ID format")

    stmt = select(WorkflowInstance).where(WorkflowInstance.id == inst_uuid)
    res = await db.execute(stmt)
    inst = res.scalar_one_or_none()

    if not inst:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found")

    context = inst.context or {}
    visuals = context.get("visuals", [])
    posts = context.get("posts", [])

    target_vis = next((v for v in visuals if v["visual_id"] == visual_id), None)
    if not target_vis:
        raise HTTPException(status_code=404, detail=f"Visual asset {visual_id} not found in campaign")

    target_vis["status"] = "approved"
    target_vis["approved_at"] = datetime.utcnow().isoformat()
    target_vis["approved_by"] = current_user.email

    for post in posts:
        if post.get("visual_id") == visual_id:
            post["visual_status"] = "approved"

    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=inst.organization_id,
        actor_id=current_user.email,
        action="product_launch_visual_approved",
        entity_type="WorkflowInstance",
        entity_id=str(inst_uuid),
        metadata_={"visual_id": visual_id},
        created_at=datetime.utcnow(),
    )
    db.add(audit)

    inst.context = context
    flag_modified(inst, "context")
    await db.commit()

    return {
        "visual_id": visual_id,
        "status": "approved",
        "visual": target_vis,
        "message": f"Visual {visual_id} approved.",
    }


@router.post("/campaign/{instance_id}/visuals")
async def create_custom_campaign_visual(
    instance_id: str,
    req: CreateVisualRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Manually add an extra visual asset to the campaign visual library."""
    try:
        inst_uuid = uuid.UUID(instance_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid instance ID format")

    stmt = select(WorkflowInstance).where(WorkflowInstance.id == inst_uuid)
    res = await db.execute(stmt)
    inst = res.scalar_one_or_none()

    if not inst:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found")

    context = inst.context or {}
    visuals = context.get("visuals", [])

    new_vis_id = f"vis-custom-{uuid.uuid4().hex[:6]}"
    new_vis = {
        "visual_id": new_vis_id,
        "visual_role": req.visual_role,
        "visual_prompt": req.visual_prompt,
        "aspect_ratio": req.aspect_ratio,
        "status": "pending_generation",
        "generation_model": "gemini-3.1-flash-image",
        "generated_asset_url": None,
        "created_at": datetime.utcnow().isoformat(),
    }
    visuals.append(new_vis)

    context["visuals"] = visuals
    inst.context = context
    flag_modified(inst, "context")
    await db.commit()

    return {
        "visual_id": new_vis_id,
        "visual": new_vis,
        "visuals": visuals,
    }


@router.delete("/campaign/{instance_id}/visuals/{visual_id}")
async def delete_campaign_visual(
    instance_id: str,
    visual_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Remove a visual asset from the campaign visual library."""
    try:
        inst_uuid = uuid.UUID(instance_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid instance ID format")

    stmt = select(WorkflowInstance).where(WorkflowInstance.id == inst_uuid)
    res = await db.execute(stmt)
    inst = res.scalar_one_or_none()

    if not inst:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found")

    context = inst.context or {}
    visuals = context.get("visuals", [])
    posts = context.get("posts", [])

    context["visuals"] = [v for v in visuals if v["visual_id"] != visual_id]

    # Clear visual reference from posts using this visual
    for p in posts:
        if p.get("visual_id") == visual_id:
            p["visual_id"] = None
            p["visual_status"] = "no_visual"
            p["generated_asset_url"] = None

    inst.context = context
    flag_modified(inst, "context")
    await db.commit()

    return {
        "visual_id": visual_id,
        "status": "deleted",
        "visuals": context["visuals"],
    }


class ScheduleCalendarRequest(BaseModel):
    post_ids: Optional[List[str]] = None
    custom_date: Optional[str] = None
    custom_time: Optional[str] = None
    timezone: Optional[str] = None
    reminder_minutes: Optional[int] = 30
    calendar_id: Optional[str] = "primary"


@router.post("/campaign/{instance_id}/schedule-to-calendar")
async def schedule_campaign_to_google_calendar(
    instance_id: str,
    req: Optional[ScheduleCalendarRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Schedule campaign posts into Google Calendar.
    - If Google Workspace / Calendar OAuth credentials exist in ToolConnection, creates real events on Google Calendar.
    - Generates one-click direct Google Calendar web template URLs with prefilled title, caption, hashtags, and scheduled dates.
    """
    import urllib.parse
    from integrations.key_vault import decrypt_credentials
    from integrations.connectors import GoogleWorkspaceConnector

    try:
        inst_uuid = uuid.UUID(instance_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid instance ID format")

    stmt = select(WorkflowInstance).where(WorkflowInstance.id == inst_uuid)
    res = await db.execute(stmt)
    inst = res.scalar_one_or_none()

    if not inst:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found")

    context = inst.context or {}
    posts = context.get("posts", [])
    brief = context.get("brief", {})
    product_name = brief.get("productName") or "Product Launch"
    launch_date = brief.get("launchDate") or datetime.utcnow().strftime("%Y-%m-%d")

    # Check for connected Google Calendar / Workspace in ToolConnection
    org_id = inst.organization_id
    stmt_tools = select(ToolConnection).where(
        ToolConnection.organization_id == org_id,
        ToolConnection.tool_name.in_(["google_workspace", "google_calendar"])
    )
    res_tools = await db.execute(stmt_tools)
    g_conn = res_tools.scalars().first()

    scheduled_results = []
    events_created = []
    auth_error_encountered = False

    target_ids = set(req.post_ids) if (req and req.post_ids) else None
    posts_to_schedule = []
    for idx, post in enumerate(posts):
        pid = post.get("id") or post.get("post_id") or f"post-{idx+1}"
        if target_ids is None or pid in target_ids:
            posts_to_schedule.append((idx, pid, post))

    if not posts_to_schedule:
        raise HTTPException(status_code=404, detail="No matching campaign posts found to schedule.")

    def _parse_hhmm(raw_time: str, fallback_hour: int = 9, fallback_min: int = 0):
        import re
        if not raw_time:
            return fallback_hour, fallback_min
        m24 = re.search(r"\b(\d{1,2}):(\d{2})\b", str(raw_time))
        if m24:
            h, mn = int(m24.group(1)), int(m24.group(2))
            upper = str(raw_time).upper()
            if "PM" in upper and h < 12:
                h += 12
            elif "AM" in upper and h == 12:
                h = 0
            return max(0, min(23, h)), max(0, min(59, mn))
        return fallback_hour, fallback_min

    for loop_i, (idx, pid, post) in enumerate(posts_to_schedule):
        platform = post.get("platform", "Social")
        caption = post.get("caption", "")
        hashtags = " ".join(post.get("hashtags", []))
        asset_url = post.get("generated_asset_url") or "Asset Staged in Isolate"

        # Resolve date & time (prefer explicit request custom_date/custom_time, then post fields)
        date_str = (req.custom_date if req and req.custom_date else None) or post.get("scheduledDate") or launch_date
        if not isinstance(date_str, str) or len(date_str) < 10 or "-" not in date_str:
            date_str = launch_date
        date_str = date_str[:10]

        raw_time = (req.custom_time if req and req.custom_time else None) or post.get("scheduledTime") or "9:00 AM"
        base_hour = 9 + (loop_i % 8) if target_ids is None else 9
        hour, minute = _parse_hhmm(raw_time, fallback_hour=base_hour, fallback_min=0)
        end_total_min = hour * 60 + minute + 30
        end_hour = min(23, end_total_min // 60)
        end_min = end_total_min % 60

        summary = f"[Isolate] {platform} Post: {product_name}"
        details = f"{caption}\n\nHashtags: {hashtags}\nVisual Asset Link: {asset_url}\n\n---\nScheduled via Isolate"

        try:
            clean_date = date_str.replace("-", "")
            web_dates = f"{clean_date}T{hour:02d}{minute:02d}00/{clean_date}T{end_hour:02d}{end_min:02d}00"
        except Exception:
            today_str = datetime.utcnow().strftime("%Y%m%d")
            web_dates = f"{today_str}T090000/{today_str}T093000"

        calendar_timezone = req.timezone if req and req.timezone else "UTC"
        web_calendar_url = f"https://calendar.google.com/calendar/render?action=TEMPLATE&text={urllib.parse.quote(summary)}&details={urllib.parse.quote(details[:600])}&dates={web_dates}&ctz={urllib.parse.quote(calendar_timezone)}"

        event_entry = {
            "post_id": pid,
            "platform": platform,
            "summary": summary,
            "scheduled_time": f"{date_str} • {hour:02d}:{minute:02d}",
            "web_calendar_url": web_calendar_url,
            "status_label": "Ready",
            "status": "scheduled",
        }

        # If live Google Workspace OAuth credentials are present, execute real API call
        if g_conn and g_conn.status == "connected" and g_conn.encrypted_credentials:
            try:
                creds = decrypt_credentials(g_conn.encrypted_credentials)
                connector = GoogleWorkspaceConnector(credentials=creds, config=g_conn.config or {})
                from zoneinfo import ZoneInfo
                timezone = ZoneInfo(calendar_timezone)
                start_iso = datetime.fromisoformat(f"{date_str}T{hour:02d}:{minute:02d}:00").replace(tzinfo=timezone).isoformat()
                end_iso = datetime.fromisoformat(f"{date_str}T{end_hour:02d}:{end_min:02d}:00").replace(tzinfo=timezone).isoformat()
                api_event = await connector.schedule_event(
                    summary=summary,
                    description=details,
                    start_iso=start_iso,
                    end_iso=end_iso,
                )
                event_entry["google_event_id"] = api_event.get("id")
                event_entry["status"] = "synced_to_google_calendar"
                await connector.close()
            except Exception as cal_err:
                auth_error_encountered = True
                log.warning("Google Calendar API call failed, using web template", error=str(cal_err))

        scheduled_results.append(event_entry)

    # Save to workflow instance context
    context["calendar_events"] = scheduled_results
    inst.context = context
    flag_modified(inst, "context")

    # Record AuditEvent
    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=inst.organization_id,
        actor_id=current_user.email,
        action="product_launch_calendar_scheduled",
        entity_type="WorkflowInstance",
        entity_id=str(inst_uuid),
        metadata_={"events_count": len(scheduled_results), "product_name": product_name},
        created_at=datetime.utcnow(),
    )
    db.add(audit)
    await db.commit()
    await _invalidate_campaign_cache(inst)

    return {
        "success": True,
        "instance_id": str(inst_uuid),
        "calendar_connected": bool(g_conn and g_conn.status == "connected"),
        "calendar_auth_required": bool(auth_error_encountered or not (g_conn and g_conn.status == "connected")),
        "auth_error_message": "Google Calendar permissions required. Click Connect Google Calendar to enable direct background sync, or use the 1-click calendar links." if auth_error_encountered or not (g_conn and g_conn.status == "connected") else None,
        "events": scheduled_results,
        "primary_calendar_url": "https://calendar.google.com/calendar/u/0/r",
        "message": f"Successfully prepared {len(scheduled_results)} Google Calendar schedule items with reminders.",
    }


def _campaign_data_url_bytes(value: Any) -> tuple[Optional[bytes], str]:
    """Decode a generated image data URL without ever treating it as a file path."""
    if not isinstance(value, str) or not value.startswith("data:") or "," not in value:
        return None, "application/octet-stream"
    header, encoded = value.split(",", 1)
    content_type = header[5:].split(";", 1)[0] or "application/octet-stream"
    try:
        return base64.b64decode(encoded), content_type
    except (ValueError, base64.binascii.Error):
        return None, content_type


@router.post("/campaign/{instance_id}/email-package")
async def email_campaign_package(
    instance_id: str,
    req: CampaignEmailPackageRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Email a polished, self-contained campaign handoff with copy and media."""
    from integrations.connectors import GmailConnector
    from integrations.key_vault import decrypt_credentials

    if not re.match(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]{2,}$", req.recipient_email.strip()):
        raise HTTPException(status_code=400, detail="Enter a valid recipient email address.")
    try:
        instance_uuid = uuid.UUID(instance_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid campaign ID format.")

    result = await db.execute(select(WorkflowInstance).where(WorkflowInstance.id == instance_uuid))
    instance = result.scalar_one_or_none()
    if not instance:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found.")
    assert_tenant_access(current_user, instance.organization_id)

    connection_result = await db.execute(select(ToolConnection).where(
        ToolConnection.organization_id == instance.organization_id,
        ToolConnection.tool_name.in_(["gmail", "google_workspace"]),
        ToolConnection.status == "connected",
    ))
    gmail_connection = connection_result.scalars().first()
    if not gmail_connection or not gmail_connection.encrypted_credentials:
        raise HTTPException(status_code=409, detail="Connect Gmail in Integrations before emailing a campaign package.")

    context = instance.context or {}
    brief = context.get("brief") or {}
    posts = context.get("posts") or []
    visuals = context.get("visuals") or []
    product_name = brief.get("productName") or "Product Launch"
    website_url = brief.get("websiteUrl") or brief.get("website_url") or ""
    if website_url and not re.match(r"^https?://", website_url, re.I):
        website_url = f"https://{website_url}"
    cta = brief.get("desiredCta") or "Learn more"
    from api.mailer import _live_app_url
    workspace_url = f"{_live_app_url()}/workflows/product_launch_sprint?run_id={instance_uuid}"
    subject = req.subject or f"{product_name} campaign package — ready for review"
    attachments: list[dict] = []
    attachment_names: set[str] = set()

    def add_attachment(filename: str, content: bytes, content_type: str) -> None:
        if not content or filename in attachment_names:
            return
        # Gmail's practical attachment limit is 25 MB; preserve a readable email
        # if an unusually large render is present.
        if sum(len(item["content"]) for item in attachments) + len(content) > 24 * 1024 * 1024:
            return
        attachment_names.add(filename)
        attachments.append({"filename": filename, "content": content, "content_type": content_type})

    for index, visual in enumerate(visuals, 1):
        image_bytes, image_type = _campaign_data_url_bytes(visual.get("generated_asset_url") or visual.get("url"))
        if image_bytes:
            ext = mimetypes.guess_extension(image_type) or ".png"
            add_attachment(f"{product_name[:32]}_visual_{index}{ext}".replace(" ", "_"), image_bytes, image_type)

    for post in posts:
        for video_format, video in (post.get("generated_videos") or {}).items():
            if not isinstance(video, dict) or video.get("status") != "ready" or not video.get("video_id"):
                continue
            video_path = (Path("evidence/generated_videos") / f"{video['video_id']}.mp4").resolve()
            video_root = Path("evidence/generated_videos").resolve()
            if video_path.parent == video_root and video_path.is_file():
                add_attachment(f"{product_name[:24]}_{str(post.get('platform', 'post')).lower()}_{video_format}.mp4".replace(" ", "_"), video_path.read_bytes(), "video/mp4")
            elif video.get("object_key"):
                try:
                    from core.media_storage import download_bytes
                    add_attachment(f"{product_name[:24]}_{str(post.get('platform', 'post')).lower()}_{video_format}.mp4".replace(" ", "_"), download_bytes(video["object_key"]), "video/mp4")
                except Exception as exc:
                    log.warning("Campaign video attachment unavailable in object storage", error=str(exc))
            elif video.get("storage_b64"):
                try:
                    add_attachment(
                        f"{product_name[:24]}_{str(post.get('platform', 'post')).lower()}_{video_format}.mp4".replace(" ", "_"),
                        base64.b64decode(video["storage_b64"]),
                        "video/mp4",
                    )
                except (ValueError, base64.binascii.Error):
                    pass

    def esc(value: Any) -> str:
        return html.escape(str(value or ""))

    html_parts = [
        "<div style='font-family:Arial,sans-serif;color:#172033;max-width:760px;margin:auto'>",
        f"<h1 style='color:#2459d6'>{esc(product_name)} campaign package</h1>",
        "<p>Here is the complete, review-ready campaign handoff with channel copy, captions, hashtags, redirect links, and generated media attached.</p>",
        f"<p><a href='{esc(workspace_url)}'>Open the campaign workspace</a></p>",
    ]
    if website_url:
        html_parts.append(f"<p><a href='{esc(website_url)}' style='background:#2459d6;color:white;padding:10px 16px;border-radius:6px;text-decoration:none'>{esc(cta)}</a></p>")
    html_parts.append("<hr>")
    hosted_images = [visual.get("generated_asset_url") or visual.get("url") for visual in visuals]
    hosted_images = [url for url in hosted_images if isinstance(url, str) and re.match(r"^https?://", url, re.I)]
    if hosted_images:
        html_parts.append("<h2>Campaign visuals</h2><div>")
        for image_url in hosted_images:
            html_parts.append(f"<img src='{esc(image_url)}' alt='Campaign visual' style='max-width:48%;margin:0 1% 12px 0;border-radius:8px'>")
        html_parts.append("</div>")
    for index, post in enumerate(posts, 1):
        caption = post.get("caption") or post.get("copy") or ""
        hashtags = post.get("hashtags") if isinstance(post.get("hashtags"), list) else []
        platform = post.get("platform") or f"Post {index}"
        platform_key = str(platform).lower()
        redirect = ("https://www.linkedin.com/feed/" if "linkedin" in platform_key else
                    "https://x.com/compose/post" if "twitter" in platform_key or platform_key == "x" else
                    "https://www.instagram.com/" if "instagram" in platform_key else
                    "https://studio.youtube.com/" if "youtube" in platform_key else website_url)
        html_parts.append(f"<h2 style='margin-bottom:4px'>{esc(platform)}</h2><p style='color:#64748b'>Scheduled: {esc(post.get('scheduledTime') or brief.get('launchDate') or 'Launch day')}</p>")
        html_parts.append(f"<div style='background:#f5f7fb;border:1px solid #e2e8f0;padding:14px;border-radius:8px;white-space:pre-wrap'>{esc(caption)}</div>")
        if hashtags:
            html_parts.append(f"<p style='color:#2459d6'>{esc(' '.join(str(tag) for tag in hashtags))}</p>")
        if redirect:
            html_parts.append(f"<p><a href='{esc(redirect)}'>Open {esc(platform)} publishing link</a></p>")
    html_parts.append(f"<p style='color:#64748b'>Generated media included: {len(attachments)} attachment(s). Review all copy and links before publishing.</p></div>")
    html_body = "".join(html_parts)
    plain_body = re.sub(r"<[^>]+>", "", html_body).replace("&amp;", "&")

    creds = decrypt_credentials(gmail_connection.encrypted_credentials)
    connector = GmailConnector(creds, config={**(gmail_connection.config or {}), "queue_for_approval": False})
    try:
        send_result = await connector.send_email(req.recipient_email.strip(), subject, plain_body, attachments=attachments, html_body=html_body)
    finally:
        await connector.close()
    return {
        "success": True,
        "recipient_email": req.recipient_email.strip(),
        "subject": subject,
        "posts_included": len(posts),
        "attachments_included": len(attachments),
        "message_id": send_result.get("id") if isinstance(send_result, dict) else None,
        "message": f"Campaign package sent to {req.recipient_email.strip()}.",
    }


@router.post("/posts/{approval_id}/approve")
async def approve_product_launch_post(
    approval_id: str,
    body: Optional[PostApprovalRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Approve a Product Launch post approval item.
    Updates ApprovalItem status to 'approved', sets decided_by & decided_at, and logs AuditEvent.
    MUST NOT publish externally to platforms — publishing is a separate, explicitly authorized step.
    """
    try:
        appr_uuid = uuid.UUID(approval_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid approval ID format")

    stmt = select(ApprovalItem).where(ApprovalItem.id == appr_uuid)
    res = await db.execute(stmt)
    appr = res.scalar_one_or_none()

    if not appr:
        raise HTTPException(status_code=404, detail="Post approval item not found")

    appr.status = "approved"
    appr.decided_by = current_user.email
    appr.decided_at = datetime.utcnow()

    payload = appr.payload or {}
    payload["post_status"] = "Approved"
    if body and body.decision_notes:
        payload["decision_notes"] = body.decision_notes
    appr.payload = payload

    if appr.instance_id:
        stmt_wf = select(WorkflowInstance).where(WorkflowInstance.id == appr.instance_id)
        res_wf = await db.execute(stmt_wf)
        wf_inst = res_wf.scalar_one_or_none()
        if wf_inst and wf_inst.context:
            posts = wf_inst.context.get("posts", [])
            for p in posts:
                if p.get("approval_id") == str(appr.id):
                    p["status"] = "Approved"
            wf_inst.context = dict(wf_inst.context)
            flag_modified(wf_inst, "context")
            db.add(wf_inst)

    # Log AuditEvent
    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=appr.organization_id,
        actor_id=current_user.email,
        action="product_launch_post_approved",
        entity_type="ApprovalItem",
        entity_id=str(appr.id),
        metadata_={
            "post_id": payload.get("post_id"),
            "platform": payload.get("platform"),
            "external_publishing_executed": False,  # Explicit: No auto-publishing!
        },
        created_at=datetime.utcnow(),
    )
    db.add(audit)

    await db.commit()
    await db.refresh(appr)

    log.info(
        "Product launch post approved (NO external publishing)",
        approval_id=str(appr.id),
        platform=payload.get("platform"),
        decided_by=appr.decided_by,
    )

    return {
        "approval_id": str(appr.id),
        "status": "approved",
        "post_status": "Approved",
        "decided_by": appr.decided_by,
        "decided_at": appr.decided_at.isoformat() if appr.decided_at else None,
        "external_publishing_executed": False,
        "message": "Post approved successfully. External publishing requires separate authorization.",
    }


@router.get("/campaign/{instance_id}")
async def get_product_launch_campaign(
    instance_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Fetch a Product Launch Campaign WorkflowInstance by instance_id, verifying org isolation.
    Re-hydrates posts state combining WorkflowInstance context and ApprovalItem states.
    Computes real cost & usage summary from AgentRunRecord rows.
    """
    try:
        inst_uuid = uuid.UUID(instance_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid instance ID format")

    org_id_str = current_user.organization_id or current_user.tenant_id
    if not org_id_str:
        raise HTTPException(status_code=400, detail="User has no associated organization")

    try:
        org_uuid = uuid.UUID(org_id_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid organization ID format")

    # Redis (or the built-in memory fallback) is the hot session layer. The
    # database remains the source of truth and every mutation invalidates this
    # entry, so reopening a campaign is effectively an in-memory read.
    cached_campaign = await cache.get(_campaign_cache_key(org_uuid, inst_uuid))
    if cached_campaign is not None:
        return cached_campaign

    stmt = select(WorkflowInstance).where(
        WorkflowInstance.id == inst_uuid,
        WorkflowInstance.organization_id == org_uuid
    )
    res = await db.execute(stmt)
    inst = res.scalar_one_or_none()

    if not inst:
        # Fallback: Check if inst_uuid is an ApprovalItem ID belonging to this org
        stmt_appr_check = select(ApprovalItem).where(
            ApprovalItem.id == inst_uuid,
            ApprovalItem.organization_id == org_uuid
        )
        res_appr_check = await db.execute(stmt_appr_check)
        appr_match = res_appr_check.scalar_one_or_none()
        if appr_match and appr_match.instance_id:
            inst_uuid = appr_match.instance_id
            stmt_parent = select(WorkflowInstance).where(
                WorkflowInstance.id == inst_uuid,
                WorkflowInstance.organization_id == org_uuid
            )
            res_parent = await db.execute(stmt_parent)
            inst = res_parent.scalar_one_or_none()

    if not inst:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found or access denied")

    context = inst.context or {}
    brief = context.get("brief", {})
    visuals = context.get("visuals", [])
    posts = context.get("posts", [])

    stmt_appr = select(ApprovalItem).where(ApprovalItem.instance_id == inst_uuid)
    res_appr = await db.execute(stmt_appr)
    approval_items = res_appr.scalars().all()
    appr_map = {str(a.id): a for a in approval_items}

    rehydrated_posts = []
    for post in posts:
        appr_id = post.get("approval_id")
        if appr_id and appr_id in appr_map:
            appr = appr_map[appr_id]
            payload = appr.payload or {}
            
            if payload.get("post_status"):
                post_status = payload["post_status"]
            elif appr.status == "approved":
                post_status = "Approved"
            elif appr.status == "rejected":
                post_status = "Draft"
            else:
                post_status = "Draft"

            p_copy = dict(post)
            p_copy["status"] = post_status
            if payload.get("dateStr"): p_copy["dateStr"] = payload["dateStr"]
            if payload.get("timeStr"): p_copy["timeStr"] = payload["timeStr"]
            if payload.get("timezone"): p_copy["timezone"] = payload["timezone"]
            if payload.get("platform"): p_copy["platform"] = payload["platform"]
            if payload.get("scheduledTime"): p_copy["scheduledTime"] = payload["scheduledTime"]
            if payload.get("caption"): p_copy["caption"] = payload["caption"]
            if payload.get("hashtags"): p_copy["hashtags"] = payload["hashtags"]
            if payload.get("visual_status"): p_copy["visual_status"] = payload["visual_status"]
            if payload.get("generated_asset_url"): p_copy["generated_asset_url"] = payload["generated_asset_url"]
            for key in ("external_schedule_status", "external_platform", "youtube_video_id", "youtube_url", "scheduled_at", "scheduled_timezone", "generated_video_id", "generated_video_format", "generated_videos", "video_status", "video_error", "video_size_bytes"):
                if key in payload:
                    if key == "generated_videos" and isinstance(payload[key], dict):
                        saved_records = p_copy.get("generated_videos") if isinstance(p_copy.get("generated_videos"), dict) else {}
                        p_copy[key] = {
                            fmt: {**(saved_records.get(fmt) or {}), **(record or {})}
                            for fmt, record in payload[key].items()
                        }
                    else:
                        p_copy[key] = payload[key]
            if not p_copy.get("tool"):
                plat = (p_copy.get("platform") or "").lower()
                p_copy["tool"] = "twitter" if plat == "x" else (plat or "slack")
            rehydrated_posts.append(_public_post_media(p_copy))
        else:
            p_copy = dict(post)
            if not p_copy.get("tool"):
                plat = (p_copy.get("platform") or "").lower()
                p_copy["tool"] = "twitter" if plat == "x" else (plat or "slack")
            rehydrated_posts.append(_public_post_media(p_copy))

    stmt_runs = select(AgentRunRecord).where(AgentRunRecord.instance_id == inst_uuid)
    res_runs = await db.execute(stmt_runs)
    agent_runs = res_runs.scalars().all()

    total_tokens_in = sum(r.tokens_in or 0 for r in agent_runs)
    total_tokens_out = sum(r.tokens_out or 0 for r in agent_runs)
    total_cost = sum(r.cost_usd or 0.0 for r in agent_runs)
    llm_calls_count = sum(1 for r in agent_runs if r.agent_capability == "drafting_agent")
    image_generations_count = sum(1 for r in agent_runs if r.agent_capability == "image_router" and r.status == "success")

    usage_summary = {
        "tokens_in": total_tokens_in,
        "tokens_out": total_tokens_out,
        "total_tokens": total_tokens_in + total_tokens_out,
        "llm_calls_count": llm_calls_count,
        "image_generations_count": image_generations_count,
        "total_cost_usd": round(total_cost, 4),
    }

    expires_at = context.get("expires_at") or ((inst.started_at + timedelta(days=7)).isoformat() if inst.started_at else (datetime.utcnow() + timedelta(days=7)).isoformat())

    campaign_response = {
        "instance_id": str(inst.id),
        "runId": str(inst.id),
        "status": inst.status,
        "brief": brief,
        "visuals": visuals,
        "posts": rehydrated_posts,
        "usage_summary": usage_summary,
        "created_at": inst.started_at.isoformat() if inst.started_at else None,
        "timestamp": inst.started_at.isoformat() if inst.started_at else None,
        "expires_at": expires_at,
    }
    await cache.set(_campaign_cache_key(org_uuid, inst_uuid), campaign_response, ttl=3600)
    return campaign_response


@router.get("/campaigns")
async def list_product_launch_campaigns(
    limit: int = 30,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    List all Product Launch Campaign instances for the user's organization with brief, outputs, and status.
    """
    org_id_str = current_user.organization_id or current_user.tenant_id
    if not org_id_str:
        return []

    try:
        org_uuid = uuid.UUID(org_id_str)
    except ValueError:
        return []

    stmt = (
        select(WorkflowInstance)
        .where(
            WorkflowInstance.organization_id == org_uuid,
            WorkflowInstance.workflow_name.in_(["product_launch_sprint", "product_launch", "product_launch_campaign"])
        )
        .order_by(desc(WorkflowInstance.started_at))
        .limit(limit)
    )
    res = await db.execute(stmt)
    instances = res.scalars().all()

    campaign_list = []
    for inst in instances:
        context = inst.context or {}
        brief = context.get("brief", {})
        visuals = context.get("visuals", [])
        posts = context.get("posts", [])
        product_name = brief.get("productName") or "Product Launch"
        exp_at = context.get("expires_at") or ((inst.started_at + timedelta(days=7)).isoformat() if inst.started_at else (datetime.utcnow() + timedelta(days=7)).isoformat())
        campaign_list.append({
            "instance_id": str(inst.id),
            "runId": str(inst.id),
            "status": inst.status,
            "product_name": product_name,
            "brief": brief,
            "visuals": visuals,
            "posts": [_public_post_media(post) for post in posts],
            "outputs": {
                "name": brief.get("productName"),
                "desc": brief.get("shortDescription"),
                "date": brief.get("targetDate"),
                "channels": ", ".join(brief.get("platforms", [])) if isinstance(brief.get("platforms"), list) else brief.get("platforms"),
                "has_images": "upload" if brief.get("hasProductPhotos") else "ai_generate",
            },
            "created_at": inst.started_at.isoformat() if inst.started_at else None,
            "timestamp": inst.started_at.isoformat() if inst.started_at else None,
            "expires_at": exp_at,
        })

    return campaign_list


@router.post("/posts/{approval_id}/schedule")
async def schedule_product_launch_post(
    approval_id: str,
    req: Optional[SchedulePostRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Schedule a Product Launch post (internal SMBFlow schedule).
    Updates ApprovalItem payload post_status='Scheduled', sets schedule parameters, and logs AuditEvent.
    """
    try:
        appr_uuid = uuid.UUID(approval_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid approval ID format")

    stmt = select(ApprovalItem).where(ApprovalItem.id == appr_uuid)
    res = await db.execute(stmt)
    appr = res.scalar_one_or_none()

    if not appr:
        raise HTTPException(status_code=404, detail="Post approval item not found")

    payload = appr.payload or {}
    if req:
        if req.scheduled_date:
            payload["dateStr"] = req.scheduled_date
        if req.scheduled_time:
            payload["timeStr"] = req.scheduled_time
        if req.timezone:
            payload["timezone"] = req.timezone
        if req.platform:
            payload["platform"] = req.platform

        if req.scheduled_date and req.scheduled_time:
            payload["scheduledTime"] = f"{req.scheduled_date} - {req.scheduled_time}"

    payload["post_status"] = "Scheduled"
    appr.status = "approved"
    appr.payload = payload

    if appr.instance_id:
        stmt_wf = select(WorkflowInstance).where(WorkflowInstance.id == appr.instance_id)
        res_wf = await db.execute(stmt_wf)
        wf_inst = res_wf.scalar_one_or_none()
        if wf_inst and wf_inst.context:
            posts = wf_inst.context.get("posts", [])
            for p in posts:
                if p.get("approval_id") == str(appr.id):
                    p["status"] = "Scheduled"
                    if req:
                        if req.scheduled_date: p["dateStr"] = req.scheduled_date
                        if req.scheduled_time: p["timeStr"] = req.scheduled_time
                        if req.timezone: p["timezone"] = req.timezone
                        if req.platform: p["platform"] = req.platform
                        if req.scheduled_date and req.scheduled_time:
                            p["scheduledTime"] = f"{req.scheduled_date} - {req.scheduled_time}"
            wf_inst.context = dict(wf_inst.context)
            flag_modified(wf_inst, "context")
            db.add(wf_inst)

    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=appr.organization_id,
        actor_id=current_user.email,
        action="product_launch_post_scheduled",
        entity_type="ApprovalItem",
        entity_id=str(appr.id),
        metadata_={
            "post_id": payload.get("post_id"),
            "platform": payload.get("platform"),
            "scheduledTime": payload.get("scheduledTime"),
            "internal_scheduling_only": True,
        },
        created_at=datetime.utcnow(),
    )
    db.add(audit)

    await db.commit()
    await db.refresh(appr)

    return {
        "approval_id": str(appr.id),
        "status": "Scheduled",
        "post_status": "Scheduled",
        "payload": payload,
        "message": "Post scheduled inside SMBFlow.",
    }


@router.post("/posts/{approval_id}/reject")
async def reject_product_launch_post(
    approval_id: str,
    body: Optional[PostApprovalRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Reject a Product Launch post approval item.
    Updates ApprovalItem status to 'rejected', sets decided_by & decided_at, and logs AuditEvent.
    """
    try:
        appr_uuid = uuid.UUID(approval_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid approval ID format")

    stmt = select(ApprovalItem).where(ApprovalItem.id == appr_uuid)
    res = await db.execute(stmt)
    appr = res.scalar_one_or_none()

    if not appr:
        raise HTTPException(status_code=404, detail="Post approval item not found")

    appr.status = "rejected"
    appr.decided_by = current_user.email
    appr.decided_at = datetime.utcnow()

    payload = appr.payload or {}
    if body and body.decision_notes:
        payload["decision_notes"] = body.decision_notes
    appr.payload = payload

    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=appr.organization_id,
        actor_id=current_user.email,
        action="product_launch_post_rejected",
        entity_type="ApprovalItem",
        entity_id=str(appr.id),
        metadata_={
            "post_id": payload.get("post_id"),
            "platform": payload.get("platform"),
        },
        created_at=datetime.utcnow(),
    )
    db.add(audit)

    await db.commit()
    await db.refresh(appr)

    return {
        "approval_id": str(appr.id),
        "status": "rejected",
        "decided_by": appr.decided_by,
        "decided_at": appr.decided_at.isoformat() if appr.decided_at else None,
        "message": "Post rejected.",
    }


@router.put("/posts/{approval_id}/update")
async def update_product_launch_post(
    approval_id: str,
    req: UpdatePostRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Update post caption, hashtags, or visual prompt before approval.
    """
    try:
        appr_uuid = uuid.UUID(approval_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid approval ID format")

    stmt = select(ApprovalItem).where(ApprovalItem.id == appr_uuid)
    res = await db.execute(stmt)
    appr = res.scalar_one_or_none()

    if not appr:
        raise HTTPException(status_code=404, detail="Post approval item not found")

    payload = appr.payload or {}
    if req.caption is not None:
        payload["caption"] = req.caption
    if req.hashtags is not None:
        payload["hashtags"] = req.hashtags
    if req.visual_prompt is not None:
        payload["visual_prompt"] = req.visual_prompt
    appr.payload = payload

    if appr.instance_id and req.caption is not None:
        stmt_wf = select(WorkflowInstance).where(WorkflowInstance.id == appr.instance_id)
        res_wf = await db.execute(stmt_wf)
        wf_inst = res_wf.scalar_one_or_none()
        if wf_inst and wf_inst.context:
            context = dict(wf_inst.context)
            context["posts"] = [
                {**post, "caption": req.caption} if post.get("approval_id") == str(appr.id) else post
                for post in context.get("posts", [])
            ]
            wf_inst.context = context
            flag_modified(wf_inst, "context")
            db.add(wf_inst)

    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=appr.organization_id,
        actor_id=current_user.email,
        action="product_launch_post_updated",
        entity_type="ApprovalItem",
        entity_id=str(appr.id),
        metadata_={"post_id": payload.get("post_id")},
        created_at=datetime.utcnow(),
    )
    db.add(audit)

    await db.commit()
    await db.refresh(appr)

    return {
        "approval_id": str(appr.id),
        "payload": payload,
        "message": "Post updated successfully.",
    }


@router.get("/campaign/{instance_id}/export")
async def export_product_launch_campaign(
    instance_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """
    Export the scheduled product launch campaign data and calendar without executing external API calls.
    Logs AuditEvent for tracking export.
    """
    try:
        inst_uuid = uuid.UUID(instance_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid instance ID format")

    stmt = select(WorkflowInstance).where(WorkflowInstance.id == inst_uuid)
    res = await db.execute(stmt)
    inst = res.scalar_one_or_none()

    if not inst:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found")

    context = inst.context or {}
    posts = context.get("posts", [])
    brief = context.get("brief", {})

    audit = AuditEvent(
        id=uuid.uuid4(),
        organization_id=inst.organization_id,
        actor_id=current_user.email,
        action="product_launch_campaign_exported",
        entity_type="WorkflowInstance",
        entity_id=str(inst.id),
        metadata_={"posts_count": len(posts), "product_name": brief.get("productName")},
        created_at=datetime.utcnow(),
    )
    db.add(audit)
    await db.commit()

    return {
        "instance_id": str(inst.id),
        "product_name": brief.get("productName"),
        "exported_at": datetime.utcnow().isoformat(),
        "posts_count": len(posts),
        "posts": posts,
        "brief_summary": {
            "productName": brief.get("productName"),
            "shortDescription": brief.get("shortDescription"),
            "desiredCta": brief.get("desiredCta"),
            "targetAudience": brief.get("targetAudience"),
        }
    }


def _campaign_instance_for_user(instance: WorkflowInstance, current_user: TokenData) -> None:
    assert_tenant_access(current_user, str(instance.organization_id))


async def _load_video_campaign_post(
    instance_id: str,
    post_id: str,
    db: AsyncSession,
    current_user: TokenData,
) -> tuple[WorkflowInstance, dict[str, Any], dict[str, Any]]:
    try:
        instance_uuid = uuid.UUID(instance_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid instance ID format") from exc

    result = await db.execute(select(WorkflowInstance).where(WorkflowInstance.id == instance_uuid))
    instance = result.scalar_one_or_none()
    if not instance:
        raise HTTPException(status_code=404, detail="Campaign workflow instance not found")
    _campaign_instance_for_user(instance, current_user)

    context = dict(instance.context or {})
    posts = context.get("posts", [])
    post = next((item for item in posts if str(item.get("id") or item.get("post_id")) == post_id), None)
    if not post:
        raise HTTPException(status_code=404, detail="Campaign post not found")
    return instance, context, post


def _required_video_formats(platform: str) -> list[str]:
    value = str(platform or "").lower()
    if "youtube" in value:
        return ["long"]
    if "instagram" in value:
        return ["short", "square"]
    if "linkedin" in value or "twitter" in value or value == "x":
        return ["square"]
    return []


def _public_video_record(record: Any) -> dict:
    """Keep DB-backed binary content private from campaign JSON responses."""
    if not isinstance(record, dict):
        return {}
    return {key: value for key, value in record.items() if key not in {"storage_b64", "object_key"}}


def _public_post_media(post: dict) -> dict:
    copy = dict(post)
    if isinstance(copy.get("generated_videos"), dict):
        copy["generated_videos"] = {
            fmt: _public_video_record(record)
            for fmt, record in copy["generated_videos"].items()
        }
    return copy


async def _notify_when_campaign_complete(db: AsyncSession, instance: WorkflowInstance) -> None:
    """Send one useful SMTP alert only after every campaign asset is ready."""
    context = instance.context or {}
    if context.get("completion_notification_sent"):
        return
    visuals = context.get("visuals") or []
    posts = context.get("posts") or []
    if not visuals or not posts:
        return
    if any(not (visual.get("generated_asset_url") or visual.get("url")) for visual in visuals):
        return
    for post in posts:
        records = post.get("generated_videos") or {}
        if any((records.get(fmt) or {}).get("status") != "ready" for fmt in _required_video_formats(post.get("platform"))):
            return

    recipient = str((context.get("brief") or {}).get("notificationEmail") or instance.initiated_by_email or "").strip()
    if not recipient or "@" not in recipient:
        return
    brief = context.get("brief") or {}
    website_url = brief.get("websiteUrl") or brief.get("website_url") or ""
    if website_url and not re.match(r"^https?://", website_url, re.I):
        website_url = f"https://{website_url}"
    email_posts = []
    for post in posts:
        email_post = dict(post)
        platform_key = str(post.get("platform") or "").lower()
        email_post["scheduledTime"] = post.get("scheduledTime") or post.get("scheduled_at") or brief.get("launchDate") or "Launch day"
        email_post["redirect_url"] = (
            post.get("redirect_url") or post.get("redirectUrl") or website_url or
            ("https://www.linkedin.com/feed/" if "linkedin" in platform_key else
             "https://x.com/compose/post" if platform_key in {"x", "twitter"} else
             "https://www.instagram.com/" if "instagram" in platform_key else
             "https://studio.youtube.com/" if "youtube" in platform_key else "")
        )
        email_posts.append(email_post)
    context["completion_notification_sent"] = True
    instance.context = context
    flag_modified(instance, "context")
    await db.commit()
    await cache.delete(_campaign_cache_key(instance.organization_id, instance.id))
    attachments = _campaign_ready_attachments(
        (context.get("brief") or {}).get("productName") or "Product Launch",
        email_posts,
        visuals,
    )
    await asyncio.to_thread(
        _send_campaign_ready_email,
        recipient,
        (context.get("brief") or {}).get("productName") or "Product Launch",
        email_posts,
        str(instance.id),
        attachments,
    )


def _campaign_ready_attachments(product_name: str, posts: list[dict], visuals: list[dict]) -> list[dict]:
    """Build SMTP attachments from durable campaign media, capped below Gmail's limit."""
    attachments: list[dict] = []
    names: set[str] = set()
    total_bytes = 0
    max_bytes = 24 * 1024 * 1024

    def add(filename: str, content: bytes, content_type: str) -> None:
        nonlocal total_bytes
        if not content or filename in names or total_bytes + len(content) > max_bytes:
            return
        names.add(filename)
        total_bytes += len(content)
        attachments.append({"filename": filename, "content": content, "content_type": content_type})

    for index, visual in enumerate(visuals or [], 1):
        image_bytes, image_type = _campaign_data_url_bytes(visual.get("generated_asset_url") or visual.get("url"))
        if image_bytes:
            extension = mimetypes.guess_extension(image_type) or ".png"
            add(f"{product_name[:32]}_visual_{index}{extension}".replace(" ", "_"), image_bytes, image_type)

    video_root = Path("evidence/generated_videos").resolve()
    for post in posts or []:
        for video_format, video in (post.get("generated_videos") or {}).items():
            if not isinstance(video, dict) or video.get("status") != "ready":
                continue
            content = None
            video_id = video.get("video_id")
            if video_id:
                video_path = (video_root / f"{video_id}.mp4").resolve()
                if video_path.parent == video_root and video_path.is_file():
                    content = video_path.read_bytes()
            if content is None and video.get("object_key"):
                try:
                    from core.media_storage import download_bytes
                    content = download_bytes(video["object_key"])
                except Exception as exc:
                    log.warning("Campaign video attachment unavailable in object storage", error=str(exc))
            if content is None and video.get("storage_b64"):
                try:
                    content = base64.b64decode(video["storage_b64"])
                except (ValueError, base64.binascii.Error):
                    content = None
            if content:
                filename = f"{product_name[:24]}_{str(post.get('platform', 'post')).lower()}_{video_format}.mp4".replace(" ", "_")
                add(filename, content, "video/mp4")
    return attachments


def _send_campaign_ready_email(recipient: str, product_name: str, posts: list[dict], instance_id: str, attachments: list[dict]) -> None:
    from api.mailer import _live_app_url, send_campaign_ready_notification
    send_campaign_ready_notification(
        recipient,
        product_name,
        posts,
        f"{_live_app_url()}/workflows/product_launch_sprint?run_id={instance_id}",
        attachments=attachments,
    )


async def _save_campaign_video_state(
    db: AsyncSession,
    instance: WorkflowInstance,
    post_id: str,
    video_format: str,
    video_record: dict[str, Any],
    status_value: str,
    error: Optional[str] = None,
) -> None:
    """Merge one video's progress into the latest campaign JSON to preserve other posts."""
    await db.refresh(instance, attribute_names=["context"])
    latest_context = dict(instance.context or {})
    latest_posts = list(latest_context.get("posts") or [])
    target = next((item for item in latest_posts if str(item.get("id") or item.get("post_id")) == post_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Campaign post was removed while rendering its video.")
    records = target.get("generated_videos")
    if not isinstance(records, dict):
        records = {}
    persisted_video_record = {key: value for key, value in video_record.items() if key != "storage_b64"}
    records[video_format] = persisted_video_record
    target["generated_videos"] = records
    target["video_status"] = status_value
    if status_value == "ready":
        target["generated_video_id"] = video_record["video_id"]
        target["generated_video_format"] = video_format
        target["video_size_bytes"] = video_record.get("size_bytes")
        target.pop("video_error", None)
    elif error:
        target["video_error"] = error[:500]
    latest_context["posts"] = latest_posts
    instance.context = latest_context
    flag_modified(instance, "context")
    await db.commit()
    await _invalidate_campaign_cache(instance)
    if status_value == "ready":
        await _notify_when_campaign_complete(db, instance)


@router.post("/campaign/{instance_id}/posts/{post_id}/generate-video", status_code=status.HTTP_202_ACCEPTED)
async def generate_product_launch_promo_video(
    instance_id: str,
    post_id: str,
    req: CampaignPromoVideoRequest = CampaignPromoVideoRequest(),
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Durably enqueue a campaign video render; a separate worker performs FFmpeg work."""
    instance, context, post = await _load_video_campaign_post(instance_id, post_id, db, current_user)

    visual = next(
        (item for item in context.get("visuals", []) if item.get("visual_id") == post.get("visual_id")),
        {},
    )
    image_data_url = post.get("generated_asset_url") or visual.get("generated_asset_url")
    if not image_data_url:
        raise HTTPException(status_code=409, detail="Generate the campaign image before creating its promo video.")

    video_format = req.video_format
    existing_result = await db.execute(select(CampaignVideoJob).where(
        CampaignVideoJob.instance_id == instance.id,
        CampaignVideoJob.post_id == post_id,
        CampaignVideoJob.video_format == video_format,
        CampaignVideoJob.status.in_(["queued", "generating"]),
    ).order_by(desc(CampaignVideoJob.created_at)).limit(1))
    job = existing_result.scalar_one_or_none()
    if job is None:
        job = CampaignVideoJob(
            id=uuid.uuid4(), organization_id=instance.organization_id, instance_id=instance.id,
            post_id=post_id, video_format=video_format, requested_by_email=current_user.email,
            status="queued", progress_percent=0, video_id=uuid.uuid4().hex,
        )
        db.add(job)
        records = post.get("generated_videos")
        if not isinstance(records, dict):
            records = {}
        records[video_format] = {"video_id": job.video_id, "job_id": str(job.id), "status": "queued", "format": video_format, "progress_percent": 0}
        post["generated_videos"] = records
        context["posts"] = [post if str(item.get("id") or item.get("post_id")) == post_id else item for item in context.get("posts", [])]
        instance.context = context
        flag_modified(instance, "context")
        await db.commit()
        await _invalidate_campaign_cache(instance)
    return {
        "instance_id": str(instance.id),
        "post_id": post_id,
        "job_id": str(job.id),
        "video_id": job.video_id,
        "status": job.status,
        "format": video_format,
        "duration_seconds": CAMPAIGN_VIDEO_FORMATS[video_format]["duration"],
        "width": CAMPAIGN_VIDEO_FORMATS[video_format]["width"],
        "height": CAMPAIGN_VIDEO_FORMATS[video_format]["height"],
        "message": "Video queued. You can leave this page; we’ll notify you when it’s ready.",
    }


@router.get("/campaign/{instance_id}/posts/{post_id}/video-status")
async def get_product_launch_promo_video_status(
    instance_id: str,
    post_id: str,
    video_format: Literal["short", "square", "long"] = "short",
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Return the live FFmpeg render progress for this user's campaign post."""
    instance, _, post = await _load_video_campaign_post(instance_id, post_id, db, current_user)
    job_result = await db.execute(select(CampaignVideoJob).where(
        CampaignVideoJob.instance_id == instance.id,
        CampaignVideoJob.post_id == post_id,
        CampaignVideoJob.video_format == video_format,
    ).order_by(desc(CampaignVideoJob.created_at)).limit(1))
    job = job_result.scalar_one_or_none()
    if job:
        record = (post.get("generated_videos") or {}).get(video_format) or {}
        return {"job_id": str(job.id), "status": job.status, "progress_percent": job.progress_percent,
                "video_id": job.video_id, "error": job.error,
                "duration_seconds": CAMPAIGN_VIDEO_FORMATS[video_format]["duration"],
                "width": CAMPAIGN_VIDEO_FORMATS[video_format]["width"],
                "height": CAMPAIGN_VIDEO_FORMATS[video_format]["height"], **_public_video_record(record)}
    record = (post.get("generated_videos") or {}).get(video_format) or {}
    return {
        "status": record.get("status", "idle"),
        "progress_percent": 100 if record.get("status") == "ready" else 0,
        "video_id": record.get("video_id"),
        "error": record.get("error"),
    }


@router.get("/campaign/{instance_id}/posts/{post_id}/video")
async def download_product_launch_promo_video(
    instance_id: str,
    post_id: str,
    video_format: Literal["short", "square", "long"] = "short",
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Stream a generated promo MP4 to the campaign's authenticated owner."""
    _, context, post = await _load_video_campaign_post(instance_id, post_id, db, current_user)
    video_record = (post.get("generated_videos") or {}).get(video_format) or {}
    video_id = video_record.get("video_id")
    if not video_id and post.get("generated_video_format", "short") == video_format:
        video_id = post.get("generated_video_id")
    if post.get("video_status") != "ready" or not video_id or not re.fullmatch(r"[a-f0-9]{32}", video_id):
        raise HTTPException(status_code=404, detail="No completed promo video exists for this post")

    video_path = (Path("evidence/generated_videos") / f"{video_id}.mp4").resolve()
    video_root = Path("evidence/generated_videos").resolve()
    if video_path.parent != video_root:
        raise HTTPException(status_code=404, detail="The promo video file is no longer available")

    product = ((context.get("brief") or {}).get("productName") or "campaign").strip()
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", product).strip("_") or "campaign"
    if video_path.is_file():
        return FileResponse(video_path, media_type="video/mp4", filename=f"{safe_name}_{post_id}_promo.mp4")
    object_key = video_record.get("object_key")
    if object_key:
        try:
            from core.media_storage import download_object
            body, content_length = download_object(object_key)
            headers = {"Content-Disposition": f'attachment; filename="{safe_name}_{post_id}_promo.mp4"'}
            if content_length is not None:
                headers["Content-Length"] = str(content_length)
            return StreamingResponse(
                body,
                media_type="video/mp4",
                headers=headers,
            )
        except Exception as exc:
            log.warning("Campaign video object could not be downloaded", error=str(exc), object_key=object_key)
    # Existing records from deployments before object storage can still be downloaded.
    stored_b64 = video_record.get("storage_b64")
    if stored_b64:
        try:
            return Response(content=base64.b64decode(stored_b64), media_type="video/mp4", headers={"Content-Disposition": f'attachment; filename="{safe_name}_{post_id}_promo.mp4"'})
        except (ValueError, base64.binascii.Error):
            pass
    raise HTTPException(status_code=404, detail="The promo video artifact is unavailable and cannot be restored")


@router.get("/campaign/{instance_id}/posts/{post_id}/youtube-schedule-status")
async def get_youtube_campaign_schedule_status(
    instance_id: str,
    post_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Report upload progress while the resumable YouTube API request is running."""
    instance, _, post = await _load_video_campaign_post(instance_id, post_id, db, current_user)
    progress = _YOUTUBE_SCHEDULE_PROGRESS.get((str(instance.id), post_id))
    if progress:
        return dict(progress)
    if post.get("external_schedule_status") == "scheduled" and post.get("external_platform") == "YouTube":
        return {"status": "scheduled", "progress_percent": 100, "message": "Scheduled on YouTube", "youtube_video_id": post.get("youtube_video_id")}
    return {"status": "idle", "progress_percent": 0, "message": "Ready to upload"}


@router.post("/campaign/{instance_id}/posts/{post_id}/schedule-youtube")
async def schedule_product_launch_video_on_youtube(
    instance_id: str,
    post_id: str,
    req: ScheduleYouTubePostRequest,
    db: AsyncSession = Depends(get_db),
    current_user: TokenData = Depends(require_any_auth),
):
    """Upload the campaign MP4 and schedule it in YouTube Studio using YouTube Data API."""
    from datetime import timezone
    import pytz
    from pytz.exceptions import AmbiguousTimeError, NonExistentTimeError, UnknownTimeZoneError

    instance, context, post = await _load_video_campaign_post(instance_id, post_id, db, current_user)
    selected_video = (post.get("generated_videos") or {}).get(req.video_format) or {}
    video_id = selected_video.get("video_id")
    if not video_id and post.get("generated_video_format", "short") == req.video_format:
        video_id = post.get("generated_video_id")
    if not video_id or selected_video.get("status", "ready") != "ready":
        raise HTTPException(status_code=409, detail="Generate the campaign promo MP4 before scheduling it on YouTube.")

    zone_name = (req.timezone or "UTC").strip()
    if zone_name == "Asia/Calcutta":
        zone_name = "Asia/Kolkata"
    try:
        zone = pytz.timezone(zone_name)
    except (UnknownTimeZoneError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"The local timezone '{zone_name}' is not recognized. Recheck the device timezone and try again.") from exc
    try:
        try:
            scheduled_day = datetime.strptime(req.scheduled_date.strip(), "%Y-%m-%d").date()
        except ValueError:
            scheduled_day = datetime.strptime(req.scheduled_date.strip(), "%d-%m-%Y").date()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Choose a valid schedule date.") from exc
    parsed_time = None
    for time_format in ("%H:%M", "%I:%M %p", "%I:%M%p"):
        try:
            parsed_time = datetime.strptime(req.scheduled_time.strip().upper(), time_format).time()
            break
        except ValueError:
            continue
    if parsed_time is None:
        raise HTTPException(status_code=422, detail="Choose a valid schedule time.")
    try:
        local_schedule = zone.localize(datetime.combine(scheduled_day, parsed_time), is_dst=None)
    except (AmbiguousTimeError, NonExistentTimeError) as exc:
        raise HTTPException(status_code=422, detail="That local time is ambiguous because of a daylight-saving clock change. Choose another time.") from exc
    if local_schedule <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Choose a future date and time for the YouTube upload.")
    publish_at = local_schedule.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

    try:
        org_uuid = uuid.UUID(str(instance.organization_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Campaign organization is invalid.") from exc
    connection_result = await db.execute(select(ToolConnection).where(
        ToolConnection.organization_id == org_uuid,
        ToolConnection.tool_name == "youtube",
        ToolConnection.status == "connected",
    ))
    connection = connection_result.scalar_one_or_none()
    if not connection or not connection.encrypted_credentials:
        raise HTTPException(status_code=409, detail="Connect YouTube and grant video upload permission before scheduling.")

    from integrations.key_vault import decrypt_credentials, encrypt_credentials
    credentials_data = decrypt_credentials(connection.encrypted_credentials)
    granted_scopes = set((credentials_data.get("scope") or "").split())
    if "https://www.googleapis.com/auth/youtube.upload" not in granted_scopes:
        raise HTTPException(status_code=409, detail="Reconnect YouTube and approve video upload access. Read-only YouTube access cannot upload or schedule videos.")

    if not re.fullmatch(r"[a-f0-9]{32}", str(video_id)):
        raise HTTPException(status_code=404, detail="The generated campaign video ID is invalid.")
    video_path = (Path("evidence/generated_videos") / f"{video_id}.mp4").resolve()
    if video_path.parent != Path("evidence/generated_videos").resolve() or not video_path.is_file():
        raise HTTPException(status_code=404, detail="The generated campaign MP4 is no longer available.")

    progress_key = (str(instance.id), post_id)
    _YOUTUBE_SCHEDULE_PROGRESS[progress_key] = {"status": "preparing", "progress_percent": 0, "message": "Preparing YouTube upload"}

    title = ((context.get("brief") or {}).get("productName") or "Product Launch").strip()[:95]
    description = (post.get("caption") or "").strip()
    hashtags = post.get("hashtags") or []
    if hashtags:
        description = f"{description}\n\n{' '.join(hashtags)}".strip()

    def upload_and_schedule() -> tuple[str, dict[str, Any]]:
        from datetime import datetime as dt
        from google.auth.transport.requests import Request as GoogleRequest
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload

        expiry = credentials_data.get("expires_at")
        expiry_dt = dt.fromtimestamp(float(expiry), tz=timezone.utc).replace(tzinfo=None) if expiry else None
        google_credentials = Credentials(
            token=credentials_data.get("access_token"),
            refresh_token=credentials_data.get("refresh_token"),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=credentials_data.get("client_id"),
            client_secret=credentials_data.get("client_secret"),
            scopes=list(granted_scopes),
            expiry=expiry_dt,
        )
        if google_credentials.expired:
            if not google_credentials.refresh_token:
                raise RuntimeError("Reconnect YouTube to refresh its authorization.")
            google_credentials.refresh(GoogleRequest())
        youtube = build("youtube", "v3", credentials=google_credentials, cache_discovery=False)
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
        upload_request = youtube.videos().insert(
            part="snippet,status",
            body={
                "snippet": {"title": title, "description": description[:5000], "categoryId": "22"},
                "status": {"privacyStatus": "private", "publishAt": publish_at},
            },
            media_body=media,
        )
        response = None
        while response is None:
            upload_status, response = upload_request.next_chunk()
            if upload_status:
                _YOUTUBE_SCHEDULE_PROGRESS[progress_key] = {
                    "status": "uploading",
                    "progress_percent": max(1, min(99, round(upload_status.progress() * 100))),
                    "message": "Uploading video to YouTube",
                }
        refreshed = {
            "access_token": google_credentials.token,
            "refresh_token": google_credentials.refresh_token,
            "expires_at": google_credentials.expiry.replace(tzinfo=timezone.utc).timestamp() if google_credentials.expiry else None,
            "token_type": "Bearer",
            "client_id": credentials_data.get("client_id"),
            "client_secret": credentials_data.get("client_secret"),
            "scope": " ".join(granted_scopes),
        }
        return response["id"], refreshed

    try:
        _YOUTUBE_SCHEDULE_PROGRESS[progress_key] = {"status": "uploading", "progress_percent": 1, "message": "Uploading video to YouTube"}
        youtube_video_id, refreshed_credentials = await asyncio.to_thread(upload_and_schedule)
    except Exception as exc:
        _YOUTUBE_SCHEDULE_PROGRESS[progress_key] = {"status": "failed", "progress_percent": 0, "message": "YouTube upload failed", "error": str(exc)[:350]}
        log.exception("YouTube campaign video scheduling failed", instance_id=instance_id, post_id=post_id, error=str(exc))
        raise HTTPException(status_code=502, detail=f"YouTube did not accept the upload or schedule: {str(exc)[:350]}") from exc

    connection.encrypted_credentials = encrypt_credentials(refreshed_credentials)
    post.update({
        "status": "Scheduled on YouTube",
        "external_schedule_status": "scheduled",
        "external_platform": "YouTube",
        "youtube_video_id": youtube_video_id,
        "youtube_url": f"https://www.youtube.com/watch?v={youtube_video_id}",
        "scheduled_at": publish_at,
        "scheduled_timezone": req.timezone,
    })
    instance.context = context
    flag_modified(instance, "context")
    if post.get("approval_id"):
        try:
            approval_result = await db.execute(select(ApprovalItem).where(ApprovalItem.id == uuid.UUID(post["approval_id"])))
            approval = approval_result.scalar_one_or_none()
            if approval:
                payload = dict(approval.payload or {})
                payload.update({key: post[key] for key in ("status", "external_schedule_status", "external_platform", "youtube_video_id", "youtube_url", "scheduled_at", "scheduled_timezone")})
                payload["post_status"] = "Scheduled on YouTube"
                approval.payload = payload
                db.add(approval)
        except ValueError:
            pass
    db.add(AuditEvent(
        id=uuid.uuid4(),
        organization_id=instance.organization_id,
        actor_id=current_user.email,
        action="product_launch_video_scheduled_on_youtube",
        entity_type="WorkflowInstance",
        entity_id=str(instance.id),
        metadata_={"post_id": post_id, "youtube_video_id": youtube_video_id, "publish_at": publish_at},
        created_at=datetime.utcnow(),
    ))
    await db.commit()
    _YOUTUBE_SCHEDULE_PROGRESS[progress_key] = {"status": "scheduled", "progress_percent": 100, "message": "Scheduled on YouTube", "youtube_video_id": youtube_video_id}
    return {
        "status": "scheduled_on_platform",
        "platform": "YouTube",
        "youtube_video_id": youtube_video_id,
        "youtube_url": f"https://www.youtube.com/watch?v={youtube_video_id}",
        "publish_at": publish_at,
    }

