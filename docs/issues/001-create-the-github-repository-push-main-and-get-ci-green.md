---
title: Create the GitHub repository, push main and get CI green
labels: roadmap: pending, type: infra, priority: high
---

## Why

The project only exists locally. The roadmap's last step (remote repository) was blocked because the dev sandbox could not use the `gh` CLI.

## What

Create the GitHub repository, add it as `origin`, push `main`, and confirm the existing workflow (`.github/workflows/ci.yml`: `uv sync --locked`, ruff check, ruff format check, pytest) passes. Then post the tickets in `docs/issues/` with `scripts/create_issues.py`.

## Acceptance criteria

- [ ] Repository exists and `main` is pushed
- [ ] CI run on `main` is green
- [ ] Branch protection on `main` requires CI
- [ ] Tickets from `docs/issues/` are posted and labelled

## Notes

`gh repo create wardrobe-helper --private --source . --push`
