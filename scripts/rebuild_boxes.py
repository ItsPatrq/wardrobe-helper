# /// script
# requires-python = ">=3.12"
# dependencies = ["opencv-python-headless", "numpy"]
# ///
"""Work out where each piece is in its look's photo, for looks analysed before the app kept
that. No AI: every stored cut-out is searched for in its own photo.

    uv run scripts/rebuild_boxes.py [data folder]

Only fills pieces without a place yet; running it twice changes nothing. A cut-out has a
margin around the piece, so these outlines are a little wide.
"""

import sqlite3
import sys
from pathlib import Path

import cv2
import numpy as np

SMALL = 48  # pixels: the first, coarse search is done at this size
SAME = 0.9  # how alike the found place must be (1: identical)


def find(photo: np.ndarray, crop: np.ndarray) -> tuple[int, int] | None:
    """The top left corner of ``crop`` in ``photo``."""
    height, width = crop.shape
    if height > photo.shape[0] or width > photo.shape[1]:
        return None
    scale = min(1.0, SMALL / min(height, width))
    small = [cv2.resize(i, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
             for i in (photo, crop)]  # fmt: skip
    small[1] = small[1][: small[0].shape[0], : small[0].shape[1]]
    _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(*small, cv2.TM_CCOEFF_NORMED))
    reach = int(3 / scale) + 2
    left, top = max(0, int(x / scale) - reach), max(0, int(y / scale) - reach)
    window = photo[top : top + height + 2 * reach, left : left + width + 2 * reach]
    if window.shape[0] < height or window.shape[1] < width:
        window, left, top = photo, 0, 0
    _, alike, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(window, crop, cv2.TM_CCOEFF_NORMED))
    return (left + x, top + y) if alike >= SAME else None


def main(data: Path) -> None:
    db = sqlite3.connect(data / "wardrobe.sqlite3")
    rows = db.execute(
        "SELECT p.id, p.crop, i.photo FROM inspirationpiece p "
        "JOIN inspiration i ON i.id = p.inspiration_id "
        "WHERE p.crop IS NOT NULL AND p.box_left IS NULL"
    ).fetchall()
    placed = 0
    for piece_id, crop_path, photo_path in rows:
        photo = cv2.imread(str(data / "media" / photo_path), cv2.IMREAD_GRAYSCALE)
        crop = cv2.imread(str(data / "media" / crop_path), cv2.IMREAD_GRAYSCALE)
        place = None if photo is None or crop is None else find(photo, crop)
        if place is None:
            continue
        (x, y), (height, width) = place, photo.shape
        box = (x / width, y / height, (x + crop.shape[1]) / width, (y + crop.shape[0]) / height)
        db.execute(
            "UPDATE inspirationpiece SET box_left = ?, box_top = ?, box_right = ?, "
            "box_bottom = ? WHERE id = ?",
            (*box, piece_id),
        )
        placed += 1
    db.commit()
    print(f"{placed} of {len(rows)} pieces placed")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "data"))
