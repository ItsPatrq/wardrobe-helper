# Wardrobe Helper

A self-hosted personal wardrobe assistant for people who find clothes hard.

- **Wardrobe** — catalogue clothes, shoes and accessories with photos, tags, sizes,
  condition and purchase price; track how often you wear each piece.
- **Inspirations** — save photos of looks you love. The AI breaks each photo into
  pieces (cap, tee, trousers, shoes…), names them the way shops do, crops them out,
  writes search queries in English and your language, and shows similar items you
  already own.
- **Shopping** — for every piece: search links for shops in your country, AI web search
  for concrete products, and price tracking with history, sale detection and deals.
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

## Quick start

```bash
uv sync
cp .env.example .env      # set country, currency, language, sizes, AI provider
uv run wardrobe serve     # http://127.0.0.1:8000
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
| `WARDROBE_AI_PROVIDER` | `anthropic` to enable AI features, `none` for offline mode |
| `WARDROBE_AI_MODEL` | Claude model id (default `claude-opus-5-5`) |
| `WARDROBE_ANTHROPIC_API_KEY` | Anthropic API key (or set `ANTHROPIC_API_KEY`) |
| `WARDROBE_SHOPS_FILE` | optional JSON file adding or replacing shops (format in `wardrobe/shops.py`) |

Built-in shop and marketplace links cover Poland, Germany, the UK and the US
(`wardrobe/data/shops.json`); Google Shopping works everywhere.

## Command line

```bash
uv run wardrobe serve                                   # web app
uv run wardrobe refresh-prices                          # check tracked prices, print drops
uv run wardrobe import-inspirations ~/Pictures/*.jpg --source instagram --analyze
uv run wardrobe launchd-plist --hour 9 > ~/Library/LaunchAgents/local.wardrobe-helper.refresh-prices.plist
launchctl load ~/Library/LaunchAgents/local.wardrobe-helper.refresh-prices.plist
```

On Linux use cron instead: `0 9 * * * cd /path/to/repo && uv run wardrobe refresh-prices`.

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

See [docs/ROADMAP.md](docs/ROADMAP.md) for the task list.
