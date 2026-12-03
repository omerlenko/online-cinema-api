import logging
from typing import Annotated, TYPE_CHECKING

import aioboto3
from aiobotocore.config import AioConfig
from botocore.exceptions import ClientError, BotoCoreError
from fastapi import Depends

from src.core.config import Settings, get_settings

if TYPE_CHECKING:
    from aiobotocore.session import ClientCreatorContext
    from types_aiobotocore_s3.client import S3Client

logger = logging.getLogger(__name__)


class StorageNotFoundError(Exception):
    """
    Raised when the bucket or the object does not exist.
    """


class StorageError(Exception):
    """
    Raised when MinIO is down, misconfigured or unexpected.
    """


class ObjectStorage:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.session = aioboto3.Session()

    def _client(self) -> "ClientCreatorContext[S3Client]":

        return self.session.client(
            service_name="s3",
            endpoint_url=self.settings.MINIO_ENDPOINT_URL,
            aws_access_key_id=self.settings.MINIO_ROOT_USER,
            aws_secret_access_key=self.settings.MINIO_ROOT_PASSWORD,
            region_name="us-east-1",
            config=AioConfig(
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=10,
                retries={"max_attempts": 2},
            ),
        )

    async def _create_bucket(self) -> None:
        async with self._client() as s3:
            try:
                await s3.create_bucket(Bucket=self.settings.MINIO_BUCKET)

            except ClientError as exc:
                code = exc.response["Error"]["Code"]
                if code == "BucketAlreadyOwnedByYou":
                    pass
                else:
                    logger.exception(
                        "Failed to create bucket %s", self.settings.MINIO_BUCKET
                    )
                    raise StorageError() from exc

            except BotoCoreError as exc:
                logger.exception(
                    "Failed to create bucket %s", self.settings.MINIO_BUCKET
                )
                raise StorageError() from exc

    async def upload(self, key: str, data: bytes, content_type: str) -> None:
        async with self._client() as s3:
            try:
                await s3.put_object(
                    Bucket=self.settings.MINIO_BUCKET,
                    Key=key,
                    Body=data,
                    ContentType=content_type,
                )

            except ClientError as exc:
                code = exc.response["Error"]["Code"]
                if code == "NoSuchBucket":
                    await self._create_bucket()
                    await self.upload(key, data, content_type)
                else:
                    logger.exception("Failed to upload file %s", key)
                    raise StorageError() from exc

            except BotoCoreError as exc:
                logger.exception("Failed to upload file %s", key)
                raise StorageError() from exc

    async def download(self, key: str) -> bytes:
        async with self._client() as s3:
            try:
                response = await s3.get_object(
                    Bucket=self.settings.MINIO_BUCKET, Key=key
                )
                async with response["Body"] as stream:
                    data = await stream.read()

            except ClientError as exc:
                code = exc.response["Error"]["Code"]
                if code in ["NoSuchKey", "NoSuchBucket"]:
                    raise StorageNotFoundError() from exc
                else:
                    logger.exception("Failed to download file %s", key)
                    raise StorageError() from exc

            except BotoCoreError as exc:
                logger.exception("Failed to download file %s", key)
                raise StorageError() from exc

            return data

    async def delete(self, key: str) -> None:
        async with self._client() as s3:
            try:
                await s3.delete_object(Bucket=self.settings.MINIO_BUCKET, Key=key)
            except (ClientError, BotoCoreError) as exc:
                logger.exception("Failed to delete file %s", key)
                raise StorageError() from exc


def get_object_storage() -> ObjectStorage:
    return ObjectStorage(get_settings())


ObjectStorageDep = Annotated[ObjectStorage, Depends(get_object_storage)]
