---
title: Protect the app when it is reachable beyond localhost
labels: roadmap: pending, type: feature, area: platform, priority: medium
---

## Why

The app has no authentication. That is fine on `127.0.0.1`, but unsafe if it runs on a home server or is opened from a phone on the LAN.

## What

Optional single-user password (`WARDROBE_PASSWORD`) with a session cookie, CSRF protection on forms, and a startup warning when serving on a non-local host without a password.

## Acceptance criteria

- [ ] All pages require login when a password is set
- [ ] POST forms carry a CSRF token
- [ ] Warning logged when host is not local and no password is set
- [ ] Tests for login, logout and CSRF rejection
