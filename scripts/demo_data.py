"""Fill an empty data folder with made-up looks, offers and clothes: for screenshots and for
trying the app. Every picture is drawn here (clothes on a tailor's dummy) and every shop is
invented, so nothing shows a real person, account or offer.

    uv run python scripts/demo_data.py demo-data
    WARDROBE_DATA_DIR=demo-data uv run wardrobe serve

``--photos folder`` also writes 14 drawn photos of clothes, to try "Add many photos" with.
"""

import argparse
import os
import random
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

WIDE, HIGH = 900, 1350  # a look photo; garments are drawn in these units
INK = {
    "white": "#f1efea", "black": "#26262a", "navy": "#27344f", "grey": "#9a9da2",
    "olive": "#5d6442", "cream": "#e6dcc4", "brown": "#6d4a32", "tan": "#b98d5f",
    "red": "#b4423a", "sky": "#9dbbd6", "blue": "#4b6d98", "washed black": "#46474d",
    "light blue": "#8fadc9", "burgundy": "#6b2b38", "green": "#3f6b57", "silver": "#c3c6ca",
    "rust": "#b0613a", "sand": "#cdb894",
}  # fmt: skip


def shade(color: str, by: float) -> tuple[int, int, int]:
    """Lighter (above 0) or darker (below 0)."""
    code = INK.get(color, color).lstrip("#")
    rgb = [int(code[i : i + 2], 16) for i in (0, 2, 4)]
    return tuple(round(c + (255 - c) * by if by > 0 else c * max(0, 1 + by)) for c in rgb)


class Pen:
    """Draws in look units onto any canvas: the same garment on the dummy or on its own."""

    def __init__(self, image: Image.Image, scale: float, left: float = 0, top: float = 0):
        self.draw, self.scale, self.left, self.top = ImageDraw.Draw(image), scale, left, top

    def at(self, points):
        return [((x - self.left) * self.scale, (y - self.top) * self.scale) for x, y in points]

    def px(self, width):
        return max(1, round(width * self.scale))

    def shape(self, points, color, by=0.0, edge=True):
        """A closed outline through the points, with its corners rounded a little."""

        def between(a, b, share):
            return tuple(p + (q - p) * share for p, q in zip(a, b, strict=True))

        smooth = []
        for i, corner in enumerate(points):
            start = between(corner, points[i - 1], 0.12)
            end = between(corner, points[(i + 1) % len(points)], 0.12)
            for t in (0, 0.25, 0.5, 0.75, 1):
                smooth.append(between(between(start, corner, t), between(corner, end, t), t))
        dots = self.at(smooth)
        self.draw.polygon(dots, fill=shade(color, by))
        if edge:
            self.draw.line([*dots, dots[0]], fill=shade(color, by - 0.22), width=self.px(2.5))

    def line(self, points, color, by=-0.18, width=3):
        self.draw.line(self.at(points), fill=shade(color, by), width=self.px(width), joint="curve")

    def oval(self, x, y, rx, ry, color, by=0.0, edge=2):
        box = [c for p in self.at([(x - rx, y - ry), (x + rx, y + ry)]) for c in p]
        self.draw.ellipse(
            box, fill=shade(color, by), outline=shade(color, by - 0.25), width=self.px(edge)
        )


def both(points):
    """The points and their mirror image."""
    return points, [(WIDE - x, y) for x, y in points]


def dummy(pen):
    wood = "#d8c3a5"
    for arm in both([(318, 345), (352, 380), (318, 560), (292, 742), (262, 738), (276, 540)]):
        pen.shape(arm, wood)
    for hand in both([(258, 735), (298, 738), (294, 800), (268, 812), (254, 780)]):
        pen.shape(hand, wood, -0.06)
    for leg in both([(352, 690), (446, 690), (432, 950), (418, 1230), (368, 1230), (350, 950)]):
        pen.shape(leg, wood)
    pen.shape(
        [(425, 250), (475, 250), (482, 305), (582, 335), (556, 520), (552, 640), (566, 730),
         (334, 730), (348, 640), (344, 520), (318, 335), (418, 305)], wood)  # fmt: skip
    pen.oval(450, 188, 58, 76, wood, 0.08)
    pen.line([(450, 115), (450, 262)], wood, -0.1, 2)


