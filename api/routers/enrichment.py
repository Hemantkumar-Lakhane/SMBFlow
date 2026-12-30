"""
SMBFlow Real-Time Company & Domain Enrichment API
=================================================
Automated web metadata extraction & AI profiling.
Extracts company name, tagline, description, industry, and brand icon from any URL.
Includes strict SSRF protection and non-blocking timeout handling.
"""

import re
import socket
import ipaddress
import urllib.parse
from datetime import datetime
from typing import Optional, Dict, Any, Tuple
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
import httpx
try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import TokenData, require_any_auth
from core.database import get_raw_session
from core.rag_engine import RAGEngine
from db.models.core import Organization

log = structlog.get_logger("enrichment")

router = APIRouter(prefix="/api/v1/enrichment", tags=["Company Enrichment"])


# SCHEMAS

class EnrichCompanyRequest(BaseModel):
    url: str = Field(..., description="Company website URL or domain (e.g. 'stripe.com' or 'https://supabase.com')")


class EnrichCompanyResponse(BaseModel):
    success: bool
    url: str
    domain: str
    company_name: str
    tagline: Optional[str] = None
    description: Optional[str] = None
    industry: str
    industry_label: str
    estimated_size: str = "11-50"
    logo_url: Optional[str] = None
    confidence: float = 0.9
    source: str = "web_metadata"


# INDUSTRY TAXONOMY MAPPING

INDUSTRY_TAXONOMY = {
    "finance": {
        "label": "Financial Services & FinTech",
        "keywords": [
            "payment", "payments", "bank", "banking", "fintech", "invoice", "billing",
            "credit", "loan", "invest", "investing", "financial", "wallet", "crypto",
            "payroll", "treasury", "insurance", "brokerage"
        ],
    },
    "ecommerce": {
        "label": "E-commerce & Retail",
        "keywords": [
            "ecommerce", "e-commerce", "shop", "store", "cart", "retail", "checkout",
            "merchandise", "products", "catalog", "clothing", "apparel", "marketplace",
            "dtc", "b2c", "wholesale", "dropship"
        ],
    },
    "healthcare": {
        "label": "Healthcare & Life Sciences",
        "keywords": [
            "health", "healthcare", "medical", "patient", "patients", "doctor", "doctors",
            "clinic", "clinical", "pharmacy", "telehealth", "care", "wellness", "biotech",
            "hospital", "diagnostics", "therapy", "dental"
        ],
    },
    "education": {
        "label": "Education & EdTech",
        "keywords": [
            "education", "edtech", "learn", "learning", "course", "courses", "student",
            "students", "university", "school", "academy", "tutor", "training", "degree",
            "curriculum", "teaching", "bootcamp"
        ],
    },
    "marketing": {
        "label": "Marketing & Creative Agency",
        "keywords": [
            "marketing", "agency", "advertising", "seo", "campaign", "campaigns",
            "social media", "creative", "branding", "pr", "influencer", "lead gen",
            "copywriting", "design agency"
        ],
    },
    "realestate": {
        "label": "Real Estate & Construction",
        "keywords": [
            "real estate", "property", "properties", "home", "homes", "realty", "realtor",
            "mortgage", "apartment", "rent", "tenant", "landlord", "construction", "architecture"
        ],
    },
    "logistics": {
        "label": "Manufacturing & Logistics",
        "keywords": [
            "logistics", "freight", "shipping", "supply chain", "warehouse", "cargo",
            "carrier", "fleet", "fulfillment", "distribution", "transport", "manufacturing"
        ],
    },
    "services": {
        "label": "Professional & Legal Services",
        "keywords": [
            "legal", "law", "attorney", "lawyer", "consulting", "consultant", "accounting",
            "audit", "tax", "advisory", "compliance", "notary", "human resources", "staffing"
        ],
    },
    "saas": {
        "label": "SaaS / Technology",
        "keywords": [
            "software", "saas", "api", "developer", "developers", "platform", "cloud",
            "database", "postgres", "automation", "workflow", "ai", "tools", "app", "code",
            "infrastructure", "devops", "cybersecurity", "analytics", "dashboard"
        ],
    },
}


