# Roadmap

Each task ships on its own branch (developed in a git worktree under `.worktrees/`),
goes through `/simplify` and `/code-review`, and is merged into `main`.

- [x] 1. Scaffold — FastAPI app, settings, SQLite, templates, tests, CI
- [x] 2. Wardrobe catalogue — clothes + shoes + accessories, photos, tags, filters
- [x] 3. AI provider layer + inspirations — upload looks, detect & tag each piece
- [ ] 4. Shopping search — country-aware shop links, product candidates per piece
- [ ] 5. Price tracking — price history, discount/sale detection, refresh command
- [ ] 6. Outfit builder — compose outfits, collage preview, rule + AI suggestions
- [ ] 7. Lookbook — photos of me wearing outfits, linked to items
- [ ] 8. Valuation & selling — resale estimate, marketplace listing drafts
- [ ] 9. AI stylist chat — conversational advice grounded in the whole database
- [ ] 10. Local setup — country and currency config, seed data, scheduled price refresh
- [ ] 11. Remote repository — GitHub repo, push, CI green
