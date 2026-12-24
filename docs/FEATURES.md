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
- "Wore it today" counts once a day and can be undone.
- "Add item" starts with the photo; the usual size is filled in from My sizes, and
  "Save and add another" goes on with the next one.
- "Add many photos" (`/wardrobe/import`): up to 30 photos at once, one item each. A photo
  that fails, is no photo or was added before never loses the rest, and photos that did
  not upload are sent again together. Each photo is kept as a draft (`ItemDraft`), which
  outfits, selling and the stylist never see. The AI describes the drafts in the
  background, four per call and two calls at a time, starting while photos still arrive.
  On the check page the items to look at come first; what the owner typed always wins
  over a later answer, an item nobody has seen described cannot be added, and adding can
  be undone. Without AI the same page is filled in by hand. HEIC photos are not supported.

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
"free delivery"), unknown ones show "+ delivery?" and totals say so. Every found price is then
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
section labelled as secondary. The look page lists every piece once, with its best buy and
the decision (want, skip, bought); opening a piece shows its offers, filters, what is
close to it in your wardrobe and links to all local shop searches. The head shows what
the whole look costs, and what the originals cost where they were found. "Search shops again" repeats the search,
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
- "Close to it in your wardrobe" for each piece: same category, ranked by shared colour
  and garment words.
- "You own one like this", on the look page and in decide mode, when an owned item is the
  same kind of thing in the same main colour, patterned alike, and for jackets of the same
  material. "Use mine" ends the search for the piece; it can be undone, and "Buy one after
  all" puts the piece on the list to buy.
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

The sizes come first on the page and the measurements are folded; saving stays in reach at
the bottom, and leaving with unsaved changes asks first.

"I shop in the" men's / women's section: searches return only that section's or
unisex items, and every offer carries a men's / women's / unisex mark (from the
search, the shop page's schema.org audience, or words like "damski" / "men's" in the
title or link). Offers from the other section are flagged "not your section", drop to
the end and never count as the cheapest.

## Buy list — `/buy`

- One row per piece of every look (a piece shared by several looks appears once), with
  the one offer worth buying. Offers are ranked on price adjusted for confidence:
  unknown size (clothes and shoes only) ×1.25, price not read from the shop page ×1.10,
  real deal ×0.90, the original item ×0.95. Offers out of the owner's size never win.
- Want / Skip / Bought per piece, saved in place with an undo. Bought stops price checks
  for the piece's offers and offers to add it to the wardrobe.
- **Similar pieces** (`/buy/kinds`): all 14 belts of all looks on one screen, the largest
  kind first. Picked ones are wanted, the others on the page are skipped, with undo.
  "Skip all, and stop searching for belts" keeps that kind out of the searches of new looks;
  My sizes lists such kinds and allows them again.
- **Decide mode** (`/buy/decide`): one piece per screen, the photo of the look beside the
  offer, with keys (S, L, W, B), "Later", undo, another offer to pick instead, filters
  (category, size, price, real deals) and "Skip all" for a category. It keeps its place.
- **Want** is a shopping trip: pieces grouped by shop; open the offer, then say "Bought
  it", "Gone" (the next best offer takes its place) or "Don't want it". Second-hand offers
  not checked for three days no longer count as ready to buy.
- Tabs to decide, wanted, skipped and bought; group by look or category; filters for the
  confirmed size and for real deals. 30 rows at a time, and Back returns to the same row.
- `/buy/unfound`: searched pieces without a single offer, grouped by category, with a
  bulk deep search. The chosen pieces are searched one after another (a queue), with a
  usage estimate from past searches of the same kind.

## Shopping and price tracking — `/shopping`

- The All offers page (under More) filters tracked offers (real deals, any markdown, my size, price
  checked, category, look, shop, text) and sorts them (newest, cheapest, biggest
  discount, recently checked), 50 per page. Offers the photo check turned down are
  hidden (and not price-checked) unless asked for.
- Shops that block automatic checks (401/403/429) are grouped by domain in one note
  instead of an error per offer; offers say "shop blocks checks".
- A "real deal" is judged against the shop's stated 30-day lowest (EU Omnibus), or
  against prices this app read on the shop page in the 30 days before. A price reported
  by an AI search is never history: price points record whether they were read from
  the page. A shown discount that is not below the 30-day lowest shows that lowest
  instead of a percentage.
- Price chart on the product page: page reads and search reports marked differently,
  the 30-day lowest drawn as a dashed line.