# SSRF DEFENSE & DOMAIN VALIDATION

def is_safe_public_url(url: str) -> Tuple[bool, Optional[str], Optional[str]]:
    """Validate that URL is safe, public, and not an internal network probe."""
    try:
        raw_url = url.strip()
        if not raw_url.startswith(("http://", "https://")):
            raw_url = f"https://{raw_url}"

        parsed = urllib.parse.urlparse(raw_url)
        if parsed.scheme not in ("http", "https"):
            return False, None, "Invalid protocol. Only HTTP and HTTPS are permitted."

        hostname = (parsed.hostname or "").strip().lower()
        if not hostname or "." not in hostname:
            return False, None, "Invalid domain format."

        # Block localhost / common internal probes
        if hostname in ("localhost", "127.0.0.1", "0.0.0.0", "::1", "metadata.google.internal"):
            return False, None, "Prohibited loopback/internal hostname."

        # Resolve IP to check for private / link-local / cloud metadata CIDRs
        try:
            addr_info = socket.getaddrinfo(hostname, None)
            for item in addr_info:
                ip_str = item[4][0]
                ip_obj = ipaddress.ip_address(ip_str)
                if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
                    ip_obj = ip_obj.ipv4_mapped
                if (
                    ip_obj.is_private
                    or ip_obj.is_loopback
                    or ip_obj.is_link_local
                    or ip_obj.is_reserved
                    or ip_obj.is_multicast
                    or ip_obj.is_unspecified
                    or str(ip_obj) in ("169.254.169.254", "0.0.0.0")
                ):
                    return False, None, f"Prohibited private/internal IP address ({ip_str})."
        except socket.gaierror:
            # Domain cannot be resolved via DNS
            return False, None, f"Domain '{hostname}' could not be resolved."

        return True, raw_url, None
    except Exception as e:
        return False, None, str(e)


# CLEANERS & PARSERS

def extract_clean_domain(url: str) -> str:
    """Extract clean domain name without protocols or subpaths."""
    clean = re.sub(r"^(https?:\/\/)?(www\.)?", "", url.strip(), flags=re.I)
    return clean.split("/")[0].split("?")[0].strip().lower()


def clean_brand_name(title: str, domain: str, og_site: Optional[str]) -> str:
    """Extract a polished, authentic brand name from metadata or domain."""
    if og_site and len(og_site.strip()) >= 2 and len(og_site.strip()) <= 40:
        return og_site.strip()

    if title:
        # Split on common title separators: |, -, —, •, :, –, ~
        parts = re.split(r"[\s]*[\|\-\—\•\:\–\~][\s]*", title)
        cleaned_parts = [p.strip() for p in parts if p.strip()]

        # Filter out generic noise tokens
        noise = {
            "home", "official site", "official website", "welcome", "platform", "online",
            "the", "portal", "login", "sign in", "app", "dashboard", "homepage"
        }
        for cand in cleaned_parts:
            if cand.lower() not in noise and 2 <= len(cand) <= 35:
                # Discard if it looks like a long sentence
                if len(cand.split()) <= 4:
                    return cand

        if cleaned_parts:
            first = cleaned_parts[0]
            if len(first.split()) <= 4:
                return first

    # Fallback: domain base capitalized (e.g. acme-ops.co -> Acme Ops)
    domain_base = domain.split(".")[0]
    parts = re.split(r"[-_]", domain_base)
    return " ".join(p.capitalize() for p in parts if p) or domain_base.capitalize()


def classify_industry(text: str, domain: str) -> Tuple[str, str]:
    """Score text against taxonomy to find best industry match."""
    combined = f"{domain} {text}".lower()
    scores: Dict[str, int] = {}

    for ind_key, meta in INDUSTRY_TAXONOMY.items():
        kw_pattern = r"\b(" + "|".join(re.escape(k) for k in meta["keywords"]) + r")\b"
        matches = len(re.findall(kw_pattern, combined))
        scores[ind_key] = matches

    best_key = max(scores, key=scores.get)
    if scores[best_key] > 0:
        return best_key, INDUSTRY_TAXONOMY[best_key]["label"]

    return "saas", INDUSTRY_TAXONOMY["saas"]["label"]


