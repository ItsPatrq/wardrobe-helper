---
title: Price alerts: target price and notifications
labels: roadmap: idea, type: feature, area: shopping, priority: high
---

## Why

Price drops are only visible if you open the app or read CLI output.

## What

Set a target price per product, and get notified on drops or when the target is reached via a pluggable channel (email via SMTP, ntfy.sh push, Telegram bot).

## Acceptance criteria

- [ ] Target price field on products
- [ ] Notification channels configured in settings; at least email and ntfy
- [ ] `refresh-prices` sends one digest per run
- [ ] Tests with a fake notifier
