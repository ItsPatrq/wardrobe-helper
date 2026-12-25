# Changelog

Versions are git tags. Each has the same notes as a [release](https://github.com/ItsPatrq/wardrobe-helper/releases). All pictures show made-up data from `scripts/demo_data.py`: drawn clothes and invented shops, no real people.

## v0.2.0 · 2026-12-25

Twelve rounds of design review and fixes, from adding a look to buying it and wearing it. [All code changes](https://github.com/ItsPatrq/wardrobe-helper/compare/v0.1.0...v0.2.0).

### What changed on screen

![The window now, with the changed areas numbered](docs/changelog/v0.2.0/areas.png)

<details><summary>How it looked before</summary>

![The window before](docs/changelog/v0.2.0/before.png)

</details>

<sub>Same made-up data in both: drawn clothes, invented shops, no real people.</sub>

| | Area | Before | Now |
|---|---|---|---|
| 1 | **Menu** | Prices had its own place, Outfits was hidden under More. | Outfits is in the menu. Prices moved to More and is called All offers. |
| 2 | **Photos of the post** | Numbers from 1 to 8. | Small photos. Arrow keys or a swipe go to the next one. |
| 3 | **Photo** | Only the photo. | Point at a piece and it is outlined here. In the large photo the rest goes darker. |
| 4 | **Total** | Two large tiles and a paragraph came before the pieces. | One line with the price of the best buys. <kbd>Decide these</kbd> goes through the open pieces one by one. |
| 5 | **Search depth** | Not shown. | Says how many pieces were searched thoroughly. One button searches the others and names the cost first. |
| 6 | **Piece** | One line without a picture. Offers were listed again further down. | Offer photo, price, size, shop and what the last search found. Offers open in place. |
| 7 | **Decision** | Every press loaded the page again. | Saved in place, with Undo. Want puts it on the buy list. |

### The flows now in place

#### Start with an empty app

Home shows three steps

| 1 | 2 |
| --- | --- |
| ![Sizes, a look you like, and a few things you own.](docs/changelog/v0.2.0/start-1.png) | ![Finished steps get a tick. The first outfit idea appears once there is a top, trousers and shoes.](docs/changelog/v0.2.0/add-3.png) |
| Sizes, a look you like, and a few things you own. | Finished steps get a tick. The first outfit idea appears once there is a top, trousers and shoes. |

#### Add many clothes at once

Wardrobe, then <kbd>Add many photos</kbd>

| 1 | 2 |
| --- | --- |
| ![Choose up to 30 photos.](docs/changelog/v0.2.0/add-1.png) | ![The AI fills in kind, name and colour. Doubtful ones come first and are not added until you look.](docs/changelog/v0.2.0/add-2.png) |
| Choose up to 30 photos. | The AI fills in kind, name and colour. Doubtful ones come first and are not added until you look. |

#### Decide one by one

<kbd>Decide one by one</kbd> on the buy list. Keys: <kbd>W</kbd> <kbd>S</kbd> <kbd>L</kbd> <kbd>B</kbd> <kbd>U</kbd>

| 1 | 2 | 3 |
| --- | --- | --- |
| ![Your look beside the offer. A small piece is outlined.](docs/changelog/v0.2.0/decide-1.png) | ![It says when you own one like this. Other offers open in a strip.](docs/changelog/v0.2.0/decide-2.png) | ![The end says what you decided and what is left.](docs/changelog/v0.2.0/decide-3.png) |
| Your look beside the offer. A small piece is outlined. | It says when you own one like this. Other offers open in a strip. | The end says what you decided and what is left. |

#### Compare similar pieces

<kbd>Compare similar pieces</kbd> on the buy list

| 1 | 2 |
| --- | --- |
| ![All jeans of all looks on one screen. Pick some, the rest are skipped.](docs/changelog/v0.2.0/kinds-1.png) | ![The next kind opens. Undo brings the last one back with your picks.](docs/changelog/v0.2.0/kinds-2.png) |
| All jeans of all looks on one screen. Pick some, the rest are skipped. | The next kind opens. Undo brings the last one back with your picks. |

#### Buy what you want

Buy list, then <kbd>Want</kbd>

| 1 | 2 |
| --- | --- |
| ![Grouped by shop. Open the offer, then say how it went.](docs/changelog/v0.2.0/want-1.png) | ![Gone puts the next best offer in its place.](docs/changelog/v0.2.0/want-2.png) |
| Grouped by shop. Open the offer, then say how it went. | <kbd>Gone</kbd> puts the next best offer in its place. |

#### Search a look thoroughly

The button under the total of a look

| 1 | 2 | 3 |
| --- | --- | --- |
| ![Usual cost and time stand below the button.](docs/changelog/v0.2.0/deep-1.png) | ![Pieces run one after another and wait for the usage limit. Cancel all stops them.](docs/changelog/v0.2.0/deep-2.png) | ![Home says what the searches found and opens just those pieces.](docs/changelog/v0.2.0/news-1.png) |
| Usual cost and time stand below the button. | Pieces run one after another and wait for the usage limit. <kbd>Cancel all</kbd> stops them. | Home says what the searches found and opens just those pieces. |

#### What to wear today

Outfits, then <kbd>What to wear</kbd>

| 1 | 2 |
| --- | --- |
| ![Ideas from your own clothes, for this season.](docs/changelog/v0.2.0/wear-1.png) | ![The outfit you wear today shows on Home and can be undone.](docs/changelog/v0.2.0/wear-2.png) |
| Ideas from your own clothes, for this season. | The outfit you wear today shows on Home and can be undone. |

### Changes

**Looks**

- **New:** Search looks by piece, style or account
- **New:** The piece meant is outlined in the photo
- **New:** Search all remaining pieces thoroughly, with cost and time first
- **Changed:** Each piece is listed once and opens its offers in place
- **Changed:** Coming back from an offer keeps pieces open and offers in place
- **Fixed:** A cancelled search shows at once
- **Fixed:** A look that failed offers <kbd>Try again</kbd>

**Deciding and buying**

- **New:** Decide mode: one piece per screen, with keys, Later and Undo
- **New:** Compare all pieces of one kind on one screen
- **New:** Stop searching for a kind, and allow it again on My sizes
- **New:** <kbd>You own one like this</kbd>, with <kbd>Use mine</kbd>
- **New:** Pick another offer than the one ranked best
- **Changed:** Wanted pieces are a shopping trip, shop by shop
- **Changed:** Old second-hand finds say they may be gone
- **Fixed:** Prices of 0 and mixed currencies no longer count as deals
- **Fixed:** Enter could skip a whole kind, Back could tick a wrong piece

**Searches**

- **New:** Every search says what changed, for example <kbd>Cheaper: 47.99 USD, was 84.98 USD</kbd>
- **New:** Offers from the last search are marked new
- **Changed:** A look's search waits for the usage limit instead of failing
- **Changed:** Children's clothes are left out
- **Fixed:** Cost and time of a search included everything queued before it

**Wardrobe**

- **New:** Add up to 30 photos at once and check what the AI wrote
- **New:** <kbd>Save and add another</kbd>, with your usual size filled in
- **Changed:** Forms keep what you typed when something fails
- **Fixed:** A photo the AI is still looking at cannot be added unseen

**Outfits and selling**

- **New:** <kbd>Wear this today</kbd> with Undo; counts once a day
- **Changed:** Outfit ideas vary by style and season
- **Changed:** Selling goes step by step, with copy buttons
- **Changed:** A listing needs a price, and keeps what the buyer paid

**Everywhere**

- **New:** Home says what to do next
- **New:** First steps for an empty app
- **Changed:** Fits phones from 360 px wide
- **Changed:** Works by keyboard, with a link past the header
- **Fixed:** A wrong address shows a page instead of raw data

### New shortcuts

| Keys | Does |
|---|---|
| <kbd>W</kbd> | Want (decide mode) |
| <kbd>S</kbd> | Skip |
| <kbd>L</kbd> | Later |
| <kbd>B</kbd> | Bought it |
| <kbd>N</kbd> | Not like the photo |
| <kbd>M</kbd> | More offers |
| <kbd>O</kbd> | Open the offer |
| <kbd>U</kbd> | Undo |
| <kbd>← →</kbd> | Previous or next photo of a post |

### Upgrade

['Back up the `data/` folder before the first start: the database is upgraded in place, and some wrongly read prices and search times are corrected once.', 'Then run `uv run scripts/rebuild_boxes.py` once to get outlines for looks you already have.']

### Known issues

- iPhone HEIC photos cannot be read. The app asks for JPG.
- Looks added before this version keep their badly framed cut-outs.
- Training shirts and button-up shirts are compared as one kind.
