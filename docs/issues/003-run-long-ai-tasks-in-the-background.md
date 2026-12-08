---
title: Run long AI tasks in the background
labels: roadmap: pending, type: enhancement, area: platform, priority: medium
---

## Why

Shop the look (upload, link import, re-analyse, search shops again) already runs in the background: `wardrobe/look.py` keeps a status on the inspiration, the page polls a small progress endpoint, duplicate runs are ignored and unfinished runs resume on startup.

The remaining AI tasks still run inside the HTTP request and can take a minute: product search for a single piece (`/shopping/pieces/{id}/find`), lookbook feedback, AI valuation and listing drafts. The page hangs, and a double click pays twice.

## What

Move those tasks onto the same pattern as `wardrobe/look.py`: a status on the object, a background task, a progress endpoint polled by htmx, and no duplicate runs.

## Acceptance criteria

- [x] Upload, link import and re-analyse (shop the look) return immediately and show progress
- [ ] Single-piece find, lookbook feedback, valuation and listing drafts do the same
- [ ] The page updates when the task finishes or fails, showing the error
- [ ] A second request while one is running is ignored
- [ ] Tests cover success, failure and duplicate submission
