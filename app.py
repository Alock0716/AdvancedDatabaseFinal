import os
import re
from decimal import Decimal, InvalidOperation
from datetime import datetime

from bson import Decimal128, ObjectId
from bson.errors import InvalidId
from dotenv import load_dotenv
from flask import Flask, flash, g, redirect, render_template, request, url_for
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

load_dotenv()

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "local-development-key")

MONGO_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017/")
DATABASE_NAME = os.getenv("MONGODB_DATABASE", "Arena")
client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000)
database = client[DATABASE_NAME]

COLLECTIONS = {
    "teams": {
        "label": "Teams",
        "description": "Organizations competing across supported games.",
        "icon": "shield",
        "fields": ["name", "game", "region", "founded_year", "status"],
        "schema": [
            ("_id", "ObjectId", "Primary key"),
            ("name", "string", "Team display name; unique"),
            ("game", "string", "Primary competitive title"),
            ("region", "string", "Competition region"),
            ("founded_year", "int", "Year established"),
            ("status", "string", "active | inactive"),
            ("created_at", "date", "Document creation time"),
        ],
        "indexes": ["name (unique)", "game + region"],
    },
    "players": {
        "label": "Players",
        "description": "Player profiles, roles, and team references.",
        "icon": "users",
        "fields": ["gamer_tag", "real_name", "games", "role", "team_ids", "is_starter", "ranking"],
        "schema": [
            ("_id", "ObjectId", "Primary key"),
            ("gamer_tag", "string", "Competitive handle; unique"),
            ("real_name", "string", "Optional real name"),
            ("games", "string[]", "Games inferred from roster teams"),
            ("role", "string", "In-game role"),
            ("team_ids", "ObjectId[]", "Team references; supports multiple rosters"),
            ("is_starter", "bool", "Starting roster status"),
            ("ranking", "int", "Automatically updated rank based on win rate"),
            ("joined_at", "date", "Team roster start date"),
        ],
        "indexes": ["gamer_tag (unique)", "team_ids"],
    },
    "tournaments": {
        "label": "Tournaments",
        "description": "Events, schedules, and prize pools.",
        "icon": "trophy",
        "fields": ["name", "game", "season", "team_ids", "status", "prize_pool_usd"],
        "schema": [
            ("_id", "ObjectId", "Primary key"),
            ("name", "string", "Event name"),
            ("game", "string", "Competitive title"),
            ("season", "string", "Season or split identifier"),
            ("team_ids", "ObjectId[]", "Registered teams; references to teams._id"),
            ("status", "string", "upcoming | live | completed"),
            ("prize_pool_usd", "decimal", "Prize pool in USD"),
            ("starts_at", "date", "Event start time"),
        ],
        "indexes": ["status + starts_at", "game + season"],
    },
    "matches": {
        "label": "Matches",
        "description": "Fixtures and results linked to tournament and team IDs.",
        "icon": "swords",
        "fields": ["tournament_id", "game", "round", "team_a_id", "team_b_id", "team_a_score", "team_b_score", "status"],
        "schema": [
            ("_id", "ObjectId", "Primary key"),
            ("tournament_id", "ObjectId", "Reference to tournaments._id"),
            ("game", "string", "Competitive title"),
            ("round", "string", "Bracket round or stage"),
            ("team_a_id", "ObjectId", "Reference to teams._id"),
            ("team_b_id", "ObjectId", "Reference to teams._id"),
            ("team_a_score", "int | null", "Score for team A"),
            ("team_b_score", "int | null", "Score for team B"),
            ("status", "string", "scheduled | live | completed"),
            ("winner_team_id", "ObjectId | null", "Winning team reference"),
            ("scheduled_at", "date", "Scheduled match time"),
        ],
        "indexes": ["tournament_id + scheduled_at", "team_a_id + team_b_id"],
    },
    "player_stats": {
        "label": "Player Stats",
        "description": "Per-player performance recorded for each match.",
        "icon": "chart-no-axes-column-increasing",
        "fields": ["player_id", "match_id", "kills", "deaths", "assists", "damage", "score"],
        "schema": [
            ("_id", "ObjectId", "Primary key"),
            ("player_id", "ObjectId", "Reference to players._id"),
            ("match_id", "ObjectId", "Reference to matches._id"),
            ("team_id", "ObjectId", "Team represented for this match"),
            ("kills", "int", "Per-match kills"),
            ("deaths", "int", "Per-match deaths"),
            ("assists", "int", "Per-match assists"),
            ("damage", "int", "Per-match damage"),
            ("score", "int", "Per-match score"),
            ("updated_at", "date", "Most recent stat update"),
        ],
        "indexes": ["player_id + match_id (unique)", "match_id"],
    },
}

PLAYER_STAT_FIELDS = ("kills", "deaths", "assists", "damage", "score")


