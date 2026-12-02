import io

from PIL import Image, UnidentifiedImageError, ImageOps

MAX_WIDTH = 4096
MAX_HEIGHT = 4096
ALLOWED_FORMATS = ["JPEG", "PNG", "WEBP"]
AVATAR_SIZE = (512, 512)
QUALITY = 85
MAX_UPLOAD_MEGABYTES = 10
MAX_UPLOAD_BYTES = MAX_UPLOAD_MEGABYTES * 1024 * 1024


class InvalidImageError(Exception):
    """
    Raised when the file is not an image,
    has an unsupported format or dimensions, or is damaged.
    """


def process_avatar(data: bytes) -> bytes:

    try:
        source = Image.open(io.BytesIO(data))
    except UnidentifiedImageError as exc:
        raise InvalidImageError("File must be an image") from exc
    except Image.DecompressionBombError as exc:
        raise InvalidImageError(
            f"Image dimensions must be at most {MAX_WIDTH}x{MAX_HEIGHT} pixels"
        ) from exc
    # Pillow raises many exception types for damaged files,
    # and documents no complete list
    except Exception as exc:
        raise InvalidImageError("Image file is damaged") from exc

    if source.format not in ALLOWED_FORMATS:
        raise InvalidImageError("Image format must be JPEG, PNG or WebP")
    if source.width > MAX_WIDTH or source.height > MAX_HEIGHT:
        raise InvalidImageError(
            f"Image dimensions must be at most {MAX_WIDTH}x{MAX_HEIGHT} pixels"
        )

    try:
        source.load()
        image = ImageOps.exif_transpose(source)
    except Exception as exc:
        raise InvalidImageError("Image file is damaged") from exc

    if image.mode not in ["RGB", "RGBA"]:
        image = image.convert("RGBA")
    image = ImageOps.fit(image, AVATAR_SIZE)

    out = io.BytesIO()
    image.save(out, format="WEBP", quality=QUALITY)

    return out.getvalue()
