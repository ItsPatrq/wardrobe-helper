---
title: Backup, export and restore
labels: roadmap: idea, type: feature, area: platform, priority: high
---

## Why

All data lives in one SQLite file and a media folder on one machine. One disk failure loses everything.

## What

CLI and UI to export a zip (database plus media) and restore from it, plus an optional scheduled backup to a folder (e.g. iCloud Drive/Dropbox) with retention.

## Acceptance criteria

- [ ] `wardrobe backup [--to DIR]` and `wardrobe restore FILE`
- [ ] Download backup from the UI
- [ ] Restore round-trip test
- [ ] Docs for scheduled backups
