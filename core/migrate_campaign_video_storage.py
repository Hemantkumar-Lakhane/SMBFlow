"""Move legacy base64 video records from workflow JSON into object storage.

Run once after migration 014 and S3-compatible storage is configured:
``python -m core.migrate_campaign_video_storage``.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import tempfile
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from core.database import AsyncSessionLocal, engine
from core.media_storage import upload_file
from db.models.core import WorkflowInstance

log = structlog.get_logger()


async def migrate() -> None:
    async with AsyncSessionLocal() as db:
        last_id = None
        while True:
            query = select(WorkflowInstance).where(WorkflowInstance.context.is_not(None)).order_by(WorkflowInstance.id).limit(1)
            if last_id is not None:
                query = query.where(WorkflowInstance.id > last_id)
            result = await db.execute(query)
            instance = result.scalar_one_or_none()
            if instance is None:
                break
            last_id = instance.id
            context = dict(instance.context or {})
            posts = list(context.get("posts") or [])
            changed = False
            for post in posts:
                records = post.get("generated_videos")
                if not isinstance(records, dict):
                    continue
                for video_format, record in records.items():
                    if not isinstance(record, dict) or not record.get("storage_b64"):
                        continue
                    encoded = record.pop("storage_b64")
                    video_id = str(record.get("video_id") or "")
                    if not video_id or not video_id.isalnum():
                        record["storage_b64"] = encoded
                        continue
                    try:
                        content = base64.b64decode(encoded, validate=True)
                    except (ValueError, binascii.Error):
                        log.warning("Skipping invalid legacy campaign video data", video_id=video_id)
                        record["storage_b64"] = encoded
                        continue
                    object_key = f"campaign-videos/{instance.organization_id}/{instance.id}/{video_id}.mp4"
                    try:
                        with tempfile.NamedTemporaryFile(prefix="legacy-campaign-video-", suffix=".mp4", delete=False) as tmp:
                            tmp.write(content)
                            temp_path = Path(tmp.name)
                        try:
                            await asyncio.to_thread(upload_file, str(temp_path), object_key)
                        finally:
                            temp_path.unlink(missing_ok=True)
                        record["object_key"] = object_key
                        record["size_bytes"] = len(content)
                        changed = True
                        log.info("Migrated legacy campaign video", instance_id=str(instance.id), video_format=video_format)
                    except Exception:
                        record["storage_b64"] = encoded
                        raise
                post["generated_videos"] = records
            if changed:
                context["posts"] = posts
                instance.context = context
                flag_modified(instance, "context")
                await db.commit()


if __name__ == "__main__":
    try:
        asyncio.run(migrate())
    finally:
        asyncio.run(engine.dispose())
