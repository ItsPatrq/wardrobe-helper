"""Country-aware shop directory used to turn a search query into shop links.

Built-in defaults cover a few countries; anyone can add or replace shops with a JSON
file pointed to by ``WARDROBE_SHOPS_FILE``::

    [{"name": "My Shop", "search_url": "https://shop.example/search?q={query}",
      "countries": ["PL"], "kind": "retail"}]
"""

import json
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from urllib.parse import quote_plus

from wardrobe.config import get_settings


@dataclass(frozen=True)
class Shop:
    name: str
    search_url: str  # contains "{query}"
    countries: tuple[str, ...] = ()  # empty = everywhere
    kind: str = "retail"  # retail | marketplace | second-hand | comparison

    def link(self, query: str) -> str:
        return self.search_url.format(query=quote_plus(query))


@dataclass(frozen=True)
class ShopLink:
    shop: Shop
    url: str
    query: str = field(compare=False)


BUILTIN_SHOPS = (
    # Everywhere
    Shop("Google Shopping", "https://www.google.com/search?tbm=shop&q={query}", (), "comparison"),
    # Poland
    Shop("Zalando", "https://www.zalando.pl/katalog/?q={query}", ("PL",)),
    Shop("Answear", "https://answear.com/pl/k/on?q={query}", ("PL",)),
    Shop("Modivo", "https://modivo.pl/search?q={query}", ("PL",)),
    Shop("Sizeer", "https://sizeer.com/pl/search?query={query}", ("PL",)),
    Shop("Footshop", "https://www.footshop.pl/pl/search?q={query}", ("PL",)),
    Shop("H&M", "https://www2.hm.com/pl_pl/search-results.html?q={query}", ("PL",)),
    Shop("Zara", "https://www.zara.com/pl/pl/search?searchTerm={query}", ("PL",)),
    Shop("Reserved", "https://www.reserved.com/pl/pl/search?q={query}", ("PL",)),
    Shop("Allegro", "https://allegro.pl/listing?string={query}", ("PL",), "marketplace"),
    Shop("Ceneo", "https://www.ceneo.pl/szukaj-{query}", ("PL",), "comparison"),
    Shop("Vinted", "https://www.vinted.pl/catalog?search_text={query}", ("PL",), "second-hand"),
    Shop("OLX", "https://www.olx.pl/oferty/q-{query}/", ("PL",), "second-hand"),
    # Germany
    Shop("Zalando", "https://www.zalando.de/katalog/?q={query}", ("DE",)),
    Shop("Vinted", "https://www.vinted.de/catalog?search_text={query}", ("DE",), "second-hand"),
    # United Kingdom
    Shop("ASOS", "https://www.asos.com/search/?q={query}", ("GB",)),
    Shop("END.", "https://www.endclothing.com/gb/catalogsearch/result/?q={query}", ("GB",)),
    Shop("Vinted", "https://www.vinted.co.uk/catalog?search_text={query}", ("GB",), "second-hand"),
    # United States
    Shop("Nordstrom", "https://www.nordstrom.com/sr?keyword={query}", ("US",)),
    Shop("SSENSE", "https://www.ssense.com/en-us/men?q={query}", ("US",)),
    Shop("Grailed", "https://www.grailed.com/shop?query={query}", ("US",), "second-hand"),
)


def load_custom_shops(path: Path) -> tuple[Shop, ...]:
    entries = json.loads(path.read_text())
    return tuple(
        Shop(e["name"], e["search_url"], tuple(e.get("countries", ())), e.get("kind", "retail"))
        for e in entries
    )


@cache
def shops_for(country: str, custom_file: Path | None = None) -> tuple[Shop, ...]:
    """Shops that serve ``country``. Custom shops replace built-ins with the same name."""
    custom = load_custom_shops(custom_file) if custom_file else ()
    custom_names = {s.name for s in custom}
    candidates = [s for s in BUILTIN_SHOPS if s.name not in custom_names] + list(custom)
    return tuple(s for s in candidates if not s.countries or country.upper() in s.countries)


def shop_links(query: str, local_query: str = "") -> list[ShopLink]:
    """Search links in every shop for the configured country.

    Local shops get the query in the local language when one is available.
    """
    settings = get_settings()
    links = []
    for shop in shops_for(settings.country, settings.shops_file):
        q = (local_query if shop.countries else "") or query
        if q:
            links.append(ShopLink(shop, shop.link(q), q))
    return links
