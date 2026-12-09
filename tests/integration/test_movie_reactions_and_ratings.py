from collections.abc import Callable, Awaitable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import User, UserGroupEnum
from src.core.config import get_settings
from src.movies.models import (
    Movie,
    MovieReaction,
    ReactionEnum,
    MovieRating,
)
from tests.helpers import auth_headers

settings = get_settings()
MOVIES_URL = f"{settings.API_VERSION_PREFIX}/movies"


async def test_get_reaction_with_no_reaction_set(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    response = await client.get(
        f"{MOVIES_URL}/{movie.id}/reaction", headers=auth_headers(user)
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json()["reaction"] is None


async def test_set_reaction(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    payload = {"reaction": ReactionEnum.LIKE}

    response_put = await client.put(
        f"{MOVIES_URL}/{movie.id}/reaction", json=payload, headers=auth_headers(user)
    )
    assert response_put.status_code == 200, "Expected status code 200 OK"
    assert response_put.json() == {"likes": 1, "dislikes": 0}

    response_get = await client.get(
        f"{MOVIES_URL}/{movie.id}/reaction", headers=auth_headers(user)
    )
    assert response_get.status_code == 200, "Expected status code 200 OK"
    assert response_get.json()["reaction"] == "like"


async def test_change_reaction(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_reaction: Callable[..., Awaitable[MovieReaction]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    await create_movie_reaction(
        user_id=user.id, movie_id=movie.id, reaction=ReactionEnum.LIKE
    )
    payload = {"reaction": ReactionEnum.DISLIKE}

    response = await client.put(
        f"{MOVIES_URL}/{movie.id}/reaction", json=payload, headers=auth_headers(user)
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json() == {"likes": 0, "dislikes": 1}
    reactions = await db_session.scalars(
        select(MovieReaction.reaction).where(
            MovieReaction.user_id == user.id, MovieReaction.movie_id == movie.id
        )
    )
    assert reactions.all() == [ReactionEnum.DISLIKE]


async def test_set_reaction_twice(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    payload = {"reaction": ReactionEnum.LIKE}

    for _ in range(2):
        response = await client.put(
            f"{MOVIES_URL}/{movie.id}/reaction",
            json=payload,
            headers=auth_headers(user),
        )
        assert response.status_code == 200, "Expected status code 200 OK"
        assert response.json() == {"likes": 1, "dislikes": 0}


async def test_different_users_set_reaction(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_reaction: Callable[..., Awaitable[MovieReaction]],
):
    user_1 = await create_user(
        email="user1@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    user_2 = await create_user(
        email="user2@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    await create_movie_reaction(
        user_id=user_1.id, movie_id=movie.id, reaction=ReactionEnum.LIKE
    )
    payload = {"reaction": ReactionEnum.DISLIKE}

    response_put = await client.put(
        f"{MOVIES_URL}/{movie.id}/reaction", json=payload, headers=auth_headers(user_2)
    )
    assert response_put.status_code == 200, "Expected status code 200 OK"
    assert response_put.json() == {"likes": 1, "dislikes": 1}


async def test_delete_reaction(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_reaction: Callable[..., Awaitable[MovieReaction]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    await create_movie_reaction(
        user_id=user.id, movie_id=movie.id, reaction=ReactionEnum.LIKE
    )

    response_delete_1 = await client.delete(
        f"{MOVIES_URL}/{movie.id}/reaction", headers=auth_headers(user)
    )
    assert response_delete_1.status_code == 204, "Expected status code 204 No Content"

    response_get = await client.get(
        f"{MOVIES_URL}/{movie.id}/reaction", headers=auth_headers(user)
    )
    assert response_get.status_code == 200, "Expected status code 200 OK"
    assert response_get.json()["reaction"] is None

    response_delete_2 = await client.delete(
        f"{MOVIES_URL}/{movie.id}/reaction", headers=auth_headers(user)
    )
    assert response_delete_2.status_code == 204, "Expected status code 204 No Content"


async def test_set_invalid_reaction(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    payload = {"reaction": "love"}

    response_put = await client.put(
        f"{MOVIES_URL}/{movie.id}/reaction", json=payload, headers=auth_headers(user)
    )
    assert (
        response_put.status_code == 422
    ), "Expected status code 422 Unprocessable Content"
    assert response_put.json()["detail"][0]["loc"] == ["body", "reaction"]


@pytest.mark.parametrize(
    "method, payload",
    [("get", None), ("put", {"reaction": "like"}), ("delete", None)],
    ids=["get", "put", "delete"],
)
async def test_set_reaction_with_unknown_movie(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    method: str,
    payload: dict[str, str] | None,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    response = await client.request(
        method, f"{MOVIES_URL}/12345/reaction", json=payload, headers=auth_headers(user)
    )
    assert response.status_code == 404, "Expected status code 404 Not Found"


async def test_get_rating_with_no_rating_set(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    response = await client.get(
        f"{MOVIES_URL}/{movie.id}/rating", headers=auth_headers(user)
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json()["score"] is None


async def test_rate_movie(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    payload = {"score": 8}

    response_put = await client.put(
        f"{MOVIES_URL}/{movie.id}/rating", json=payload, headers=auth_headers(user)
    )
    assert response_put.status_code == 200, "Expected status code 200 OK"
    assert response_put.json() == {"average_rating": 8.0, "rating_count": 1}

    response_get = await client.get(
        f"{MOVIES_URL}/{movie.id}/rating", headers=auth_headers(user)
    )
    assert response_get.status_code == 200, "Expected status code 200 OK"
    assert response_get.json()["score"] == 8


async def test_change_rating(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_rating: Callable[..., Awaitable[MovieRating]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    await create_movie_rating(user_id=user.id, movie_id=movie.id, score=8)
    payload = {"score": 6}

    response = await client.put(
        f"{MOVIES_URL}/{movie.id}/rating", json=payload, headers=auth_headers(user)
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json() == {"average_rating": 6.0, "rating_count": 1}
    ratings = await db_session.scalars(
        select(MovieRating.score).where(
            MovieRating.user_id == user.id, MovieRating.movie_id == movie.id
        )
    )
    assert ratings.all() == [6]


async def test_rating_rounding(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_rating: Callable[..., Awaitable[MovieRating]],
):
    user_1 = await create_user(
        email="user1@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    user_2 = await create_user(
        email="user2@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    user_3 = await create_user(
        email="user3@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    await create_movie_rating(user_id=user_1.id, movie_id=movie.id, score=7)
    await create_movie_rating(user_id=user_2.id, movie_id=movie.id, score=8)
    payload = {"score": 8}

    response = await client.put(
        f"{MOVIES_URL}/{movie.id}/rating", json=payload, headers=auth_headers(user_3)
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert response.json() == {"average_rating": 7.7, "rating_count": 3}


@pytest.mark.parametrize(
    "value, status_code",
    [
        (0, 422),
        (11, 422),
        (7.5, 422),
        ("abc", 422),
        (1, 200),
        (10, 200),
    ],
    ids=[
        "below_min_0",
        "above_max_11",
        "float_7.5",
        "non_numeric_str",
        "min_bound_1",
        "max_bound_10",
    ],
)
async def test_rating_score_bounds(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    value: int | float | str,
    status_code: int,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    payload = {"score": value}

    response_put = await client.put(
        f"{MOVIES_URL}/{movie.id}/rating", json=payload, headers=auth_headers(user)
    )
    assert response_put.status_code == status_code


async def test_delete_rating(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_rating: Callable[..., Awaitable[MovieRating]],
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")
    await create_movie_rating(user_id=user.id, movie_id=movie.id, score=8)

    response_delete_1 = await client.delete(
        f"{MOVIES_URL}/{movie.id}/rating", headers=auth_headers(user)
    )
    assert response_delete_1.status_code == 204, "Expected status code 204 No Content"

    response_get = await client.get(
        f"{MOVIES_URL}/{movie.id}/rating", headers=auth_headers(user)
    )
    assert response_get.status_code == 200, "Expected status code 200 OK"
    assert response_get.json()["score"] is None

    response_delete_2 = await client.delete(
        f"{MOVIES_URL}/{movie.id}/rating", headers=auth_headers(user)
    )
    assert response_delete_2.status_code == 204, "Expected status code 204 No Content"


@pytest.mark.parametrize(
    "method, payload",
    [("get", None), ("put", {"score": 8}), ("delete", None)],
    ids=["get", "put", "delete"],
)
async def test_rate_unknown_movie(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    method: str,
    payload: dict[str, Any] | None,
):
    user = await create_user(
        email="user@example.com", is_active=True, user_group=UserGroupEnum.USER
    )

    response = await client.request(
        method, f"{MOVIES_URL}/12345/rating", json=payload, headers=auth_headers(user)
    )
    assert response.status_code == 404, "Expected status code 404 Not Found"


@pytest.mark.parametrize(
    "method, url, payload",
    [
        ("get", f"{MOVIES_URL}/12345/reaction", None),
        ("put", f"{MOVIES_URL}/12345/reaction", {"reaction": "like"}),
        ("delete", f"{MOVIES_URL}/12345/reaction", None),
        ("get", f"{MOVIES_URL}/12345/rating", None),
        ("put", f"{MOVIES_URL}/12345/rating", {"score": 8}),
        ("delete", f"{MOVIES_URL}/12345/rating", None),
    ],
    ids=[
        "get_reaction",
        "put_reaction",
        "delete_reaction",
        "get_rating",
        "put_rating",
        "delete_rating",
    ],
)
async def test_reactions_and_ratings_unauthenticated(
    client: AsyncClient, method: str, payload: dict[str, Any] | None, url: str
):
    response = await client.request(method, url, json=payload)
    assert response.status_code == 401, "Expected status code 401 Unauthorized"


async def test_movie_detail_with_reactions_and_ratings_data(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_reaction: Callable[..., Awaitable[MovieReaction]],
    create_movie_rating: Callable[..., Awaitable[MovieRating]],
):
    user_1 = await create_user(
        email="user1@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    user_2 = await create_user(
        email="user2@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    user_3 = await create_user(
        email="user3@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    await create_movie_reaction(
        user_id=user_1.id, movie_id=movie.id, reaction=ReactionEnum.LIKE
    )
    await create_movie_reaction(
        user_id=user_2.id, movie_id=movie.id, reaction=ReactionEnum.LIKE
    )
    await create_movie_reaction(
        user_id=user_3.id, movie_id=movie.id, reaction=ReactionEnum.DISLIKE
    )
    await create_movie_rating(user_id=user_1.id, movie_id=movie.id, score=7)
    await create_movie_rating(user_id=user_2.id, movie_id=movie.id, score=8)

    response = await client.get(f"{MOVIES_URL}/{movie.id}")
    assert response.status_code == 200, "Expected status code 200 OK"
    expected = {"likes": 2, "dislikes": 1, "average_rating": 7.5, "rating_count": 2}
    assert expected.items() <= response.json().items()


async def test_movie_detail_with_no_reactions_and_ratings_data(
    client: AsyncClient,
    create_movie: Callable[..., Awaitable[Movie]],
):
    movie = await create_movie(name="Movie 1")

    response = await client.get(f"{MOVIES_URL}/{movie.id}")
    assert response.status_code == 200, "Expected status code 200 OK"
    expected = {"likes": 0, "dislikes": 0, "average_rating": None, "rating_count": 0}
    assert expected.items() <= response.json().items()


async def test_movie_list_shows_reactions_and_ratings_fields(
    client: AsyncClient,
    create_movie: Callable[..., Awaitable[Movie]],
):
    await create_movie(name="Movie 1")
    await create_movie(name="Movie 2")
    await create_movie(name="Movie 3")

    response = await client.get(MOVIES_URL)
    assert response.status_code == 200, "Expected status code 200 OK"
    fields = ["likes", "dislikes", "average_rating", "rating_count"]
    for movie in response.json()["items"]:
        assert set(fields) <= set(movie.keys())


async def test_movie_list_sort_by_likes(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_reaction: Callable[..., Awaitable[MovieReaction]],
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

    await create_movie_reaction(
        user_id=user_1.id, movie_id=movie_1.id, reaction=ReactionEnum.LIKE
    )
    await create_movie_reaction(
        user_id=user_2.id, movie_id=movie_2.id, reaction=ReactionEnum.LIKE
    )
    await create_movie_reaction(
        user_id=user_1.id, movie_id=movie_3.id, reaction=ReactionEnum.LIKE
    )
    await create_movie_reaction(
        user_id=user_2.id, movie_id=movie_3.id, reaction=ReactionEnum.LIKE
    )

    response = await client.get(
        MOVIES_URL, params={"sort_by": "likes", "sort_order": "desc"}
    )
    assert response.status_code == 200, "Expected status code 200 OK"
    assert [movie["id"] for movie in response.json()["items"]] == [
        movie_3.id,
        movie_1.id,
        movie_2.id,
    ]


async def test_movie_list_sort_by_weighted_rating(
    client: AsyncClient,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_rating: Callable[..., Awaitable[MovieRating]],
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

    await create_movie_rating(user_id=user_1.id, movie_id=movie_2.id, score=10)
    await create_movie_rating(user_id=user_1.id, movie_id=movie_3.id, score=9)
    await create_movie_rating(user_id=user_2.id, movie_id=movie_3.id, score=9)

    response_desc = await client.get(
        MOVIES_URL, params={"sort_by": "rating", "sort_order": "desc"}
    )
    assert response_desc.status_code == 200, "Expected status code 200 OK"
    assert [movie["id"] for movie in response_desc.json()["items"]] == [
        movie_3.id,
        movie_2.id,
        movie_1.id,
    ]

    response_asc = await client.get(
        MOVIES_URL, params={"sort_by": "rating", "sort_order": "asc"}
    )
    assert response_asc.status_code == 200, "Expected status code 200 OK"
    assert [movie["id"] for movie in response_asc.json()["items"]] == [
        movie_2.id,
        movie_3.id,
        movie_1.id,
    ]


async def test_deleting_a_movie_deletes_reactions_and_ratings(
    client: AsyncClient,
    db_session: AsyncSession,
    create_user: Callable[..., Awaitable[User]],
    create_movie: Callable[..., Awaitable[Movie]],
    create_movie_reaction: Callable[..., Awaitable[MovieReaction]],
    create_movie_rating: Callable[..., Awaitable[MovieRating]],
):
    moderator = await create_user(
        email="moderator@example.com",
        is_active=True,
        user_group=UserGroupEnum.MODERATOR,
    )
    user_1 = await create_user(
        email="user1@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    user_2 = await create_user(
        email="user2@example.com", is_active=True, user_group=UserGroupEnum.USER
    )
    movie = await create_movie(name="Movie 1")

    await create_movie_reaction(
        user_id=user_1.id, movie_id=movie.id, reaction=ReactionEnum.LIKE
    )
    await create_movie_reaction(
        user_id=user_2.id, movie_id=movie.id, reaction=ReactionEnum.DISLIKE
    )
    await create_movie_rating(user_id=user_1.id, movie_id=movie.id, score=10)
    await create_movie_rating(user_id=user_2.id, movie_id=movie.id, score=9)

    response = await client.delete(
        f"{MOVIES_URL}/{movie.id}", headers=auth_headers(moderator)
    )
    assert response.status_code == 204, "Expected status code 204 No Content"
    reactions = await db_session.scalars(
        select(MovieReaction).where(MovieReaction.movie_id == movie.id)
    )
    ratings = await db_session.scalars(
        select(MovieRating).where(MovieRating.movie_id == movie.id)
    )
    assert reactions.all() == []
    assert ratings.all() == []
