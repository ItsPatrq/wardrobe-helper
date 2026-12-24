"""Finding concrete products for an inspiration piece: the exact item, alternatives,
the cheapest lookalikes and second-hand listings.

Searches are validated: the AI must sweep every shop configured for the country
(price comparison, deals, marketplaces, retailers) and report which it covered, offers
are compared per item, and every found price is then read from the shop's own page —
pages that do not exist are dropped, prices that cannot be read stay "unconfirmed".
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from wardrobe import jobs
from wardrobe.ai import AI, AIError, Effort, LimitReached, web_search_tool
from wardrobe.config import get_settings
from wardrobe.models import Gender, InspirationPiece, Match, Product
from wardrobe.photo_check import check_offers
from wardrobe.pricing import PriceInfo, record_price, refresh, shop_name
from wardrobe.profile import guess_gender
from wardrobe.shops import Shop, shops_for
from wardrobe.storage import media_file

logger = logging.getLogger(__name__)


class ProductCandidate(BaseModel):
    title: str
    shop: str
    url: str = Field(description="Direct product page URL found in search results")
    match: Match = Field(
        description="exact = the same brand and model; similar = close alternative; "
        "budget = cheapest acceptable lookalike; second-hand = used/marketplace listing"
    )
    why: str = Field(description="One short sentence: what matches and what differs")
    pack_size: int = Field(default=1, ge=1, description="Items in the offer, e.g. 3 for a 3-pack")
    in_my_size: bool | None = Field(
        default=None,
        description="Is the owner's size in stock at this offer? null if the page does not say",
    )
    price: float | None = Field(description="Current price of the whole offer, if shown")
    shipping_cost: float | None = Field(
        default=None,
        description="Delivery cost to the owner's country in the offer's currency; 0 if free; "
        "null if the page does not say",
    )
    regular_price: float | None = Field(description="Pre-sale price if discounted, else null")
    currency: str = Field(description="ISO 4217 code")
    gender: Gender = Field(
        default=Gender.ANY,
        description="Shop section: men, women or unisex; empty if the page does not say",
    )
    image_url: str = ""


class ProductSearch(BaseModel):
    products: list[ProductCandidate]
    search_terms: list[str] = Field(
        default_factory=list,
        description="The search phrases that found matching products, best first, for the "
        "owner's own searching",
    )
    checked_sources: list[str] = Field(
        description="Names of the required sources you actually searched"
    )


@dataclass(frozen=True)
class SearchMode:
    """How hard a product search tries; quick is the cheap default."""

    name: str
    label: str
    effort: Effort
    max_offers: int
    every_source: bool  # quick: price comparison, marketplaces, deals and favourites only
    every_term: bool  # thorough: search with every alternative name, in both languages


# Both modes run as several smaller searches side by side, one per SOURCE_GROUPS entry:
# one search over every source is too slow for the default model, and the cheaper quick
# model stops after a handful of searches when asked to cover everything at once.
QUICK = SearchMode("quick", "Quick search", "medium", 5, every_source=False, every_term=False)
THOROUGH = SearchMode(
    "thorough", "Thorough search", "medium", 6, every_source=True, every_term=True
)
SOURCE_GROUPS = (
    ("price comparison sites, deals and marketplaces", ("comparison", "deals", "marketplace")),
    ("shops", ("retail",)),
    ("second-hand listings, and the exact model on brand sites", ("second-hand",)),
)
MODES = {mode.name: mode for mode in (QUICK, THOROUGH)}
QUICK_MODELS = {"claude-code": "sonnet", "anthropic": "claude-sonnet-5-5"}


def search_mode(name: str | None) -> SearchMode:
    return MODES.get(name or "", MODES.get(get_settings().search_mode, QUICK))


def mode_model(mode: SearchMode) -> str | None:
    """Quick searches run on a cheaper model; thorough ones on the configured default."""
    if mode.every_term:
        return None
    s = get_settings()
    return s.quick_search_model or QUICK_MODELS.get(s.ai_provider)


def required_sources(mode: SearchMode = THOROUGH) -> list[Shop]:
    """Shops a search must cover. Thorough: every shop configured for the owner's
    country. Quick: price comparison, deals and marketplaces (they list most retailers)
    plus the owner's favourite shops."""
    s = get_settings()
    shops = list(shops_for(s.country, s.shops_file))
    if mode.every_source:
        return shops
    favourites = {name.strip().casefold() for name in favourite_shops().split(",")}
    return [shop for shop in shops if shop.kind != "retail" or shop.name.casefold() in favourites]