def database_ready():
    if hasattr(g, "mongodb_connected"):
        return g.mongodb_connected
    try:
        client.admin.command("ping")
        g.mongodb_connected = True
    except PyMongoError as error:
        app.logger.warning("MongoDB ping failed: %s", error)
        g.mongodb_connected = False
    return g.mongodb_connected


def ensure_indexes():
    database.teams.create_index("name", unique=True)
    database.teams.create_index([("game", 1), ("region", 1)])
    database.players.create_index("gamer_tag", unique=True)
    database.players.create_index("team_ids")
    database.tournaments.create_index([("status", 1), ("starts_at", 1)])
    database.tournaments.create_index([("game", 1), ("season", 1)])
    database.matches.create_index([("tournament_id", 1), ("scheduled_at", 1)])
    database.matches.create_index([("team_a_id", 1), ("team_b_id", 1)])
    database.player_stats.create_index([("player_id", 1), ("match_id", 1)], unique=True)
    database.player_stats.create_index("match_id")


def get_counts():
    if not database_ready():
        return {}, False
    try:
        ensure_indexes()
        return {key: database[key].count_documents({}) for key in COLLECTIONS}, True
    except PyMongoError:
        return {}, False


@app.context_processor
def inject_globals():
    return {
        "collections": COLLECTIONS,
        "current_year": datetime.now().year,
    }


def stringify_document_values(document):
    for key, value in list(document.items()):
        if isinstance(value, ObjectId):
            document[key] = str(value)
        elif isinstance(value, Decimal128):
            document[key] = str(value.to_decimal())
        elif isinstance(value, datetime):
            document[key] = value.isoformat()
        elif isinstance(value, list):
            document[key] = [str(item) if isinstance(item, ObjectId) else item for item in value]
    return document


def player_team_ids(player):
    team_ids = player.get("team_ids") or ([player["team_id"]] if player.get("team_id") else [])
    return list(dict.fromkeys(team_ids))


def player_performance(players=None):
    players = list(players if players is not None else database.players.find())
    completed_matches = list(database.matches.find({"status": "completed"}, {"team_a_id": 1, "team_b_id": 1, "winner_team_id": 1}))
    stats_by_player = {}
    for stat in database.player_stats.find():
        stats_by_player.setdefault(stat["player_id"], []).append(stat)

    performance = {}
    for player in players:
        team_ids = set(player_team_ids(player))
        wins = 0
        losses = 0
        matches_played = 0
        for match in completed_matches:
            participants = {match.get("team_a_id"), match.get("team_b_id")}
            player_sides = team_ids.intersection(participants)
            if not player_sides:
                continue
            matches_played += 1
            winner_id = match.get("winner_team_id")
            if winner_id in player_sides:
                wins += 1
            elif winner_id in participants:
                losses += 1

        player_stats = stats_by_player.get(player["_id"], [])
        averages = {
            field: round(sum(stat.get(field, 0) for stat in player_stats) / len(player_stats), 1) if player_stats else None
            for field in PLAYER_STAT_FIELDS
        }
        decisions = wins + losses
        performance[player["_id"]] = {
            "wins": wins,
            "losses": losses,
            "matches_played": matches_played,
            "win_rate": round(wins / decisions * 100, 1) if decisions else 0,
            "stat_matches": len(player_stats),
            "averages": averages,
        }

    ranked_players = sorted(
        players,
        key=lambda player: (
            -performance[player["_id"]]["win_rate"],
            -performance[player["_id"]]["matches_played"],
            (player.get("gamer_tag") or "").casefold(),
        ),
    )
    for ranking, player in enumerate(ranked_players, start=1):
        performance[player["_id"]]["ranking"] = ranking
    return performance


def refresh_player_rankings():
    players = list(database.players.find())
    performance = player_performance(players)
    for player in players:
        database.players.update_one(
            {"_id": player["_id"]},
            {"$set": {"ranking": performance[player["_id"]]["ranking"]}},
        )
    return performance


def form_record(document, collection):
    if document is None:
        return None
    result = public_record(document)
    if collection == "players":
        result["team_ids"] = [str(team_id) for team_id in player_team_ids(document)]
    return result


def public_record(document):
    document = stringify_document_values(document)
    document["_id"] = str(document["_id"])
    return document


def match_view_record(match):
    team_a = database.teams.find_one({"_id": match.get("team_a_id")}) or {}
    team_b = database.teams.find_one({"_id": match.get("team_b_id")}) or {}
    match["team_a_name"] = team_a.get("name", "Unknown team")
    match["team_b_name"] = team_b.get("name", "Unknown team")
    return public_record(match)


