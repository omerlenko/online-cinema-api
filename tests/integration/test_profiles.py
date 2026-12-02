import io
import re
from collections.abc import Callable, Awaitable
from datetime import date, timedelta

import pytest
from PIL import Image
from _pytest.logging import LogCaptureFixture
from httpx import AsyncClient
from sqlalchemy import select, exists, func
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.avatars import AVATAR_SIZE, MAX_UPLOAD_BYTES, MAX_UPLOAD_MEGABYTES
from src.accounts.models import User, UserGroupEnum, UserProfile, GenderEnum
from src.core.config import get_settings

from tests.helpers import auth_headers, make_image, FakeObjectStorage, upload_avatar

settings = get_settings()
ACCOUNTS_URL = f"{settings.API_VERSION_PREFIX}/accounts"


async def get_avatar_key(db_session: AsyncSession, user_id: int) -> str | None:
    key = await db_session.scalar(
        select(UserProfile.avatar).where(UserProfile.user_id == user_id)
    )
    return key


async def test_get_profile_as_new_user(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    response = await client.get(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user)
    )

    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json() == {
        "first_name": None,
        "last_name": None,
        "gender": None,
        "date_of_birth": None,
        "info": None,
        "avatar_url": None,
    }


async def test_first_patch_creates_profile(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    payload = {
        "first_name": "Test",
        "last_name": "User",
        "gender": GenderEnum.MALE,
        "date_of_birth": str(date(2000, 1, 1)),
        "info": "Test Info",
    }
    expected_values = {
        "first_name": payload["first_name"],
        "last_name": payload["last_name"],
        "gender": "male",
        "date_of_birth": "2000-01-01",
        "info": "Test Info",
        "avatar_url": None,
    }

    response_patch = await client.patch(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user), json=payload
    )
    assert response_patch.status_code == 200, "Expected status code 200 OK"
    assert await db_session.scalar(
        select(exists().where(UserProfile.user_id == user.id))
    )
    assert response_patch.json() == expected_values

    response_get = await client.get(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user)
    )
    assert response_get.status_code == 200, "Expected status code 200 OK"
    assert response_get.json() == expected_values


async def test_patch_profile(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    payload_1 = {"first_name": "Test"}
    response_1 = await client.patch(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user), json=payload_1
    )
    assert response_1.status_code == 200, "Expected status code 200 OK"
    assert response_1.json()["first_name"] == "Test"

    payload_2 = {"last_name": "User"}
    response_2 = await client.patch(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user), json=payload_2
    )
    assert response_2.status_code == 200, "Expected status code 200 OK"
    assert response_2.json()["first_name"] == "Test"
    assert response_2.json()["last_name"] == "User"


@pytest.mark.parametrize(
    "field",
    [
        "first_name",
        "last_name",
        "gender",
        "date_of_birth",
        "info",
    ],
)
async def test_patch_null_clears_field(
    client: AsyncClient, create_user: Callable[..., Awaitable[User]], field: str
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    payload = {
        "first_name": "Test",
        "last_name": "User",
        "gender": GenderEnum.MALE,
        "date_of_birth": str(date(2000, 1, 1)),
        "info": "Test Info",
    }
    response_1 = await client.patch(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user), json=payload
    )
    assert response_1.status_code == 200, "Expected status code 200 OK"

    payload_null = {field: None}
    response_null = await client.patch(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user), json=payload_null
    )
    assert response_null.status_code == 200, "Expected status code 200 OK"
    assert response_null.json()[field] is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"first_name": ""},
        {"last_name": "X" * 101},
        {"gender": "test"},
        {"date_of_birth": str(date.today() + timedelta(days=1))},
        {"date_of_birth": "1924-12-31"},
        {"info": "X" * 256},
    ],
    ids=[
        "empty_name",
        "name_too_long",
        "wrong_gender",
        "date_of_birth_in_future",
        "date_of_birth_lt_limit",
        "info_too_long",
    ],
)
async def test_patch_with_invalid_input(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    overrides,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    payload = {
        "first_name": "Test",
        "last_name": "User",
        "gender": GenderEnum.MALE,
        "date_of_birth": str(date(2000, 1, 1)),
        "info": "Test Info",
        **overrides,
    }

    response = await client.patch(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user), json=payload
    )
    assert response.status_code == 422, "Expected status code 422 Unprocessable Content"
    (key,) = overrides
    assert response.json()["detail"][0]["loc"][-1] == key


