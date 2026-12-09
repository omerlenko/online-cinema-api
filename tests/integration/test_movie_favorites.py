from collections.abc import Callable, Awaitable

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import User, UserGroupEnum
from src.core.config import get_settings
from src.movies.models import (
    Movie,
    MovieFavorite,
)
from tests.helpers import auth_headers

settings = get_settings()
MOVIES_URL = f"{settings.API_VERSION_PREFIX}/movies"


async def test_add_movie_to_favorites(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    response_put = await client.put(
        f"{MOVIES_URL}/{movie.id}/favorite", headers=auth_headers(user)
    )
    assert response_put.status_code == 204, "Expected status code 204 No Content"

    response_get = await client.get(
        f"{MOVIES_URL}/{movie.id}/favorite", headers=auth_headers(user)
    )
    assert response_get.status_code == 200, "Expected status code 200 OK"
    assert response_get.json()["is_favorite"] is True


async def test_add_movie_to_favorites_twice(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    response_1 = await client.put(
        f"{MOVIES_URL}/{movie.id}/favorite", headers=auth_headers(user)
    )
    assert response_1.status_code == 204, "Expected status code 204 No Content"

    response_2 = await client.put(
        f"{MOVIES_URL}/{movie.id}/favorite", headers=auth_headers(user)
    )
    assert response_2.status_code == 204, "Expected status code 204 No Content"

    favorites = await db_session.scalars(
        select(MovieFavorite).where(
            MovieFavorite.user_id == user.id, MovieFavorite.movie_id == movie.id
        )
    )
    assert len(favorites.all()) == 1


async def test_get_movie_user_didnt_add_to_favorites(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    response = await client.get(
        f"{MOVIES_URL}/{movie.id}/favorite", headers=auth_headers(user)
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json()["is_favorite"] is False


async def test_remove_movie_from_favorites(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_favorite: Callable[..., Awaitable[MovieFavorite]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    await create_movie_favorite(user_id=user.id, movie_id=movie.id)

    response_delete_1 = await client.delete(
        f"{MOVIES_URL}/{movie.id}/favorite", headers=auth_headers(user)
    )
    assert response_delete_1.status_code == 204, "Expected status code 204 No Content"

    response_get = await client.get(
        f"{MOVIES_URL}/{movie.id}/favorite", headers=auth_headers(user)
    )
    assert response_get.status_code == 200, "Expected status code 200 OK"
    assert response_get.json()["is_favorite"] is False

    response_delete_2 = await client.delete(
        f"{MOVIES_URL}/{movie.id}/favorite", headers=auth_headers(user)
    )
    assert response_delete_2.status_code == 204, "Expected status code 204 No Content"


async def test_list_favorite_movies(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_favorite: Callable[..., Awaitable[MovieFavorite]],
):
    user_1 = await create_user(
        email="user1@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    user_2 = await create_user(
        email="user2@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie_1 = await create_movie(name="Movie 1")
    movie_2 = await create_movie(name="Movie 2")
    movie_3 = await create_movie(name="Movie 3")

    await create_movie_favorite(user_id=user_1.id, movie_id=movie_1.id)
    await create_movie_favorite(user_id=user_1.id, movie_id=movie_2.id)
    await create_movie_favorite(user_id=user_2.id, movie_id=movie_3.id)

    response = await client.get(f"{MOVIES_URL}/favorites", headers=auth_headers(user_1))
    assert response.status_code == 200, "Expected status code 200 OK"
    assert [movie["id"] for movie in response.json()["items"]] == [
        movie_1.id,
        movie_2.id,
    ]
    assert response.json()["total"] == 2


async def test_list_favorite_movies_with_no_favorites(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    await create_movie(name="Movie 1")
    await create_movie(name="Movie 2")
    await create_movie(name="Movie 3")

    response = await client.get(f"{MOVIES_URL}/favorites", headers=auth_headers(user))
    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


async def test_list_favorite_movies_with_search_and_sorting(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_favorite: Callable[..., Awaitable[MovieFavorite]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie_1 = await create_movie(name="Matrix 1")
    movie_2 = await create_movie(name="Matrix 2")
    movie_3 = await create_movie(name="Inception")

    await create_movie_favorite(user_id=user.id, movie_id=movie_1.id)
    await create_movie_favorite(user_id=user.id, movie_id=movie_2.id)
    await create_movie_favorite(user_id=user.id, movie_id=movie_3.id)

    query_params = {"search": "matrix", "sort_by": "name", "sort_order": "desc"}

    response = await client.get(
        f"{MOVIES_URL}/favorites", params=query_params, headers=auth_headers(user)
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert [movie["id"] for movie in response.json()["items"]] == [
        movie_2.id,
        movie_1.id,
    ]
    assert response.json()["total"] == 2


@pytest.mark.parametrize(
    "method",
    ["get", "put", "delete"],
)
async def test_favorite_unknown_movie(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    method: str,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    response = await client.request(
        method, f"{MOVIES_URL}/12345/favorite", headers=auth_headers(user)
    )
    assert response.status_code == 404, "Expected status code 404 Not Found"


@pytest.mark.parametrize(
    "method, url",
    [
        ("get", f"{MOVIES_URL}/favorites"),
        ("get", f"{MOVIES_URL}/12345/favorite"),
        ("put", f"{MOVIES_URL}/12345/favorite"),
        ("delete", f"{MOVIES_URL}/12345/favorite"),
    ],
    ids=[
        "list_favorites",
        "favorite_status",
        "add_favorite",
        "remove_favorite",
    ],
)
async def test_favorites_unauthenticated(client: AsyncClient, method: str, url: str):
    response = await client.request(method, url)
    assert response.status_code == 401, "Expected status code 401 Unauthorized"


async def test_deleting_a_movie_deletes_favorite(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_favorite: Callable[..., Awaitable[MovieFavorite]],
):
    moderator = await create_user(
        email="moderator@example.com",
        is_active=True,
        user_group=UserGroupEnum.MODERATOR,
    )
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    await create_movie_favorite(user_id=user.id, movie_id=movie.id)

    response = await client.delete(
        f"{MOVIES_URL}/{movie.id}", headers=auth_headers(moderator)
    )
    assert response.status_code == 204, "Expected status code 204 No Content"
    favorites = await db_session.scalars(
        select(MovieFavorite).where(MovieFavorite.movie_id == movie.id)
    )
    assert favorites.all() == []
