# Magical Masters

A trading card battle game played in the browser, where intelligence, speed, viciousness and resolve decide the fight. It is hosted on the Painted Pillars band website: the band site serves the domain root and the game lives under `/MMM/`.

## Run locally

```
pip install -r requirements.txt
python3 manage.py migrate
python3 manage.py add_deck_cards
python3 manage.py runserver
```

Then open http://127.0.0.1:8000/ for the band site and http://127.0.0.1:8000/MMM/ for the game. `python3 manage.py test` runs the test suite.

## Project layout

- `mysite/` — Django settings and the root URL configuration.
- `MMM/` — the game, the band site, the APIs, accounts, and the orchestration dashboard.
- `var/www/static/` — static assets: card art, sounds, music, styles and scripts.
- `scripts/production.py`, `scripts/pr_environments.py` — the paintedpillars.com production and per-PR deployment managers; see their `.md` files.

## Scaffolding

Roadmap, rules, and agent tooling live in the separate [authentic-software-engineering-platform](https://github.com/LucasWillemsens/authentic-software-engineering-platform) repository, checked out beside this one (`../authentic-software-engineering-platform`). The game runs without it; the orchestration dashboard reads it from there, or from `MMM_WORKING_REPO` when set, and shows empty sections when it is absent.

<!-- VPS PR-environment check; this PR is closed unmerged. -->
