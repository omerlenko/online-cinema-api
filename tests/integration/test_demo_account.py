import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast

import pytest
from httpx import AsyncClient, Response
from pytest import LogCaptureFixture, MonkeyPatch
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts import demo
from src.accounts.models import User, UserGroup, UserGroupEnum, UserProfile
from src.cart.models import Cart, CartItem
from src.core.config import get_settings
from src.core.security import hash_password
from src.core.storage import ObjectStorage
from src.movies.models import (
    Movie,
    MovieFavorite,
    MovieRating,
    MovieReaction,
    ReactionEnum,
)
from src.orders.models import Order, OrderItem, OrderStatusEnum
from src.payments.models import Payment, PaymentStatusEnum
from tests.helpers import FakeObjectStorage, auth_headers

settings = get_settings()
ACCOUNTS_URL = f"{settings.API_VERSION_PREFIX}/accounts"
CART_URL = f"{settings.API_VERSION_PREFIX}/cart"

DEMO_EMAIL = "demo@example.org"
DEMO_PASSWORD = "DemoPassword123!"
DEMO_MOVIES = [
    ("Terminator 2: Judgment Day", 1991, 137),
    ("Heat", 1995, 170),
    ("Apocalypse Now", 1979, 147),
    ("Good Will Hunting", 1997, 126),
    ("The Grand Budapest Hotel", 2014, 99),
]


