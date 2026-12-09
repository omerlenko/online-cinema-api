from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from httpx import AsyncClient

from src.accounts.models import UserGroupEnum, User
from src.core.config import get_settings
from src.core.schemas import MAX_INTEGER
from tests.helpers import auth_headers, create_movie_payload

settings = get_settings()
MOVIES_URL = f"{settings.API_VERSION_PREFIX}/movies"
CART_URL = f"{settings.API_VERSION_PREFIX}/cart"


@pytest.mark.parametrize(
    "method, url, json, expected_loc",
    [
        ("get", f"{MOVIES_URL}/{MAX_INTEGER + 1}", None, ["path", "movie_id"]),
        (
            "get",
            f"{MOVIES_URL}?genre_id={MAX_INTEGER + 1}",
            None,
            ["query", "genre_id"],
        ),
        (
            "get",
            f"{MOVIES_URL}?year_from={MAX_INTEGER + 1}",
            None,
            ["query", "year_from"],
        ),
        (
            "get",
            f"{MOVIES_URL}?page={MAX_INTEGER + 1}",
            None,
            ["query", "page"],
        ),
        (
            "post",
            f"{CART_URL}/items",
            {"movie_id": MAX_INTEGER + 1},
            ["body", "movie_id"],
        ),
        (
            "post",
            f"{MOVIES_URL}",
            create_movie_payload(
                certification_id=1,
                genre_ids=[MAX_INTEGER + 1],
                star_ids=[1, 2, 3],
                director_ids=[1, 2, 3],
            ),
            ["body", "genre_ids", 0],
        ),
    ],
    ids=["path", "query", "year_filter", "page", "body", "id_in_list"],
)
async def test_input_bounds_with_too_large_integer(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    method: str,
    url: str,
    json: dict[str, Any] | None,
    expected_loc: list[str | int],
):
    moderator = await create_user(
        email="mod@example.com", is_active=True, user_group=UserGroupEnum.MODERATOR
    )

    response = await client.request(
        method, url, json=json, headers=auth_headers(moderator)
    )
    assert response.status_code == 422, "Expected status code 422 Unprocessable Content"
    assert response.json()["detail"][0]["loc"] == expected_loc


async def test_input_bounds_with_max_integer(
    client: AsyncClient,
):
    response = await client.get(f"{MOVIES_URL}/{MAX_INTEGER}")
    assert response.status_code == 404, "Expected status code 404 Not Found"
