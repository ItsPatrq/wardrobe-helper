# Roadmap

What exists today is described in [FEATURES.md](FEATURES.md). Every open item below has
a ticket in [issues/](issues/) that can be posted to GitHub as-is (see
[Posting the tickets](#posting-the-tickets)).

## Done

Each step was built on its own branch in a git worktree, went through `/simplify` and
`/code-review`, and was merged into `main`.

- [x] 1. Scaffold: FastAPI app, settings, SQLite, templates, tests, CI
- [x] 2. Wardrobe catalogue: clothes, shoes and accessories, photos, tags, filters, wear tracking
- [x] 3. AI provider layer and inspirations: upload looks, detect, tag and crop each piece
- [x] 4. Shopping search: country-aware shop links, AI web product search
- [x] 5. Price tracking: price history, deal detection, parallel refresh command
- [x] 6. Outfit builder: flat-lay preview, explainable style rules, rule and AI suggestions
- [x] 7. Lookbook: photos of the owner in outfits, tagged items, AI feedback
- [x] 8. Valuation and selling: resale estimates, marketplace listing drafts and lifecycle
- [x] 9. AI stylist chat grounded in the whole database; dashboard
- [x] 10. Local setup: country and currency config, seeded example inspiration, schedule docs
- [x] 11. Import inspirations from a link: Instagram posts and reels, Pinterest, shop pages, image URLs
- [x] 12. Shop the look: background pipeline (breakdown, parallel product search with exact / similar / budget / second-hand matches, whole-look cost) and a redesigned UI
- [x] 13. Ten rounds of design review: decide mode, the want list as a shopping trip, adding many photos at once, first steps, phone layout, undo

## Pending

Known gaps and follow-ups from the first build, including the GitHub setup that was
blocked during development.

| Ticket | Area | Priority |
| --- | --- | --- |
| [Create the GitHub repository, push main and get CI green](issues/001-create-the-github-repository-push-main-and-get-ci-green.md) | — | high |
| [Validate AI features against the real Claude API](issues/002-validate-ai-features-against-the-real-claude-api.md) | ai | high |
| [Run long AI tasks in the background](issues/003-run-long-ai-tasks-in-the-background.md) | platform | medium |
| [Replace the ad-hoc column migration with Alembic](issues/004-replace-the-ad-hoc-column-migration-with-alembic.md) | platform | medium |
| [Fix men-only shop search URLs and add a department setting](issues/005-fix-men-only-shop-search-urls-and-add-a-department-setting.md) | shopping | medium |
| [Fallback when a product page has no readable price](issues/006-fallback-when-a-product-page-has-no-readable-price.md) | shopping | medium |
| ["I bought it": turn a product or inspiration piece into a wardrobe item](issues/007-i-bought-it-turn-a-product-or-inspiration-piece-into-a-wardr.md) | wardrobe, shopping | high |
| [Normalised colour family on items](issues/008-normalised-colour-family-on-items.md) | outfits | medium |
| [Context budget for AI prompts on large wardrobes](issues/009-context-budget-for-ai-prompts-on-large-wardrobes.md) | ai | low |
| [Structured item references in AI replies](issues/010-structured-item-references-in-ai-replies.md) | stylist | low |
| [Store the marketplace key on listings](issues/011-store-the-marketplace-key-on-listings.md) | selling | low |
| [Pagination on list pages](issues/012-pagination-on-list-pages.md) | platform | low |
| [Protect the app when it is reachable beyond localhost](issues/013-protect-the-app-when-it-is-reachable-beyond-localhost.md) | platform | medium |
| [Photorealistic outfit preview with an image-generation provider](issues/014-photorealistic-outfit-preview-with-an-image-generation-provi.md) | outfits, ai | medium |

## Ideas

New features that fit the goal of helping someone who finds clothes hard.

| Ticket | Area | Priority |
| --- | --- | --- |
| [Add items from a photo with AI auto-fill](issues/015-add-items-from-a-photo-with-ai-auto-fill.md) | wardrobe, ai | high |
| [Bulk add: photograph many items at once](issues/016-bulk-add-photograph-many-items-at-once.md): one item per photo works; several items in one photo is open | wardrobe, ai | medium |
| [Weather-aware outfit of the day](issues/017-weather-aware-outfit-of-the-day.md) | outfits | high |
| [Wear statistics and declutter suggestions](issues/018-wear-statistics-and-declutter-suggestions.md) | wardrobe | medium |
| [Wardrobe gap analysis and wishlist with budget](issues/019-wardrobe-gap-analysis-and-wishlist-with-budget.md) | shopping, ai | high |
| [Price alerts: target price and notifications](issues/020-price-alerts-target-price-and-notifications.md) | shopping | high |
| [Size profile per brand and fit notes](issues/021-size-profile-per-brand-and-fit-notes.md) | wardrobe | medium |
| [Laundry and care status](issues/022-laundry-and-care-status.md) | wardrobe | low |
| [Mobile-friendly PWA with camera upload](issues/024-mobile-friendly-pwa-with-camera-upload.md) | platform | medium |
| [Backup, export and restore](issues/025-backup-export-and-restore.md) | platform | high |
| [Allegro API integration for posting listings](issues/026-allegro-api-integration-for-posting-listings.md) | selling | low |
| [Polish UI translation (i18n)](issues/027-polish-ui-translation-i18n.md) | platform | medium |
| ["How close am I?": compare a lookbook photo with an inspiration](issues/028-how-close-am-i-compare-a-lookbook-photo-with-an-inspiration.md) | lookbook, ai | low |
| [Personal colour palette analysis](issues/029-personal-colour-palette-analysis.md) | stylist, ai | low |
| [Trip packing lists and occasion planning](issues/030-trip-packing-lists-and-occasion-planning.md) | outfits | low |
| [Second-hand first: saved searches on Vinted and OLX](issues/031-second-hand-first-saved-searches-on-vinted-and-olx.md) | shopping | low |
| [Duplicate detection when adding items](issues/032-duplicate-detection-when-adding-items.md) | wardrobe | low |
| [Outfit calendar: plan and log outfits by date](issues/033-outfit-calendar-plan-and-log-outfits-by-date.md) | outfits | medium |

## Posting the tickets

Each file in `docs/issues/` starts with a small header:

```
---
title: Short imperative title
labels: roadmap: idea, type: feature, area: outfits, priority: high
---
```

The body below the header is the issue text. Post them all with the GitHub CLI:

```bash
uv run python scripts/create_issues.py --dry-run   # preview
uv run python scripts/create_issues.py             # create labels and issues
```

The script creates or updates the labels, skips tickets whose title already exists as an
issue, and accepts `--repo owner/name` to target a specific repository.

Once posted, GitHub issues are the source of truth: close issues there and treat
`docs/issues/` as the original specs.

Label scheme: `roadmap:` (pending or idea), `type:` (feature, enhancement, bug,
tech-debt, task, infra), `area:` (part of the app), `priority:` (high, medium, low).
