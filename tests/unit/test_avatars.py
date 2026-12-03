import io

import pytest
from PIL import Image

from src.accounts.avatars import (
    process_avatar,
    AVATAR_SIZE,
    InvalidImageError,
    MAX_WIDTH,
    MAX_HEIGHT,
)
from tests.helpers import make_image, image_to_bytes


@pytest.mark.parametrize(
    "fmt, mode",
    [
        ("PNG", "RGB"),
        ("JPEG", "RGB"),
        ("WEBP", "RGB"),
        ("PNG", "P"),
        ("JPEG", "L"),
        ("JPEG", "CMYK"),
    ],
)
def test_image_processing(fmt: str, mode: str):
    data = make_image(fmt=fmt, size=(800, 400), mode=mode)
    result = Image.open(io.BytesIO(process_avatar(data)))

    assert result.format == "WEBP"
    assert result.size == AVATAR_SIZE
    assert result.mode == "RGB"


def test_image_orientation():
    photo = Image.new("RGB", (800, 400), "blue")
    photo.paste("red", (0, 0, 400, 400))

    exif = Image.Exif()
    exif[0x0112] = 6
    data = image_to_bytes(photo, "JPEG", exif=exif)

    result = Image.open(io.BytesIO(process_avatar(data)))
    assert result.getpixel((256, 50)) == pytest.approx((255, 0, 0), abs=5)
    assert result.getpixel((256, 460)) == pytest.approx((0, 0, 255), abs=5)


def test_transparent_image():
    picture = Image.new("RGBA", (800, 400), (0, 0, 0, 0))
    picture.paste((255, 0, 0, 255), (300, 100, 500, 300))

    data = image_to_bytes(picture, "PNG")

    result = Image.open(io.BytesIO(process_avatar(data)))
    assert result.format == "WEBP"
    assert result.mode == "RGBA"
    assert result.getpixel((0, 0)) == (0, 0, 0, 0)
    assert result.getpixel((256, 256)) == pytest.approx((255, 0, 0, 255), abs=5)


def test_image_metadata_is_removed():
    photo = Image.new("RGB", (800, 400), "red")

    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"
    data = image_to_bytes(photo, "JPEG", exif=exif)

    before_processing = Image.open(io.BytesIO(data))
    result = Image.open(io.BytesIO(process_avatar(data)))
    assert before_processing.getexif()
    assert not result.getexif()


@pytest.mark.parametrize(
    "invalid_input, error_message",
    [
        (b"invalid text bytes input", "File must be an image"),
        (bytes(), "File must be an image"),
        (
            make_image(fmt="GIF", size=(800, 400)),
            "Image format must be JPEG, PNG or WebP",
        ),
        (
            make_image(fmt="PNG", size=(MAX_WIDTH + 1, 400)),
            "Image dimensions must be at most",
        ),
        (
            make_image(fmt="PNG", size=(800, MAX_HEIGHT + 1)),
            "Image dimensions must be at most",
        ),
        (make_image(size=(20000, 10000), mode="1"), "Image dimensions must be at most"),
        (make_image(fmt="JPEG", size=(800, 400))[:100], "Image file is damaged"),
        (
            (data := make_image(fmt="JPEG", size=(800, 400)))[: len(data) // 2],
            "Image file is damaged",
        ),
    ],
    ids=[
        "plain-text",
        "empty-bytes",
        "unsupported-gif",
        "exceeds-max-width",
        "exceeds-max-height",
        "decompression-bomb",
        "truncated-jpeg-header-only",
        "truncated-jpeg-half",
    ],
)
def test_image_processing_with_invalid_input(invalid_input: bytes, error_message: str):
    with pytest.raises(InvalidImageError, match=error_message):
        process_avatar(invalid_input)
