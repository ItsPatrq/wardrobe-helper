"""Sizes written in listing titles ("rozm. M", "W32 L32", "size 41") versus the owner's.

Marketplace listings rarely have a size selector: the size is in the text. Reading it
lets an offer be marked as in the owner's size (or not) without opening the page.
"""

import re

from wardrobe.models import BodyProfile, Category

LETTER = r"(?:XXS|XS|S|M|L|XL|XXL|XXXL|2XL|3XL)"
# "rozm. M", "rozmiar: L", "size M", "r. S", "roz. XL", "(M)", "/ M /"
SIZE_WORD = r"\b(?:rozm(?:iar)?|roz|size|gr(?:öße)?|taille|r)\b\.?\s*:?\s*"
LETTER_SIZE = re.compile(rf"(?:{SIZE_WORD}|[(/|]\s*)({LETTER})(?=\s*[)/|,.;]|\s|$)", re.I)
WAIST = re.compile(r"\bW\s?(\d{2})\b", re.I)  # "W32", "W 32 L 34"
WAIST_LENGTH = re.compile(r"\b(\d{2})\s?/\s?(\d{2})\b")  # "32/34"
NUMBER_SIZE = re.compile(r"\b(?:rozm(?:iar)?|roz|size|r|eu)\b\.?\s*:?\s*(\d{2}(?:[.,]5)?)\b", re.I)
FOOTWEAR_CATEGORIES = (Category.SHOES,)
TROUSER_CATEGORIES = (Category.BOTTOM,)


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def listed_sizes(text: str, category: Category) -> dict[str, set]:
    """Sizes the text names: letters, waists (inches) and numeric (EU shoe) sizes."""
    letters = {
        m.upper().replace("2XL", "XXL").replace("3XL", "XXXL") for m in LETTER_SIZE.findall(text)
    }
    waists = {int(w) for w in WAIST.findall(text)}
    if category in TROUSER_CATEGORIES:
        waists |= {int(w) for w, length in WAIST_LENGTH.findall(text) if 26 <= int(w) <= 40}
    numbers = {_number(n) for n in NUMBER_SIZE.findall(text)}
    return {"letters": letters, "waists": waists, "numbers": numbers}


def _profile_waist(profile: BodyProfile) -> int | None:
    found = WAIST.search(profile.size_trousers) or re.search(r"\b(\d{2})\b", profile.size_trousers)
    return int(found.group(1)) if found else None


def fits(text: str, category: Category, profile: BodyProfile) -> bool | None:
    """Whether the sizes named in ``text`` include the owner's; None when it names none
    or the owner's size for that kind of size is not set."""
    sizes = listed_sizes(text, category)
    if category in FOOTWEAR_CATEGORIES:
        mine = {_number(s) for s in (profile.size_shoes_eu, profile.size_shoes_eu_alt) if s}
        named = sizes["numbers"]
        if not mine or not named:
            return None
        return bool(mine & named)
    answers = []
    letters_mine = {s.upper() for s in (profile.size_general, profile.size_general_alt) if s}
    if sizes["letters"] and letters_mine:
        answers.append(bool(letters_mine & sizes["letters"]))
    waist = _profile_waist(profile)
    if sizes["waists"] and waist:
        answers.append(any(abs(w - waist) <= 1 for w in sizes["waists"]))
    if not answers:
        return None
    return any(answers)
