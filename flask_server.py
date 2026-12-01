# CMSC 447 - Shared-State Wordle
# Created: 10/11/26

import os
from flask import Flask, jsonify, request, g
from werkzeug.exceptions import HTTPException
from auth import require_user
import helpers

# IMPORT GAME CLASS
# IMPORT PLAYER/USER CLASS
# IMPORT GUESS CLASS
# IMPORT TEAM B's MODULE

app = Flask(__name__)
# This might change once we deploy
# with gunicorn but it also might not...
@app.errorhandler(HTTPException)
def handle_http_error(e):
    return jsonify({"error": e.name}), e.code
app.secret_key = os.getenv("FLASK_SECRET_KEY")

# Request to create account
# TODO: @app.route("/users", methods=["POST"])

# Request to login
@app.route("/users/login", methods=["POST"])
def login():
    data = request.get_json()

    username = data.get("username")
    password = data.get("password")

    user = helpers.verify_user(username, password)

    if user is None:
        return jsonify({"error": "Invalid username or password"}), 401

    return jsonify(user), 200

# Request to get user's history
# TODO: @app.route("/users/<username>/history", methods=["POST"])

# Request to change user language preference
@app.route("/users/edit/language", methods=["POST"])
@require_user()
def config_lang():
    data = request.get_json()

    # Check that the JSON recieved is structured as expected
    if not isinstance(data, dict) or not isinstance(data.get("lang_code"), str): 
        return jsonify({"error": "Missing language code"}), 400
    
    try:
        helpers.update_player_language(g.user.id, data["lang_code"])
    except helpers.LanguageInvalid:
        return jsonify({"error": "Invalid language code"}), 400
    except helpers.PlayerNotFound:
        return jsonify({"error": "No player found for this account"}), 404
    return jsonify({"lang_code": data["lang_code"]}), 200

""" GAME MANAGEMENT ROUTES """

# Request to get a game's state
@app.route("/games/<uuid:game_id>", methods=["GET"])
@require_user()
def get_game_state(game_id):
    try:
        state = helpers.get_game_state(str(game_id), g.user.id)
    except helpers.GameNotFound:
        return jsonify({"error": "Game not found"}), 404
    except helpers.GameForbidden:
        return jsonify({"error": "You did not play in this game"}), 403
    return jsonify(state), 200

""" MATCHMAKING ROUTES """

# Request to be matched against another player
@app.route("/games/match", methods=["POST"])
@require_user()
def join_matchmaking():
    try:
        game = helpers.match_player(g.user.id)
    except helpers.PlayerNotFound:
        return jsonify({"error": "No player found for this account"}), 404
    except helpers.GameConflict as e:
        return jsonify({"error": str(e)}), 409

    if game is None:
        return jsonify({"queued": True, "game_id": None}), 202
    return jsonify({"queued": False, "game_id": game["game_id"]}), 201

# Request to leave matchmaking
@app.route("/games/match", methods=["DELETE"])
@require_user()
def leave_matchmaking():
    helpers.leave_queue(g.user.id)
    return jsonify(), 204 # Always returns the same result where or not player was queued

# Request to check in on matchmaking status.
@app.route("/games/match", methods={"GET"})
@require_user()
def get_matchmaking_status():
    return jsonify(helpers.matchmaking_status(g.user.id)), 200

""" INVITE ROUTES """

# Request to create an invite game
@app.route("/games", methods=["POST"])
@require_user()
def create_invite():
    try:
        game = helpers.create_invite_game(g.user.id)
    except helpers.PlayerNotFound:
        return jsonify({"error": "No player found for this account"}), 404
    except helpers.GameConflict as e:
        return jsonify({"error": str(e)}), 409

    return jsonify({"game_id": game["game_id"],
                    "status": game["status"],
                    "language": game["language"],
                    }), 201

# Request to cancel an invite game
@app.route("/games/<uuid:game_id>", methods=["DELETE"])
@require_user()
def cancel_game(game_id):
    try:
        helpers.cancel_game(str(game_id), g.user.id)
    except helpers.GameNotFound:
        return jsonify({"error": "Game not fonud"}), 404
    except helpers.GameForbidden:
        return jsonify({"error": "Only the host can canel this game"}), 403
    except helpers.GameConflict as e:
        return jsonify({"error": str(e)}), 409
    return jsonify(), 204

