"""Country-aware shop directory used to turn a search query into shop links.

Built-in shops live in ``wardrobe/data/shops.json``. Anyone can add or replace shops
with their own JSON file (same format) pointed to by ``WARDROBE_SHOPS_FILE``::

    [{"name": "My Shop", "search_url": "https://shop.example/search?q={query}",
      "countries": ["PL"], "kind": "retail", "local_query": true}]

``countries`` empty means the shop serves everyone; ``local_query`` makes the shop get
the search query in the configured local language instead of English; ``sell_url``
marks a marketplace where the owner can list items for sale.
"""

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from urllib.parse import quote_plus

from wardrobe.config import get_settings

BUILTIN_FILE = Path(__file__).parent / "data" / "shops.json"


@dataclass(frozen=True)
class Shop:
    name: str
    search_url: str  # contains "{query}"
    countries: tuple[str, ...] = ()
    kind: str = "retail"  # retail | marketplace | second-hand | comparison
    local_query: bool = False
    sell_url: str = ""  # where to create a listing, for marketplaces

    def link(self, query: str) -> str:
        return self.search_url.format(query=quote_plus(query))


@dataclass(frozen=True)
class ShopLink:
    shop: Shop
    url: str
    query: str


def load_shops(path: Path) -> tuple[Shop, ...]:
    return tuple(
        Shop(**{**entry, "countries": tuple(entry.get("countries", ()))})
        for entry in json.loads(path.read_text())
    )


@cache
def shops_for(country: str, custom_file: Path | None = None) -> tuple[Shop, ...]:
    """Shops that serve ``country``. Custom shops replace built-ins with the same name."""
    custom = load_shops(custom_file) if custom_file else ()
    custom_names = {s.name for s in custom}
    candidates = [s for s in load_shops(BUILTIN_FILE) if s.name not in custom_names]
    return tuple(
        s for s in (*candidates, *custom) if not s.countries or country.upper() in s.countries
    )


def shop_links(query: str, local_query: str = "") -> list[ShopLink]:
    """Search links in every shop for the configured country."""
    settings = get_settings()
    links = []
    for shop in shops_for(settings.country, settings.shops_file):
        q = (local_query if shop.local_query else "") or query
        links.append(ShopLink(shop, shop.link(q), q))
    return links


def marketplaces() -> list[Shop]:
    """Places to sell second-hand clothes in the configured country."""
    settings = get_settings()
    return [s for s in shops_for(settings.country, settings.shops_file) if s.sell_url]
