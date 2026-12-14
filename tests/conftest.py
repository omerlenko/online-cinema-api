from datetime import datetime, timezone, timedelta
from collections.abc import AsyncIterator, Awaitable, Coroutine
from decimal import Decimal
from typing import Any, Callable

import pytest
from pytest import MonkeyPatch
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from src.accounts.models import (
    UserGroup,
    UserGroupEnum,
    User,
    ActivationToken,
    RefreshToken,
    PasswordResetToken,
)
from src.cart.models import CartItem, Cart
from src.core.mailer import get_email_sender
from src.core.config import get_settings
from src.core.rate_limit import limiter
from src.core.security import (
    hash_password,
    generate_token,
    create_refresh_token,
    hash_token,
)
from src.core.storage import get_object_storage
from src.database.base import Base
from src.database.session import get_db
from src.main import app
from src.movies.models import (
    Genre,
    Movie,
    Certification,
    UniqueNameBase,
    Star,
    Director,
    MovieReaction,
    MovieRating,
    ReactionEnum,
    MovieFavorite,
)
from src.orders.models import Order, OrderStatusEnum, OrderItem
from src.payments.gateway import get_stripe_gateway
from src.payments.models import Payment, PaymentStatusEnum, PaymentItem
from tests.helpers import FakeEmailSender, FakeStripeGateway, FakeObjectStorage

settings = get_settings()
TEST_DB_NAME = f"{settings.POSTGRES_DB}_test"
TEST_DB_URL = settings.POSTGRES_URL.set(database=TEST_DB_NAME)


async def create_test_database() -> None:
    """Create the test database if it doesn't exist yet."""
    # CREATE DATABASE can't run inside a transaction, so connect to the
    # built-in "postgres" database in autocommit mode.
    admin_engine = create_async_engine(
        settings.POSTGRES_URL.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
    )
    async with admin_engine.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": TEST_DB_NAME},
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    await admin_engine.dispose()


@pytest.fixture(scope="session")
async def engine() -> AsyncIterator[AsyncEngine]:
    await create_test_database()
    test_engine = create_async_engine(TEST_DB_URL)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(insert(UserGroup), [{"name": g} for g in UserGroupEnum])
    yield test_engine
    await test_engine.dispose()


@pytest.fixture
async def db_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            autoflush=False,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def override_get_db() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
def fake_email_sender(monkeypatch: MonkeyPatch) -> FakeEmailSender:
    fake = FakeEmailSender()
    monkeypatch.setitem(
        app.dependency_overrides,
        get_email_sender,
        lambda: fake,
    )
    return fake


@pytest.fixture
def create_user(db_session: AsyncSession) -> Callable[..., Awaitable[User]]:
    async def _create_user(
        email: str = "user@example.com",
        password: str = "Password12345!",
        is_active: bool = False,
        user_group: UserGroupEnum = UserGroupEnum.USER,
    ) -> User:
        group = await db_session.scalar(
            select(UserGroup).where(UserGroup.name == user_group)
        )
        assert group is not None
        user = User(
            email=email,
            hashed_password=await hash_password(password),
            group_id=group.id,
            is_active=is_active,
        )
        db_session.add(user)
        await db_session.flush()
        return user

    return _create_user


@pytest.fixture
def create_activation_token(
    db_session: AsyncSession,
) -> Callable[..., Awaitable[ActivationToken]]:
    async def _create_activation_token(
        user_id: int,
        expires_at: datetime | None = None,
    ) -> ActivationToken:
        token = generate_token()
        if expires_at is None:
            expires_at = datetime.now(timezone.utc) + timedelta(
                days=settings.ACTIVATION_TOKEN_LIFETIME_DAYS
            )
        activation_token = ActivationToken(
            user_id=user_id, token=token, expires_at=expires_at
        )
        db_session.add(activation_token)
        await db_session.flush()
        return activation_token

    return _create_activation_token


