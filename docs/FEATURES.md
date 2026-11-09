# Implemented features

Reference of what the app does today. Pending work and ideas live in
[ROADMAP.md](ROADMAP.md); each has a ready-to-post ticket in [issues/](issues/).

AI features use Claude through `wardrobe/ai.py` and are optional: with
`WARDROBE_AI_PROVIDER=none` every feature falls back to manual or rule-based behaviour.

## Wardrobe catalogue — `/wardrobe`

- Add, edit and delete items: name, category (top, bottom, outerwear, shoes, headwear,
  accessory, bag, other), type, colour, brand, size, material, pattern, formality,
  season, condition, status (owned, listed, sold, gone), tags, notes, purchase price
  and date.
- Photo upload: EXIF rotation, downscaled to 1600 px, 480 px thumbnail for grids.
- Search by name, brand, colour and tags; filter by category and status.
- "Wore it today" wear counter and last-worn date.
- Estimated resale value shown on the item page, plus a "Sell" shortcut.

## Inspirations — `/inspirations`

- Upload photos of looks you like, with source and notes.
- AI breakdown of each photo into pieces: shop-style name, category, colour, material,
  fit, details, likely brand, and search queries in English and the configured
  language. Bounding boxes are used to crop each piece out of the photo.
- The AI also gives the look a title, a summary of why it works and style tags.
- Re-analyse at any time; add, edit or remove pieces by hand (works without AI).
- "Similar in your wardrobe" for each piece: same category, ranked by shared colour
  and garment words.
- "Recreate with my clothes" builds an outfit from the closest owned items.
- CLI bulk import: `wardrobe import-inspirations PATH... [--source] [--analyze]`.

## Shopping and price tracking — `/shopping`

- For each piece, "Where to buy" opens search links for shops in the configured country.
  Built-in shops cover PL, DE, GB and US, and Google Shopping works everywhere.
  Local shops get the query in the local language.
- Shops live in `wardrobe/data/shops.json` and can be extended or replaced with
  `WARDROBE_SHOPS_FILE`.
- AI product search: Claude web search (localised to the country) finds concrete
  products and saves them with price, shop and image.
- Track any product URL. The price is read from schema.org JSON-LD or Open Graph
  meta tags, and handles formats like "1 299,00 zł", "1,299.00" and "1.299".
- Price history with sparkline, lowest and highest price seen, and the shop's regular
  price. A deal is a discount against the regular or highest price.
- "Deals right now" list, "Check all prices now", and the CLI
  `wardrobe refresh-prices` (fetches in parallel and prints drops).
- Fetch errors are stored on the product and shown in the UI.

## Outfits — `/outfits`

- Build outfits by ticking items, with a live head-to-toe flat-lay preview (PNG,
  cached).
- Explainable style check: missing pieces, colour balance (neutrals plus at most one
  accent), formality clash, mixed seasons, pattern overload.
- Rule-based suggestions filtered by formality and season, one per top for variety,
  with outerwear added in autumn/winter.
- AI suggestions for a free-text occasion, built only from owned items and grounded in
  your inspirations and profile.
- Rate outfits 1–5, "wearing it today" (updates the item counters too), copy and edit,
  delete.

## Lookbook — `/lookbook`

- Upload photos of yourself, with date, linked outfit and notes. Picking an outfit tags
  its items and counts a wear.
- Tag or untag worn items (sold items stay tagged), notes and rating.
- AI stylist feedback on the photo: verdict, what works, and what to improve, including
  swaps from your wardrobe.

## Selling — `/selling`

- Estimated resale value of the whole wardrobe.
- Per item: offline heuristic (purchase price × condition share × age decay) or AI
  valuation with comparable listings found by web search (low/high range, suggested
  price, reasoning).
- Listing drafts per marketplace: a plain template offline, or AI-written in the local
  language on request.
- Listing lifecycle: draft, posted (with offer URL), sold or withdrawn. The item status
  follows: listed, sold, or back to owned.
- Guided posting: copy the text, download the photo, and open the marketplace's
  new-listing form (Vinted, OLX, Allegro, Grailed links per country).

## Stylist chat — `/stylist`

- Conversations with an AI stylist whose context includes your profile, the wardrobe
  (by `#id`), admired looks, saved outfits, recent lookbook feedback and current deals.
- `#12` references in replies link to the item.
- History is kept per conversation; the last 40 messages are sent; prompt caching is
  enabled.

## Dashboard — `/`

- Counts of items, outfits, inspirations and lookbook photos.
- Best current deals and items never worn.

## Platform

- Generic repository: personal settings come from `WARDROBE_*` environment variables or
  a git-ignored `.env`, and data lives in a git-ignored `data/`.
- SQLite via SQLModel with foreign keys enforced, plus a forward migration that adds new
  columns to existing databases.
- Optional-AI helper (`run_ai`) gives the same "not configured" and error handling
  everywhere. Missing credentials show a friendly message.
- Claude calls use structured outputs, effort control, server-side refusal fallback and
  a 300 s timeout.
- Tests: 57 pytest tests with a fake AI and a mocked HTTP shop. CI (GitHub Actions)
  runs ruff check, ruff format and pytest.
