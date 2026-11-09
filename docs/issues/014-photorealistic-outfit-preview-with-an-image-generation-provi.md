---
title: Photorealistic outfit preview with an image-generation provider
labels: roadmap: pending, type: feature, area: outfits, area: ai, priority: medium
---

## Why

The outfit preview is a flat-lay collage. The original wish was to see an example of how the outfit looks on a person, ideally on the owner.

## What

Add an optional image-generation provider (configured like the AI provider) that renders the outfit on a model from the item photos and descriptions, optionally using a reference photo of the owner. Store generated images with the outfit.

## Acceptance criteria

- [ ] Provider is optional and configured via settings; the app works without it
- [ ] "Generate look" on an outfit produces an image and stores it
- [ ] Optional owner reference photo is used when configured
- [ ] Cost and privacy notes in README
