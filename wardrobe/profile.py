"""The owner's body measurements and sizes, and how they are used when shopping.

Sizes depend on the kind of piece: shoe sizes for shoes, hat size for headwear,
trouser size (or the general size) for bottoms, the general size for everything else.
Product searches ask shops for these sizes and mark offers "in your size" or not.
"""

import re
from functools import lru_cache

from sqlmodel import Session

from wardrobe.db import get_engine
from wardrobe.models import BodyProfile, Category, Gender

# field, label, how to measure (all in cm, weight in kg)
MEASUREMENTS = [
    (
        "height_cm",
        "Height",
        "Barefoot, back against a wall, from the floor to the top of the head.",
    ),
    ("weight_kg", "Weight (kg)", "In the morning, without clothes."),
    ("chest_cm", "Chest", "Around the fullest part of the chest, under the armpits, tape level."),
    ("waist_cm", "Waist", "Around the natural waist (just above the belly button), relaxed."),
    ("hips_cm", "Hips / seat", "Around the widest part of the seat, feet together."),
    ("neck_cm", "Neck", "Around the base of the neck, one finger under the tape."),
    ("shoulder_cm", "Shoulder width", "Across the back, from one shoulder bone to the other."),
    ("sleeve_cm", "Sleeve length", "From the shoulder bone to the wrist bone, arm relaxed."),
    ("inseam_cm", "Inseam", "From the crotch to the floor along the inside of the leg, barefoot."),
    ("thigh_cm", "Thigh", "Around the fullest part of the upper thigh."),
    (
        "foot_length_cm",
        "Foot length",
        "Heel against a wall, to the tip of the longest toe; take the longer foot.",
    ),
    ("head_cm", "Head", "Around the head just above the ears and eyebrows (for caps and hats)."),
]

# What a person can measure (cm, kg); anything else is a slip of the finger.
PLAUSIBLE = {
    "neck_cm": (20, 80), "thigh_cm": (25, 120), "foot_length_cm": (15, 40), "head_cm": (40, 75),
}  # fmt: skip
PLAUSIBLE_OTHERWISE = (30, 250)

SIZES = [
    ("size_general", "Usual size", "e.g. S"),
    ("size_general_alt", "Also fits", "e.g. M"),
    ("size_trousers", "Trousers", "e.g. W34 L34"),
    ("size_shoes_eu", "Shoes (EU)", "e.g. 41"),
    ("size_shoes_eu_alt", "Shoes also (EU)", "e.g. 41.5"),
    ("size_shoes_us", "Shoes (US)", "e.g. 8"),
    ("size_hat", "Cap / hat", "e.g. 57 cm or one size"),
]


def get_profile(session: Session) -> BodyProfile:
    """The single profile row, created empty on first use."""
    profile = session.get(BodyProfile, 1)
    if profile is None:
        profile = BodyProfile(id=1)
        session.add(profile)
        session.commit()
    return profile


@lru_cache
def owner_gender() -> Gender:
    """The section the owner shops in (cached; cleared when the profile is saved)."""
    with Session(get_engine()) as session:
        profile = session.get(BodyProfile, 1)
        return profile.shops_for if profile else Gender.ANY


WOMEN_WORDS = re.compile(
    r"damsk|kobie|\bwomen|\bwoman|\bfemale|ladies|\bwmns\b|dla niej|/dam/", re.I
)
MEN_WORDS = re.compile(
    r"męsk|mesk|(?<!wo)\bmen'?s?\b|(?<!wo)\bman\b|\bmale\b|dla niego|mezczyz|mężczyz", re.I
)
UNISEX_WORDS = re.compile(r"unisex", re.I)


def guess_gender(*texts: str) -> Gender:
    """Read the section from a product's title or URL, e.g. "Sweter damski" or /men/."""
    text = " ".join(texts).replace("-", " ").replace("_", " ")
    if UNISEX_WORDS.search(text):
        return Gender.UNISEX
    if WOMEN_WORDS.search(text):
        return Gender.WOMEN
    if MEN_WORDS.search(text):
        return Gender.MEN
    return Gender.ANY


def _join(*values: str) -> str:
    return " or ".join(v for v in values if v)


def sizes_for(profile: BodyProfile, category: Category) -> str:
    """The owner's size(s) for a kind of piece, as shops label them ("" if unknown)."""
    if category == Category.SHOES:
        eu = _join(profile.size_shoes_eu, profile.size_shoes_eu_alt)
        us = profile.size_shoes_us
        return ", ".join(
            part for part in (f"EU {eu}" if eu else "", f"US {us}" if us else "") if part
        )
    if category == Category.HEADWEAR:
        return profile.size_hat or "one size / adjustable"
    general = _join(profile.size_general, profile.size_general_alt)
    if category == Category.BOTTOM and profile.size_trousers:
        return _join(profile.size_trousers, general)
    return general


def usual_size(profile: BodyProfile, category: Category) -> str:
    """The one size to fill in for a new item ("" where sizes say little, like bags)."""
    if category == Category.SHOES:
        return profile.size_shoes_eu
    if category == Category.HEADWEAR:
        return profile.size_hat
    if category == Category.BOTTOM:
        return profile.size_trousers or profile.size_general
    return profile.size_general if category in (Category.TOP, Category.OUTERWEAR) else ""


def summary(profile: BodyProfile) -> list[str]:
    """Lines describing the owner's body and sizes, for AI prompts."""
    lines = [f"shops in the {profile.shops_for.value}'s section"] if profile.shops_for else []
    lines += [
        f"{label.split(' (')[0].lower()}: {value:g} {'kg' if field == 'weight_kg' else 'cm'}"
        for field, label, _ in MEASUREMENTS
        if (value := getattr(profile, field)) is not None
    ]
    lines += [
        f"{label.lower()}: {value}"
        for field, label, _ in SIZES
        if (value := getattr(profile, field))
    ]
    if profile.fit_notes:
        lines.append(f"fit notes: {profile.fit_notes}")
    if profile.favourite_shops:
        lines.append(f"favourite shops: {profile.favourite_shops}")
    return lines


def load_summary() -> list[str]:
    """``summary`` for code without a session at hand (prompt builders)."""
    with Session(get_engine()) as session:
        profile = session.get(BodyProfile, 1)
        return summary(profile) if profile else []