def favourite_shops() -> str:
    from wardrobe.db import get_engine
    from wardrobe.models import BodyProfile

    with Session(get_engine()) as session:
        profile = session.get(BodyProfile, 1)
        return profile.favourite_shops if profile else ""


def source_lines(mode: SearchMode = THOROUGH, shops: list[Shop] | None = None) -> str:
    lines = []
    for shop in required_sources(mode) if shops is None else shops:
        domain = urlparse(shop.search_url.replace("{query}", "x")).hostname or ""
        if "google." in domain and "site%3A" in shop.search_url:  # site-limited Google search
            domain = shop.search_url.split("site%3A", 1)[1].split("+", 1)[0]
        lines.append(f"- {shop.name} ({domain}, {shop.kind})")
    return "\n".join(lines)


def owner_preferences(piece: InspirationPiece) -> tuple[str, str, Gender]:
    """The owner's size for this kind of piece, favourite shops and shop section."""
    from wardrobe.db import get_engine
    from wardrobe.models import BodyProfile
    from wardrobe.profile import sizes_for

    with Session(get_engine()) as session:
        profile = session.get(BodyProfile, 1)
        if profile is None:
            return "", "", Gender.ANY
        return sizes_for(profile, piece.category), profile.favourite_shops, profile.shops_for


POST_TEXT_LIMIT = 1500


def post_text(piece: InspirationPiece) -> str:
    """The post's caption, notes or video transcript: brands and models are often named."""
    notes = piece.inspiration.post_text if piece.inspiration else ""
    if not notes:
        return ""
    return (
        "From the post (caption, notes or what is said in the video; it may name the "
        f"brand or model):\n<post>{notes[:POST_TEXT_LIMIT]}</post>\n"
    )


def merge_terms(*groups: str | list[str]) -> str:
    """Search terms joined with " | ", without repeats (ignoring case)."""
    seen: dict[str, str] = {}
    for group in groups:
        terms = group.split("|") if isinstance(group, str) else group
        for term in terms:
            if (clean := term.strip()) and clean.casefold() not in seen:
                seen[clean.casefold()] = clean
    return " | ".join(list(seen.values())[:12])


def describe(piece: InspirationPiece) -> str:
    size, favourites, section = owner_preferences(piece)
    return (
        f"Item: {piece.name}\nCategory: {piece.category.value}\nColour: {piece.color}\n"
        f"Material: {piece.material}\nFit: {piece.fit}\nDetails: {piece.details}\n"
        f"Signature (must-have features): {piece.signature or 'none, a plain basic'}\n"
        f"Brand guess: {piece.brand_guess or 'unknown'}\n"
        f"Search ideas: {piece.search_query} / {piece.search_query_local}\n"
        + (f"Also called: {piece.search_terms}\n" if piece.search_terms else "")
        + post_text(piece)
        + (
            f"Owner's size: {size}. Prefer offers that have this size in stock and set "
            "in_my_size accordingly; an offer only left in other sizes can still be listed "
            "with in_my_size=false."
            if size
            else "Owner's size: unknown."
        )
        + (
            f"\nOwner's favourite shops ({favourites}): check them first for alternatives "
            "and lookalikes, and include their closest match when they have one."
            if favourites
            else ""
        )
        + (
            f"\nOwner shops in the {section.value}'s section: return only {section.value}'s "
            "or unisex items, never ones from the other section, and set gender on every "
            "offer."
            if section in (Gender.MEN, Gender.WOMEN)
            else "\nSet gender (men, women or unisex) on every offer when the shop says."
        )
        + (
            "\nThe owner turned these offers down; never return them:\n" + "\n".join(piece.rejected)
            if piece.rejected
            else ""
        )
    )


