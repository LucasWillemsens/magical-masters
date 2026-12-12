# Parity tools

Ad-hoc comparison tools from the 2026-12-12 megans → magical-masters refactor. Not part of the Django test suite.

| Tool | Purpose | Invocation |
| --- | --- | --- |
| `driver.py` | Renders ~540 pages (anonymous pages, every player/card/game, demo, team, challenge and API games, admin) of one app through `django.test.Client`, seeding `random` per request. | `python3 driver.py <app_dir> <db_copy> <out_dir> [--scratch DIR] [--admin-email EMAIL]` |
| `compare.py` | Page-by-page diff of two `driver.py` outputs, whitespace-insensitive. | `python3 compare.py <out_a> <out_b>` |
| `browser_diff.py` | Same Playwright board flow (play, draw, drag, end turn, flip) on two running servers; prints `same`/`DIFF` per step. | `python3 browser_diff.py [base_a] [base_b]` |
| `snapshot.sh` | Renders 21 main pages from a seeded test DB into `<out_dir>` (copies `snapshot_pages.py` into `MMM/` for the run, then removes it). | `./snapshot.sh <repo_dir> <out_dir>` |
| `htmlcompare.py` | Diff of two snapshot dirs after canonicalizing HTML. | `python3 htmlcompare.py <before> <after> [--known]` |
| `cmp.sh` | `snapshot.sh` into `<after_dir>`, then `htmlcompare.py`. | `./cmp.sh <repo_dir> <before_dir> <after_dir> [--known]` |
| `play_bot_game.py` | Plays an anonymous demo game over HTTP (draw + end turn) to the result page. | `python3 play_bot_game.py [base] [--max-turns N]` |

Inputs and defaults:

- `driver.py` writes to `<db_copy>`: give each app its own copy of the same production DB. `--scratch` (env `PARITY_SCRATCH`, default `/tmp/opencode/parity`) holds the empty working repo and `HOME` the dashboard sees; `--admin-email` (env `PARITY_ADMIN_EMAIL`, default `paintedpillars@gmail.com`) is force-logged-in for the admin pages.
- `browser_diff.py` defaults: `http://127.0.0.1:8781` and `http://127.0.0.1:8782`; needs Playwright with Chromium. `play_bot_game.py` default: `http://127.0.0.1:8765`; needs `requests`.
- Start a server on a DB copy: `MMM_DB_PATH=<copy>.sqlite3 python3 manage.py runserver 127.0.0.1:<port> --noreload`.
- `htmlcompare.py --known` drops the refactor's accepted differences (img `draggable`, `p.cardTitle`, `/static/1flubeltje.jpg` → `/static/MMM/1flubeltje.jpg`).

Typical runs:

```
python3 driver.py ~/MMM/repo a.sqlite3 out-a && python3 driver.py ~/MMM/magical-masters b.sqlite3 out-b
python3 compare.py out-a out-b
./snapshot.sh <repo> before   # on the base commit
./cmp.sh <repo> before after  # after the change
```
