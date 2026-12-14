import asyncio
import io
import logging
import sys

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts import crud as accounts_crud
from src.accounts.models import UserGroupEnum
from src.accounts.schemas import UserRegistrationRequestSchema
from src.accounts.service import handle_avatar_upload
from src.cart import crud as cart_crud
from src.core.config import get_settings
from src.core.security import hash_password
from src.core.storage import ObjectStorage, StorageError
from src.database.session import TaskSession
from src.movies import crud as movies_crud
from src.movies.models import MovieReaction, MovieFavorite, MovieRating, ReactionEnum
from src.orders import crud as orders_crud
from src.orders.models import Order, OrderStatusEnum
from src.payments import crud as payments_crud
from src.payments.models import Payment

settings = get_settings()
logger = logging.getLogger(__name__)


def generate_letter_avatar(
    letter: str = "D",
    size: int = 512,
    bg_color: str = "#3B82F6",  # Clean modern blue
    text_color: str = "#FFFFFF",
    fmt: str = "PNG",
) -> bytes:
    image = Image.new("RGB", (size, size), color=bg_color)
    draw = ImageDraw.Draw(image)

    font_size = int(size * 0.55)
    font = ImageFont.load_default(size=font_size)

    center = (size / 2, size / 2)
    draw.text(center, letter.upper(), fill=text_color, font=font, anchor="mm")

    out = io.BytesIO()
    image.save(out, format=fmt)
    return out.getvalue()


async def reset_demo_account(db: AsyncSession, storage: ObjectStorage) -> None:
    if not (settings.DEMO_USER_EMAIL and settings.DEMO_USER_PASSWORD):
        logger.info("Demo account is not configured, skipping reset")
        return

    # get or create the demo user
    demo_user_data = UserRegistrationRequestSchema(
        email=settings.DEMO_USER_EMAIL, password=settings.DEMO_USER_PASSWORD
    )
    demo_user = await accounts_crud.get_user_by_email(db=db, email=demo_user_data.email)

    user_group = await accounts_crud.get_user_group_by_name(
        db=db, name=UserGroupEnum.USER
    )
    if user_group is None:
        raise ValueError("Default user group not found")

    if demo_user is None:
        demo_user = await accounts_crud.create_user(
            db=db, data=demo_user_data, user_group=user_group
        )
        demo_user.is_active = True
    else:
        demo_user.hashed_password = await hash_password(demo_user_data.password)
        demo_user.is_active = True
        demo_user.group_id = user_group.id

        await db.flush()

    # delete the demo user's refresh and password reset tokens
    await accounts_crud.delete_refresh_token_objects_by_user_id(
        db=db, user_id=demo_user.id
    )
    await accounts_crud.delete_password_reset_token_by_user_id(
        db=db, user_id=demo_user.id
    )

    # delete the demo user's payments and orders
    await db.execute(delete(Payment).where(Payment.user_id == demo_user.id))
    await db.execute(delete(Order).where(Order.user_id == demo_user.id))

    # delete the demo user's reactions, ratings, favorites and empty the cart
    await db.execute(delete(MovieReaction).where(MovieReaction.user_id == demo_user.id))
    await db.execute(delete(MovieRating).where(MovieRating.user_id == demo_user.id))
    await db.execute(delete(MovieFavorite).where(MovieFavorite.user_id == demo_user.id))
    cart = await cart_crud.get_cart_by_user_id(db=db, user_id=demo_user.id)
    if cart is not None:
        await cart_crud.delete_cart_items_by_cart_id(db=db, cart_id=cart.id)

    # set the demo user's reactions, ratings, favorites and fill in the cart
    # look up movies
    movies = []
    for name, year, time in [
        ("Terminator 2: Judgment Day", 1991, 137),
        ("Heat", 1995, 170),
        ("Apocalypse Now", 1979, 147),
        ("Good Will Hunting", 1997, 126),
        ("The Grand Budapest Hotel", 2014, 99),
    ]:
        movie = await movies_crud.get_movie_by_name_year_time(
            db=db, name=name, year=year, time=time
        )
        if movie is not None:
            movies.append(movie)
        else:
            logger.warning("Demo movie %r not found; is the catalog seeded?", name)

    if len(movies) == 5:
        # reactions
        for movie, reaction in [
            (movies[0], ReactionEnum.LIKE),
            (movies[1], ReactionEnum.LIKE),
            (movies[4], ReactionEnum.DISLIKE),
        ]:
            await movies_crud.set_movie_reaction(
                db=db,
                movie_id=movie.id,
                user_id=demo_user.id,
                reaction=reaction,
            )

        # ratings
        for movie, score in [
            (movies[0], 10),
            (movies[1], 10),
            (movies[2], 9),
            (movies[3], 8),
            (movies[4], 6),
        ]:
            await movies_crud.set_movie_rating(
                db=db, movie_id=movie.id, user_id=demo_user.id, score=score
            )

        # favorites
        await movies_crud.add_movie_to_favorites(
            db=db, movie_id=movies[0].id, user_id=demo_user.id
        )
        await movies_crud.add_movie_to_favorites(
            db=db, movie_id=movies[1].id, user_id=demo_user.id
        )

        # cart items
        cart = await cart_crud.get_or_create_cart(db=db, user_id=demo_user.id)
        await cart_crud.create_cart_item(db=db, cart_id=cart.id, movie=movies[0])
        await cart_crud.create_cart_item(db=db, cart_id=cart.id, movie=movies[1])

        # paid order
        order = await orders_crud.create_order(
            db=db, user_id=demo_user.id, movies=movies[2:]
        )
        order.status = OrderStatusEnum.PAID

        await payments_crud.create_payment(
            db=db,
            user_id=demo_user.id,
            order_id=order.id,
            amount=order.total_amount,
            external_payment_id="pi_demo",
            order_items=order.items,
        )

    # set profile details
    profile = await accounts_crud.get_or_create_user_profile(
        db=db, user_id=demo_user.id
    )
    profile.first_name = "Demo"
    profile.last_name = "User"
    profile.gender = None
    profile.date_of_birth = None
    profile.info = (
        "Shared demo account. Feel free to try anything: "
        "everything here is reset every night at 03:00 UTC."
    )

    await db.commit()

    # generate and add avatar
    data = generate_letter_avatar()
    try:
        await handle_avatar_upload(
            db=db, user_id=demo_user.id, data=data, storage=storage
        )
    except StorageError:
        logger.exception("Demo avatar upload failed, keeping the previous avatar")


async def _run() -> None:
    async with TaskSession() as session:
        await reset_demo_account(db=session, storage=ObjectStorage(settings))


def main() -> None:
    if not (settings.DEMO_USER_EMAIL and settings.DEMO_USER_PASSWORD):
        sys.exit(
            str(
                "Demo account is not configured "
                "(set DEMO_USER_EMAIL and DEMO_USER_PASSWORD)"
            )
        )

    try:
        asyncio.run(_run())
    except ValueError as exc:
        sys.exit(str(exc))

    print("Demo account is ready")


if __name__ == "__main__":
    main()
