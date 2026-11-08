"""Saving uploaded photos into the media directory."""

import uuid
from pathlib import Path
from typing import BinaryIO

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from wardrobe.config import get_settings

MAX_SIDE = 1600
THUMB_SIDE = 480


def thumb_of(relative: str) -> str:
    """Media-relative path of the small preview stored next to an image."""
    return relative.removesuffix(".jpg") + "_s.jpg"


def save_image(upload: UploadFile | None, folder: str) -> str | None:
    """Store an uploaded image as a normalised JPEG and return its media-relative path.

    Returns ``None`` when no file was uploaded. EXIF rotation is applied, large photos
    are downscaled and a small preview (see ``thumb_of``) is written for grids.
    """
    if upload is None or not upload.filename:
        return None
    try:
        return store_image(load_image(upload.file), folder)
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Uploaded file is not an image") from exc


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


def media_file(relative: str) -> Path:
    return get_settings().media_dir / relative


def delete_media(relative: str | None) -> None:
    if relative:
        for path in (relative, thumb_of(relative)):
            media_file(path).unlink(missing_ok=True)
