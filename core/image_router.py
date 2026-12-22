"""
core/image_router.py
====================
Multi-Provider Intelligent Image Generation Router for SMBFlow.

Supported Providers:
  1. Hugging Face ComfyUI/Gradio Space (IMAGE_SPACE_URL)
  2. Hugging Face open-weight Inference API models
  3. OpenAI DALL-E 3
  4. Google Gemini / Imagen
  5. Pollinations AI

Features:
  - Agent Security Firewall integration to reject prompt injection / malicious exploit generation
  - AI Prompt Enhancement (Style & Tone synthesis via Groq / OpenAI / Gemini)
  - Automatic quota exhaustion recovery (429 gracefully cascades to next provider)
  - Base64 local artifact persistence + data URL delivery
"""

import asyncio
import base64
import hashlib
import json
import os
import random
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
import structlog
from core.security_firewall import AgentSecurityFirewall
from core.redis_cache import cache

log = structlog.get_logger()


class ImageRouter:
    """
    Multi-Provider Image Generation Router for Product Launch & Marketing visuals.
    Cascades through configured providers: OpenAI DALL-E 3 -> Gemini -> Hugging Face -> Pollinations.
    Never returns fake placeholders. Real images only.
    """

    def __init__(
        self,
        default_model: str = "dall-e-3",
        pollinations_model: str = "flux",
    ):
        self.default_model = default_model
        self.pollinations_model = pollinations_model

    def _generation_cache_key(
        self,
        prompt: str,
        visual_role: str,
        aspect_ratio: str,
        negative_prompt: str,
    ) -> str:
        digest = hashlib.sha256(
            json.dumps(
                {
                    "prompt": prompt,
                    "visual_role": visual_role,
                    "aspect_ratio": aspect_ratio,
                    "negative_prompt": negative_prompt,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        return f"image:generation:{digest}"

    async def _cache_generated_result(
        self,
        cache_key: str,
        result: Dict[str, Any],
    ) -> None:
        if "PYTEST_CURRENT_TEST" in os.environ:
            return
        if os.environ.get("IMAGE_CACHE_ENABLED", "true").lower() == "false":
            return
        ttl = max(300, int(os.environ.get("IMAGE_CACHE_TTL_SECONDS", "86400")))
        await cache.set(cache_key, result, ttl=ttl)

    async def generate(
        self,
        prompt: str,
        visual_role: str,
        aspect_ratio: str = "16:9",
        product_brief: Optional[Dict[str, Any]] = None,
        brand_context: Optional[Dict[str, Any]] = None,
        reference_images: Optional[List[str]] = None,
        resolution: str = "1K",
        model_override: Optional[str] = None,
        preview_only: bool = False,
        style: Optional[str] = None,
        tone: Optional[str] = None,
        enhanced_prompt: Optional[str] = None,
        negative_prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Generate image asset from prompt, visual role, brief, and brand context.
        Enhances prompt with style and tone if not already enhanced.
        Cascades through OpenAI DALL-E 3 -> Google Gemini -> Hugging Face -> Pollinations AI.
        """
        brief = product_brief or {}
        product_name = brief.get("productName") or brief.get("product_name") or "SMBFlow Launch"
        platform = brief.get("platform") or (brief.get("platforms")[0] if isinstance(brief.get("platforms"), list) and brief.get("platforms") else "LinkedIn")

        # ── 1. Security Firewall Gate ─────────────────────────────────────────
        AgentSecurityFirewall.assert_safe(f"{product_name} {visual_role} {prompt} {enhanced_prompt or ''}", agent_name="image_router")

        from core.prompt_enhancer import enhance_image_prompt, PLATFORM_SPECS, _get_platform_key

        platform_key = _get_platform_key(platform)
        specs = PLATFORM_SPECS[platform_key]
        img_width = specs["width"]
        img_height = specs["height"]
        applied_style = style or "photorealistic"
        applied_tone = tone or "professional"
        suggested_caption = None

        if enhanced_prompt and enhanced_prompt.strip():
            positive_prompt = enhanced_prompt.strip()
            negative_prompt = (negative_prompt or "").strip()
            log.info("ImageRouter: using user-refined enhanced prompt", prompt_preview=positive_prompt[:80])
        else:
            enhanced = await enhance_image_prompt(
                product_brief=brief,
                visual_role=visual_role,
                raw_prompt=prompt or "",
                aspect_ratio=aspect_ratio,
                platform=platform,
                style=style,
                tone=tone,
            )
            positive_prompt = enhanced["positive_prompt"]
            negative_prompt = enhanced["negative_prompt"]
            img_width = enhanced.get("width", img_width)
            img_height = enhanced.get("height", img_height)
            applied_style = enhanced.get("style", applied_style)
            applied_tone = enhanced.get("tone", applied_tone)
            suggested_caption = enhanced.get("suggested_caption")

        positive_prompt = self._build_professional_prompt(
            positive_prompt=positive_prompt,
            product_name=product_name,
            visual_role=visual_role,
            platform=platform,
            aspect_ratio=aspect_ratio,
        )

        generation_cache_key = self._generation_cache_key(
            prompt=positive_prompt,
            visual_role=visual_role,
            aspect_ratio=aspect_ratio,
            negative_prompt=negative_prompt or "",
        )
        cache_enabled = (
            "PYTEST_CURRENT_TEST" not in os.environ
            and os.environ.get("IMAGE_CACHE_ENABLED", "true").lower() != "false"
        )
        cached_result = await cache.get(generation_cache_key) if cache_enabled else None
        if cached_result and cached_result.get("status") == "generated":
            log.info("Image generation served from cache", role=visual_role)
            cached_result.update({
                "enhanced_prompt": positive_prompt,
                "negative_prompt": negative_prompt,
                "style": applied_style,
                "tone": applied_tone,
                "suggested_caption": suggested_caption,
                "cache_hit": True,
            })
            return cached_result

        log.info(
            "ImageRouter.generate starting",
            role=visual_role,
            aspect_ratio=aspect_ratio,
            product_name=product_name,
            resolution=resolution,
            style=applied_style,
            tone=applied_tone,
            preview_only=preview_only,
        )

        if preview_only:
            preview_url = self._generate_preview_svg_url(product_name, visual_role, positive_prompt, aspect_ratio, resolution)
            return {
                "status": "preview_only",
                "generated_asset_url": preview_url,
                "generation_model": "svg_preview",
                "provider": "preview",
                "resolution": resolution,
                "aspect_ratio": aspect_ratio,
                "visual_role": visual_role,
                "visual_prompt": prompt,
                "enhanced_prompt": positive_prompt,
                "negative_prompt": negative_prompt,
                "style": applied_style,
                "tone": applied_tone,
                "suggested_caption": suggested_caption,
                "created_at": datetime.utcnow().isoformat(),
            }

        provider_errors = []

        # ── 1. PROVIDER: Hugging Face ComfyUI/Gradio Space ──────────────────
        image_space_url = os.environ.get("IMAGE_SPACE_URL", "").strip()
        if image_space_url:
            try:
                for attempt in range(1, int(os.environ.get("IMAGE_SPACE_MAX_ATTEMPTS", "2")) + 1):
                    space_res = await self._generate_huggingface_space(
                        prompt=positive_prompt,
                        visual_role=visual_role,
                        aspect_ratio=aspect_ratio,
                        product_name=product_name,
                        negative_prompt=negative_prompt or "",
                        space_url=image_space_url,
                        width=img_width,
                        height=img_height,
                    )
                    if space_res and space_res.get("status") == "generated":
                        log.info("Image generation (Hugging Face Space) succeeded", role=visual_role, attempt=attempt)
                        space_res.update({
                            "enhanced_prompt": positive_prompt,
                            "negative_prompt": negative_prompt,
                            "style": applied_style,
                            "tone": applied_tone,
                            "suggested_caption": suggested_caption,
                        })
                        await self._cache_generated_result(generation_cache_key, space_res)
                        return space_res
                    provider_errors.append(
                        f"HuggingFaceSpace attempt {attempt}: "
                        f"{space_res.get('error') if space_res else 'empty response'}"
                    )
            except Exception as e:
                provider_errors.append(f"HuggingFaceSpace Exception: {str(e)}")
                log.warning("HuggingFace Space generation failed, cascading", error=str(e))

        # ── 2. PROVIDER: Hugging Face open-weight models ─────────────────────
        hf_token = os.environ.get("HUGGINGFACE_API_KEY") or os.environ.get("HF_TOKEN")
        hf_models = [
            os.environ.get("HF_IMAGE_FLUX_MODEL", "black-forest-labs/FLUX.1-schnell"),
            os.environ.get("HF_IMAGE_Z_IMAGE_MODEL", "Tongyi-MAI/Z-Image-Turbo"),
            os.environ.get("HF_IMAGE_SDXL_MODEL", "stabilityai/stable-diffusion-xl-base-1.0"),
        ]
        if hf_token:
            for hf_model in dict.fromkeys(hf_models):
                if not hf_model:
                    continue
                try:
                    hf_res = await self._generate_huggingface(
                        prompt=positive_prompt,
                        visual_role=visual_role,
                        aspect_ratio=aspect_ratio,
                        product_name=product_name,
                        api_key=hf_token,
                        negative_prompt=negative_prompt or "",
                        model_id=hf_model,
                    )
                    if hf_res and hf_res.get("status") == "generated":
                        log.info("Image generation (Hugging Face) succeeded", role=visual_role, model=hf_model)
                        hf_res.update({
                            "enhanced_prompt": positive_prompt,
                            "negative_prompt": negative_prompt,
                            "style": applied_style,
                            "tone": applied_tone,
                            "suggested_caption": suggested_caption,
                        })
                        await self._cache_generated_result(generation_cache_key, hf_res)
                        return hf_res
                    provider_errors.append(f"HuggingFace/{hf_model}: {hf_res.get('error') if hf_res else 'empty response'}")
                except Exception as e:
                    provider_errors.append(f"HuggingFace/{hf_model} Exception: {str(e)}")
                    log.warning(
                        "HuggingFace image model failed, cascading to next model",
                        model=hf_model,
                        error=str(e),
                    )

        # ── 2. PROVIDER: OpenAI DALL-E 3 (skip fast if disabled or quota exhausted) ─
        openai_api_key = os.environ.get("OPENAI_API_KEY")
        if openai_api_key and os.environ.get("ENABLE_OPENAI_IMAGES", "false").lower() == "true":
            try:
                dall_res = await self._generate_openai_dalle(
                    prompt=positive_prompt,
                    visual_role=visual_role,
                    aspect_ratio=aspect_ratio,
                    product_name=product_name,
                    api_key=openai_api_key,
                )
                if dall_res and dall_res.get("status") == "generated":
                    log.info("Image generation (OpenAI DALL-E 3) succeeded", role=visual_role)
                    dall_res.update({
                        "enhanced_prompt": positive_prompt,
                        "negative_prompt": negative_prompt,
                        "style": applied_style,
                        "tone": applied_tone,
                        "suggested_caption": suggested_caption,
                    })
                    await self._cache_generated_result(generation_cache_key, dall_res)
                    return dall_res
                provider_errors.append(f"OpenAI: {dall_res.get('error') if dall_res else 'empty response'}")
            except Exception as e:
                provider_errors.append(f"OpenAI Exception: {str(e)}")
                log.warning("OpenAI DALL-E generation failed, cascading to next provider", error=str(e))

        # ── 3. PROVIDER: Google Gemini / Imagen ───────────────────────────────
        gemini_api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if gemini_api_key:
            try:
                gem_res = await self._generate_gemini(
                    prompt=positive_prompt,
                    visual_role=visual_role,
                    aspect_ratio=aspect_ratio,
                    product_name=product_name,
                    model=model_override or "gemini-3.8-flash",
                    resolution=resolution,
                    api_key=gemini_api_key,
                )
                if gem_res and gem_res.get("status") == "generated":
                    log.info("Image generation (Gemini) succeeded", role=visual_role, model=gem_res.get("generation_model"))
                    gem_res.update({
                        "enhanced_prompt": positive_prompt,
                        "negative_prompt": negative_prompt,
                        "style": applied_style,
                        "tone": applied_tone,
                        "suggested_caption": suggested_caption,
                    })
                    await self._cache_generated_result(generation_cache_key, gem_res)
                    return gem_res
                provider_errors.append(f"Gemini: {gem_res.get('error') if gem_res else 'empty response'}")
            except Exception as e:
                provider_errors.append(f"Gemini Exception: {str(e)}")
                log.warning("Gemini image generation failed, cascading to next provider", error=str(e))

        # ── 4. PROVIDER: Pollinations AI (Flux / SDXL Resilient Fallback) ───────
        pollinations_api_key = os.environ.get("POLLINATIONS_API_KEY") or ""
        try:
            poll_res = await self._generate_pollinations(
                prompt=positive_prompt,
                visual_role=visual_role,
                aspect_ratio=aspect_ratio,
                product_name=product_name,
                model=self.pollinations_model,
                resolution=resolution,
                api_key=pollinations_api_key,
                negative_prompt=negative_prompt or "",
                width=img_width,
                height=img_height,
            )
            if poll_res and poll_res.get("status") == "generated":
                log.info("Image generation (Pollinations AI) succeeded", role=visual_role, model=poll_res.get("generation_model"))
                poll_res["fallback_used"] = len(provider_errors) > 0
                poll_res["previous_provider_errors"] = provider_errors
                poll_res.update({
                    "enhanced_prompt": positive_prompt,
                    "negative_prompt": negative_prompt,
                    "style": applied_style,
                    "tone": applied_tone,
                    "suggested_caption": suggested_caption,
                })
                await self._cache_generated_result(generation_cache_key, poll_res)
                return poll_res

            poll_err = poll_res.get("error", "Pollinations generation failed") if poll_res else "Empty response"
            provider_errors.append(f"Pollinations: {poll_err}")
        except Exception as poll_exc:
            provider_errors.append(f"Pollinations Exception: {str(poll_exc)}")
            log.error("Pollinations fallback exception", error=str(poll_exc))

        log.error("All image generation providers failed", errors=provider_errors)
        return {
            "status": "failed",
            "generated_asset_url": None,
            "error": " | ".join(provider_errors),
            "generation_model": self.pollinations_model,
            "provider": "multi_provider_fallback",
            "enhanced_prompt": positive_prompt,
            "negative_prompt": negative_prompt,
            "style": applied_style,
            "tone": applied_tone,
            "created_at": datetime.utcnow().isoformat(),
        }

    async def _generate_openai_dalle(
        self,
        prompt: str,
        visual_role: str,
        aspect_ratio: str,
        product_name: str,
        api_key: str,
    ) -> Dict[str, Any]:
        """Generate high-resolution commercial asset using OpenAI DALL-E 3 API."""
        try:
            import litellm
            size = "1792x1024" if aspect_ratio == "16:9" else ("1024x1792" if aspect_ratio == "9:16" else "1024x1024")
            dalle_prompt = f"Commercial product visual for '{product_name}'. Role: {visual_role}. {prompt}"
            
            response = await litellm.aimage_generation(
                model="dall-e-3",
                prompt=dalle_prompt,
                size=size,
                quality="standard",
                n=1,
                api_key=api_key,
            )

            image_url = response.data[0]["url"] if response and hasattr(response, "data") and response.data else None
            if not image_url:
                return {"status": "failed", "error": "OpenAI DALL-E returned no image URL"}

            def fetch_url(url: str) -> bytes:
                req = urllib.request.Request(url, headers={"User-Agent": "SMBFlow/1.0"})
                with urllib.request.urlopen(req, timeout=40) as resp:
                    return resp.read()

            loop = asyncio.get_running_loop()
            img_bytes = await loop.run_in_executor(None, fetch_url, image_url)

            storage_dir = Path("evidence/generated_assets")
            storage_dir.mkdir(parents=True, exist_ok=True)
            filename = f"vis_dalle_{uuid.uuid4().hex[:8]}.png"
            file_path = storage_dir / filename
            file_path.write_bytes(img_bytes)

            b64_img = base64.b64encode(img_bytes).decode("utf-8")
            asset_url = f"data:image/png;base64,{b64_img}"

            return {
                "status": "generated",
                "generated_asset_url": asset_url,
                "storage_path": str(file_path),
                "generation_model": "dall-e-3",
                "provider": "openai",
                "aspect_ratio": aspect_ratio,
                "visual_role": visual_role,
                "visual_prompt": prompt,
                "cost_usd": 0.04,
                "created_at": datetime.utcnow().isoformat(),
            }
        except Exception as err:
            return {"status": "failed", "error": str(err)}

    def _build_professional_prompt(
        self,
        positive_prompt: str,
        product_name: str,
        visual_role: str,
        platform: str,
        aspect_ratio: str,
    ) -> str:
        """Add commercial framing without replacing the campaign-specific prompt."""
        base = " ".join((positive_prompt or "").split())
        return (
            f"{base}. "
            f"Commercial campaign hero for {product_name}, visual role: {visual_role}. "
            f"Composition tailored for {platform} in {aspect_ratio} format, "
            "premium advertising art direction, intentional three-point lighting, "
            "realistic materials, crisp product edges, tactile reflections, "
            "shallow depth of field, subtle atmospheric separation, "
            "high-end editorial marketing photography, exact product silhouette, "
            "clean uncluttered background, no logos, no typography, no UI text, "
            "no mock packaging, no invented buttons or labels"
        )

    async def _generate_huggingface_space(
        self,
        prompt: str,
        visual_role: str,
        aspect_ratio: str,
        product_name: str,
        negative_prompt: str,
        space_url: str,
        width: int,
        height: int,
    ) -> Dict[str, Any]:
        """Generate an image through a deployed Hugging Face Gradio Space."""
        try:
            try:
                from gradio_client import Client
            except ImportError as import_err:
                return {
                    "status": "failed",
                    "error": "gradio_client is not installed",
                    "provider": "huggingface_space",
                }

            def sync_space_request() -> bytes:
                hf_token = os.environ.get("HUGGINGFACE_API_KEY") or os.environ.get("HF_TOKEN")
                client = Client(space_url, token=hf_token)
                result = client.predict(
                    prompt=f"Product marketing for '{product_name}'. {prompt}",
                    negative_prompt=negative_prompt,
                    width=max(256, int(width)),
                    height=max(256, int(height)),
                    api_name="/generate",
                )
                if isinstance(result, (list, tuple)):
                    result = result[0]
                if isinstance(result, dict):
                    result = result.get("path") or result.get("url")
                if not result:
                    raise RuntimeError("Hugging Face Space returned no image")

                if isinstance(result, str) and result.startswith(("http://", "https://", "data:image/")):
                    if result.startswith("data:image/"):
                        b64 = result.split(",", 1)[1]
                        return base64.b64decode(b64)
                    req = urllib.request.Request(result, headers={"User-Agent": "SMBFlow/1.0"})
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        return resp.read()

                image_path = str(result)
                with open(image_path, "rb") as image_file:
                    return image_file.read()

            loop = asyncio.get_running_loop()
            img_bytes = await loop.run_in_executor(None, sync_space_request)
            if not img_bytes or len(img_bytes) < 1000:
                return {"status": "failed", "error": "Hugging Face Space returned invalid image bytes"}

            storage_dir = Path("evidence/generated_assets")
            storage_dir.mkdir(parents=True, exist_ok=True)
            filename = f"vis_hf_space_{uuid.uuid4().hex[:8]}.png"
            file_path = storage_dir / filename
            file_path.write_bytes(img_bytes)

            b64_img = base64.b64encode(img_bytes).decode("utf-8")
            return {
                "status": "generated",
                "generated_asset_url": f"data:image/png;base64,{b64_img}",
                "storage_path": str(file_path),
                "generation_model": os.environ.get("HF_SPACE_MODEL", "Z-Image-Turbo"),
                "provider": "huggingface_space",
                "aspect_ratio": aspect_ratio,
                "visual_role": visual_role,
                "visual_prompt": prompt,
                "cost_usd": 0.0,
                "created_at": datetime.utcnow().isoformat(),
            }
        except Exception as err:
            return {"status": "failed", "error": str(err), "provider": "huggingface_space"}

    async def _generate_huggingface(
        self,
        prompt: str,
        visual_role: str,
        aspect_ratio: str,
        product_name: str,
        api_key: str,
        negative_prompt: str = "",
        model_id: str = "black-forest-labs/FLUX.1-schnell",
    ) -> Dict[str, Any]:
        """Generate one image using a Hugging Face Inference API model."""
        try:
            def sync_hf_request() -> bytes:
                try:
                    from huggingface_hub import InferenceClient
                    from PIL import Image
                except ImportError as import_err:
                    raise RuntimeError(
                        "Hugging Face image generation requires huggingface_hub and Pillow"
                    ) from import_err

                client = InferenceClient(provider="auto", api_key=api_key, timeout=30)
                image = client.text_to_image(
                    f"Product marketing for '{product_name}': {prompt}",
                    model=model_id,
                    negative_prompt=negative_prompt or None,
                )
                if not isinstance(image, Image.Image):
                    raise RuntimeError("Hugging Face returned an invalid image payload")

                from io import BytesIO
                output = BytesIO()
                image.save(output, format="PNG")
                return output.getvalue()

            loop = asyncio.get_running_loop()
            img_bytes = await loop.run_in_executor(None, sync_hf_request)

            if not img_bytes or len(img_bytes) < 1000:
                return {"status": "failed", "error": "Hugging Face returned invalid byte payload"}

            storage_dir = Path("evidence/generated_assets")
            storage_dir.mkdir(parents=True, exist_ok=True)
            filename = f"vis_hf_{uuid.uuid4().hex[:8]}.png"
            file_path = storage_dir / filename
            file_path.write_bytes(img_bytes)

            b64_img = base64.b64encode(img_bytes).decode("utf-8")
            asset_url = f"data:image/png;base64,{b64_img}"

            return {
                "status": "generated",
                "generated_asset_url": asset_url,
                "storage_path": str(file_path),
                "generation_model": model_id,
                "provider": "huggingface",
                "aspect_ratio": aspect_ratio,
                "visual_role": visual_role,
                "visual_prompt": prompt,
                "cost_usd": 0.001,
                "created_at": datetime.utcnow().isoformat(),
            }
        except Exception as err:
            return {"status": "failed", "error": str(err)}

    async def _generate_gemini(
        self,
        prompt: str,
        visual_role: str,
        aspect_ratio: str,
        product_name: str,
        model: str,
        resolution: str,
        api_key: str,
    ) -> Dict[str, Any]:
        """Real Gemini / Imagen image generation using official google-genai SDK."""
        try:
            from google import genai

            client = genai.Client(api_key=api_key)
            enhanced_prompt = (
                f"Marketing visual for product '{product_name}'. Role: {visual_role}. Aspect ratio: {aspect_ratio}. "
                f"Prompt: {prompt}. High resolution commercial product marketing visual, clean composition."
            )

            img_bytes = None

            try:
                content_res = client.models.generate_content(
                    model=model,
                    contents=f"Generate a high-quality product image: {enhanced_prompt}",
                )
                if content_res and content_res.candidates and len(content_res.candidates) > 0:
                    for part in content_res.candidates[0].content.parts:
                        if hasattr(part, "inline_data") and part.inline_data and part.inline_data.data:
                            img_bytes = part.inline_data.data
                            break
            except Exception as content_err:
                log.info("Gemini generate_content image call error", error=str(content_err))
                return {"status": "failed", "error": str(content_err)}

            if not img_bytes:
                return {
                    "status": "failed",
                    "generated_asset_url": None,
                    "error": "Gemini API returned no image data",
                    "generation_model": model,
                    "provider": "google_genai",
                }

            storage_dir = Path("evidence/generated_assets")
            storage_dir.mkdir(parents=True, exist_ok=True)
            filename = f"vis_{uuid.uuid4().hex[:8]}.png"
            file_path = storage_dir / filename
            file_path.write_bytes(img_bytes)

            b64_img = base64.b64encode(img_bytes).decode("utf-8")
            asset_url = f"data:image/png;base64,{b64_img}"

            log.info("Gemini image generation succeeded", role=visual_role, model=model, bytes_saved=len(img_bytes))

            return {
                "status": "generated",
                "generated_asset_url": asset_url,
                "storage_path": str(file_path),
                "generation_model": model,
                "provider": "google_genai",
                "resolution": resolution,
                "aspect_ratio": aspect_ratio,
                "visual_role": visual_role,
                "visual_prompt": prompt,
                "tokens_in": 50,
                "tokens_out": 100,
                "cost_usd": 0.02,
                "created_at": datetime.utcnow().isoformat(),
            }
        except Exception as api_err:
            log.error("Gemini image generation API error", error=str(api_err))
            return {
                "status": "failed",
                "generated_asset_url": None,
                "error": f"Gemini API error: {str(api_err)}",
                "generation_model": model,
                "provider": "google_genai",
                "created_at": datetime.utcnow().isoformat(),
            }

    async def _generate_pollinations(
        self,
        prompt: str,
        visual_role: str,
        aspect_ratio: str,
        product_name: str,
        model: str,
        resolution: str,
        api_key: str,
        negative_prompt: str = "",
        width: int = 1280,
        height: int = 720,
    ) -> Dict[str, Any]:
        """Generate image via Pollinations AI (Authenticated Flux or Resilient Public Fallback)."""
        if not width or not height:
            size_map = {
                "1:1":  {"width": 1024, "height": 1024},
                "16:9": {"width": 1280, "height": 720},
                "9:16": {"width": 720,  "height": 1280},
                "4:3":  {"width": 1024, "height": 768},
            }
            sz = size_map.get(aspect_ratio, {"width": 1280, "height": 720})
            width, height = sz["width"], sz["height"]

        encoded_prompt = urllib.parse.quote(prompt)

        def sync_fetch_image() -> bytes:
            if api_key and api_key not in ("dummy", "", "null"):
                auth_url = f"https://gen.pollinations.ai/image/{encoded_prompt}?key={api_key}&model={model}&width={width}&height={height}&nologo=true"
                if negative_prompt:
                    auth_url += f"&negative={urllib.parse.quote(negative_prompt[:250])}"
                try:
                    req = urllib.request.Request(auth_url, headers={"Authorization": f"Bearer {api_key}", "User-Agent": "SMBFlow/1.0"})
                    with urllib.request.urlopen(req, timeout=40) as resp:
                        data = resp.read()
                        if data and len(data) > 1000:
                            return data
                except Exception as auth_err:
                    log.warning("Pollinations auth key failed, using resilient public fallback", error=str(auth_err))

            candidate_sizes = [(width, height), (1024, 576), (800, 450), (640, 360), (512, 512)]
            last_err = None
            for w, h in candidate_sizes:
                pub_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width={w}&height={h}&safe=false"
                try:
                    req = urllib.request.Request(pub_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
                    with urllib.request.urlopen(req, timeout=35) as resp:
                        data = resp.read()
                        if data and len(data) > 1000:
                            return data
                except Exception as err:
                    last_err = err

            raise last_err or RuntimeError("All candidate resolutions failed")

        loop = asyncio.get_running_loop()
        img_bytes = await loop.run_in_executor(None, sync_fetch_image)

        storage_dir = Path("evidence/generated_assets")
        storage_dir.mkdir(parents=True, exist_ok=True)
        filename = f"vis_poll_{uuid.uuid4().hex[:8]}.png"
        file_path = storage_dir / filename
        file_path.write_bytes(img_bytes)

        b64_img = base64.b64encode(img_bytes).decode("utf-8")
        asset_url = f"data:image/png;base64,{b64_img}"

        log.info("Pollinations image generation succeeded", role=visual_role, model=model, bytes_saved=len(img_bytes))

        return {
            "status": "generated",
            "generated_asset_url": asset_url,
            "storage_path": str(file_path),
            "generation_model": model,
            "provider": "pollinations",
            "resolution": resolution,
            "aspect_ratio": aspect_ratio,
            "visual_role": visual_role,
            "visual_prompt": prompt,
            "enhanced_prompt": prompt,
            "negative_prompt": negative_prompt,
            "tokens_in": 50,
            "tokens_out": 100,
            "cost_usd": 0.00,
            "created_at": datetime.utcnow().isoformat(),
        }

    async def regenerate(
        self,
        visual_id: str,
        prompt: str,
        visual_role: str,
        aspect_ratio: str = "16:9",
        product_brief: Optional[Dict[str, Any]] = None,
        resolution: str = "1K",
        preview_only: bool = False,
        style: Optional[str] = None,
        tone: Optional[str] = None,
        enhanced_prompt: Optional[str] = None,
        negative_prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
        result = await self.generate(
            prompt=prompt,
            visual_role=visual_role,
            aspect_ratio=aspect_ratio,
            product_brief=product_brief,
            resolution=resolution,
            preview_only=preview_only,
            style=style,
            tone=tone,
            enhanced_prompt=enhanced_prompt,
            negative_prompt=negative_prompt,
        )
        result["visual_id"] = visual_id
        result["regenerated_at"] = datetime.utcnow().isoformat()
        return result

    async def edit(
        self,
        visual_id: str,
        new_prompt: str,
        visual_role: str,
        aspect_ratio: str = "16:9",
        preview_only: bool = False,
        style: Optional[str] = None,
        tone: Optional[str] = None,
        enhanced_prompt: Optional[str] = None,
        negative_prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
        result = await self.generate(
            prompt=new_prompt,
            visual_role=visual_role,
            aspect_ratio=aspect_ratio,
            preview_only=preview_only,
            style=style,
            tone=tone,
            enhanced_prompt=enhanced_prompt,
            negative_prompt=negative_prompt,
        )
        result["visual_id"] = visual_id
        result["edited_at"] = datetime.utcnow().isoformat()
        return result

    def _generate_preview_svg_url(
        self,
        product_name: str,
        role: str,
        prompt: str,
        aspect_ratio: str,
        resolution: str,
    ) -> str:
        width = 1200
        height = 1200 if aspect_ratio == "1:1" else 675
        svg_content = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}"><rect width="100%" height="100%" fill="#1e1b4b"/><text x="60" y="100" fill="#ffffff" font-size="24">{role}</text><text x="60" y="200" fill="#818cf8" font-size="40">{product_name}</text></svg>"""
        b64_svg = base64.b64encode(svg_content.encode("utf-8")).decode("utf-8")
        return f"data:image/svg+xml;base64,{b64_svg}"
