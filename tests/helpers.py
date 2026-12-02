import io
import json
import re
from dataclasses import dataclass
from typing import Any

import stripe
from PIL import Image
from httpx import AsyncClient, Response

from src.accounts.models import User
from src.core.config import get_settings
from src.core.security import create_access_token
from src.core.storage import StorageError, StorageNotFoundError
from src.payments.gateway import (
    StripeSession,
    CheckoutSessionAlreadyPaidError,
    CheckoutItem,
    PaymentProviderError,
    PaymentAlreadyRefundedError,
)

settings = get_settings()


def auth_headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@dataclass
class SentEmail:
    to: str
    subject: str
    body: str


class FakeEmailSender:

    def __init__(self) -> None:
        self.sent_emails: list[SentEmail] = []

    def send_email(self, to: str, subject: str, body: str) -> None:
        email = SentEmail(to, subject, body)
        self.sent_emails.append(email)


class FakeStripeGateway:

    def __init__(
        self,
        session_paid: bool = False,
        provider_down: bool = False,
        already_refunded: bool = False,
    ) -> None:
        self.id_counter = 0

        self.session_paid = session_paid
        self.provider_down = provider_down
        self.already_refunded = already_refunded

        self.created_sessions: list[tuple[int, list[CheckoutItem]]] = []
        self.expired_session_ids: list[str] = []
        self.refunded_payments: list[str] = []

    async def create_session(
        self, order_id: int, checkout_items: list[CheckoutItem]
    ) -> StripeSession:
        if self.provider_down:
            raise PaymentProviderError()

        self.created_sessions.append((order_id, checkout_items))

        session_id = f"cs_test_fake_{self.id_counter + 1}"
        session_url = f"https://checkout.stripe.test/{session_id}"

        self.id_counter += 1

        return StripeSession(id=session_id, url=session_url)

    async def expire_session(self, session_id: str) -> None:
        if self.provider_down:
            raise PaymentProviderError()

        self.expired_session_ids.append(session_id)
        if self.session_paid:
            raise CheckoutSessionAlreadyPaidError()

    async def refund_payment(self, payment_intent_id: str) -> None:
        if self.provider_down:
            raise PaymentProviderError()

        self.refunded_payments.append(payment_intent_id)
        if self.already_refunded:
            raise PaymentAlreadyRefundedError()


class FakeObjectStorage:
    def __init__(
        self,
        provider_down: bool = False,
        delete_fails: bool = False,
    ) -> None:
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.provider_down = provider_down
        self.delete_fails = delete_fails

    async def upload(self, key: str, data: bytes, content_type: str) -> None:
        if self.provider_down:
            raise StorageError()

        self.objects[key] = data
        self.content_types[key] = content_type

    async def download(self, key: str) -> bytes:
        if self.provider_down:
            raise StorageError()

        data = self.objects.get(key)
        if data is None:
            raise StorageNotFoundError()

        return data

    async def delete(self, key: str) -> None:
        if self.provider_down or self.delete_fails:
            raise StorageError()

        self.objects.pop(key, None)
        self.content_types.pop(key, None)


def extract_reset_token_from_email(email_body: str) -> str:
    match = re.search(r"Password reset token: (\S+)", email_body)
    assert match is not None, "No password reset token found in the email body"
    return match.group(1)


class FakeTaskSession:
    def __init__(self) -> None:
        self.committed: bool = False

    async def __aenter__(self) -> "FakeTaskSession":
        return self

    async def __aexit__(self, *exc_info) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True


def create_movie_payload(
    certification_id: int,
    genre_ids: list[int] | None = None,
    star_ids: list[int] | None = None,
    director_ids: list[int] | None = None,
    **kwargs,
) -> dict[str, Any]:
    movie_payload = {
        "name": "Test Movie",
        "year": 2026,
        "time": 120,
        "imdb": 8.5,
        "votes": 100000,
        "meta_score": 81,
        "gross": 210000000,
        "description": "Test Movie description",
        "price": 9.99,
        "certification_id": certification_id,
        "genre_ids": genre_ids or [],
        "star_ids": star_ids or [],
        "director_ids": director_ids or [],
    }
    if kwargs:
        movie_payload.update(**kwargs)
    return movie_payload


def seed_movie_payload(
    **kwargs,
) -> dict[str, Any]:
    movie_seed_data = {
        "name": "The Godfather",
        "year": 1972,
        "time": 175,
        "imdb": 9.2,
        "votes": 2050000,
        "meta_score": 100,
        "gross": 134966411,
        "price": "5.99",
        "certification": "R",
        "genres": ["Crime", "Drama"],
        "directors": ["Francis Ford Coppola"],
        "stars": ["Marlon Brando", "Al Pacino", "James Caan", "Diane Keaton"],
        "description": "Test Movie Description",
    }
    if kwargs:
        movie_seed_data.update(**kwargs)
    return movie_seed_data


def build_checkout_completed_event(
    event_type: str = "checkout.session.completed",
    session_id: str = "cs_test_1",
    order_id: int | None = None,
    amount: int = 999,
    payment_intent: str | None = "pi_test_1",
    payment_status: str = "paid",
) -> dict[str, Any]:
    metadata = {}
    if order_id is not None:
        metadata = {"order_id": str(order_id)}

    event_payload = {
        "id": "evt_test_1",
        "object": "event",
        "type": event_type,
        "data": {
            "object": {
                "id": session_id,
                "object": "checkout.session",
                "metadata": metadata,
                "amount_total": amount,
                "payment_intent": payment_intent,
                "payment_status": payment_status,
            }
        },
    }
    return event_payload


def build_charge_refunded_event(
    charge_id: str = "ch_test_1",
    amount: int = 999,
    amount_refunded: int = 999,
    payment_intent: str | None = "pi_test_1",
    refunded: bool = True,
) -> dict[str, Any]:
    event_payload = {
        "id": "evt_test_1",
        "object": "event",
        "type": "charge.refunded",
        "data": {
            "object": {
                "id": charge_id,
                "object": "charge",
                "amount": amount,
                "amount_refunded": amount_refunded,
                "payment_intent": payment_intent,
                "refunded": refunded,
            }
        },
    }
    return event_payload


async def post_signed_webhook(
    client: AsyncClient, webhook_url: str, event: dict[str, Any]
) -> Response:
    payload = json.dumps(event)
    signature = stripe.WebhookSignature.generate_signature_header(
        payload, settings.STRIPE_WEBHOOK_SECRET
    )
    return await client.post(
        webhook_url, content=payload, headers={"Stripe-Signature": signature}
    )


def image_to_bytes(image: Image.Image, fmt: str, **save_options: Any) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **save_options)
    return out.getvalue()


def make_image(
    fmt: str = "PNG", size: tuple[int, int] = (800, 400), mode: str = "RGB"
) -> bytes:
    return image_to_bytes(Image.new(mode=mode, size=size), fmt)


async def upload_avatar(client: AsyncClient, user: User, data: bytes) -> Response:
    return await client.put(
        f"{settings.API_VERSION_PREFIX}/accounts/me/profile/avatar",
        files={"file": ("avatar.png", data, "image/png")},
        headers=auth_headers(user),
    )
