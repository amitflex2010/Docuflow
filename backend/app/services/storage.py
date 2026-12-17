"""Private S3-compatible object storage. Every key sits under its tenant's prefix."""
import re
import uuid
from datetime import datetime
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import settings

EXTENSIONS = ("pdf", "png", "jpg", "xlsx")
URL_SECONDS = 300


class ForeignKeyError(Exception):
    """The key does not belong to the tenant asking for it."""


def _client(endpoint: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name="us-east-1",
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=2,
            read_timeout=30,
            retries={"max_attempts": 2},
        ),
    )


class Storage:
    def __init__(self) -> None:
        self.bucket = settings.s3_bucket
        self._internal = _client(settings.s3_endpoint)
        # Signed URLs are opened by the browser, which may use a different host.
        self._public = _client(settings.s3_public_endpoint)

    def ensure_bucket(self) -> None:
        try:
            self._internal.head_bucket(Bucket=self.bucket)
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            self._internal.create_bucket(Bucket=self.bucket)

    def put(
        self,
        tenant_id: uuid.UUID,
        document_id: uuid.UUID,
        data: bytes,
        content_type: str,
        extension: str,
        when: datetime,
    ) -> str:
        if extension not in EXTENSIONS:
            raise ValueError(f"Unsupported file extension: {extension}")
        key = f"documents/{tenant_id}/{when:%Y/%m}/{document_id}.{extension}"
        self._internal.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        return key

    def _check_key(self, tenant_id: uuid.UUID, key: str) -> None:
        pattern = rf"documents/{tenant_id}/\d{{4}}/\d{{2}}/[0-9a-f-]{{36}}\.({'|'.join(EXTENSIONS)})"
        if not re.fullmatch(pattern, key):
            raise ForeignKeyError(key)

    def get(self, tenant_id: uuid.UUID, key: str) -> bytes:
        self._check_key(tenant_id, key)
        return self._internal.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, tenant_id: uuid.UUID, key: str) -> None:
        self._check_key(tenant_id, key)
        self._internal.delete_object(Bucket=self.bucket, Key=key)

    def signed_url(self, tenant_id: uuid.UUID, key: str) -> str:
        self._check_key(tenant_id, key)
        return self._public.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=URL_SECONDS
        )

    def healthy(self) -> bool:
        # Also creates a missing bucket, e.g. when storage was not up at startup.
        try:
            self.ensure_bucket()
        except (BotoCoreError, ClientError):
            return False
        return True


@lru_cache
def get_storage() -> Storage:
    return Storage()
