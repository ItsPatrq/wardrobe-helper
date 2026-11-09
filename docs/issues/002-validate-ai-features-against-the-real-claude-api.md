---
title: Validate AI features against the real Claude API
labels: roadmap: pending, type: task, area: ai, priority: high
---

## Why

Every AI path (inspiration breakdown, product web search, outfit ideas, valuation, listing drafts, lookbook feedback, stylist) is tested only with a fake AI. Prompts, structured output schemas and bounding-box crops have never run against the real API.

## What

Run each AI feature with a real key on a few real photos, fix prompt/schema problems, and record token usage so cost per action is known.

## Acceptance criteria

- [ ] Inspiration breakdown on 5 real photos gives correct pieces and usable crops (tune crop padding if boxes are off)
- [ ] Product search returns working product URLs in the configured country; invalid URLs are dropped
- [ ] Valuation, listing draft (Polish) and lookbook feedback produce sensible output
- [ ] Stylist answers reference real `#id` items
- [ ] Token usage per action is logged (input/output/cache-read) and summarised in the README

## Notes

Model and effort are set in `wardrobe/ai.py`; AI calls go through `AI.extract` / `AI.chat`.