# Request to join an invite game
@app.route("/games/<uuid:game_id>/join", methods=["POST"])
@require_user()
def join_game(game_id):
    try:
        game = helpers.join_invite_game(str(game_id), g.user.id)
    except helpers.GameNotFound:
        return jsonify({"error": "Game not found"}), 404
    except helpers.GameConflict as e:
        return jsonify({"error": str(e)}), 409

    return jsonify({"game_id": game["game_id"],
                    "status": game["status"],
                    "turn_order": 2,
                    }), 200

""" GAMEPLAY ROUTES """

# Request to submit a guess
@app.route("/games/<uuid:game_id>/guess", methods=["POST"])
@require_user()
def submit_guess(game_id):
    data = request.get_json(silent=True)

    # Check that the JSON received is structured as expected (same pattern as config_lang)
    if not isinstance(data, dict) or not isinstance(data.get("guess"), str) or not data["guess"].strip():
        return jsonify({"error": "Guess is required"}), 400

    try:
        result = helpers.submit_guess(str(game_id), g.user.id, data["guess"].strip().lower())
    except helpers.GameNotFound:
        return jsonify({"error": "Game not found"}), 404
    except helpers.GameForbidden:
        return jsonify({"error": "You did not play in this game"}), 403
    except helpers.GameConflict as e:
        return jsonify({"error": str(e)}), 409
    except helpers.InvalidGuess as e:
        return jsonify({"error": str(e)}), 400

    return jsonify(result), 201

if __name__ == "__main__":
    app.run(debug=True)
import re
from flask import request, jsonify
from supabase import AuthApiError          # error raised by Supabase Auth calls
from postgrest.exceptions import APIError  # error raised by table queries
from db import admin

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8


def _escape_like(text: str) -> str:
    # In ilike, "_" and "%" are wildcards. Escape them so "a_b" doesn't match "axb".
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@app.route("/users", methods=["POST"])
def create_account():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    language = data.get("preferred_language_code", "en")

    # --- Validate input ---
    if not USERNAME_RE.match(username):
        return jsonify({
            "error": "Username must be 3-20 characters: letters, numbers, underscores"
        }), 400
    if not EMAIL_RE.match(email):
        return jsonify({"error": "A valid email is required"}), 400
    if len(password) < MIN_PASSWORD_LENGTH:
        return jsonify({
            "error": f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
        }), 400

    supabase = admin()

    # --- Is the username taken? ---
    try:
        existing = (
            supabase.table("player")
            .select("player_id")
            .ilike("username", _escape_like(username))
            .limit(1)
            .execute()
        )
    except Exception:
        return jsonify({"error": "Database error"}), 500

    if existing.data:
        return jsonify({"error": "Username already taken"}), 409

    # --- Step 1: create the Auth user (Supabase hashes the password) ---
    try:
        auth_result = supabase.auth.admin.create_user({
            "email": email,
            "password": password,
            "email_confirm": True,   # skip the confirmation email
        })
    except AuthApiError as e:
        if e.code == "email_exists":
            return jsonify({"error": "Email already registered"}), 409
        if e.code == "weak_password":
            return jsonify({"error": "Password is too weak"}), 400
        return jsonify({"error": "Account creation failed"}), 500
    except Exception:
        return jsonify({"error": "Account creation failed"}), 500

    user_id = str(auth_result.user.id)

    # --- Step 2: save the player row, using the Auth id as player_id ---
    try:
        supabase.table("player").insert({
            "player_id": user_id,
            "username": username,
            "preferred_language_code": language,
        }).execute()
    except Exception as e:
        # The Auth user now has no player row, so remove it to avoid orphans
        try:
            supabase.auth.admin.delete_user(user_id)
        except Exception:
            pass

        code = getattr(e, "code", None)
        if code == "23505":    # unique_violation: someone grabbed the username first
            return jsonify({"error": "Username already taken"}), 409
        if code == "23503":    # foreign_key_violation: bad language code
            return jsonify({"error": "Unknown language code"}), 400
        return jsonify({"error": "Account creation failed"}), 500

    return jsonify({
        "error": "Account created",
        "player_id": user_id,
        "username": username,
    }), 201