async def test_patch_cannot_set_avatar(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    payload = {"avatar": "http://test/avatar_url"}
    response = await client.patch(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user), json=payload
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json()["avatar_url"] is None


@pytest.mark.parametrize(
    "method, url",
    [
        ("get", f"{ACCOUNTS_URL}/me/profile"),
        ("patch", f"{ACCOUNTS_URL}/me/profile"),
        ("put", f"{ACCOUNTS_URL}/me/profile/avatar"),
        ("delete", f"{ACCOUNTS_URL}/me/profile/avatar"),
    ],
    ids=[
        "get_profile",
        "patch_profile",
        "put_avatar",
        "delete_avatar",
    ],
)
async def test_not_authenticated(client: AsyncClient, method: str, url: str):
    response = await client.request(method, url)
    assert response.status_code == 401, "Expected status code 401 Unauthorized"


async def test_upload_avatar_with_no_profile(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    image_data = make_image()

    response = await upload_avatar(client, user, image_data)
    assert response.status_code == 200, "Expected status code 200 OK"

    [(key, data)] = fake_object_storage.objects.items()
    assert re.fullmatch(rf"{user.id}/[0-9a-f]{{32}}\.webp", key)
    assert (
        response.json()["avatar_url"]
        == f"{settings.BASE_URL}{settings.API_VERSION_PREFIX}/accounts/avatars/{key}"
    )
    assert await get_avatar_key(db_session, user.id) == key

    assert fake_object_storage.content_types[key] == "image/webp"

    result = Image.open(io.BytesIO(data))
    assert result.format == "WEBP"
    assert result.size == AVATAR_SIZE


async def test_upload_avatar_twice(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    image_data_1 = make_image()
    response_1 = await upload_avatar(client, user, image_data_1)
    assert response_1.status_code == 200, "Expected status code 200 OK"
    (key_1,) = fake_object_storage.objects
    avatar_url_1 = response_1.json()["avatar_url"]

    image_data_2 = make_image()
    response_2 = await upload_avatar(client, user, image_data_2)
    assert response_2.status_code == 200, "Expected status code 200 OK"
    (key_2,) = fake_object_storage.objects

    assert response_2.json()["avatar_url"] != avatar_url_1
    assert key_1 != key_2
    assert await get_avatar_key(db_session, user.id) == key_2


async def test_upload_avatar_with_text_file(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    data = b"not an image file"

    response = await upload_avatar(client, user, data)
    assert response.status_code == 422, "Expected status code 422 Unprocessable Content"
    assert response.json()["detail"] == "File must be an image"

    assert fake_object_storage.objects == {}
    assert await get_avatar_key(db_session, user.id) is None


async def test_upload_avatar_too_large(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    data = b"x" * (MAX_UPLOAD_BYTES + 1)

    response = await upload_avatar(client, user, data)
    assert response.status_code == 413, "Expected status code 413 Content Too Large"
    assert (
        response.json()["detail"]
        == f"File exceeds the {MAX_UPLOAD_MEGABYTES} MB limit."
    )

    assert fake_object_storage.objects == {}
    assert await get_avatar_key(db_session, user.id) is None


async def test_upload_avatar_with_storage_down(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    image_data = make_image()
    fake_object_storage.provider_down = True

    response = await upload_avatar(client, user, image_data)
    assert response.status_code == 503, "Expected status code 503 Service Unavailable"

    assert fake_object_storage.objects == {}
    assert await get_avatar_key(db_session, user.id) is None


async def test_upload_avatar_when_old_avatar_delete_fails(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
    caplog: LogCaptureFixture,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    image_data_1 = make_image()
    response_1 = await upload_avatar(client, user, image_data_1)
    assert response_1.status_code == 200, "Expected status code 200 OK"
    avatar_url_1 = response_1.json()["avatar_url"]
    (key_1,) = fake_object_storage.objects

    fake_object_storage.delete_fails = True

    image_data_2 = make_image()
    response_2 = await upload_avatar(client, user, image_data_2)
    assert response_2.status_code == 200, "Expected status code 200 OK"
    key_2 = await get_avatar_key(db_session, user.id)

    assert response_2.json()["avatar_url"] != avatar_url_1
    assert set(fake_object_storage.objects) == {key_1, key_2}
    assert key_1 in caplog.text


async def test_serve_avatar(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    image_data = make_image()
    response_upload = await upload_avatar(client, user, image_data)
    (key,) = fake_object_storage.objects

    response_serve = await client.get(response_upload.json()["avatar_url"])
    assert response_serve.status_code == 200, "Expected status code 200 OK"
    assert response_serve.headers["content-type"] == "image/webp"
    assert (
        response_serve.headers["cache-control"] == "public, max-age=31536000, immutable"
    )
    assert response_serve.content == fake_object_storage.objects[key]


async def test_serve_avatar_unknown_key(
    client: AsyncClient,
):
    response = await client.get(f"{ACCOUNTS_URL}/avatars/12345")
    assert response.status_code == 404, "Expected status code 404 Not Found"


async def test_avatar_that_no_profile_uses_gets_404(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    key = f"{user.id}/{'0' * 32}.webp"

    image_data = make_image()
    fake_object_storage.objects[key] = image_data

    response = await client.get(f"{ACCOUNTS_URL}/avatars/{key}")
    assert response.status_code == 404, "Expected status code 404 Not Found"


async def test_avatar_that_is_missing_from_storage_gets_404(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    image_data = make_image()
    response_upload = await upload_avatar(client, user, image_data)
    fake_object_storage.objects.clear()

    response_serve = await client.get(response_upload.json()["avatar_url"])
    assert response_serve.status_code == 404, "Expected status code 404 Not Found"


async def test_serve_avatar_storage_down(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    image_data = make_image()
    response_upload = await upload_avatar(client, user, image_data)

    fake_object_storage.provider_down = True

    response_serve = await client.get(response_upload.json()["avatar_url"])
    assert (
        response_serve.status_code == 503
    ), "Expected status code 503 Service Unavailable"


async def test_delete_avatar(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    image_data = make_image()
    response_upload = await upload_avatar(client, user, image_data)

    response_delete = await client.delete(
        f"{ACCOUNTS_URL}/me/profile/avatar", headers=auth_headers(user)
    )
    assert response_delete.status_code == 204, "Expected status code 204 No Content"

    response_profile = await client.get(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user)
    )
    assert response_profile.status_code == 200, "Expected status code 200 OK"
    assert response_profile.json()["avatar_url"] is None
    assert await get_avatar_key(db_session, user.id) is None
    assert fake_object_storage.objects == {}

    response_serve = await client.get(response_upload.json()["avatar_url"])
    assert response_serve.status_code == 404, "Expected status code 404 Not Found"


async def test_delete_avatar_with_no_profile(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    response_delete = await client.delete(
        f"{ACCOUNTS_URL}/me/profile/avatar", headers=auth_headers(user)
    )
    assert response_delete.status_code == 204, "Expected status code 204 No Content"
    assert (
        await db_session.scalar(
            select(func.count(UserProfile.id)).where(UserProfile.user_id == user.id)
        )
        == 0
    )


async def test_delete_avatar_with_no_avatar(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    response_patch = await client.patch(
        f"{ACCOUNTS_URL}/me/profile",
        json={"first_name": "Test"},
        headers=auth_headers(user),
    )
    assert response_patch.status_code == 200, "Expected status code 200 OK"

    response_delete = await client.delete(
        f"{ACCOUNTS_URL}/me/profile/avatar", headers=auth_headers(user)
    )
    assert response_delete.status_code == 204, "Expected status code 204 No Content"
    profile = await db_session.scalar(
        select(UserProfile).where(UserProfile.user_id == user.id)
    )
    assert profile is not None
    assert profile.first_name == "Test"


async def test_delete_avatar_with_storage_down(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    fake_object_storage: FakeObjectStorage,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    image_data = make_image()
    await upload_avatar(client, user, image_data)
    (key,) = fake_object_storage.objects

    fake_object_storage.provider_down = True

    response_delete = await client.delete(
        f"{ACCOUNTS_URL}/me/profile/avatar", headers=auth_headers(user)
    )
    assert response_delete.status_code == 204, "Expected status code 204 No Content"

    response_profile = await client.get(
        f"{ACCOUNTS_URL}/me/profile", headers=auth_headers(user)
    )
    assert response_profile.status_code == 200, "Expected status code 200 OK"
    assert response_profile.json()["avatar_url"] is None
    assert await get_avatar_key(db_session, user.id) is None
    assert key in fake_object_storage.objects


async def test_avatar_upload_rate_limiter(
    client: AsyncClient, create_user: Callable[..., Awaitable[User]]
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    image_data = make_image()

    for _ in range(5):
        response = await upload_avatar(client, user, image_data)
        assert response.status_code == 200, "Expected status code 200 OK"

    response_limit = await upload_avatar(client, user, image_data)
    assert (
        response_limit.status_code == 429
    ), "Expected status code 429 Too Many Requests"
    assert "Rate limit exceeded" in response_limit.json()["detail"]