def trousers(pen, color, wide=0, denim=False, short=False):
    end = 930 if short else 1222
    leg = [(346, 655), (451, 655), (452, 760), (440, 950), (432 + wide / 3, end),
           (358 - wide, end), (340 - wide / 2, 950), (332, 760)]  # fmt: skip
    for side, half in enumerate(both(leg)):
        pen.shape(half, color, -0.05 * side)
    if denim:
        for fade in both([(372, 800), (410, 800), (404, 960), (372, 960)]):
            pen.shape(fade, color, 0.13, edge=False)
        for pocket in both([(352, 676), (368, 716), (412, 722)]):
            pen.line(pocket, color, 0.35, 2)
    else:
        for crease in both([(396, 700), (392, 900), (394, end - 8)]):
            pen.line(crease, color, -0.12, 2)
    pen.line([(346, 676), (554, 676)], color, -0.2, 2)
    pen.line([(450, 676), (450, 760)], color, -0.25, 2)


def top(pen, color, sleeves="short", collar=False, stripes="", pocket=False, hood=False):
    hem = 700 if collar or hood else 688
    if hood:
        pen.shape([(388, 262), (512, 262), (560, 340), (450, 372), (340, 340)], color, -0.14)
    reach = {
        "short": [(322, 330), (366, 400), (332, 530), (262, 508)],
        "long": [(322, 330), (366, 400), (330, 560), (306, 736), (250, 730), (262, 530)],
    }[sleeves]
    for sleeve in both(reach):
        pen.shape(sleeve, color, -0.08)
    body = [(404, 296), (450, 330), (496, 296), (584, 330), (566, 520), (566, hem),
            (334, hem), (334, 520), (316, 330)]  # fmt: skip
    pen.shape(body, color)
    if stripes:
        for y in range(372, hem - 12, 34):
            pen.line([(340, y), (560, y)], stripes, 0, 9)
    for fold in both([(352, 560), (366, 610), (358, 662)]):
        pen.line(fold, color, -0.12, 3)
    if collar:
        pen.line([(450, 336), (450, hem - 6)], color, -0.2, 3)
        for y in range(372, hem - 20, 62):
            pen.oval(458, y, 4, 4, color, 0.5)
        for half in both([(402, 288), (450, 334), (424, 372), (384, 318)]):
            pen.shape(half, color, 0.1)
    else:
        pen.line([(408, 300), (430, 330), (450, 338), (470, 330), (492, 300)], color, -0.2, 5)
    if hood:
        pen.shape([(386, 590), (514, 590), (536, 676), (364, 676)], color, -0.08)
        for cord in both([(428, 340), (424, 430)]):
            pen.line(cord, color, 0.55, 4)
        pen.line([(450, 340), (450, hem - 6)], color, -0.28, 5)
    if pocket:
        pen.shape([(478, 420), (532, 420), (530, 486), (480, 486)], color, -0.07)


def jacket(pen, color, hem=716):
    for sleeve in both([(312, 322), (362, 392), (338, 560), (312, 742), (238, 736), (250, 520)]):
        pen.shape(sleeve, color, -0.1)
    front = [(398, 286), (420, 330), (404, 520), (398, hem), (314, hem), (318, 520), (304, 326)]
    for half in both(front):
        pen.shape(half, color)
    for lapel in both([(400, 282), (424, 330), (412, 440), (372, 366), (380, 310)]):
        pen.shape(lapel, color, 0.12)
    for flap in both([(330, hem - 130), (388, hem - 130), (388, hem - 104), (330, hem - 104)]):
        pen.shape(flap, color, -0.12)


def coat(pen, color):
    jacket(pen, color, hem=860)


