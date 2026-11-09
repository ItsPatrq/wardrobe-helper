---
title: Weather-aware outfit of the day
labels: roadmap: idea, type: feature, area: outfits, priority: high
---

## Why

"What should I wear today?" depends on the weather, which the app ignores.

## What

Fetch today's forecast for the owner's city (Open-Meteo, no key needed) and show an outfit of the day on the dashboard, picked from rules (season, layers, rain) and favouring rarely worn items. Optionally refine it with AI.

## Acceptance criteria

- [ ] `WARDROBE_CITY` setting; forecast cached for the day
- [ ] Dashboard card with outfit preview, the weather and why it was picked
- [ ] "Another one" and "Wearing it" actions
- [ ] Rules tested for cold, hot and rainy days
