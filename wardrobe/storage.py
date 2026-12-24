"""Saving uploaded photos into the media directory."""

import uuid
from pathlib import Path
from typing import BinaryIO

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from wardrobe.config import get_settings

MAX_SIDE = 1600
THUMB_SIDE = 480


def thumb_of(relative: str) -> str:
    """Media-relative path of the small preview stored next to an image."""
    return relative.removesuffix(".jpg") + "_s.jpg"


class NotAnImage(ValueError):
    """The data could not be read as an image."""


def save_file(source: BinaryIO | Path, folder: str) -> str:
    """Store image data as a normalised JPEG and return its media-relative path.

    EXIF rotation is applied, large photos are downscaled and a small preview (see
    ``thumb_of``) is written for grids. Raises ``NotAnImage`` for unreadable data.
    """
    try:
        return store_image(load_image(source), folder)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise NotAnImage(str(exc)) from exc


def save_image(upload: UploadFile | None, folder: str) -> str | None:
    """Store an uploaded image (see ``save_file``); ``None`` when nothing was uploaded.
    Raises ``NotAnImage`` with a message for the owner."""
    if upload is None or not upload.filename:
        return None
    try:
        return save_file(upload.file, folder)
    except NotAnImage as exc:
        raise NotAnImage("That file is not a photo. Choose a JPG, PNG or WebP.") from exc


def load_image(source: BinaryIO | Path) -> Image.Image:
    """Open an image upright, downscaled to MAX_SIDE, as RGB."""
    image = Image.open(source)
    image.draft("RGB", (MAX_SIDE, MAX_SIDE))  # cheap DCT-scaled decode for JPEGs
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    return ImageOps.exif_transpose(image).convert("RGB")


def store_image(image: Image.Image, folder: str) -> str:
    """Write an RGB image plus its preview into ``folder``; return the media-relative path."""
    relative = f"{folder}/{uuid.uuid4().hex}.jpg"
    target = media_file(relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, "JPEG", quality=88)
    image.thumbnail((THUMB_SIDE, THUMB_SIDE))
    image.save(target.with_name(Path(thumb_of(relative)).name), "JPEG", quality=82)
    return relative


def save_small(source: BinaryIO | Path, folder: str) -> str:
    """Store only a preview-sized copy (for the many offer photos)."""
    try:
        image = load_image(source)
    except (UnidentifiedImageError, OSError) as exc:
        raise NotAnImage(str(exc)) from exc
    image.thumbnail((THUMB_SIDE, THUMB_SIDE))
    relative = f"{folder}/{uuid.uuid4().hex}.jpg"
    media_file(relative).parent.mkdir(parents=True, exist_ok=True)
    image.save(media_file(relative), "JPEG", quality=82)
    return relative


def media_file(relative: str) -> Path:
    return get_settings().media_dir / relative


def delete_media(relative: str | None) -> None:
    if relative:
        for path in (relative, thumb_of(relative)):
            media_file(path).unlink(missing_ok=True)
