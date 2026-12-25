# Wardrobe Helper

A self-hosted personal wardrobe assistant for people who find clothes hard.

- **Wardrobe** — catalogue clothes, shoes and accessories with photos, tags, sizes,
  condition and purchase price; track how often you wear each piece.
- **Shop the look** — paste an Instagram post (all carousel photos), Pinterest pin or shop
  page, or upload a photo. Every outfit is broken down piece by piece and each piece is
  found in local shops: the exact item when identifiable, alternatives, the cheapest
  options and second-hand, with the whole-look cost and price tracking.
- **Inspirations** — the saved looks behind Shop the look. The AI breaks each photo into
  pieces (cap, tee, trousers, shoes…), names them the way shops do, crops them out,
  writes search queries in English and your language, and shows similar items you
  already own.
- **Buy list** — the one offer worth buying for every piece, weighing price, your size,
  a confirmed price and genuine discounts; mark pieces want / bought / skip.
- **Prices** — for every piece: search links for shops in your country, AI web search
  for concrete products, and price tracking with history, filters and real-deal
  detection (EU 30-day lowest price).
- **Outfits** — build outfits from what you own with a head-to-toe flat-lay preview,
  explainable style checks (colour balance, formality, season, patterns), rule-based
  and AI suggestions, and "recreate this inspiration with my clothes".
- **Lookbook** — photos of you wearing outfits, tagged with items, with optional AI
  feedback on fit and proportions.
- **Selling** — resale value estimates (offline heuristic or AI with comparable
  listings) and marketplace listing drafts with a guided posting checklist.
- **Stylist** — chat with an AI stylist that knows your wardrobe, inspirations,
  outfits, lookbook feedback and current deals.

The repository is generic. Everything personal — country, currency, language, sizes,
API keys and your data — lives in a git-ignored `.env` file and `data/` directory.

What changed in each version, with pictures: [CHANGELOG.md](CHANGELOG.md).

## Quick start

```bash
uv sync
cp .env.example .env      # set country, currency, language, sizes, AI provider
uv run wardrobe serve     # http://127.0.0.1:8000
```

To look around first, fill a separate folder with made-up looks, offers and clothes:

```bash
uv run python scripts/demo_data.py demo-data
WARDROBE_DATA_DIR=demo-data uv run wardrobe serve
```

Without an AI provider everything still works manually (adding pieces by hand,
rule-based outfit suggestions, heuristic valuation, plain listing drafts).

## Configuration

All settings are environment variables prefixed with `WARDROBE_` (see `.env.example`).

| Variable | Meaning |
| --- | --- |
| `WARDROBE_DATA_DIR` | where the SQLite database and photos live (default `data/`) |
| `WARDROBE_COUNTRY` / `WARDROBE_CURRENCY` / `WARDROBE_LANGUAGE` | locale for shops, prices, search terms and listings, e.g. `PL` / `PLN` / `pl` |
| `WARDROBE_OWNER_NAME`, `WARDROBE_OWNER_SIZES`, `WARDROBE_OWNER_STYLE_NOTES` | context for the stylist |
| `WARDROBE_AI_PROVIDER` | `claude-code` to run AI features on your Claude subscription via the logged-in Claude Code CLI, `anthropic` for an API key (billed per request), `none` for offline mode |
| `WARDROBE_CLAUDE_CODE_PATH`, `WARDROBE_CLAUDE_CODE_MODEL` | where the `claude` CLI is and which model it uses (default: its own default) |
| `WARDROBE_AI_MODEL` | Claude model id (default `claude-opus-5-5`) |
| `WARDROBE_ANTHROPIC_API_KEY` | Anthropic API key (or set `ANTHROPIC_API_KEY`) |
| `WARDROBE_AUTO_SHOP` | search shops for every piece after a look is broken down (default `true`) |
| `WARDROBE_SHOPS_FILE` | optional JSON file adding or replacing shops (format in `wardrobe/shops.py`) |

Built-in shop and marketplace links cover Poland, Germany, the UK and the US
(`wardrobe/data/shops.json`); Google Shopping works everywhere.

## Command line

```bash
uv run wardrobe serve                                   # web app
uv run wardrobe refresh-prices                          # check tracked prices, print drops
uv run wardrobe import-inspirations ~/Pictures/*.jpg --source instagram --analyze
uv run wardrobe import-url 'https://www.instagram.com/p/SHORTCODE/' --every-photo --analyze
```

To check prices every day, see [docs/schedule-price-checks.md](docs/schedule-price-checks.md).

## Honest limitations

- **Previews** are flat-lay collages of your own item photos. Photorealistic "try-on"
  images need an image-generation model, which is not integrated.
- **Posting offers**: Vinted and OLX have no public posting API, so the app prepares the
  listing (text, price, photo) and opens the marketplace's form; the final click is yours.
- **Prices** are read from product pages' structured data (schema.org / Open Graph).
  Shops that hide prices behind scripts or bot protection will show a check error.
- **Piece detection and product search** are AI best-effort; edit pieces freely.

## Development

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Full feature reference: [docs/FEATURES.md](docs/FEATURES.md). Pending work and ideas, with
ready-to-post GitHub tickets: [docs/ROADMAP.md](docs/ROADMAP.md).

## License

[MIT](LICENSE)
