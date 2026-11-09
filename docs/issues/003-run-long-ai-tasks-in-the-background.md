---
title: Run long AI tasks in the background
labels: roadmap: pending, type: enhancement, area: platform, priority: medium
---

## Why

Inspiration analysis, AI product search and valuation run inside the HTTP request and can take a minute. The page hangs, and a double click pays twice.

## What

Run these tasks in the background with a status that the page shows and refreshes (e.g. htmx polling). Prevent duplicate runs for the same object.

## Acceptance criteria

- [ ] Upload/re-analyse/find/value return immediately and show a "working…" state
- [ ] The page updates when the task finishes or fails, showing the error
- [ ] A second request while one is running is ignored
- [ ] Tests cover success, failure and duplicate submission
