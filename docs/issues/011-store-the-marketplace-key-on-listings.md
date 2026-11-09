---
title: Store the marketplace key on listings
labels: roadmap: pending, type: tech-debt, area: selling, priority: low
---

## Why

Listings store the marketplace as free text and find its `sell_url` by matching the shop name. Renaming a shop in `shops.json` orphans existing listings.

## What

Give shops a stable `id` in `shops.json` and store it on listings, keeping the display name separate.

## Acceptance criteria

- [ ] Shops have stable ids; custom shops file supports them
- [ ] Listings reference shop id; existing rows migrated by name
- [ ] Sell link survives a shop rename
