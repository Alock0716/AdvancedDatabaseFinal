# Arena Ops

A small esports organization database app built with Flask and MongoDB. The project is intentionally database-first: it makes collection boundaries, document shapes, references, and index choices visible in the interface.

## Run locally

1. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. Install dependencies:

   ```powershell
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and set `MONGODB_URI`, `MONGODB_DATABASE`, and a local `SECRET_KEY`. For local MongoDB, use `mongodb://localhost:27017/`. For Atlas, paste the connection string from **Connect → Drivers** and replace its username, password, and cluster host. Keep `.env` private; it is ignored by Git.

4. In Atlas, add your current IP to **Network Access** and create a database user with read/write access to the selected database.

5. Start the app:

   ```powershell
   flask --app app run --debug
   ```

   Open http://127.0.0.1:5000.

## Deploy on Render

- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn --bind 0.0.0.0:$PORT app:app`
- Add `MONGODB_URI`, `MONGODB_DATABASE`, and `SECRET_KEY` as Render environment variables. Do not commit the Atlas URI or secret key.

The app can also start without MongoDB. Dashboard metrics and records stay unavailable until the database responds to a ping; schema references remain viewable. On the first successful database-backed request, the app creates the indexes defined in `app.py`.

## Data model

Database: `Arena` by default. Override with `MONGODB_DATABASE`.

| Collection | Purpose | Important references |
| --- | --- | --- |
| `teams` | Organizations by game, region, and active status | Referenced by players and matches |
| `players` | Player handles, roles, multi-team roster membership, starter status, and ranking | `team_ids[]` → `teams._id`; games are derived from those teams |
| `tournaments` | Events, seasons, dates, prize pools, and team registration | `team_ids[]` → `teams._id` |
| `matches` | Fixtures, participating teams, scores, and results | `tournament_id` → `tournaments._id`; `team_a_id` and `team_b_id` must reference teams registered in that tournament |
| `player_stats` | Per-player performance metrics for a single match | `player_id` → `players._id`; `match_id` → `matches._id` |

References use MongoDB `ObjectId`s. This keeps rosters and event data independently updateable instead of duplicating whole documents. The schema page describes the expected document contract; MongoDB itself remains flexible-schema.

Indexes are provisioned idempotently: unique team name and gamer tag; team game/region; player team membership; tournament status/start and game/season; match tournament/schedule and participant pair; unique player/match stat entry. Player rankings recalculate from completed-match win rate, and player/tournament averages are calculated from `player_stats`.

## Current scope

Teams, players, tournaments, and matches have create/edit forms, searchable tables, and linked detail pages. Player stats are entered on the match detail page and stored in `player_stats`. Team tables sort by game; player tables sort by win rate, match stats, and ranking. Team deletion is blocked while referenced; deleting a tournament removes its matches and their player-stat rows.
