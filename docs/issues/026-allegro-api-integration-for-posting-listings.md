---
title: Allegro API integration for posting listings
labels: roadmap: idea, type: feature, area: selling, priority: low
---

## Why

Vinted and OLX have no public posting API, but Allegro has a REST API with OAuth, so listings could be published from the app.

## What

Optional Allegro integration: OAuth device flow, category and parameter mapping, upload photos, create the offer from a listing draft, and sync the status back.

## Acceptance criteria

- [ ] OAuth flow and token storage in local data
- [ ] Publish a draft listing as an Allegro offer
- [ ] Offer status synced (active/sold/ended)
- [ ] Feature hidden unless configured
