---
title: Context budget for AI prompts on large wardrobes
labels: roadmap: pending, type: enhancement, area: ai, priority: low
---

## Why

The stylist and AI outfit suggestions send the whole wardrobe every time. With hundreds of items this costs more and dilutes the context.

## What

Add a size budget to the context builder in `wardrobe/catalogue.py`: compact item lines, and above a threshold pre-select relevant items (category/season/occasion) instead of sending all of them.

## Acceptance criteria

- [ ] Prompt size stays under a configurable token budget
- [ ] Selection is deterministic so prompt caching still works
- [ ] Tests with a 500-item wardrobe