@pytest.fixture
def create_refresh_token_object(
    db_session: AsyncSession,
) -> Callable[..., Awaitable[RefreshToken]]:
    async def _create_refresh_token_object(
        user_id: int, expires_at: datetime | None = None
    ) -> RefreshToken:
        if expires_at is None:
            expires_at = datetime.now(timezone.utc) + timedelta(
                days=settings.JWT_REFRESH_TOKEN_LIFETIME_DAYS
            )
        token = create_refresh_token(user_id, expires_at)
        refresh_token = RefreshToken(
            user_id=user_id, token=token, expires_at=expires_at
        )
        db_session.add(refresh_token)
        await db_session.flush()
        return refresh_token

    return _create_refresh_token_object


@pytest.fixture
def create_reset_token(
    db_session: AsyncSession,
) -> Callable[..., Coroutine[Any, Any, tuple[PasswordResetToken, str]]]:
    async def _create_reset_token(
        user_id: int,
        expires_at: datetime | None = None,
    ) -> tuple[PasswordResetToken, str]:
        plain_token = generate_token()
        hashed_token = hash_token(plain_token)
        if expires_at is None:
            expires_at = datetime.now(timezone.utc) + timedelta(
                minutes=settings.PASSWORD_RESET_TOKEN_LIFETIME_MINUTES
            )
        password_reset_token = PasswordResetToken(
            user_id=user_id, token=hashed_token, expires_at=expires_at
        )
        db_session.add(password_reset_token)
        await db_session.flush()
        return password_reset_token, plain_token

    return _create_reset_token


@pytest.fixture
def toggle_docs_auth(monkeypatch: MonkeyPatch) -> Callable[[bool], None]:
    def _toggle_docs_auth(is_enabled: bool) -> None:
        monkeypatch.setattr(settings, "DOCS_REQUIRE_AUTH", is_enabled)

    return _toggle_docs_auth


@pytest.fixture
def create_unique_name_object(
    db_session: AsyncSession,
) -> Callable[..., Awaitable[UniqueNameBase]]:
    async def _create_unique_name_object(
        name: str, model: type[UniqueNameBase]
    ) -> UniqueNameBase:
        obj = model(
            name=name,
        )
        db_session.add(obj)
        await db_session.flush()
        return obj

    return _create_unique_name_object


@pytest.fixture
def create_movie(db_session: AsyncSession) -> Callable[..., Awaitable[Movie]]:

    async def _create_movie(
        name: str = "Test Movie",
        year: int = 1999,
        time: int = 120,
        imdb: float = 7.5,
        votes: int = 100000,
        meta_score: float | None = None,
        gross: float | None = None,
        description: str = "A Test Movie description.",
        price: Decimal = Decimal("9.99"),
        certification_id: int | None = None,
        genres: list[Genre] | None = None,
        stars: list[Star] | None = None,
        directors: list[Director] | None = None,
    ) -> Movie:
        if certification_id is None:
            certification_name = "PG-13"
            certification = await db_session.scalar(
                select(Certification).where(Certification.name == certification_name)
            )

            if certification is None:
                certification = Certification(name=certification_name)
                db_session.add(certification)
                await db_session.flush()
                await db_session.refresh(certification)

            certification_id = certification.id

        movie = Movie(
            name=name,
            year=year,
            time=time,
            imdb=imdb,
            votes=votes,
            meta_score=meta_score,
            gross=gross,
            description=description,
            price=price,
            certification_id=certification_id,
            genres=genres or [],
            stars=stars or [],
            directors=directors or [],
        )
        db_session.add(movie)
        await db_session.flush()
        return movie

    return _create_movie


@pytest.fixture
def create_cart(db_session: AsyncSession) -> Callable[..., Awaitable[Cart]]:

    async def _create_cart(user_id: int) -> Cart:
        cart = Cart(user_id=user_id)
        db_session.add(cart)
        await db_session.flush()
        return cart

    return _create_cart


@pytest.fixture
def create_cart_item(
    db_session: AsyncSession, create_movie: Callable[..., Awaitable[Movie]]
) -> Callable[..., Awaitable[CartItem]]:

    async def _create_cart_item(cart: Cart, movie: Movie | None = None) -> CartItem:
        if movie is None:
            movie = await create_movie()

        cart_item = CartItem(cart=cart, movie=movie)
        db_session.add(cart_item)
        await db_session.flush()
        return cart_item

    return _create_cart_item


