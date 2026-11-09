---
title: Fallback when a product page has no readable price
labels: roadmap: pending, type: enhancement, area: shopping, priority: medium
---

## Why

Price tracking reads schema.org JSON-LD or Open Graph tags. Shops that render prices with JavaScript or block bots end up with a permanent "no price found" error.

## What

When structured data is missing, try cheap fallbacks (common microdata such as `itemprop=price`, shop-specific JSON blobs like `__NEXT_DATA__`), and optionally an AI web-fetch extraction behind a setting.

## Acceptance criteria

- [ ] Microdata `itemprop="price"` is parsed
- [ ] Optional AI fallback (`WARDROBE_AI_PRICE_FALLBACK=true`) extracts price and currency
- [ ] Products that still fail show a clear explanation and a "set price manually" action
- [ ] Parser tests with saved HTML fixtures from at least 3 Polish shops