def shoes(pen, color, boots=False):
    ankle = 1168 if boots else 1205
    upper = [(362, ankle), (430, ankle), (434, 1262), (420, 1290), (330, 1290), (322, 1262),
             (358, 1236)]  # fmt: skip
    for shoe in both(upper):
        pen.shape(shoe, color)
    for sole in both([(320, 1278), (438, 1278), (438, 1300), (320, 1300)]):
        pen.shape(sole, "#3b2a20" if boots else "#fbfaf6")
    if not boots:
        for lace in both([(372, 1226), (404, 1232), (366, 1240), (398, 1248)]):
            pen.line(lace, color, 0.6 if color == "black" else -0.3, 3)


def belt(pen, color):
    pen.shape([(342, 652), (558, 652), (558, 682), (342, 682)], color)
    pen.shape([(430, 646), (472, 646), (472, 688), (430, 688)], "silver")
    pen.shape([(440, 656), (462, 656), (462, 678), (440, 678)], color, -0.2)


def watch(pen, color):
    pen.shape([(606, 712), (642, 712), (644, 756), (608, 756)], color)
    pen.oval(625, 734, 22, 22, "silver", 0, 3)
    pen.oval(625, 734, 15, 15, color, -0.3)


def cap(pen, color):
    pen.shape([(388, 168), (400, 108), (450, 88), (500, 108), (512, 168)], color)
    pen.shape([(392, 160), (530, 160), (566, 186), (500, 184), (392, 178)], color, -0.18)


def sunglasses(pen, color):
    for lens in both([(396, 178), (440, 178), (438, 208), (404, 210)]):
        pen.shape(lens, color, -0.2)
    pen.line([(436, 184), (464, 184)], color, -0.2, 5)


def bag(pen, color):
    pen.line([(330, 330), (450, 520), (585, 690)], color, -0.15, 12)
    pen.shape([(540, 660), (690, 660), (704, 812), (530, 812)], color)
    pen.shape([(540, 660), (690, 660), (680, 730), (552, 730)], color, -0.14)


# How it is drawn and where that is in the photo (left, top, right, bottom), inner layers first.
KINDS = {
    "trousers": (trousers, (300, 648, 600, 1228)),
    "shoes": (shoes, (310, 1160, 590, 1304)),
    "tee": (top, (238, 284, 662, 706)),
    "top": (top, (238, 256, 662, 746)),
    "belt": (belt, (336, 640, 564, 694)),
    "jacket": (jacket, (232, 278, 668, 750)),
    "coat": (coat, (232, 278, 668, 866)),
    "bag": (bag, (320, 320, 710, 818)),
    "watch": (watch, (596, 700, 654, 768)),
    "cap": (cap, (380, 82, 572, 194)),
    "sunglasses": (sunglasses, (388, 170, 512, 216)),
}


def look_photo(clothes, wall: str, floor: str) -> Image.Image:
    image = Image.new("RGB", (WIDE * 2, HIGH * 2), shade(wall, 0))
    pen = Pen(image, 2)
    pen.shape([(-40, 1130), (940, 1130), (940, 1400), (-40, 1400)], floor, edge=False)
    pen.line([(0, 1130), (900, 1130)], wall, 0.35, 12)
    pen.shape([(90, 70), (330, 70), (330, 560), (90, 560)], wall, 0.12)
    pen.shape([(110, 90), (310, 90), (310, 540), (110, 540)], wall, 0.3, edge=False)
    for x, y in ((690, 700), (742, 640), (800, 650), (862, 720)):
        pen.shape([(765, 965), (785, 965), (x + 22, y + 60), (x, y)], "green")
    pen.shape([(700, 960), (850, 960), (838, 1190), (712, 1190)], "rust", -0.05)
    shadow = Image.new("L", image.size)
    ImageDraw.Draw(shadow).ellipse((480, 2540, 1320, 2650), fill=110)
    image.paste(shade(floor, -0.45), mask=shadow.filter(ImageFilter.GaussianBlur(22)))
    dummy(pen)
    for kind, (draw, _) in KINDS.items():
        for piece in clothes:
            if piece["draw"] == kind:
                draw(pen, piece["ink"], **piece["how"])
    return image.resize((WIDE, HIGH), Image.LANCZOS)


