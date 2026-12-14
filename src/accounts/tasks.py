import asyncio

from src.accounts import demo
from src.core.config import get_settings
from src.core.storage import ObjectStorage
from src.database.session import TaskSession
from src.accounts.crud import delete_expired_tokens
from src.celery_app import app


async def _purge_expired_tokens() -> int:
    async with TaskSession() as session:
        deleted_count = await delete_expired_tokens(db=session)
        await session.commit()
    return deleted_count


@app.task
def purge_expired_tokens() -> int:
    """Delete expired activation, refresh and password reset tokens."""

    return asyncio.run(_purge_expired_tokens())


async def _reset_demo_account() -> None:
    async with TaskSession() as session:
        await demo.reset_demo_account(db=session, storage=ObjectStorage(get_settings()))


@app.task
def reset_demo_account() -> None:
    asyncio.run(_reset_demo_account())