def match_roster_entries(match):
    match_id = match["_id"]
    assigned_team_ids = [match.get("team_a_id"), match.get("team_b_id")]
    stats_by_player = {
        stat["player_id"]: stat
        for stat in database.player_stats.find({"match_id": match_id})
    }
    seen_players = set()
    result = []
    for team_id in assigned_team_ids:
        team = database.teams.find_one({"_id": team_id}) or {}
        entries = []
        players = database.players.find({"$or": [{"team_ids": team_id}, {"team_id": team_id}]}).sort("gamer_tag", 1)
        for player in players:
            if player["_id"] in seen_players:
                continue
            seen_players.add(player["_id"])
            stat = stats_by_player.get(player["_id"], {})
            entries.append({
                "_id": str(player["_id"]),
                "gamer_tag": player.get("gamer_tag", "Unknown player"),
                "team_id": str(team_id),
                "team_name": team.get("name", "Unknown team"),
                "stats": {field: stat.get(field, 0) for field in PLAYER_STAT_FIELDS},
            })
        result.append(entries)
    return result


@app.route("/")
def dashboard():
    counts, connected = get_counts()
    recent_teams = []
    if connected:
        recent_teams = list(database.teams.find({}, {"name": 1, "game": 1, "region": 1, "status": 1}).sort("created_at", -1).limit(5))
        for team in recent_teams:
            stringify_document_values(team)
    return render_template("dashboard.html", counts=counts, connected=connected, recent_teams=recent_teams)


@app.get("/search")
def search_records():
    query = request.args.get("q", "").strip()
    results = []
    connected = database_ready()
    if query and connected:
        name_filter = {"$regex": re.escape(query), "$options": "i"}
        teams = list(database.teams.find({"name": name_filter}).limit(30))
        players = list(database.players.find({"$or": [{"gamer_tag": name_filter}, {"real_name": name_filter}]}).limit(30))
        tournaments = list(database.tournaments.find({"name": name_filter}).limit(30))
        team_ids = [team["_id"] for team in teams]
        tournament_ids = [tournament["_id"] for tournament in tournaments]
        match_filter = [{"round": name_filter}]
        if team_ids:
            match_filter.extend([{"team_a_id": {"$in": team_ids}}, {"team_b_id": {"$in": team_ids} }])
        if tournament_ids:
            match_filter.append({"tournament_id": {"$in": tournament_ids}})
        matches = list(database.matches.find({"$or": match_filter}).limit(50))

        for team in teams:
            results.append({"collection": "teams", "name": team.get("name", "Team"), "detail": f"{team.get('game', '')} · {team.get('region', '')}", "url": url_for("record_detail", collection="teams", record_id=str(team["_id"]))})
        for player in players:
            games = player.get("games") or ([player.get("game")] if player.get("game") else [])
            results.append({"collection": "players", "name": player.get("gamer_tag", "Player"), "detail": player.get("real_name") or ", ".join(games) or "Player", "url": url_for("record_detail", collection="players", record_id=str(player["_id"]))})
        for tournament in tournaments:
            results.append({"collection": "tournaments", "name": tournament.get("name", "Tournament"), "detail": f"{tournament.get('game', '')} · {tournament.get('season', '')}", "url": url_for("record_detail", collection="tournaments", record_id=str(tournament["_id"]))})
        for match in matches:
            match_view_record(match)
            results.append({"collection": "matches", "name": match.get("round") or "Match", "detail": f"{match.get('team_a_name')} vs {match.get('team_b_name')}", "url": url_for("record_detail", collection="matches", record_id=match["_id"])})
    return render_template("search_results.html", query=query, results=results, connected=connected)


@app.route("/teams/new", methods=["GET", "POST"])
def new_team():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        game = request.form.get("game", "").strip()
        region = request.form.get("region", "").strip()
        status = request.form.get("status", "active")
        try:
            founded_year = int(request.form.get("founded_year", ""))
        except ValueError:
            founded_year = 0

        if not all((name, game, region)) or status not in {"active", "inactive"} or not 1900 <= founded_year <= datetime.now().year:
            flash("Enter a name, game, region, valid year, and status.", "error")
            return render_template("team_form.html"), 400
        if not database_ready():
            flash("Records are temporarily unavailable. Try again shortly.", "error")
            return render_template("team_form.html"), 503
        try:
            ensure_indexes()
            database.teams.insert_one({
                "name": name,
                "game": game,
                "region": region,
                "founded_year": founded_year,
                "status": status,
                "created_at": datetime.utcnow(),
            })
        except DuplicateKeyError:
            flash("A team with that name already exists.", "error")
            return render_template("team_form.html"), 409
        except PyMongoError:
            flash("The team could not be saved. Try again shortly.", "error")
            return render_template("team_form.html"), 503
        flash(f"{name} added to the teams collection.", "success")
        return redirect(url_for("collection_page", collection="teams"))
    return render_template("team_form.html")