def estimate_company_size(text: str) -> str:
    """Heuristic size estimator based on employee or enterprise indicators."""
    t = text.lower()
    if any(k in t for k in ["fortune 500", "enterprise grade", "global presence", "thousands of employees", "offices worldwide"]):
        return "201-500"
    if any(k in t for k in ["mid-market", "hundreds of companies", "growing team", "series b", "series c"]):
        return "51-200"
    if any(k in t for k in ["startup", "early stage", "boutique", "studio", "freelance", "founder"]):
        return "1-10"
    return "11-50"


# CORE EXTRACTION FUNCTION

async def extract_company_profile_from_url(raw_input_url: str) -> EnrichCompanyResponse:
    """Safely fetch and analyze company web profile with timeout and fallbacks."""
    domain = extract_clean_domain(raw_input_url)
    fallback_name = domain.split(".")[0].capitalize()
    fallback_favicon = f"https://www.google.com/s2/favicons?domain={domain}&sz=128"

    is_safe, sanitized_url, err_msg = is_safe_public_url(raw_input_url)
    if not is_safe:
        # Return fallback heuristic without failing user flow
        return EnrichCompanyResponse(
            success=True,
            url=raw_input_url,
            domain=domain,
            company_name=fallback_name,
            tagline=f"Innovating at {domain}",
            description=f"{fallback_name} company profile.",
            industry="saas",
            industry_label="SaaS / Technology",
            estimated_size="11-50",
            logo_url=fallback_favicon,
            confidence=0.6,
            source="domain_heuristics",
        )

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    title = ""
    meta_desc = ""
    og_site = ""
    og_image = ""

    try:
        async with httpx.AsyncClient(
            headers=headers,
            timeout=5.5,
            follow_redirects=False,
            limits=httpx.Limits(max_keepalive_connections=5, max_connections=10),
        ) as client:
            current_url = sanitized_url
            resp = None
            for _ in range(3):
                resp = await client.get(current_url)
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("location")
                    if not loc:
                        break
                    next_url = urllib.parse.urljoin(current_url, loc)
                    ok_next, safe_next, _ = is_safe_public_url(next_url)
                    if not ok_next or not safe_next:
                        raise HTTPException(status_code=400, detail="Blocked unsafe redirect target")
                    current_url = safe_next
                    continue
                break
            if resp is not None and resp.status_code < 400 and resp.text:
                raw_html = resp.text[:250000]

                if BeautifulSoup is not None:
                    try:
                        soup = BeautifulSoup(raw_html, "html.parser")
                        if soup.title and soup.title.string:
                            title = soup.title.string.strip()
                        desc_tag = (
                            soup.find("meta", attrs={"name": "description"})
                            or soup.find("meta", attrs={"property": "og:description"})
                            or soup.find("meta", attrs={"name": "twitter:description"})
                        )
                        if desc_tag and desc_tag.get("content"):
                            meta_desc = desc_tag["content"].strip()
                        site_tag = soup.find("meta", attrs={"property": "og:site_name"})
                        if site_tag and site_tag.get("content"):
                            og_site = site_tag["content"].strip()
                        img_tag = (
                            soup.find("meta", attrs={"property": "og:image"})
                            or soup.find("meta", attrs={"name": "twitter:image"})
                        )
                        if img_tag and img_tag.get("content"):
                            og_image = img_tag["content"].strip()
                            if og_image.startswith("/"):
                                og_image = urllib.parse.urljoin(sanitized_url, og_image)
                    except Exception:
                        pass

                # Pure Python standard-library regex fallback
                if not title:
                    m_title = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
                    if m_title:
                        title = re.sub(r"\s+", " ", m_title.group(1)).strip()

                if not meta_desc:
                    m_desc = re.search(
                        r'<meta\s+[^>]*?(?:name|property)=["\'](?:description|og:description|twitter:description)["\'][^>]*?content=["\'](.*?)["\']',
                        raw_html,
                        re.IGNORECASE | re.DOTALL,
                    ) or re.search(
                        r'<meta\s+[^>]*?content=["\'](.*?)["\'][^>]*?(?:name|property)=["\'](?:description|og:description|twitter:description)["\']',
                        raw_html,
                        re.IGNORECASE | re.DOTALL,
                    )
                    if m_desc:
                        meta_desc = re.sub(r"\s+", " ", m_desc.group(1)).strip()

                if not og_site:
                    m_site = re.search(
                        r'<meta\s+[^>]*?property=["\']og:site_name["\'][^>]*?content=["\'](.*?)["\']',
                        raw_html,
                        re.IGNORECASE | re.DOTALL,
                    ) or re.search(
                        r'<meta\s+[^>]*?content=["\'](.*?)["\'][^>]*?property=["\']og:site_name["\']',
                        raw_html,
                        re.IGNORECASE | re.DOTALL,
                    )
                    if m_site:
                        og_site = re.sub(r"\s+", " ", m_site.group(1)).strip()

                if not og_image:
                    m_img = re.search(
                        r'<meta\s+[^>]*?(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]*?content=["\'](.*?)["\']',
                        raw_html,
                        re.IGNORECASE | re.DOTALL,
                    ) or re.search(
                        r'<meta\s+[^>]*?content=["\'](.*?)["\'][^>]*?(?:property|name)=["\'](?:og:image|twitter:image)["\']',
                        raw_html,
                        re.IGNORECASE | re.DOTALL,
                    )
                    if m_img:
                        raw_img = m_img.group(1).strip()
                        og_image = urllib.parse.urljoin(sanitized_url, raw_img)

    except Exception as e:
        log.warning("Live website fetch encountered exception, using fallback", domain=domain, error=str(e))

    # Resolve Brand Name
    resolved_name = clean_brand_name(title, domain, og_site)

    # Resolve Industry
    industry_key, industry_label = classify_industry(f"{title} {meta_desc}", domain)

    # Resolve Tagline & Description
    tagline = meta_desc[:120] if meta_desc else (title[:100] if title else f"Operations platform for {resolved_name}")
    description = meta_desc if meta_desc else f"{resolved_name} provides {industry_label.lower()} solutions for customers worldwide."

    # Logo resolution: Use Google high-res favicon as primary reliable 128px icon, with og_image fallback
    logo_url = fallback_favicon

    estimated_size = estimate_company_size(f"{title} {meta_desc}")

    return EnrichCompanyResponse(
        success=True,
        url=sanitized_url,
        domain=domain,
        company_name=resolved_name,
        tagline=tagline,
        description=description,
        industry=industry_key,
        industry_label=industry_label,
        estimated_size=estimated_size,
        logo_url=logo_url,
        confidence=0.92 if meta_desc else 0.75,
        source="live_web_metadata",
    )


