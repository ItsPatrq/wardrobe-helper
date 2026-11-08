"""Saving uploaded photos into the media directory."""

import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from wardrobe.config import get_settings

MAX_SIDE = 1600


def save_image(upload: UploadFile | None, folder: str) -> str | None:
    """Store an uploaded image as a normalised JPEG and return its media-relative path.

    Returns ``None`` when no file was uploaded. EXIF rotation is applied and large
    photos are downscaled so the library stays small and loads fast.
    """
    if upload is None or not upload.filename:
        return None
    try:
        image = ImageOps.exif_transpose(Image.open(upload.file))
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Uploaded file is not an image") from exc
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    relative = Path(folder) / f"{uuid.uuid4().hex}.jpg"
    target = get_settings().media_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(target, "JPEG", quality=88)
    return relative.as_posix()


def media_path(relative: str) -> Path:
    return get_settings().media_dir / relative


def delete_media(relative: str | None) -> None:
    if relative:
        media_path(relative).unlink(missing_ok=True)