def flat_photo(piece, ground="#f7f6f3", side=700) -> Image.Image:
    """The garment on its own, like a shop's photo."""
    image, ink = Image.new("RGB", (side * 2, side * 2), shade(ground, 0)), piece["ink"]
    draw, (left, upper, right, lower) = KINDS[piece["draw"]]
    size = max(right - left, lower - upper) * 1.16
    pen = Pen(image, side / 350)
    if piece["draw"] == "belt":  # rolled up: a strip is hard to see
        pen.oval(350, 370, 230, 150, ink, 0, 5)
        pen.oval(350, 350, 196, 112, ink, -0.35, 4)
        pen.oval(350, 366, 186, 104, ground)
        pen.shape([(480, 400), (600, 330), (636, 400), (520, 474)], "silver")
        pen.shape([(506, 406), (590, 356), (610, 398), (530, 446)], ink, -0.1)
    elif piece["draw"] == "watch":
        pen.shape([(290, 60), (410, 60), (424, 640), (276, 640)], ink)
        pen.oval(350, 350, 140, 140, "silver", 0, 8)
        pen.oval(350, 350, 112, 112, ink, -0.3)
        pen.line([(350, 268), (350, 350), (408, 384)], "white", 0, 9)
    else:
        pen = Pen(image, side * 2 / size, (left + right - size) / 2, (upper + lower - size) / 2)
        draw(pen, ink, **piece["how"])
    return image.resize((side, side), Image.LANCZOS)


def piece(name, category, color, draw, price, ink="", **how) -> dict:
    return {"name": name, "category": category, "color": color, "draw": draw, "price": price,
            "ink": ink or color, "how": how}  # fmt: skip


def jeans(name, color, price, wide=0) -> dict:
    return piece(name, "bottom", color, "trousers", price, wide=wide, denim=True)