def get_related_form_options():
    teams = list(database.teams.find({}, {"name": 1, "game": 1}).sort("name", 1))
    tournaments = list(database.tournaments.find({}, {"name": 1, "game": 1, "team_ids": 1}).sort("name", 1))
    for team in teams:
        team["_id"] = str(team["_id"])
    for tournament in tournaments:
        tournament["_id"] = str(tournament["_id"])
        tournament["team_ids"] = [str(team_id) for team_id in tournament.get("team_ids", [])]
    return teams, tournaments


def render_related_form(collection, teams, tournaments, status=200, record=None):
    match_options = [
        {"id": tournament["_id"], "team_ids": tournament["team_ids"]}
        for tournament in tournaments
    ]
    return render_template(
        "record_form.html",
        collection=collection,
        teams=teams,
        tournaments=tournaments,
        match_options=match_options,
        record=record,
        is_edit=record is not None,
    ), status


@app.route("/<collection>/new", methods=["GET", "POST"])
@app.route("/<collection>/<record_id>/edit", methods=["GET", "POST"])
def new_related_record(collection, record_id=None):
    if collection not in {"teams", "players", "tournaments", "matches"} or (collection == "teams" and record_id is None):
        return "Not found", 404
    existing_record = None
    object_id = None
    if record_id is not None:
        try:
            object_id = ObjectId(record_id)
        except InvalidId:
            return "Not found", 404
    if not database_ready():
        flash("Records are temporarily unavailable. Try again shortly.", "error")
        return render_related_form(collection, [], []) if request.method == "GET" else (render_related_form(collection, [], [], 503))

    try:
        if object_id is not None:
            existing_record = database[collection].find_one({"_id": object_id})
            if existing_record is None:
                return "Not found", 404
        teams, tournaments = get_related_form_options()
    except PyMongoError:
        flash("Could not load the available options. Try again shortly.", "error")
        return render_related_form(collection, [], [], 503)
    if request.method == "GET":
        return render_related_form(collection, teams, tournaments, record=form_record(existing_record, collection))

    form = request.form
    try:
        ensure_indexes()
        if collection == "teams":
            name = form.get("name", "").strip()
            game = form.get("game", "").strip()
            region = form.get("region", "").strip()
            status = form.get("status", "active")
            try:
                founded_year = int(form.get("founded_year", ""))
            except ValueError:
                founded_year = 0
            if not all((name, game, region)) or status not in {"active", "inactive"} or not 1900 <= founded_year <= datetime.now().year:
                raise ValueError("Enter a name, game, region, valid year, and status.")
            if existing_record and game.casefold() != existing_record.get("game", "").casefold():
                linked_tournaments = database.tournaments.find({"team_ids": object_id}, {"game": 1})
                if any(tournament.get("game", "").casefold() != game.casefold() for tournament in linked_tournaments):
                    raise ValueError("This team is registered in a tournament for its current game; remove that registration before changing games.")
            document = {"name": name, "game": game, "region": region, "founded_year": founded_year, "status": status}
            success_message = f"{name} updated."

        elif collection == "players":
            gamer_tag = form.get("gamer_tag", "").strip()
            real_name = form.get("real_name", "").strip()
            role = form.get("role", "").strip()
            team_ids = [ObjectId(value) for value in form.getlist("team_ids")]
            if not all((gamer_tag, role)) or not team_ids or len(set(team_ids)) != len(team_ids):
                raise ValueError("Enter a gamer tag and role, and select one or more teams.")
            player_teams = list(database.teams.find({"_id": {"$in": team_ids}}))
            if len(player_teams) != len(team_ids):
                raise ValueError("One or more selected teams no longer exist.")
            games = sorted({team.get("game", "") for team in player_teams if team.get("game")})
            document = {
                "gamer_tag": gamer_tag,
                "real_name": real_name or None,
                "games": games,
                "role": role,
                "team_ids": team_ids,
                "is_starter": form.get("is_starter") == "on",
                "ranking": existing_record.get("ranking") if existing_record else None,
                "joined_at": existing_record.get("joined_at", datetime.utcnow()) if existing_record else datetime.utcnow(),
            }
            success_message = f"{gamer_tag} added to the players collection."

        elif collection == "tournaments":
            name = form.get("name", "").strip()
            game = form.get("game", "").strip()
            season = form.get("season", "").strip()
            status = form.get("status", "upcoming")
            starts_at = datetime.fromisoformat(form.get("starts_at", ""))
            prize_pool = Decimal(form.get("prize_pool_usd", "0"))
            team_ids = [ObjectId(value) for value in form.getlist("team_ids")]
            if not all((name, game, season)) or status not in {"upcoming", "live", "completed"}:
                raise ValueError("Enter a name, game, season, start time, and valid status.")
            if not team_ids or len(set(team_ids)) != len(team_ids):
                raise ValueError("Register at least one team, without selecting duplicates.")
            if not prize_pool.is_finite() or prize_pool < 0:
                raise ValueError("Prize pool must be a non-negative amount.")
            registered_teams = list(database.teams.find({"_id": {"$in": team_ids}}))
            if len(registered_teams) != len(team_ids):
                raise ValueError("One or more selected teams no longer exist.")
            if any(team.get("game", "").casefold() != game.casefold() for team in registered_teams):
                raise ValueError("Registered teams must compete in the tournament's game.")
            if existing_record:
                for match in database.matches.find({"tournament_id": object_id}):
                    if match.get("team_a_id") not in team_ids or match.get("team_b_id") not in team_ids:
                        raise ValueError("A team used in an existing match cannot be removed from this tournament.")
            document = {
                "name": name,
                "game": game,
                "season": season,
                "team_ids": team_ids,
                "status": status,
                "prize_pool_usd": Decimal128(prize_pool),
                "starts_at": starts_at,
            }
            success_message = f"{name} added with {len(team_ids)} registered team(s)."

        else:
            tournament_id = ObjectId(form.get("tournament_id", ""))
            team_a_id = ObjectId(form.get("team_a_id", ""))
            team_b_id = ObjectId(form.get("team_b_id", ""))
            round_name = form.get("round", "").strip()
            status = form.get("status", "scheduled")
            scheduled_at = datetime.fromisoformat(form.get("scheduled_at", ""))
            team_a_score = form.get("team_a_score", "").strip()
            team_b_score = form.get("team_b_score", "").strip()
            tournament = database.tournaments.find_one({"_id": tournament_id})
            if tournament is None:
                raise ValueError("Select an existing tournament.")
            if team_a_id == team_b_id:
                raise ValueError("A match must have two different teams.")
            registered_ids = {ObjectId(value) for value in tournament.get("team_ids", [])}
            if team_a_id not in registered_ids or team_b_id not in registered_ids:
                raise ValueError("Both match teams must be registered in the selected tournament.")
            match_teams = list(database.teams.find({"_id": {"$in": [team_a_id, team_b_id]}}))
            if len(match_teams) != 2 or any(team.get("game", "").casefold() != tournament.get("game", "").casefold() for team in match_teams):
                raise ValueError("Both match teams must exist and match the tournament's game.")
            if not round_name or status not in {"scheduled", "live", "completed"}:
                raise ValueError("Enter a round and select a valid match status.")
            if bool(team_a_score) != bool(team_b_score):
                raise ValueError("Enter both team scores or leave both blank.")
            score_a = int(team_a_score) if team_a_score else None
            score_b = int(team_b_score) if team_b_score else None
            if (score_a is not None and score_a < 0) or (score_b is not None and score_b < 0):
                raise ValueError("Scores cannot be negative.")
            if status == "completed" and (score_a is None or score_b is None or score_a == score_b):
                raise ValueError("Completed matches need scores with a clear winner.")
            document = {
                "tournament_id": tournament_id,
                "game": tournament["game"],
                "round": round_name,
                "team_a_id": team_a_id,
                "team_b_id": team_b_id,
                "team_a_score": score_a,
                "team_b_score": score_b,
                "status": status,
                "winner_team_id": team_a_id if score_a is not None and score_a > score_b else team_b_id if score_b is not None and score_b > score_a else None,
                "scheduled_at": scheduled_at,
            }
            success_message = f"Match added to {tournament['name']}."

        if existing_record:
            database[collection].update_one({"_id": object_id}, {"$set": document})
            if collection == "matches" and any(
                existing_record.get(field) != document[field]
                for field in ("team_a_id", "team_b_id")
            ):
                database.player_stats.delete_many({"match_id": object_id})
            success_message = success_message.replace(" added", " updated") if " added" in success_message else success_message
        else:
            database[collection].insert_one(document)
        if collection in {"players", "matches"}:
            refresh_player_rankings()
    except (InvalidId, InvalidOperation, ValueError) as error:
        flash(str(error) or "Check the submitted values and try again.", "error")
        return render_related_form(collection, teams, tournaments, 400, form_record(existing_record, collection))
    except DuplicateKeyError:
        flash("That name or player tag is already in use.", "error")
        return render_related_form(collection, teams, tournaments, 409, form_record(existing_record, collection))
    except PyMongoError:
        app.logger.exception("Failed to create a %s record", collection)
        flash("The record could not be saved. Try again shortly.", "error")
        return render_related_form(collection, teams, tournaments, 503, form_record(existing_record, collection))

    flash(success_message, "success")
    return redirect(url_for("collection_page", collection=collection))


