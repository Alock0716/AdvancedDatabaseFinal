# Arena Ops: Esports Management Database

## What I Intended to Do

I intended to build a simple esports management web app that organizes teams, players, tournaments, and matches. The main goal was to design a clear MongoDB data model and make the records and their relationships useful through a Flask interface.

## How I Did It

I used Python and Flask for the application, PyMongo to communicate with MongoDB Atlas, and HTML and CSS for the user interface. The database separates teams, players, tournaments, matches, and per-match player statistics into collections. ObjectId references connect records: players belong to teams, tournaments register teams, matches belong to tournaments and include registered teams, and player-stat records reference both a player and a match. Indexes support common lookups and prevent duplicate team names, gamer tags, and player/match stat entries.

## What I Produced

The app provides searchable collection tables, record detail pages, and create, edit, and delete workflows. Match pages include team rosters and forms for recording player performance. Those entries are stored in `player_stats`; player and tournament pages calculate average statistics from them. Player win rates are calculated from completed matches and used to update rankings. The About and Reports pages contain the database design and technical information.

## How to Use It

Install dependencies with `pip install -r requirements.txt`, configure `MONGODB_URI`, `MONGODB_DATABASE`, and `SECRET_KEY`, then run locally with `flask --app app run --debug`. On Render, use `pip install -r requirements.txt` as the build command and `gunicorn --bind 0.0.0.0:$PORT app:app` as the start command, with the same settings added as environment variables. Create teams first, then register them in tournaments, add players to teams, schedule matches, and enter player statistics from each match page.

## What I Learned

This project showed me why database relationships and application workflows need to be designed together. References keep shared records such as teams and players from being duplicated, while indexes make important lookups more reliable. I also learned to distinguish stored facts, such as a player's score in one match, from calculated summaries, such as averages, win rates, and rankings. Those summaries can be recalculated from source records, which helps keep the displayed results consistent.