@pytest.fixture
def create_order(db_session: AsyncSession) -> Callable[..., Awaitable[Order]]:

    async def _create_order(
        user_id: int,
        movies: list[Movie],
        status: OrderStatusEnum = OrderStatusEnum.PENDING,
        created_at: datetime | None = None,
        checkout_session_id: str | None = None,
    ) -> Order:
        if created_at is None:
            created_at = datetime.now(timezone.utc)

        total_amount = Decimal("0.00")
        order_items = []
        for movie in movies:
            order_item = OrderItem(movie_id=movie.id, price_at_order=movie.price)
            order_items.append(order_item)
            total_amount += movie.price

        order = Order(
            user_id=user_id,
            status=status,
            created_at=created_at,
            total_amount=total_amount,
            checkout_session_id=checkout_session_id,
        )
        order.items = order_items

        db_session.add(order)
        await db_session.flush()
        return order

    return _create_order


@pytest.fixture(autouse=True)
def fake_stripe_gateway(monkeypatch: MonkeyPatch) -> FakeStripeGateway:
    fake = FakeStripeGateway()
    monkeypatch.setitem(
        app.dependency_overrides,
        get_stripe_gateway,
        lambda: fake,
    )
    return fake


@pytest.fixture(autouse=True)
def reset_limiter() -> None:
    limiter.reset()


@pytest.fixture
def create_payment(db_session: AsyncSession) -> Callable[..., Awaitable[Payment]]:
    count = 0

    async def _create_payment(
        order: Order,
        status: PaymentStatusEnum = PaymentStatusEnum.SUCCESSFUL,
        created_at: datetime | None = None,
        external_payment_id: str | None = None,
    ) -> Payment:
        if external_payment_id is None:
            nonlocal count
            count += 1
            external_payment_id = f"pi_test_{count}"

        if created_at is None:
            created_at = datetime.now(timezone.utc)

        payment_items = []
        for order_item in order.items:
            payment_item = PaymentItem(
                order_item=order_item, price_at_payment=order_item.price_at_order
            )
            payment_items.append(payment_item)

        payment = Payment(
            user_id=order.user.id,
            status=status,
            created_at=created_at,
            amount=order.total_amount,
            external_payment_id=external_payment_id,
        )
        payment.order = order
        payment.items = payment_items

        db_session.add(payment)
        await db_session.flush()
        return payment

    return _create_payment


@pytest.fixture(autouse=True)
def fake_object_storage(monkeypatch: MonkeyPatch) -> FakeObjectStorage:
    fake = FakeObjectStorage()
    monkeypatch.setitem(
        app.dependency_overrides,
        get_object_storage,
        lambda: fake,
    )
    return fake


@pytest.fixture
def create_movie_reaction(
    db_session: AsyncSession,
) -> Callable[..., Awaitable[MovieReaction]]:

    async def _create_movie_reaction(
        user_id: int, movie_id: int, reaction: ReactionEnum
    ) -> MovieReaction:
        movie_reaction = MovieReaction(
            user_id=user_id, movie_id=movie_id, reaction=reaction
        )
        db_session.add(movie_reaction)
        await db_session.flush()
        return movie_reaction

    return _create_movie_reaction


@pytest.fixture
def create_movie_rating(
    db_session: AsyncSession,
) -> Callable[..., Awaitable[MovieRating]]:

    async def _create_movie_rating(
        user_id: int, movie_id: int, score: int
    ) -> MovieRating:
        movie_rating = MovieRating(user_id=user_id, movie_id=movie_id, score=score)
        db_session.add(movie_rating)
        await db_session.flush()
        return movie_rating

    return _create_movie_rating


@pytest.fixture
def create_movie_favorite(
    db_session: AsyncSession,
) -> Callable[..., Awaitable[MovieFavorite]]:

    async def _create_movie_favorite(user_id: int, movie_id: int) -> MovieFavorite:
        movie_favorite = MovieFavorite(user_id=user_id, movie_id=movie_id)
        db_session.add(movie_favorite)
        await db_session.flush()
        return movie_favorite

    return _create_movie_favorite
