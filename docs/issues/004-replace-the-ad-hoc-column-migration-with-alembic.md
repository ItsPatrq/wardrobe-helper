---
title: Replace the ad-hoc column migration with Alembic
labels: roadmap: pending, type: tech-debt, area: platform, priority: medium
---

## Why

`wardrobe/db.py:add_missing_columns` only adds columns. Renames, new indexes/foreign keys on existing tables and NOT NULL changes silently diverge from the models.

## What

Introduce Alembic with SQLModel metadata, create a baseline revision matching the current schema, and run `alembic upgrade head` on startup (or via a CLI command).

## Acceptance criteria

- [ ] Baseline revision applies cleanly to an empty DB and stamps an existing DB
- [ ] `init_db` runs migrations instead of `add_missing_columns`
- [ ] Contributor docs explain how to add a migration
- [ ] Existing tests pass; a test applies migrations to a temp DB