def looks() -> tuple[list, list]:
    """Eight photos of one post, and single looks: title, wall, floor and the pieces."""
    white_tee = piece("White crew-neck cotton T-shirt", "top", "white", "tee", 19)
    brown_belt = piece("Brown leather belt with silver buckle", "accessory", "brown", "belt", 35)
    black_belt = piece("Slim black leather belt", "accessory", "black", "belt", 29)
    steel_watch = piece("Black round watch with steel case", "accessory", "black", "watch", 79)
    trainers = piece("White leather low-top sneakers", "shoes", "white", "shoes", 85)
    boots = piece("Brown leather ankle boots", "shoes", "brown", "shoes", 139, boots=True)
    post = [
        ("Olive shirt and mid-blue jeans", "#a9b7ae", "sand", [
            piece("Olive short-sleeve button-up shirt", "top", "olive", "tee", 45, collar=True),
            brown_belt, jeans("Straight-leg jeans, mid-blue wash", "blue", 69, 8), boots,
            steel_watch]),
        ("Navy stripes and cream chinos", "#c4b7a6", "tan", [
            piece("Navy striped long-sleeve top", "top", "cream", "top", 39, sleeves="long",
                  stripes="navy"),
            piece("Cream straight-leg chinos", "bottom", "cream", "trousers", 55, wide=6),
            black_belt, trainers, piece("Navy cotton cap", "headwear", "navy", "cap", 25)]),
        ("Grey zip hoodie and washed black denim", "#8f9aa8", "grey", [
            piece("Grey zip hoodie", "top", "grey", "top", 59, sleeves="long", hood=True),
            jeans("Baggy washed black jeans", "washed black", 75, 34), trainers,
            piece("Black cotton cap", "headwear", "black", "cap", 22),
            piece("Olive canvas shoulder bag", "bag", "olive", "bag", 65)]),
        ("Tan work jacket", "#b9c3c9", "sand", [
            piece("Tan canvas work jacket", "outerwear", "tan", "jacket", 119), white_tee,
            jeans("Straight-leg jeans, dark indigo", "navy", 79, 6), brown_belt, boots]),
        ("Rust overshirt and black jeans", "#cbbfae", "brown", [
            piece("Rust long-sleeve overshirt", "top", "rust", "top", 69, sleeves="long",
                  collar=True, pocket=True),
            jeans("Slim black jeans", "black", 59), black_belt,
            piece("Black leather ankle boots", "shoes", "black", "shoes", 149, boots=True),
            piece("Black square sunglasses", "accessory", "black", "sunglasses", 39)]),
        ("All sky blue", "#d9cfc0", "sand", [
            piece("Sky blue linen shirt", "top", "sky", "top", 49, sleeves="long", collar=True),
            jeans("Wide-leg jeans, light blue wash", "light blue", 72, 30),
            piece("Tan leather belt with brass buckle", "accessory", "tan", "belt", 32), trainers,
            steel_watch]),
        ("Burgundy knit", "#a7afa2", "brown", [
            piece("Burgundy crew-neck sweater", "top", "burgundy", "top", 65, sleeves="long"),
            piece("Grey pleated trousers", "bottom", "grey", "trousers", 69, wide=16),
            black_belt, boots, piece("Tan leather sling bag", "bag", "tan", "bag", 89)]),
        ("Black coat over white", "#bcc2c7", "grey", [
            piece("Long black wool coat", "outerwear", "black", "coat", 189), white_tee,
            jeans("Straight-leg jeans, light grey", "silver", 65, 10),
            piece("Dark brown leather belt, square buckle", "accessory", "brown", "belt", 38),
            boots]),
    ]  # fmt: skip
    single = [
        ("Green bomber and baggy denim", "#c9bda8", "tan", [
            piece("Green bomber jacket", "outerwear", "green", "jacket", 99),
            piece("Boxy white T-shirt", "top", "white", "tee", 24),
            jeans("Baggy jeans, mid-blue vintage wash", "blue", 82, 38),
            piece("Grey suede sneakers", "shoes", "grey", "shoes", 78),
            piece("Silver round watch", "accessory", "silver", "watch", 95)]),
        ("Red cap weekend", "#b2bcc6", "sand", [
            piece("Red cotton cap", "headwear", "red", "cap", 24),
            piece("Heavyweight cream T-shirt", "top", "cream", "tee", 29),
            jeans("Relaxed jeans, washed black", "washed black", 68, 20), black_belt,
            piece("Black canvas sneakers", "shoes", "black", "shoes", 59)]),
        ("Sand linen for summer", "#9fb4bd", "cream", [
            piece("White linen shirt", "top", "white", "tee", 45, collar=True),
            piece("Sand linen shorts", "bottom", "sand", "trousers", 39, wide=14, short=True),
            piece("Woven tan belt", "accessory", "tan", "belt", 27),
            piece("Brown suede shoes", "shoes", "brown", "shoes", 95),
            piece("Tortoise sunglasses", "accessory", "brown", "sunglasses", 45)]),
    ]  # fmt: skip
    return post, single


def own_clothes() -> list[dict]:
    return [
        piece("White cotton T-shirt", "top", "white", "tee", 15),
        piece("Navy linen shirt", "top", "navy", "top", 49, sleeves="long", collar=True),
        piece("Grey sweatshirt", "top", "grey", "top", 45, sleeves="long"),
        piece("Olive overshirt", "outerwear", "olive", "jacket", 79),
        jeans("Dark blue straight jeans", "navy", 69, 8),
        piece("Cream chinos", "bottom", "cream", "trousers", 55, wide=6),
        jeans("Black slim jeans", "black", 59),
        piece("White leather sneakers", "shoes", "white", "shoes", 85),
        piece("Brown leather boots", "shoes", "brown", "shoes", 139, boots=True),
        piece("Dark brown leather belt", "accessory", "brown", "belt", 30),
    ]


