# CMSC 447 - Shared-State Wordle
# Created: 11/2/26

import os
from flask import Flask, jsonify, request, g
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from auth import require_user
import helpers

# IMPORT GAME CLASS
# IMPORT PLAYER/USER CLASS
# IMPORT GUESS CLASS
# IMPORT TEAM B's MODULE

app = Flask(__name__)

CORS(
    app,
    origins=[o.strip().rstrip("/") for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()],
    allow_headers=["Authorization", "Content-Type"],
)

@app.errorhandler(HTTPException)
def handle_http_error(e):
    return jsonify({"error": e.name}), e.code
app.secret_key = os.getenv("FLASK_SECRET_KEY")

""" USER ACCOUNT MANAGEMENT ROUTES """

@app.route("/users/refresh", methods=["POST"])
def refresh():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("refresh_token"), str):
        return jsonify({"error": "Missing refresh token"}), 400

    session = helpers.refresh_user_session(data["refresh_token"])
    if session is None:
        return jsonify({"error": "Invalid refresh token"}), 401
    return jsonify(session), 200

# Request to create account
@app.route("/users", methods=["POST"])
def create_account():
    data = request.get_json(silent=True)

    # Check that the JSON received is structured as expected
    if not isinstance(data, dict):
        return jsonify({"error": "Missing account details"}), 400
    username = data.get("username")
    email = data.get("email")
    password = data.get("password")
    lang_code = data.get("lang_code", helpers.DEFAULT_LANGUAGE)
    if not (isinstance(username, str) and isinstance(email, str) and isinstance(password, str)):
        return jsonify({"error": "Username, email and password are required"}), 400
    if not isinstance(lang_code, str):
        return jsonify({"error": "Unknown language code"}), 400

    try:
        result = helpers.user_account_creation(username.strip(), email.strip().lower(), password, lang_code)
    except helpers.InvalidAccountCreationInput as e:
        return jsonify({"error": str(e)}), 400
    except helpers.LanguageInvalid:
        return jsonify({"error": "Unknown language code"}), 400
    except helpers.DuplicateUsername:
        return jsonify({"error": "Username already taken"}), 409
    except helpers.DuplicateEmail:
        return jsonify({"error": "Email already registered"}), 409

    return jsonify(result), 201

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
@app.route("/users/history", methods=["POST"])
@require_user()
def user_history():
    history = helpers.compile_history(g.user.id)

    # If the player has not yet played in any games then
    # their history is an empty list. Not an error.
    if history is None:
        return jsonify({"player_id": g.user.id, "games": []}), 200
    return jsonify(history), 200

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
        return jsonify({"error": "Game not found"}), 404
    except helpers.GameForbidden:
        return jsonify({"error": "Only the host can cancel this game"}), 403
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
        result = helpers.submit_guess(str(game_id), g.user.id, data["guess"].strip())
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