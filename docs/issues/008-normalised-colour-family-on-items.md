---
title: Normalised colour family on items
labels: roadmap: pending, type: tech-debt, area: outfits, priority: medium
---

## Why

Outfit rules guess colour families from free-text colour words (`colour_family` in `wardrobe/outfits.py`), so values like "heather grey" or "bordo" in Polish can be misread.

## What

Store a normalised `colour_family` (from a fixed palette) on items, set on save from the colour text, and optionally by AI from the photo. Use it in outfit rules, matching and filters.

## Acceptance criteria

- [ ] Fixed palette defined in one place, including neutrals
- [ ] Colour family derived on save and editable in the form
- [ ] Outfit rules and matching use the stored field
- [ ] Existing items backfilled