@app.post("/<collection>/<record_id>/delete")
def delete_record(collection, record_id):
    if collection not in COLLECTIONS:
        return "Not found", 404
    try:
        object_id = ObjectId(record_id)
    except InvalidId:
        return "Not found", 404
    if not database_ready():
        flash("This record could not be deleted right now.", "error")
        return redirect(url_for("record_detail", collection=collection, record_id=record_id))
    record = database[collection].find_one({"_id": object_id})
    if record is None:
        return "Not found", 404

    try:
        if collection == "teams":
            player_reference = database.players.find_one({"$or": [{"team_ids": object_id}, {"team_id": object_id}]})
            tournament_reference = database.tournaments.find_one({"team_ids": object_id})
            match_reference = database.matches.find_one({"$or": [{"team_a_id": object_id}, {"team_b_id": object_id}]})
            stat_reference = database.player_stats.find_one({"team_id": object_id})
            if player_reference or tournament_reference or match_reference or stat_reference:
                flash("This team is still linked to players, tournaments, or matches. Remove those links before deleting it.", "error")
                return redirect(url_for("record_detail", collection=collection, record_id=record_id))
        elif collection == "tournaments":
            match_ids = [match["_id"] for match in database.matches.find({"tournament_id": object_id}, {"_id": 1})]
            database.player_stats.delete_many({"match_id": {"$in": match_ids}})
            database.matches.delete_many({"tournament_id": object_id})
        elif collection == "matches":
            database.player_stats.delete_many({"match_id": object_id})
        elif collection == "players":
            database.player_stats.delete_many({"player_id": object_id})
        database[collection].delete_one({"_id": object_id})
        if collection in {"players", "matches", "tournaments"}:
            refresh_player_rankings()
    except PyMongoError:
        app.logger.exception("Failed to delete a %s record", collection)
        flash("The record could not be deleted. Try again.", "error")
        return redirect(url_for("record_detail", collection=collection, record_id=record_id))
    singular_label = {"teams": "Team", "players": "Player", "tournaments": "Tournament", "matches": "Match", "player_stats": "Player stat"}[collection]
    flash(f"{singular_label} deleted.", "success")
    return redirect(url_for("collection_page", collection=collection))


