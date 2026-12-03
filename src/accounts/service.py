import logging
from uuid import uuid4

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.avatars import process_avatar
from src.accounts.crud import get_or_create_user_profile, get_user_profile_by_user_id
from src.accounts.models import UserProfile
from src.core.storage import ObjectStorage, StorageError

logger = logging.getLogger(__name__)


async def handle_avatar_upload(
    db: AsyncSession, user_id: int, data: bytes, storage: ObjectStorage
) -> UserProfile:
    avatar = await run_in_threadpool(process_avatar, data)
    key = f"{user_id}/{uuid4().hex}.webp"

    await storage.upload(key=key, data=avatar, content_type="image/webp")

    profile = await get_or_create_user_profile(db=db, user_id=user_id, locked=True)
    old_key = profile.avatar
    profile.avatar = key
    await db.commit()

    if old_key is not None:
        try:
            await storage.delete(key=old_key)
        except StorageError:
            logger.warning(
                "Old avatar %s was not deleted and remains in storage", old_key
            )

    return profile


async def handle_avatar_delete(
    db: AsyncSession, user_id: int, storage: ObjectStorage
) -> None:
    profile = await get_user_profile_by_user_id(db=db, user_id=user_id, locked=True)
    if profile is None or profile.avatar is None:
        return

    old_key = profile.avatar
    profile.avatar = None
    await db.commit()

    try:
        await storage.delete(key=old_key)
    except StorageError:
        logger.warning("Old avatar %s was not deleted and remains in storage", old_key)
