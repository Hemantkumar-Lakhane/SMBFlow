"""S3-compatible durable storage for generated campaign media."""

from __future__ import annotations

import os
from typing import BinaryIO


def _client():
    import boto3

    return boto3.client(
        "s3",
        region_name=os.getenv("MEDIA_S3_REGION") or os.getenv("AWS_REGION"),
        endpoint_url=os.getenv("MEDIA_S3_ENDPOINT_URL") or None,
        aws_access_key_id=os.getenv("MEDIA_S3_ACCESS_KEY_ID") or None,
        aws_secret_access_key=os.getenv("MEDIA_S3_SECRET_ACCESS_KEY") or None,
    )


def bucket_name() -> str:
    bucket = os.getenv("MEDIA_S3_BUCKET", "").strip()
    if not bucket:
        raise RuntimeError("MEDIA_S3_BUCKET must be configured for campaign video storage.")
    return bucket


def upload_file(path: str, object_key: str) -> None:
    _client().upload_file(path, bucket_name(), object_key, ExtraArgs={"ContentType": "video/mp4"})


def download_object(object_key: str) -> tuple[BinaryIO, int | None]:
    response = _client().get_object(Bucket=bucket_name(), Key=object_key)
    return response["Body"], response.get("ContentLength")


def download_bytes(object_key: str) -> bytes:
    body, _ = download_object(object_key)
    try:
        return body.read()
    finally:
        body.close()
