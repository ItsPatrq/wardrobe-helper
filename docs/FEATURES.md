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

## Shop the look — `/inspirations`

The core flow. Paste an Instagram post (every photo of a carousel), a Pinterest pin, a
shop page or upload a photo, and the app:

1. breaks each photo down into every piece (name, colour, material, fit, details,
   likely brand, search queries in English and the local language) and crops it out;
2. searches the web for every piece in parallel, localised to `WARDROBE_COUNTRY`: the
   exact item when the brand/model is identified, close alternatives, the cheapest
   lookalikes and second-hand listings (Vinted, OLX, Allegro Lokalnie), each with a
   one-line reason;
3. saves every product with its price as a tracked product, so price history and deal
   detection start immediately (`wardrobe refresh-prices` adds a point per run).

Searches are validated. The AI must sweep every shop configured for the country —
price comparison (Ceneo, Google Shopping), deals (Pepper), marketplaces (Allegro,
Amazon, Vinted, OLX) and retailers (Zalando, Street-Zone, Answear…) — and report which
it covered; the look shows "Searched N of M shops" and names the ones missed.
Multipacks carry a pack size and show the price per item. Prices in other currencies are
converted with round, approximate rates (EUR 4.3, USD 4.0, GBP 5.0 zł…, override with
`WARDROBE_FX_RATES`) and shown as "≈ 390 zł". Each offer shows its delivery cost: known
costs are added to the price used for "cheapest" and totals ("+ 21.99 zł delivery",
"free delivery"), unknown ones show "+ shipment" and totals say so. Every found price is then
read from the shop's own page: confirmed prices are marked, pages that do not exist
are dropped, and shops that block automated checks are marked "price not confirmed".
"Find much cheaper lookalikes" searches for items that look very similar at no more
than half the price of the best match. When tracking a link from a shop that blocks
checks, the title and price can be entered by hand. `wardrobe check-shops` verifies
that every shop's search link really searches.

Matches are judged against the photo. The breakdown names each piece's signature, the
visible features any match must have ("open crochet knit", "cargo pockets low on the
thigh"); the search gets the piece's photo and must not pad the list with items that
only share the category and colour. After the price check, the product photos are
compared with the piece's photo, and offers that do not look alike or lack the
signature are removed (the exact item only has to look alike). The ✕ on an offer
("not like the photo") removes it and keeps it out of later searches.

The same piece is searched once. When a new photo contains an item already in another
look (same kind, colour, material, fit, signature and brand: typically a plain basic),
the piece is marked "shared" and shows that look's offers instead of being searched
again. `wardrobe link-shared-pieces` does the same for looks analysed earlier.

Look status: "not analysed", "waiting", "identifying pieces", "searching shops", then
"offers found", "no offers", "N not searched" or "search failed". None of them means
anything was bought.

Two search modes. **Quick** (the default, also for automatic runs) searches price
comparison sites, deals, marketplaces (Allegro, Amazon PL/DE/UK) and your favourite
shops on a cheaper model (Sonnet), as two or three small searches side by side (price
comparison and marketplaces, second-hand, favourite shops), each with at least five
searches over several of the piece's names: one search asked to cover everything
stopped after a handful. Each call's tool use (web searches, pages read) is logged. **Thorough** searches every shop, with
every name the piece goes by in both languages, and looks for the exact model (brand
sites, the caption, Pinterest and Instagram shop tags). Every search button offers
both. Each piece keeps "also called" names (trade words such as crochet, pointelle,
mesh), and the search gets the post's caption and, for reels, a transcript of what is
said (optional, local: `uv sync --extra transcribe` plus ffmpeg; Instagram comments
are not readable without logging in). Offers the photo check turns down stay listed
with the reason under "Turned down by the photo check" and can be restored. "Find it
yourself" lists the names with search links to every shop, Google Images and Pinterest,
and the photo to upload to Google Lens.

Searches run in the background and can be cancelled: the look and the piece show a
bar with a Cancel button, and `/searches` lists everything running and finished. The
header shows how much of the Claude plan's 5-hour and weekly limits is used (reported by
Claude Code), and each look shows the share its searches took. Each call's
API-equivalent cost and limit readings are logged to `data/ai-usage.jsonl`.

