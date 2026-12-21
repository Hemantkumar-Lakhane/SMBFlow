"""Database-backed, restart-safe campaign video render worker.

Run as a dedicated Render Background Worker: ``python -m core.campaign_video_worker``.
One worker process claims one render at a time by default, keeping FFmpeg away from
the latency-sensitive API service and placing a durable lease on every claimed job.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import structlog
from sqlalchemy import or_, select
from sqlalchemy.orm.attributes import flag_modified

from core.database import AsyncSessionLocal, engine
from core.media_storage import upload_file
from core.redis_cache import cache
from core.video_generator import generate_campaign_promo_video
from db.models.core import AuditEvent, CampaignVideoJob, UserNotification, WorkflowInstance

log = structlog.get_logger()
LEASE_SECONDS = int(os.getenv("CAMPAIGN_VIDEO_JOB_LEASE_SECONDS", "900"))
MAX_ATTEMPTS = int(os.getenv("CAMPAIGN_VIDEO_JOB_MAX_ATTEMPTS", "3"))
POLL_SECONDS = float(os.getenv("CAMPAIGN_VIDEO_WORKER_POLL_SECONDS", "2"))


async def _claim_one() -> uuid.UUID | None:
    async with AsyncSessionLocal() as db:
        now = datetime.now(timezone.utc)
        exhausted_result = await db.execute(
            select(CampaignVideoJob).where(
                CampaignVideoJob.status == "generating",
                CampaignVideoJob.lease_expires_at < now,
                CampaignVideoJob.attempts >= MAX_ATTEMPTS,
            ).with_for_update(skip_locked=True).limit(20)
        )
        exhausted_jobs = exhausted_result.scalars().all()
        for stale in exhausted_jobs:
            stale.status = "failed"
            stale.error = "The video worker stopped repeatedly before finishing this render. Retry the video from the campaign."
            stale.lease_expires_at = None
            db.add(UserNotification(
                id=uuid.uuid4(), organization_id=stale.organization_id, user_email=stale.requested_by_email,
                notification_type="campaign_video_failed", title="Campaign video needs attention",
                message="The video worker stopped before finishing. Retry the video from your campaign.",
                meta={"instance_id": str(stale.instance_id), "post_id": stale.post_id,
                      "video_format": stale.video_format, "url": f"/workflows/product_launch_sprint?run_id={stale.instance_id}"},
            ))
        if exhausted_jobs:
            await db.commit()
        result = await db.execute(
            select(CampaignVideoJob)
            .where(
                or_(
                    CampaignVideoJob.status == "queued",
                    (CampaignVideoJob.status == "generating") & (CampaignVideoJob.lease_expires_at < now),
                ),
                CampaignVideoJob.attempts < MAX_ATTEMPTS,
            )
            .order_by(CampaignVideoJob.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        job = result.scalar_one_or_none()
        if not job:
            return None
        job.status = "generating"
        job.progress_percent = 0
        job.attempts += 1
        job.error = None
        job.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        job.updated_at = now
        await db.commit()
        return job.id


async def _update_progress(job_id: uuid.UUID, percent: int) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(CampaignVideoJob, job_id)
        if not job or job.status != "generating":
            return
        now = datetime.now(timezone.utc)
        job.progress_percent = max(job.progress_percent, min(99, int(percent)))
        job.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        job.updated_at = now
        result = await db.execute(select(WorkflowInstance).where(WorkflowInstance.id == job.instance_id))
        instance = result.scalar_one_or_none()
        if instance:
            context = dict(instance.context or {})
            posts = list(context.get("posts") or [])
            for post in posts:
                if str(post.get("id") or post.get("post_id")) == job.post_id:
                    records = dict(post.get("generated_videos") or {})
                    record = dict(records.get(job.video_format) or {})
                    record.update(status="generating", progress_percent=job.progress_percent)
                    records[job.video_format] = record
                    post["generated_videos"] = records
                    break
            context["posts"] = posts
            instance.context = context
            flag_modified(instance, "context")
        await db.commit()


async def _finish(job_id: uuid.UUID, *, object_key: str | None = None, size_bytes: int = 0, error: str | None = None) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(CampaignVideoJob, job_id)
        if not job:
            return
        result = await db.execute(select(WorkflowInstance).where(WorkflowInstance.id == job.instance_id))
        instance = result.scalar_one_or_none()
        if not instance:
            job.status, job.error = "failed", "Campaign was removed before the video job completed."
            await db.commit()
            return

        context = dict(instance.context or {})
        posts = list(context.get("posts") or [])
        target = next((p for p in posts if str(p.get("id") or p.get("post_id")) == job.post_id), None)
        if not target:
            job.status, job.error = "failed", "Campaign post was removed before the video job completed."
            await db.commit()
            return

        if error:
            job.status = "failed" if job.attempts >= MAX_ATTEMPTS else "queued"
            job.error = error[:500]
            job.progress_percent = 0
            records = dict(target.get("generated_videos") or {})
            records[job.video_format] = {
                **dict(records.get(job.video_format) or {}), "video_id": job.video_id,
                "job_id": str(job.id), "status": job.status, "format": job.video_format,
                "progress_percent": 0, "error": error[:500],
            }
            target["generated_videos"] = records
            target["video_status"] = job.status
            target["video_error"] = error[:500]
            if job.status == "failed":
                db.add(UserNotification(
                    id=uuid.uuid4(), organization_id=job.organization_id, user_email=job.requested_by_email,
                    notification_type="campaign_video_failed", title="Campaign video needs attention",
                    message=f"We couldn’t create your {job.video_format} campaign video. {error[:350]}",
                    meta={"instance_id": str(job.instance_id), "post_id": job.post_id,
                          "video_format": job.video_format, "url": f"/workflows/product_launch_sprint?run_id={job.instance_id}"},
                ))
        else:
            job.status, job.progress_percent = "ready", 100
            job.object_key, job.error = object_key, None
            record = {"video_id": job.video_id, "job_id": str(job.id), "object_key": object_key,
                      "status": "ready", "format": job.video_format, "size_bytes": size_bytes}
            records = dict(target.get("generated_videos") or {})
            records[job.video_format] = record
            target["generated_videos"] = records
            target["video_status"] = "ready"
            target["generated_video_id"] = job.video_id
            target["generated_video_format"] = job.video_format
            target["video_size_bytes"] = size_bytes
            target.pop("video_error", None)
            db.add(AuditEvent(
                id=uuid.uuid4(), organization_id=job.organization_id, actor_id=job.requested_by_email,
                action="product_launch_video_generated", entity_type="WorkflowInstance",
                entity_id=str(instance.id), metadata_={"post_id": job.post_id, "video_id": job.video_id},
                created_at=datetime.utcnow(),
            ))
            if target.get("approval_id"):
                try:
                    from db.models.core import ApprovalItem
                    approval = await db.get(ApprovalItem, uuid.UUID(target["approval_id"]))
                    if approval:
                        payload = dict(approval.payload or {})
                        payload.update(generated_video_id=job.video_id, generated_video_format=job.video_format,
                                       video_status="ready", generated_videos=records)
                        approval.payload = payload
                except (ValueError, TypeError):
                    pass
            db.add(UserNotification(
                id=uuid.uuid4(), organization_id=job.organization_id, user_email=job.requested_by_email,
                notification_type="campaign_video_ready", title="Campaign video is ready",
                message=f"Your {job.video_format} campaign video is ready. You can return to your campaign to review it.",
                meta={"instance_id": str(job.instance_id), "post_id": job.post_id,
                      "video_format": job.video_format, "url": f"/workflows/product_launch_sprint?run_id={job.instance_id}"},
            ))

        # Drop any legacy embedded video blobs encountered while this campaign is touched.
        for post in posts:
            records = post.get("generated_videos")
            if isinstance(records, dict):
                post["generated_videos"] = {fmt: {k: v for k, v in rec.items() if k != "storage_b64"}
                                             if isinstance(rec, dict) else rec for fmt, rec in records.items()}
        context["posts"] = posts
        instance.context = context
        flag_modified(instance, "context")
        job.lease_expires_at = None
        job.updated_at = datetime.now(timezone.utc)
        await db.commit()

        if job.status in {"ready", "failed"}:
            try:
                from core.redis_pubsub import pubsub
                await pubsub.publish("notification_created", {
                    "tenant_id": str(job.organization_id), "run_id": str(job.instance_id),
                    "title": "Campaign video is ready" if job.status == "ready" else "Campaign video needs attention",
                    "message": "Campaign video job completed", "job_id": str(job.id),
                })
            except Exception as exc:
                log.warning("Could not publish campaign video notification event", error=str(exc))

        try:
            await cache.delete(f"campaign:session:v2:{instance.organization_id}:{instance.id}")
        except Exception as exc:
            log.warning("Could not invalidate campaign cache after video job", error=str(exc), job_id=str(job_id))


async def _process(job_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.get(CampaignVideoJob, job_id)
        if not job:
            return
        instance_result = await db.execute(select(WorkflowInstance).where(WorkflowInstance.id == job.instance_id))
        instance = instance_result.scalar_one_or_none()
        if not instance:
            await _finish(job_id, error="Campaign not found.")
            return
        context = instance.context or {}
        post = next((p for p in context.get("posts", []) if str(p.get("id") or p.get("post_id")) == job.post_id), None)
        if not post:
            await _finish(job_id, error="Campaign post not found.")
            return
        visual = next((v for v in context.get("visuals", []) if v.get("visual_id") == post.get("visual_id")), {})
        image_data_url = post.get("generated_asset_url") or visual.get("generated_asset_url")
        if not image_data_url:
            await _finish(job_id, error="Generate the campaign image before creating its promo video.")
            return
        brief = context.get("brief") or {}
        images = [v.get("generated_asset_url") for v in context.get("visuals", []) if v.get("generated_asset_url")]
        if images:
            offset = int(hashlib.sha256(job.post_id.encode("utf-8")).hexdigest()[:8], 16) % len(images)
            images = images[offset:] + images[:offset]
        product_name = brief.get("productName") or "Product Launch"
        caption = post.get("caption") or ""
        cta = brief.get("desiredCta") or brief.get("cta") or f"Explore {product_name}"
        seed = int(hashlib.sha256(job.post_id.encode("utf-8")).hexdigest()[:8], 16)
        video_format = job.video_format
        video_id = job.video_id
        organization_id = str(job.organization_id)

    try:
        with tempfile.TemporaryDirectory(prefix="campaign-video-job-") as temp_dir:
            output_path = Path(temp_dir) / f"{video_id}.mp4"
            loop = asyncio.get_running_loop()
            last_written = {"percent": -10}

            def progress(percent: int) -> None:
                percent = max(0, min(99, int(percent)))
                if percent - last_written["percent"] < 5 and percent < 99:
                    return
                last_written["percent"] = percent
                asyncio.run_coroutine_threadsafe(_update_progress(job_id, percent), loop)

            await asyncio.to_thread(
                generate_campaign_promo_video, image_data_url, product_name, caption, output_path,
                video_format, images, cta, seed, progress,
            )
            object_key = f"campaign-videos/{organization_id}/{job_id}/{video_id}.mp4"
            await asyncio.to_thread(upload_file, str(output_path), object_key)
            size_bytes = output_path.stat().st_size
        await _finish(job_id, object_key=object_key, size_bytes=size_bytes)
    except Exception as exc:
        log.exception("Campaign video job failed", job_id=str(job_id), error=str(exc))
        await _finish(job_id, error=str(exc))


async def run_worker() -> None:
    concurrency = max(1, int(os.getenv("CAMPAIGN_VIDEO_WORKER_CONCURRENCY", "1")))
    active: set[asyncio.Task] = set()
    from core.redis_pubsub import pubsub
    await pubsub.connect()
    log.info("Campaign video worker started", concurrency=concurrency)
    while True:
        active = {task for task in active if not task.done()}
        while len(active) < concurrency:
            job_id = await _claim_one()
            if not job_id:
                break
            task = asyncio.create_task(_process(job_id))
            active.add(task)
        if active:
            await asyncio.wait(active, timeout=POLL_SECONDS, return_when=asyncio.FIRST_COMPLETED)
        else:
            await asyncio.sleep(POLL_SECONDS)


async def _main() -> None:
    try:
        await run_worker()
    finally:
        from core.redis_pubsub import pubsub
        await pubsub.stop()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
