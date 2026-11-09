---
title: Fix men-only shop search URLs and add a department setting
labels: roadmap: pending, type: bug, area: shopping, priority: medium
---

## Why

Some built-in search links (Answear `/pl/k/on`, SSENSE `/en-us/men`) only search the men's section, which is wrong for a generic app. The built-in shop list has also never been checked link by link.

## What

Add a `WARDROBE_DEPARTMENT` setting (men/women/all) and support `{department}`-style URL variants in `shops.json`. Then verify every built-in search and sell URL.

## Acceptance criteria

- [ ] Department setting documented in `.env.example` and README
- [ ] Shops with department-specific URLs pick the right one
- [ ] Every built-in search URL returns results for a sample query (manual check, noted in the PR)
- [ ] Every `sell_url` opens the marketplace's new-listing page