RULES = (
    "Rules:\n"
    "- Only clothes for adults: never children's, boys', girls' or junior items.\n"
    "- The photo of the piece is the reference. Every offer except the exact item must "
    "have the signature features and look like the photo at a glance; a product that "
    "only shares the category and colour (e.g. a plain tank top for an open-knit one) "
    "is not a match. Return fewer offers, or none of a kind, rather than padding the "
    "list. Say in why how the offer shows each signature feature, and give the product's "
    "photo URL (image_url) whenever the page shows one; offers are checked against it.\n"
    "- Search EVERY source below (and the brand's official store when the brand is "
    "known) before deciding what is cheapest; list the ones you searched in "
    "checked_sources. Price comparison and deal sites often show cheaper shops.\n"
    "- Multipacks: give pack_size and the price of the whole offer; compare offers by "
    "price per item, and include single items when they cost less to buy.\n"
    "- Only return product page URLs that appeared in your search results, with the "
    "price shown there. Never invent URLs or prices. Prices are re-checked on the page.\n"
    "- Search results often list sold-out or old-season items whose pages now redirect "
    "to a category or search page; these are dropped, so prefer items you saw on the "
    "shop's own current listing. Zara: take URLs from zara.com search, not from Google; "
    "a product page URL plus ?ajax=true returns JSON with the product, or 410 when it "
    "is gone."
)


def mode_rules(mode: SearchMode) -> str:
    if not mode.every_term:
        return (
            "- Quick search: run at least 5 web searches for your part, using 2 or more of "
            "the names in 'Also called' (English and the local language). Open the "
            "promising product pages to confirm the signature and the price.\n"
        )
    return (
        "- Thorough search: search with every name in 'Also called' and your own "
        "variants, in English and the local language, on every source. Look for the "
        "exact model too: brand sites, the post's caption, Pinterest and Instagram shop "
        "tags, Google Images results that lead to a shop.\n"
    )


def source_groups(mode: SearchMode) -> list[tuple[str, list[Shop] | None]]:
    """The searches one product search runs as, side by side: one per kind of source
    (quick: the "shops" part only covers the owner's favourite shops, if any)."""
    shops = required_sources(mode)
    groups = [(name, [s for s in shops if s.kind in kinds]) for name, kinds in SOURCE_GROUPS]
    return [(name, group) for name, group in groups if group]


def search_prompts(piece: InspirationPiece, mode: SearchMode, lookalike_ceiling=None) -> list[str]:
    """The prompts of one product search (several for a thorough search)."""
    build = (
        (lambda shops: lookalike_prompt(piece, lookalike_ceiling, mode, shops))
        if lookalike_ceiling is not False
        else (lambda shops: search_prompt(piece, mode, shops))
    )
    prompts = []
    for name, shops in source_groups(mode):
        prompt = build(shops)
        if name:
            prompt += (
                f"\n\nThis is one of several searches run side by side: cover {name}; the "
                "others cover the rest."
            )
        prompts.append(prompt)
    return prompts


def search_prompt(
    piece: InspirationPiece, mode: SearchMode = QUICK, shops: list[Shop] | None = None
) -> str:
    s = get_settings()
    return (
        f"Find where to buy this item online with delivery to country {s.country}, prices "
        f"in {s.currency}. Return up to {mode.max_offers} products covering, only when "
        "they exist:\n"
        "- the exact item, if the brand and model can be identified (match=exact), from "
        "the 2-3 cheapest shops that have it;\n"
        "- 2-3 close alternatives at different price points (match=similar);\n"
        "- the 2 cheapest lookalikes that still have the signature (match=budget);\n"
        "- 1-2 second-hand listings of the item or a lookalike with the signature, e.g. "
        "Vinted, OLX or Allegro Lokalnie (match=second-hand).\n\n"
        f"{describe(piece)}\n\n{RULES}\n{mode_rules(mode)}\n"
        f"Required sources:\n{source_lines(mode, shops)}"
    )