NEW_SHOPS = ["Bluebird", "Nordhaven", "Threadwell", "Loom & Co", "Kestrel", "Plainsmith"]
SECOND_HAND_SHOPS = ["Second Rack", "Corner Thrift"]
NOTHING_FOUND = "Green bomber jacket"
WANTED = ("Baggy washed black jeans", "Olive canvas shoulder bag", "Navy cotton cap",
          "Tan canvas work jacket", "Black canvas sneakers")  # fmt: skip
SKIPPED = ("Red cotton cap", "Tortoise sunglasses")


def slug(text: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


def offers(row_id: int, spec: dict, days: int, news: bool, dice: random.Random) -> list:
    """Three to five offers: the second one second-hand, the first two new when it is news."""
    from wardrobe.models import Match, PricePoint, Product
    from wardrobe.storage import store_image

    found, now = [], datetime.now(UTC)
    for n in range(dice.choice([3, 4, 5])):
        used, fresh = n == 1, news and n < 2
        shop = dice.choice(SECOND_HAND_SHOPS) if used else NEW_SHOPS[(row_id + n) % 6]
        price = round(spec["price"] * (dice.uniform(0.5, 1.1) if used else dice.uniform(0.7, 1.5)))
        price -= 0.01
        was = round(price * 1.3) if n == 0 and row_id % 3 == 0 else None
        ink = spec["ink"] if n < 3 else dice.choice([spec["ink"], "grey", "navy"])
        history = [
            PricePoint(
                price=round(price * factor, 2), currency="USD", verified=True,
                checked_at=now - timedelta(days=ago),
            )
            for ago, factor in ((21, 1.2 if was else 1.0), (days, 1.0))
        ]  # fmt: skip
        found.append(
            Product(
                url=f"https://{slug(shop)}.example/{slug(spec['name'])}-{row_id}-{n}",
                title=f"{spec['name']}, {shop}",
                shop=shop,
                currency="USD",
                price=price,
                regular_price=was,
                lowest_price=price,
                highest_price=was or price,
                piece_id=row_id,
                match=Match.SECOND_HAND if used else Match.SIMILAR,
                photo=store_image(flat_photo({**spec, "ink": ink}), "offers"),
                in_my_size=None if n == 2 else True,
                shipping_cost=None if used else 4.99,
                verified=n != 3,
                last_checked=now - timedelta(days=0 if fresh else days),
                created_at=now - timedelta(days=0 if fresh else days),
                history=history,
            )  # fmt: skip
        )
    return found


def finished_search(row, news: bool, n: int):
    """The record of the search that found the offers: result, time and usage."""
    from wardrobe.buying import best_offer
    from wardrobe.models import JobRecord

    best, others = best_offer(row), [p for p in row.offers() if p.buyable]
    begun = time.time() - (400 + 300 * n if news else 86400 * 9 + 400 * n)
    old = others[-1] if n % 4 == 1 and others[-1].id != best.id else None
    if news:
        for offer in row.products:
            if datetime.now(UTC) - offer.created_at.replace(tzinfo=UTC) < timedelta(days=1):
                offer.created_at = datetime.fromtimestamp(begun + 5, UTC)
    return JobRecord(
        kind="search (thorough)", title=row.name, piece_id=row.id,
        href=f"/inspirations/{row.inspiration_id}#piece-{row.id}",
        inspiration_id=row.inspiration_id, stage="done", started=begun,
        finished=begun + 180 + 20 * (n % 7), used_five_hour=8 + n % 6,
        best_before=old.id if old else None, price_before=old.local_total if old else None,
        best_after=best.id, price_after=best.local_total, shop_after=best.shop,
        new_offers=2 if news else 0,
    )  # fmt: skip


def fill(folder: Path) -> None:
    if (folder / "wardrobe.sqlite3").exists():
        raise SystemExit(f"{folder} already holds data. Choose a new folder.")
    os.environ.update(WARDROBE_DATA_DIR=str(folder), WARDROBE_CURRENCY="USD")

    from sqlmodel import Session

    from wardrobe.db import get_engine, init_db
    from wardrobe.models import BodyProfile, Decision, Inspiration, InspirationPiece, Item
    from wardrobe.storage import store_image

    init_db()
    dice, now = random.Random(7), datetime.now(UTC)
    post, single = looks()
    with Session(get_engine()) as session:
        session.add(BodyProfile(size_general="M", size_trousers="W32 L32", size_shoes_eu="43"))
        first: dict[str, InspirationPiece] = {}  # by name: the same piece in two looks is one
        news = set()
        for number, (title, wall, floor, clothes) in enumerate([*single, *reversed(post)]):
            in_post = number >= len(single)
            photo = look_photo(clothes, wall, floor)
            look = Inspiration(
                photo=store_image(photo.copy(), "inspirations"),
                title=title,
                source=f"https://example.com/p/{'eight-looks' if in_post else slug(title)}",
                summary="A drawn example look.",
                style_tags="casual, everyday",
                created_at=now - timedelta(days=12) + timedelta(minutes=number),
            )
            session.add(look)
            session.flush()
            for spec in clothes:
                left, upper, right, lower = place = KINDS[spec["draw"]][1]
                twin = first.get(spec["name"])
                row = InspirationPiece(
                    inspiration_id=look.id, name=spec["name"], category=spec["category"],
                    color=spec["color"], search_query=spec["name"],
                    crop=store_image(photo.crop(place), "pieces"),
                    box_left=left / WIDE, box_top=upper / HIGH, box_right=right / WIDE,
                    box_bottom=lower / HIGH, same_as_id=twin.id if twin else None,
                    sources_checked=", ".join(NEW_SHOPS[:4]),
                    searched_with="quick" if number == 0 else "thorough",
                )  # fmt: skip
                if spec["name"] in WANTED:
                    row.decision = Decision.WANT
                elif spec["name"] in SKIPPED:
                    row.decision = Decision.SKIP
                session.add(row)
                session.flush()
                if twin:
                    continue
                first[spec["name"]] = row
                if in_post and len(first) % 6 == 2:
                    news.add(row.id)
                if spec["name"] != NOTHING_FOUND:
                    days = 1 if number < 6 else 9
                    session.add_all(offers(row.id, spec, days, row.id in news, dice))
        session.commit()
        for n, row in enumerate(first.values()):
            session.refresh(row)
            if row.searched_with == "thorough":
                session.add(finished_search(row, row.id in news, n))
        for n, spec in enumerate(own_clothes()):
            session.add(
                Item(
                    name=spec["name"],
                    category=spec["category"],
                    color=spec["color"],
                    size={"shoes": "43", "bottom": "W32 L32"}.get(spec["category"], "M"),
                    photo=store_image(flat_photo(spec, "#e9e4da"), "items"),
                    purchase_price=spec["price"],
                    times_worn=n * 3 % 11,
                    purchase_date=date.today() - timedelta(days=40 * n + 30),
                )  # fmt: skip
            )
        session.commit()
        print(f"{len(post) + len(single)} looks with {len(first)} pieces in {folder}")


def clothes_photos(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    kinds = [
        piece("", "top", "navy", "top", 0, sleeves="long", collar=True),
        jeans("", "light blue", 0, 8),
        piece("", "shoes", "silver", "shoes", 0),
        piece("", "top", "grey", "top", 0, sleeves="long"),
    ]
    grounds = ["#e9e4da", "#dfe5e8", "#efe6e0", "#e3e6da"]
    for n in range(14):
        photo = flat_photo(kinds[n % 4], grounds[n // 4])
        photo.save(folder / f"clothes-{n + 1:02}.jpg", quality=90)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="new data folder")
    parser.add_argument("--photos", type=Path, help="also write 14 photos of clothes here")
    args = parser.parse_args()
    fill(args.folder.resolve())
    if args.photos:
        clothes_photos(args.photos)


if __name__ == "__main__":
    main()