It runs in the background; the page shows progress and refreshes itself. Each piece
spotlights **the original** — offers of the 1:1 item from the photo, cheapest first —
or says plainly that it was not identified (for example when no brand is visible).
Everything else (close alternatives, cheaper lookalikes, second-hand) sits below in a
collapsible section labelled as secondary; a "Show alternatives" switch opens or closes
them all and is remembered. Totals separate "the original look" from "with
alternatives". Each look
shows the whole-look cost (cheapest including second-hand, and cheapest new), every
piece with its cheapest offer and a cheapest-first row of options, pieces you already
own, and links to all local shop searches. "Search shops again" repeats the search,
"Re-analyse" starts from scratch. Looks from one post are grouped with slide links.
Two looks are processed at once (across every upload and import), a look already running is never started twice, and
looks a stopped server left unfinished resume on the next start. Importing a link that
was imported before opens its existing looks instead of duplicating them. Deleting a
look removes the products found for it; re-analysing keeps products the new search
finds again (with their price history) and drops the rest. Set `WARDROBE_AUTO_SHOP=false`
to only break looks down automatically ("Search shops again" still searches). Needs an AI provider; without
one, photos are saved and pieces can be added by hand.


- Upload photos of looks you like, with source and notes.
- Import from a link: paste an Instagram post or reel, a Pinterest pin, a shop page or
  an image URL. Instagram is read through the post's public embed page (photo, author,
  caption), other pages through Open Graph / Twitter card / schema.org images. The link
  is saved and shown as the source, the author and caption become the notes (unless you
  write your own) and are passed to the AI as brand hints. Optionally import every photo
  of a carousel (up to 20 slides) or page, one inspiration each; without it, a link
  with `?img_index=N` imports that slide. CLI: `wardrobe import-url URL...
  [--notes] [--every-photo] [--analyze]`.
- AI breakdown of each photo into pieces: shop-style name, category, colour, material,
  fit, details, likely brand, and search queries in English and the configured
  language. Bounding boxes are used to crop each piece out of the photo.
- The AI also gives the look a title, a summary of why it works and style tags.
- Re-analyse at any time; add, edit or remove pieces by hand (works without AI).
- "Similar in your wardrobe" for each piece: same category, ranked by shared colour
  and garment words.
- "Recreate with my clothes" builds an outfit from the closest owned items.
- CLI bulk import: `wardrobe import-inspirations PATH... [--source] [--analyze]`.

## AI providers

`WARDROBE_AI_PROVIDER=claude-code` runs every AI feature (breakdown, shop search,
lookalikes, stylist, valuation) through `claude -p` on the machine's logged-in Claude
Code, so it uses the owner's Claude subscription instead of per-request API billing.
Answers are constrained with `--json-schema`; only read-only tools are allowed (`Read`
for photos, `WebSearch`/`WebFetch` when a feature searches shops). A shop search takes
roughly 2–4 minutes per piece and counts against the plan's usage limits.
`WARDROBE_AI_PROVIDER=anthropic` uses an API key instead. Pieces no one has searched yet
are marked "not searched yet", and the looks list counts them.

## My sizes — `/profile`

Height, weight and the key body measurements (chest, waist, hips, neck, shoulders,
sleeve, inseam, thigh, foot length, head), each with how to measure it, plus usual
and backup clothing size, trouser size, EU/US shoe sizes and cap size. Product
searches ask for the size that fits the kind of piece and mark each offer "your size
in stock" or "not in your size"; offers not in your size drop to the end and never
count as the cheapest. The stylist, lookbook feedback and outfit suggestions see the
profile too.

"I shop in the" men's / women's section: searches return only that section's or
unisex items, and every offer carries a men's / women's / unisex mark (from the
search, the shop page's schema.org audience, or words like "damski" / "men's" in the
title or link). Offers from the other section are flagged "not your section", drop to
the end and never count as the cheapest.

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