@app.post("/matches/<match_id>/player-stats")
def save_match_player_stats(match_id):
    try:
        match_object_id = ObjectId(match_id)
    except InvalidId:
        return "Not found", 404
    if not database_ready():
        flash("Match stats could not be saved right now.", "error")
        return redirect(url_for("record_detail", collection="matches", record_id=match_id))

    match = database.matches.find_one({"_id": match_object_id})
    if match is None:
        return "Not found", 404
    player_ids = request.form.getlist("stat_player_ids")
    team_ids = request.form.getlist("stat_team_ids")
    try:
        if not player_ids or len(player_ids) != len(team_ids) or len(set(player_ids)) != len(player_ids):
            raise ValueError("Player stat entries are incomplete or duplicated.")
        ensure_indexes()
        match_team_ids = {match.get("team_a_id"), match.get("team_b_id")}
        now = datetime.utcnow()
        for player_id_value, team_id_value in zip(player_ids, team_ids):
            player_id = ObjectId(player_id_value)
            team_id = ObjectId(team_id_value)
            player = database.players.find_one({"_id": player_id})
            if team_id not in match_team_ids or player is None or team_id not in player_team_ids(player):
                raise ValueError("Each player must belong to a team participating in this match.")
            values = {}
            for field in PLAYER_STAT_FIELDS:
                values[field] = int(request.form.get(f"{player_id_value}_{field}", ""))
                if values[field] < 0:
                    raise ValueError("Player stats cannot be negative.")
            database.player_stats.update_one(
                {"player_id": player_id, "match_id": match_object_id},
                {"$set": {**values, "team_id": team_id, "updated_at": now}, "$setOnInsert": {"created_at": now}},
                upsert=True,
            )
    except (InvalidId, ValueError) as error:
        flash(str(error) or "Check the player stats and try again.", "error")
        return redirect(url_for("record_detail", collection="matches", record_id=match_id))
    except PyMongoError:
        app.logger.exception("Failed to save player stats for match %s", match_id)
        flash("Player stats could not be saved. Try again.", "error")
        return redirect(url_for("record_detail", collection="matches", record_id=match_id))

    flash("Match player stats saved.", "success")
    return redirect(url_for("record_detail", collection="matches", record_id=match_id))


