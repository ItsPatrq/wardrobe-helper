# Wardrobe Helper

A self-hosted personal wardrobe assistant:

- catalogue clothes, shoes and accessories with photos and tags
- keep a library of inspiration looks and break each one into named, searchable pieces
- find where to buy those pieces in your country and track their prices and sales
- build outfits from what you own, with a visual preview and suggestions
- keep a lookbook of photos of yourself in your outfits
- estimate resale value and draft marketplace listings
- chat with an AI stylist that knows your whole wardrobe

The repository is generic. Everything personal — country, currency, sizes, API keys and
your data — lives in a git-ignored `.env` file and `data/` directory on your machine.

## Quick start

```bash
uv sync
cp .env.example .env   # then edit it
uv run wardrobe serve  # http://127.0.0.1:8000
```

## Configuration

All settings are environment variables prefixed with `WARDROBE_` (see `.env.example`).

| Variable | Meaning |
| --- | --- |
| `WARDROBE_DATA_DIR` | where the SQLite database and uploaded photos live |
| `WARDROBE_COUNTRY` / `WARDROBE_CURRENCY` / `WARDROBE_LANGUAGE` | locale for shops, prices and listings |
| `WARDROBE_OWNER_*` | your name, sizes and style notes for the stylist |
| `WARDROBE_AI_PROVIDER` | `anthropic` to enable AI features, `none` for offline mode |
| `WARDROBE_AI_MODEL` | Claude model id (default `claude-opus-5-5`) |
| `WARDROBE_ANTHROPIC_API_KEY` | Anthropic API key |

## Development

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

See [docs/ROADMAP.md](docs/ROADMAP.md) for planned work.