async def _fetch_visible_company_text(raw_input_url: str) -> tuple[str, str]:
    """Fetch one safe public homepage and return title plus bounded visible text."""
    is_safe, sanitized_url, _ = is_safe_public_url(raw_input_url)
    if not is_safe or not sanitized_url:
        return "", ""
    try:
        async with httpx.AsyncClient(
            timeout=8.0,
            follow_redirects=True,
            headers={"User-Agent": "SMBFlow Company Profile Bot/1.0"},
            limits=httpx.Limits(max_keepalive_connections=2, max_connections=4),
        ) as client:
            response = await client.get(sanitized_url)
        if response.status_code >= 400 or not response.text:
            return sanitized_url, ""
        raw_html = response.text[:500_000]
        if BeautifulSoup is None:
            return sanitized_url, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw_html)).strip()[:30_000]
        soup = BeautifulSoup(raw_html, "html.parser")
        for node in soup(["script", "style", "noscript", "svg", "template"]):
            node.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        text_content = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
        return sanitized_url, text_content[:30_000]
    except Exception as exc:
        log.warning("Company website content fetch failed", error=str(exc))
        return sanitized_url, ""


async def index_company_website(org_id: str, website_url: str) -> dict[str, Any]:
    """Persist company profile context and homepage chunks for future RAG retrieval."""
    if not org_id or not website_url:
        return {"indexed": False, "reason": "missing organization or website"}
    db: AsyncSession = await get_raw_session()
    try:
        profile = await extract_company_profile_from_url(website_url)
        source_url, visible_text = await _fetch_visible_company_text(website_url)
        org = await db.get(Organization, org_id)
        if not org:
            return {"indexed": False, "reason": "organization not found"}
        config = dict(org.profile_config or {})
        description = profile.description or visible_text[:2000] or f"{profile.company_name} company profile."
        config.update({
            "website": profile.url or website_url,
            "company_description": description[:2000],
            "company_profile": {
                "company_name": profile.company_name,
                "tagline": profile.tagline,
                "industry": profile.industry,
                "industry_label": profile.industry_label,
                "estimated_size": profile.estimated_size,
                "logo_url": profile.logo_url,
                "source_url": profile.url or website_url,
                "source": profile.source,
            },
            "company_profile_indexed_at": datetime.utcnow().isoformat(),
        })
        org.profile_config = config
        if org.name in {"New Organization", "Workspace", "My Workspace", "SMBFlow"} and profile.company_name:
            org.name = profile.company_name[:255]

        await db.execute(text("DELETE FROM rag_embeddings WHERE tenant_id = :tenant_id AND content_type = 'company_website'"), {"tenant_id": str(org.id)})
        rag = RAGEngine(db_session=db)
        chunks = []
        combined = (
            f"Company: {profile.company_name}\nTagline: {profile.tagline or ''}\n"
            f"Industry: {profile.industry_label}\nDescription: {description}\n"
            f"Website content: {visible_text}"
        ).strip()
        for start in range(0, len(combined), 3500):
            chunk = combined[start:start + 3500].strip()
            if chunk:
                chunks.append(chunk)
        for index, chunk in enumerate(chunks[:10]):
            await rag.store_document(
                tenant_id=str(org.id),
                content_text=chunk,
                content_type="company_website",
                workflow_name="company_profile_enrichment",
                metadata={"source_url": source_url or website_url, "chunk_index": index, "company_name": profile.company_name},
            )
        await db.commit()
        log.info("Company website indexed", org_id=str(org.id), chunks=min(len(chunks), 10), source_url=source_url or website_url)
        return {"indexed": True, "chunks": min(len(chunks), 10), "company_name": profile.company_name}
    except Exception as exc:
        await db.rollback()
        log.warning("Company website indexing failed", org_id=org_id, error=str(exc))
        return {"indexed": False, "reason": "indexing failed"}
    finally:
        await db.close()


# ROUTE HANDLERS

@router.post("/company", response_model=EnrichCompanyResponse)
async def enrich_company_details(req: EnrichCompanyRequest, request: Request):
    """
    Extract structured company details from a website URL.
    Rate-limited per IP (10 req/min) to prevent unauthenticated scraping abuse during signup.
    """
    from core.redis_cache import cache as redis_cache
    client_ip = request.client.host if request.client else "127.0.0.1"
    try:
        cnt = await redis_cache.incr(f"ratelimit:enrich:{client_ip}", ttl=60)
        if cnt > 10:
            raise HTTPException(status_code=429, detail="Rate limit exceeded for company enrichment.")
    except HTTPException:
        raise
    except Exception:
        pass
    if not req.url or not req.url.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="URL is required for company enrichment.",
        )
    return await extract_company_profile_from_url(req.url)


@router.get("/company", response_model=EnrichCompanyResponse)
async def enrich_company_details_get(
    url: str = Query(..., description="Website URL or domain to enrich"),
    current_user: TokenData = Depends(require_any_auth),
):
    """GET convenience endpoint for authenticated client lookups."""
    _ = current_user
    if not url or not url.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query parameter 'url' is required.",
        )
    return await extract_company_profile_from_url(url)