@app.route("/data/<collection>")
def collection_page(collection):
    config = COLLECTIONS.get(collection)
    if config is None:
        return "Not found", 404
    records = []
    connected = database_ready()
    if connected:
        try:
            teams = list(database.teams.find().sort("name", 1))
            team_by_id = {team["_id"]: team for team in teams}
            raw_records = list(database[collection].find())
            player_performance_by_id = {}
            if collection == "players":
                player_performance_by_id = refresh_player_rankings()
            if collection == "teams":
                raw_records.sort(key=lambda team: (team.get("name") or "").casefold())
            elif collection == "players":
                raw_records.sort(key=lambda player: player_performance_by_id.get(player["_id"], {}).get("ranking", 999999))
            elif collection == "tournaments":
                raw_records.sort(key=lambda tournament: tournament.get("starts_at", datetime.max))
            elif collection == "player_stats":
                raw_records.sort(key=lambda stat: stat.get("updated_at", datetime.min), reverse=True)
            else:
                raw_records.sort(key=lambda match: match.get("scheduled_at", datetime.max))

            tournament_by_id = {}
            if collection == "matches":
                tournament_ids = [record.get("tournament_id") for record in raw_records if record.get("tournament_id")]
                tournament_by_id = {item["_id"]: item for item in database.tournaments.find({"_id": {"$in": tournament_ids}})}
            player_by_id = {}
            match_by_id = {}
            if collection == "player_stats":
                player_ids = [record.get("player_id") for record in raw_records]
                match_ids = [record.get("match_id") for record in raw_records]
                player_by_id = {item["_id"]: item for item in database.players.find({"_id": {"$in": player_ids}})}
                match_by_id = {item["_id"]: item for item in database.matches.find({"_id": {"$in": match_ids}})}

            for record in raw_records:
                if collection == "players":
                    linked_teams = [team_by_id[team_id] for team_id in player_team_ids(record) if team_id in team_by_id]
                    record["team_names"] = [team.get("name", "Unknown team") for team in linked_teams]
                    record["game_names"] = sorted({team.get("game", "") for team in linked_teams if team.get("game")}) or record.get("games") or ([record["game"]] if record.get("game") else [])
                    record["is_starter"] = bool(record.get("is_starter", False))
                    record["performance"] = player_performance_by_id.get(record["_id"], {})
                    record["ranking"] = record["performance"].get("ranking")
                elif collection == "tournaments":
                    record["team_names"] = [team_by_id[team_id].get("name", "Unknown team") for team_id in record.get("team_ids", []) if team_id in team_by_id]
                elif collection == "player_stats":
                    player = player_by_id.get(record.get("player_id"), {})
                    match = match_by_id.get(record.get("match_id"), {})
                    team_a = team_by_id.get(match.get("team_a_id"), {})
                    team_b = team_by_id.get(match.get("team_b_id"), {})
                    record["player_name"] = player.get("gamer_tag", "Unknown player")
                    record["match_label"] = match.get("round", "Match")
                    record["matchup"] = f"{team_a.get('name', 'Unknown team')} vs {team_b.get('name', 'Unknown team')}"
                elif collection == "matches":
                    team_a = team_by_id.get(record.get("team_a_id"), {})
                    team_b = team_by_id.get(record.get("team_b_id"), {})
                    tournament = tournament_by_id.get(record.get("tournament_id"), {})
                    record["team_a_name"] = team_a.get("name", "Unknown team")
                    record["team_b_name"] = team_b.get("name", "Unknown team")
                    record["tournament_name"] = tournament.get("name", "Unknown tournament")
                    score_a = record.get("team_a_score")
                    score_b = record.get("team_b_score")
                    record["score"] = f"{score_a if score_a is not None else '—'} : {score_b if score_b is not None else '—'}"
                records.append(public_record(record))
        except PyMongoError:
            connected = False
    return render_template("collection.html", collection=collection, config=config, records=records, connected=connected)