LOOKALIKE_SHARE = 0.5  # lookalikes must cost at most half the best match


def reference_price(piece: InspirationPiece) -> float | None:
    """The cheapest exact or close match: what a lookalike has to be much cheaper than."""
    prices = [
        p.unit_price for p in piece.offers(Match.EXACT, Match.SIMILAR) if p.unit_price is not None
    ]
    return min(prices) if prices else None


def lookalike_prompt(
    piece: InspirationPiece,
    ceiling: float | None,
    mode: SearchMode = QUICK,
    shops: list[Shop] | None = None,
) -> str:
    s = get_settings()
    limit = (
        f"Each must cost at most {ceiling:.2f} {s.currency} per item (half of the "
        "cheapest close match). "
        if ceiling
        else "Find the cheapest options you can. "
    )
    return (
        f"Find up to 8 much cheaper items that look very similar to this one, with "
        f"delivery to {s.country}, prices in {s.currency}. {limit}They must keep what makes "
        "the look: same colour, silhouette, length and the visible details (pockets, "
        "logos aside). Budget chains, marketplaces (Allegro, Amazon), deal sites and "
        "second-hand are all fine. Use match=budget (or second-hand for used items) and "
        "say in why exactly what differs. The signature features are a must.\n\n"
        f"{describe(piece)}\n\n{RULES}\n{mode_rules(mode)}\n"
        f"Required sources:\n{source_lines(mode, shops)}"
    )


def reference_photo(piece: InspirationPiece) -> Path | None:
    """The piece cut out of the look's photo, or the whole photo when it has no crop."""
    path = piece.crop or (piece.inspiration.photo if piece.inspiration else None)
    return media_file(path) if path else None


def search_products(
    prompt: str, ai: AI, photo: Path | None = None, mode: SearchMode = QUICK
) -> ProductSearch:
    """The AI web search alone (no database access), so pieces can run in parallel."""
    if photo is not None:
        prompt = "The first photo shows the piece to find.\n\n" + prompt
    return ai.extract(
        ProductSearch,
        prompt,
        images=[photo] if photo else (),
        tools=[web_search_tool(get_settings().country)],
        effort=mode.effort,
        model=mode_model(mode),
    )


def merge_searches(results: list[ProductSearch]) -> ProductSearch:
    seen: set[str] = set()
    products = []
    for result in results:
        for product in result.products:
            if product.url not in seen:
                seen.add(product.url)
                products.append(product)
    checked = list(dict.fromkeys(name for r in results for name in r.checked_sources))
    terms = list(dict.fromkeys(term for r in results for term in r.search_terms))
    return ProductSearch(products=products, checked_sources=checked, search_terms=terms)


def run_search(prompts: list[str], ai: AI, photo: Path | None, mode: SearchMode) -> ProductSearch:
    """Run a search's prompts (side by side when there are several) and merge the results.

    Some parts may fail; the search only fails when all of them do.
    """
    if len(prompts) == 1:
        return search_products(prompts[0], ai, photo, mode)

    def one(prompt: str) -> ProductSearch | AIError:
        try:
            return search_products(prompt, ai, photo, mode)
        except AIError as exc:
            return exc

    with ThreadPoolExecutor(len(prompts)) as pool:
        results = list(pool.map(jobs.in_context(one), prompts))
    found = [r for r in results if isinstance(r, ProductSearch)]
    if not found:
        raise next(r for r in results if isinstance(r, AIError))
    if limit := next((r for r in results if isinstance(r, LimitReached)), None):
        raise limit  # cut off by the plan's limit: incomplete, so search again later
    return merge_searches(found)