@pytest.fixture
def demo_settings(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(demo.settings, "DEMO_USER_EMAIL", DEMO_EMAIL)
    monkeypatch.setattr(demo.settings, "DEMO_USER_PASSWORD", DEMO_PASSWORD)


@pytest.fixture
async def demo_movies(
    create_movie: Callable[..., Awaitable[Movie]],
) -> list[Movie]:
    return [
        await create_movie(name=name, year=year, time=time)
        for name, year, time in DEMO_MOVIES
    ]


async def get_demo_user_id(db_session: AsyncSession) -> int | None:
    user_id: int | None = await db_session.scalar(
        select(User.id).where(User.email == DEMO_EMAIL)
    )
    return user_id


async def count_rows(db_session: AsyncSession, model: Any, user_id: int) -> int:
    return (
        await db_session.scalar(
            select(func.count()).select_from(model).where(model.user_id == user_id)
        )
        or 0
    )


async def reset(db_session: AsyncSession, storage: FakeObjectStorage) -> None:
    # the fake has the same methods as the real storage, so cast it for mypy
    await demo.reset_demo_account(db=db_session, storage=cast(ObjectStorage, storage))


async def login(client: AsyncClient, password: str) -> Response:
    return await client.post(
        f"{ACCOUNTS_URL}/login", json={"email": DEMO_EMAIL, "password": password}
    )


async def test_reset_does_nothing_when_not_configured(
    db_session: AsyncSession,
    fake_object_storage: FakeObjectStorage,
    monkeypatch: MonkeyPatch,
    demo_movies: list[Movie],
):
    # set explicitly: a developer's own .env may configure the demo account
    monkeypatch.setattr(demo.settings, "DEMO_USER_EMAIL", None)
    monkeypatch.setattr(demo.settings, "DEMO_USER_PASSWORD", None)
    users_before = await db_session.scalar(select(func.count()).select_from(User))

    await reset(db_session, fake_object_storage)

    users_after = await db_session.scalar(select(func.count()).select_from(User))
    assert users_after == users_before
    assert fake_object_storage.objects == {}


async def test_reset_creates_demo_account(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_object_storage: FakeObjectStorage,
    demo_settings: None,
    demo_movies: list[Movie],
):
    await reset(db_session, fake_object_storage)

    user_id = await get_demo_user_id(db_session)
    assert user_id is not None
    is_active, group_name = (
        await db_session.execute(
            select(User.is_active, UserGroup.name)
            .join(UserGroup)
            .where(User.id == user_id)
        )
    ).one()
    assert is_active is True
    assert group_name == UserGroupEnum.USER

    response = await login(client, DEMO_PASSWORD)
    assert response.status_code == 200, "Expected status code 200 OK"

    first_name, avatar = (
        await db_session.execute(
            select(UserProfile.first_name, UserProfile.avatar).where(
                UserProfile.user_id == user_id
            )
        )
    ).one()
    assert first_name == "Demo"
    assert avatar in fake_object_storage.objects

    cart_movies = await db_session.scalars(
        select(Movie.name)
        .join(CartItem, CartItem.movie_id == Movie.id)
        .join(Cart, Cart.id == CartItem.cart_id)
        .where(Cart.user_id == user_id)
    )
    assert set(cart_movies.all()) == {DEMO_MOVIES[0][0], DEMO_MOVIES[1][0]}

    orders = (
        await db_session.execute(
            select(Order.id, Order.status).where(Order.user_id == user_id)
        )
    ).all()
    assert [status for _, status in orders] == [OrderStatusEnum.PAID]
    ordered_movies = await db_session.scalars(
        select(Movie.name)
        .join(OrderItem, OrderItem.movie_id == Movie.id)
        .where(OrderItem.order_id == orders[0].id)
    )
    assert set(ordered_movies.all()) == {name for name, _, _ in DEMO_MOVIES[2:]}

    payments = (
        await db_session.execute(
            select(Payment.status, Payment.external_payment_id).where(
                Payment.user_id == user_id
            )
        )
    ).all()
    assert [tuple(payment) for payment in payments] == [
        (PaymentStatusEnum.SUCCESSFUL, "pi_demo")
    ]

    reactions = await db_session.scalars(
        select(MovieReaction.reaction).where(MovieReaction.user_id == user_id)
    )
    assert sorted(reactions.all()) == sorted(
        [ReactionEnum.LIKE, ReactionEnum.LIKE, ReactionEnum.DISLIKE]
    )
    assert await count_rows(db_session, MovieRating, user_id) == 5
    assert await count_rows(db_session, MovieFavorite, user_id) == 2


async def test_reset_restores_changed_account(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_object_storage: FakeObjectStorage,
    create_movie: Callable[..., Awaitable[Movie]],
    create_order: Callable[..., Awaitable[Order]],
    create_payment: Callable[..., Awaitable[Payment]],
    create_movie_reaction: Callable[..., Awaitable[MovieReaction]],
    demo_settings: None,
    demo_movies: list[Movie],
):
    await reset(db_session, fake_object_storage)
    user_id = await get_demo_user_id(db_session)
    assert user_id is not None

    # a reviewer logs in, and can't change the demo password through the API
    user = await db_session.get(User, user_id)
    assert user is not None
    tokens = (await login(client, DEMO_PASSWORD)).json()
    response = await client.post(
        f"{ACCOUNTS_URL}/change-password",
        json={"old_password": DEMO_PASSWORD, "new_password": "Changed12345!"},
        headers=auth_headers(user),
    )
    assert response.status_code == 403, "Expected status code 403 Forbidden"

    # ... but if the password changed some other way, the reset restores it
    user.hashed_password = await hash_password("Changed12345!")
    await db_session.commit()

    # ... and changes the account's data
    extra_movie = await create_movie(name="Extra Movie")
    await create_movie_reaction(
        user_id=user_id, movie_id=extra_movie.id, reaction=ReactionEnum.LIKE
    )
    response = await client.post(
        f"{CART_URL}/items",
        json={"movie_id": extra_movie.id},
        headers=auth_headers(user),
    )
    assert response.status_code == 201, "Expected status code 201 Created"
    await create_order(user_id=user_id, movies=[extra_movie])
    paid_order = await create_order(
        user_id=user_id, movies=[extra_movie], status=OrderStatusEnum.PAID
    )
    await create_payment(order=paid_order)

    # the nightly reset runs again
    await reset(db_session, fake_object_storage)

    assert (
        await login(client, DEMO_PASSWORD)
    ).status_code == 200, "Expected status code 200 OK"
    assert (await login(client, "Changed12345!")).status_code == 401
    response = await client.post(
        f"{ACCOUNTS_URL}/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert response.status_code == 401, "Expected status code 401 Unauthorized"

    assert await count_rows(db_session, Order, user_id) == 1
    assert await count_rows(db_session, Payment, user_id) == 1
    assert await count_rows(db_session, MovieReaction, user_id) == 3
    assert await count_rows(db_session, MovieFavorite, user_id) == 2
    cart_size = await db_session.scalar(
        select(func.count())
        .select_from(CartItem)
        .join(Cart, Cart.id == CartItem.cart_id)
        .where(Cart.user_id == user_id)
    )
    assert cart_size == 2


async def test_reset_without_catalog_movies(
    db_session: AsyncSession,
    fake_object_storage: FakeObjectStorage,
    demo_settings: None,
    caplog: LogCaptureFixture,
):
    with caplog.at_level(logging.WARNING, logger="src.accounts.demo"):
        await reset(db_session, fake_object_storage)

    user_id = await get_demo_user_id(db_session)
    assert user_id is not None
    assert "not found" in caplog.text
    assert await count_rows(db_session, Order, user_id) == 0
    first_name = await db_session.scalar(
        select(UserProfile.first_name).where(UserProfile.user_id == user_id)
    )
    assert first_name == "Demo"
