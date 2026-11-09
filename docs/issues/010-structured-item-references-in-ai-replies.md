---
title: Structured item references in AI replies
labels: roadmap: pending, type: enhancement, area: stylist, priority: low
---

## Why

Stylist replies are linked by a `#\d+` regex (`link_items` in `wardrobe/web.py`), so any `#number` becomes a link, even if no such item exists.

## What

Only link ids that exist, and render referenced items as small thumbnails under the reply.

## Acceptance criteria

- [ ] Unknown ids are not linked
- [ ] Referenced items show as thumbnails under each reply
- [ ] Test with valid and invalid ids