def save_products(
    session: Session, piece: InspirationPiece, result: ProductSearch
) -> list[Product]:
    """Add new candidates as tracked products with their first price point (not committed).

    The AI's price is provisional until ``verify`` reads it from the page.

    A page already offered for this piece is not added twice; one left over from a piece
    removed by re-analysis is moved to this piece. Other pieces (other looks) may offer
    the same page too.
    """
    urls = [candidate.url for candidate in result.products]
    known = {}
    for p in session.exec(select(Product).where(col(Product.url).in_(urls))):
        if p.piece_id in (piece.id, None) and known.get(p.url) is None:
            known[p.url] = p  # this piece's own row wins over an orphan
    added = []
    for candidate in result.products:
        if not candidate.url.startswith("http"):
            continue
        if existing := known.get(candidate.url):
            if existing.piece_id is None:
                existing.piece_id = piece.id
                existing.match, existing.note = candidate.match, candidate.why
                session.add(existing)
            continue
        product = Product(
            url=candidate.url,
            title=candidate.title,
            shop=candidate.shop or shop_name(candidate.url),
            image_url=candidate.image_url,
            currency=candidate.currency,
            piece_id=piece.id,
            match=candidate.match,
            note=candidate.why,
            pack_size=candidate.pack_size,
            in_my_size=candidate.in_my_size,
            shipping_cost=candidate.shipping_cost,
            gender=candidate.gender or guess_gender(candidate.title, candidate.url),
        )
        session.add(product)
        known[candidate.url] = product
        session.flush()  # assign an id for the first price point
        if candidate.price is not None:
            info = PriceInfo(candidate.price, candidate.currency, candidate.regular_price)
            record_price(session, product, info)
        added.append(product)
    piece.sources_checked = ", ".join(result.checked_sources)
    piece.search_terms = merge_terms(piece.search_terms, result.search_terms)
    session.add(piece)
    return added


def verify(session: Session, products: list[Product]) -> None:
    """Read every new product's price from its page; drop pages that do not exist."""
    if products:
        refresh(session, products, drop_missing=True)


def _verify_and_check(
    session: Session,
    piece: InspirationPiece,
    added: list[Product],
    photo: Path | None,
    ai: AI,
    mode: SearchMode,
) -> list[Product]:
    """Commit new offers, read their pages, compare them with the photo; return the kept."""
    session.commit()
    verify(session, added)
    kept = [p for p in added if p in session]
    logger.info("%s: %d found, %d left after the page check", piece.name, len(added), len(kept))
    check_offers(session, piece, kept, photo, ai, mode_model(mode))
    return [p for p in kept if p in session and not p.photo_rejection]


def find_products(
    session: Session, piece: InspirationPiece, ai: AI, mode: SearchMode = QUICK
) -> list[Product]:
    """Search the web for the piece and save new candidates as tracked products.

    A piece shared with another look is searched once, through the shared piece. Found
    prices are read from the shop pages, then the offers are compared with the photo.
    """
    piece = piece.base
    photo = reference_photo(piece)
    result = run_search(search_prompts(piece, mode, lookalike_ceiling=False), ai, photo, mode)
    added = save_products(session, piece, result)
    piece.searched_with = mode.name
    return _verify_and_check(session, piece, added, photo, ai, mode)


def find_lookalikes(
    session: Session, piece: InspirationPiece, ai: AI, mode: SearchMode = QUICK
) -> list[Product]:
    """Search for much cheaper items that look very similar to the piece."""
    piece = piece.base
    photo = reference_photo(piece)
    reference = reference_price(piece)
    ceiling = round(reference * LOOKALIKE_SHARE, 2) if reference else None
    result = run_search(search_prompts(piece, mode, ceiling), ai, photo, mode)
    for candidate in result.products:
        if candidate.match != Match.SECOND_HAND:
            candidate.match = Match.BUDGET
    checked_before = piece.sources_checked
    added = save_products(session, piece, result)
    piece.sources_checked = checked_before or piece.sources_checked
    return _verify_and_check(session, piece, added, photo, ai, mode)