@app.route("/<collection>/<record_id>")
def record_detail(collection, record_id):
    if collection not in COLLECTIONS:
        return "Not found", 404
    try:
        object_id = ObjectId(record_id)
    except InvalidId:
        return "Not found", 404
    if not database_ready():
        return render_template("record_detail.html", collection=collection, record=None, connected=False), 503

    record = database[collection].find_one({"_id": object_id})
    if record is None:
        return "Not found", 404
    related = {}
    if collection == "teams":
        refresh_player_rankings()
        team_id = record["_id"]
        players = list(database.players.find({"$or": [{"team_ids": team_id}, {"team_id": team_id}]}).sort("gamer_tag", 1))
        tournaments = list(database.tournaments.find({"team_ids": team_id}).sort("starts_at", 1))
        for tournament in tournaments:
            tournament["matches"] = [
                match_view_record(match)
                for match in database.matches.find({"tournament_id": tournament["_id"]}).sort("scheduled_at", 1)
            ]
        related = {
            "players": [public_record(player) for player in players],
            "tournaments": [public_record(tournament) for tournament in tournaments],
        }
    elif collection == "players":
        team_ids = player_team_ids(record)
        teams = list(database.teams.find({"_id": {"$in": team_ids}}).sort("name", 1))
        performance = refresh_player_rankings().get(record["_id"], {})
        stat_records = list(database.player_stats.find({"player_id": record["_id"]}).sort("updated_at", -1))
        stat_match_ids = [stat.get("match_id") for stat in stat_records]
        stat_matches = {match["_id"]: match for match in database.matches.find({"_id": {"$in": stat_match_ids}})} if stat_match_ids else {}
        match_stats = [
            {
                "match_id": str(stat["match_id"]),
                "match_name": stat_matches.get(stat.get("match_id"), {}).get("round") or "Match",
                **{field: stat.get(field, 0) for field in PLAYER_STAT_FIELDS},
            }
            for stat in stat_records
            if stat.get("match_id") in stat_matches
        ]
        related = {
            "teams": [public_record(team) for team in teams],
            "match_stats": match_stats,
            "stats": {
                "wins": performance.get("wins", 0),
                "losses": performance.get("losses", 0),
                "teams": len(teams),
                "games": sorted({team.get("game", "") for team in teams if team.get("game")}) or record.get("games") or ([record["game"]] if record.get("game") else []),
                "matches": performance.get("matches_played", 0),
                "is_starter": bool(record.get("is_starter", False)),
                "ranking": performance.get("ranking", record.get("ranking")),
                "win_rate": performance.get("win_rate", 0),
                "averages": performance.get("averages", {}),
                "stat_matches": performance.get("stat_matches", 0),
            },
        }
    elif collection == "tournaments":
        teams = list(database.teams.find({"_id": {"$in": record.get("team_ids", [])}}).sort("name", 1))
        raw_matches = list(database.matches.find({"tournament_id": object_id}).sort("scheduled_at", 1))
        matches = [
            match_view_record(match)
            for match in raw_matches
        ]
        for match in matches:
            winner_id = match.get("winner_team_id")
            match["winner_name"] = match["team_a_name"] if winner_id and match.get("team_a_id") == str(winner_id) else match["team_b_name"] if winner_id and match.get("team_b_id") == str(winner_id) else None
        player_stats = list(database.player_stats.find({"match_id": {"$in": [match["_id"] for match in raw_matches]}})) if raw_matches else []
        grouped_stats = {}
        for stat in player_stats:
            group = grouped_stats.setdefault(stat["player_id"], {"count": 0, **{field: 0 for field in PLAYER_STAT_FIELDS}})
            group["count"] += 1
            for field in PLAYER_STAT_FIELDS:
                group[field] += stat.get(field, 0)
        tournament_player_ids = list(grouped_stats)
        tournament_players = {player["_id"]: player for player in database.players.find({"_id": {"$in": tournament_player_ids}})}
        tournament_averages = []
        for player_id, totals in grouped_stats.items():
            player = tournament_players.get(player_id, {})
            tournament_averages.append({
                "player_id": str(player_id),
                "gamer_tag": player.get("gamer_tag", "Unknown player"),
                "matches": totals["count"],
                "averages": {field: round(totals[field] / totals["count"], 1) for field in PLAYER_STAT_FIELDS},
            })
        tournament_averages.sort(key=lambda item: (-item["averages"]["score"], item["gamer_tag"].casefold()))
        related = {"teams": [public_record(team) for team in teams], "matches": matches, "player_averages": tournament_averages}
    elif collection == "player_stats":
        player = database.players.find_one({"_id": record.get("player_id")}) or {}
        match = database.matches.find_one({"_id": record.get("match_id")}) or {}
        team = database.teams.find_one({"_id": record.get("team_id")}) or {}
        related = {
            "player": public_record(player) if player else None,
            "match": public_record(match) if match else None,
            "team": public_record(team) if team else None,
        }
    else:
        team_a = database.teams.find_one({"_id": record.get("team_a_id")}) or {}
        team_b = database.teams.find_one({"_id": record.get("team_b_id")}) or {}
        tournament = database.tournaments.find_one({"_id": record.get("tournament_id")}) or {}
        team_a_players, team_b_players = match_roster_entries(record)
        winner_id = record.get("winner_team_id")
        winner = team_a if winner_id == team_a.get("_id") else team_b if winner_id == team_b.get("_id") else {}
        related = {
            "team_a": public_record(team_a) if team_a else None,
            "team_b": public_record(team_b) if team_b else None,
            "tournament": public_record(tournament) if tournament else None,
            "winner_name": winner.get("name"),
            "team_a_players": team_a_players,
            "team_b_players": team_b_players,
        }

    return render_template("record_detail.html", collection=collection, record=public_record(record), related=related, connected=True)


@app.route("/reports")
def reports():
    counts, connected = get_counts()
    return render_template("reports.html", counts=counts, connected=connected)


@app.route("/about")
def about():
    return render_template("about.html", database_name=DATABASE_NAME, connected=database_ready())


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