- Automatic checks only fetch what is due; second-hand listings are due three times as
  often, and their cards say when they were found.
- Sizes named in a listing's title or note ("rozm. M", "W32 L32", "rozmiar 41") are
  compared with My sizes to mark the offer in or out of the owner's size.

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

- Build outfits by picking photos per category, with the picks and what is still missing
  in view.
- Explainable style check: missing pieces, colour balance (neutrals plus at most one
  accent), formality clash, mixed seasons, pattern overload.
- "What to wear": rule-based ideas filtered by formality and season, varied, with
  outerwear added in autumn/winter; what is worn today is not suggested again.
- AI suggestions for a free-text occasion, built only from owned items and grounded in
  your inspirations and profile.
- Rate outfits 1–5, "Wear this today" (updates the item counters too, can be undone),
  copy and change, delete.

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
- A listing needs a price before it counts as posted; "It is sold" asks what the buyer
  paid and can be undone. When nothing is idle, never worn items are offered first.
- Guided posting: copy the text, download the photo, and open the marketplace's
  new-listing form (Vinted, OLX, Allegro, Grailed links per country).

## Stylist chat — `/stylist`

- Conversations with an AI stylist whose context includes your profile, the wardrobe
  (by `#id`), admired looks, saved outfits, recent lookbook feedback and current deals.
- `#12` references in replies are shown as the item's name, linked to it.
- History is kept per conversation; the last 40 messages are sent; prompt caching is
  enabled.

## Home — `/`

- What to do next, most useful first: new items to check, pieces to decide, what is
  wanted and for how much, running and failed searches, pieces not found.
- What is worn today, or an outfit idea; best buys that are real deals.
- An empty app starts with three steps (sizes, a look, a few clothes), ticked as they are
  done; empty pages say what fills them.

## Navigation and running searches

- Main sections: Looks, Buy list, Wardrobe, Outfits; Lookbook, Selling, Stylist, All
  offers and My sizes sit under "More".
- Phone and desktop layouts, light and dark. Every page works with the keyboard: a skip
  link, and after a decision the focus goes on to the next useful thing.
- What just happened is said in a short message with an undo where possible. A wrong
  address or a deleted page shows a page with a way home.
- Without an AI provider, every page says so with the setting to change, and search
  buttons are shown disabled with the reason.
- Searches are recorded in the database (`JobRecord`): searches started from the CLI or
  a script appear on the Searches page, can be cancelled from there (the other process
  stops within seconds), and jobs of a process that died end as "interrupted".
- When the Claude usage limit is reached, a search pauses ("paused: usage limit
  reached, resumes at 17:41") and continues after the reset instead of failing. A reset
  more than six hours away (the weekly limit) still fails the search.
- Each search notes the best buy before and after it, and says what changed ("Cheaper: 22 zł,
  was 118 zł · 9 new offers") on Searches, Home, the look and in decide mode; offers from the
  last search carry a "new" tag, and Home opens decide mode with just the pieces with news.
- A look says how many of its pieces were searched thoroughly and searches the others, one
  after another, waiting for the usage limit when needed. Time and usage count from a
  search's own turn, not from when it was queued.
- The piece meant is outlined in the look's photo: in decide mode for small pieces, in the
  large photo, and beside the pieces of a look. For looks analysed before this existed, run
  `uv run scripts/rebuild_boxes.py` once (no AI).
- The search menu shows how much of the 5-hour limit a quick or thorough search usually
  takes, from the median of past searches.
- Looks list filters (with a real deal, pieces not found, not searched, not analysed,
  running or failed) and sorting (newest, oldest, cheapest to recreate).
- Look page: offer filters (my size, price checked, real deals, second-hand) remembered in the browser; less-used
  actions (find it yourself, track a link, edit) behind one "More" toggle per piece.
- Prices are formatted for the language: "1 234,56 zł" with `WARDROBE_LANGUAGE=pl`.

## Platform

- Generic repository: personal settings come from `WARDROBE_*` environment variables or
  a git-ignored `.env`, and data lives in a git-ignored `data/`.
- SQLite via SQLModel with foreign keys enforced, plus a forward migration that adds new
  columns to existing databases.
- Optional-AI helper (`run_ai`) gives the same "not configured" and error handling
  everywhere. Missing credentials show a friendly message.
- Claude calls use structured outputs, effort control, server-side refusal fallback and
  a 300 s timeout.
- Tests: pytest with a fake AI and a mocked HTTP shop. CI (GitHub Actions)
  runs ruff check, ruff format and pytest.
