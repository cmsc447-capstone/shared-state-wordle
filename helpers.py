# CMSC 447 - Shared-State Wordle
import random
import re
from db import admin, rows, auth_client
from postgrest.types import CountMethod
from postgrest.exceptions import APIError   # error raised by table queries
from supabase import AuthApiError           # error raised by Supabase Auth calls
from datetime import datetime, timezone

OPEN_STATUS        = ["waiting", "started"] # anything but finished
GAME_TYPE_MATCH     = "match"
GAME_TYPE_INVITE    = "invite"

MAX_GUESSES = 6                 # total guesses in a game, players alternate
WORD_LENGTH = 5
WINNING_FEEDBACK = "G" * WORD_LENGTH  # TODO: TEAM B - confirm the feedback format for a fully correct guess

RESULT_WIN = "win"
RESULT_LOSS = "loss"
RESULT_DRAW = "draw"

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8
DEFAULT_LANGUAGE = "eng" # trigger deafults

""" ERRORS """

class GameNotFound(Exception):
    """No game with that ID"""

class GameConflict(Exception):
    """Your request could not be completed"""

class GameForbidden(Exception):
    """Caller isn't a player in requested game."""

class PlayerNotFound(Exception):
    """No player found with for that ID"""

class NoWordsAvailable(Exception):
    """No words exist in the word table for that language"""

class LanguageInvalid(Exception):
    """That language is not available"""

class InvalidGuess(Exception):
    """Guess is not an accepted word"""

class InvalidAccountCreationInput(Exception):
    """Input for account creation is invalid"""

class DuplicateUsername(Exception):
    """A username is already registered to an account"""

class DuplicateEmail(Exception):
    """An email is already registered to an account"""

""" WORD HELPERS """

def pick_answer_word(language: str) -> str:
    """ Returns a randomly selected for from the word table for language """

    # Total number of words in a language
    count_res = (admin().table("word").select("word", count=CountMethod.exact).eq("language", language).limit(1).execute())
    total = count_res.count or 0
    if total == 0:
        raise NoWordsAvailable(f"There are no words available in '{language}'")

    # Fetch a word at a random position using bounds from total
    offset = random.randrange(total)
    res = (admin().table("word")
           .select("word")
           .eq("language", language)
           .order("word")
           .range(offset, offset)
           .execute())
    data = rows(res)
    if not data:
        raise NoWordsAvailable(f"There are no words available in '{language}'")
    return data[0]["word"]

""" PLAYER HELPERS """

def get_player_language(player_id: str) -> str | None:
    """ Returns a players preferred language and none if no player is found """

    res = (admin()
           .table("player")
           .select("language")
           .eq("player_id", player_id)
           .execute())
    data = rows(res)
    return data[0]["language"] if data else None

def update_player_language(player_id: str, lang_code: str) -> None:
    """ Updates a player's preferred language. Returns whether the update succeeded. """

    try:
        response = (
            admin()
            .table("player")
            .update({"language": lang_code})
            .eq("player_id", player_id)
            .execute()
        )
    except APIError as e:
        if e.code == "23503": # foreign_key_violation
            raise LanguageInvalid(lang_code)
        raise
    if not rows(response): # No row updated since no player was found.
        raise PlayerNotFound(player_id)

def get_open_game(player_id: str) -> dict | None:
    """ Returns that game_id and status if a player is in an unfinished game and
        return None if player has no unfinished games (games_status in OPEN_STATUS)"""

    res = (admin().table("plays")                               # SELECT g.game_id, g.status, g.game_type
           .select("game!inner(game_id, status, game_type)")    # FROM plays AS p JOIN game AS g ON g.game_id = p.game_id
           .eq("player_id", player_id)                          # WHERE p.player_id = player_id
           .in_("game.status", OPEN_STATUS)                     #   AND g.status IN ('waiting', 'started')
           .limit(1)                                            # LIMIT 1
           .execute())
    data = rows(res)
    return data[0]["game"] if data else None

def release_player (player_id: str, join: str | None = None) -> None:
    """ Frees the player to start a different action. This function drops whatever
        the player was waiting on, so that they can join a different game """

    game = get_open_game(player_id)                             # 1. Find the players unfinished games. If the player
    if game is not None:                                        #    has no unfinished games. Then game = None 
        if game["game_id"] == join:                             # 2. If the game they want to leave is same game they
            raise GameConflict("You are already in this game")  #    want to join refuse the request
        if game["status"] != "waiting":                         # 3. If the game they want to leave has a status of
            raise GameConflict("You are already in a game")     #    'started' refuse the request
        try:                                                    # 4. If the game they want to leave hasn't started
            cancel_game(game["game_id"], player_id)             #    and isn't the same game they want to join
        except GameNotFound:                                    #    then cancel the game
            pass
    leave_queue(player_id)

""" MATCHMAKING QUEUE HELPERS """

def in_queue(player_id: str) -> bool:
    """ Returns true is the player is currently listed in the queue """

    res = (admin().table("matchmaking_queue")   # SELECT player_id
           .select("player_id")                 # FROM matchmaking_queue
           .eq("player_id", player_id)          # WHERE player_id = player_id
           .execute())
    return len(rows(res)) > 0

def join_queue(player_id: str, language: str, joined_at: str | None = None) -> None:
    """ Insert the player and their language into the matchmaking queue """

    # Opponents that are removed from the queue but are not successfully placed into a
    # game keep their original joined_at timestamp. If joined_at is none the column's
    # default now() is applied
    ticket = {"player_id": player_id, "language": language}
    if joined_at is not None:
        ticket["joined_at"] = joined_at

    try:
        (admin().table("matchmaking_queue") # INSERT INTO matchmaking_queue
         .insert(ticket)                    # (player_id, language)
         .execute())
    except APIError as e:
        if e.code != "23505": # unique_violation: Insertion failed because player is already in queue
            raise

def leave_queue(player_id: str) -> None:
    """ Removes the player from the matchmaking queue. Their row is deleted from 
        matchmaking_queue table. If no player_id is found in this table nothing
        happens. This function is safe to call even if player_id is not it table """

    (admin().table("matchmaking_queue")     
     .delete()                              # DELETE FROM matchmaking_queue
     .eq("player_id", player_id)            # WHERE player_id = player_id
     .execute())

""" MATCHMAKING GAME HELPERS """

def find_opponent(player_id: str, language: str) -> dict | None:
    """ Finds and assigns an opponet, decided by who has been waiting the the queue 
        the longest """

    db = admin()
    waitlist = rows(db.table("matchmaking_queue")   # SELECT player_id
                    .select("player_id")            # FROM matchmaking_queue
                    .eq("language", language)       # WHERE language = language
                    .neq("player_id", player_id)    #   AND player_id != player_id
                    .order("joined_at")             # ORDER BY joined_at
                    .limit(5)                       # LIMIT 5
                    .execute())
    # Removing the to-be-opponent from the waitlist
    for w in waitlist:
        opponent = rows(db.table("matchmaking_queue")       # DELETE
                        .delete()                           # FROM matchmaking_queue
                        .eq("player_id", w["player_id"])    # WHERE player_id = w.player_id
                        .execute())                         # RETURNING *
        if opponent:
            return opponent[0]
    return None

def match_player(player_id: str) -> dict | None:
    """ Pairs player with the player with with longest waiting time in their language
        if no player is avaible to be matched with the player is placed into the
        queue. If a match is found the started games row is reutrned, otherwise none """

    language = get_player_language(player_id) # returns none if no result if found for player_id
    if language is None:
        raise PlayerNotFound(player_id)
    
    if in_queue(player_id):     # If this player is already in the queue? Return none the player
        return None             # keeps waiting, and their time of remains the same. Otherwise, 
    release_player(player_id)   # release the player first so they can join the queue.

    opponent = find_opponent(player_id, language)   # Look for an opponent if none
    if opponent is None:                            # is found add player_id to queue
        join_queue(player_id, language)
        return None

    # Randomly assign player turn order
    first, second = random.sample([player_id, opponent["player_id"]], 2)

    try:
        return start_match(first, second, language, GAME_TYPE_MATCH)
    except Exception:
        join_queue(opponent["player_id"], opponent["language"], opponent["joined_at"]) 
        raise

def matchmaking_status(player_id: str) -> dict:
    """ Players in queue wait for a match to be found. If a player is still in the
        queue, they comtinue to wait. """

    if in_queue(player_id):
        return {"queued": True, "game_id": None}
    
    game = get_open_game(player_id)
    if game is not None and game["status"] == "started":
        return {"queued": False, "game_id": game["game_id"]}
    return {"queued": False, "game_id": None}

""" INVITE GAME HELPERS """

def create_invite_game(player_id: str) -> dict:
    """ Creates an invite game in the host's langauge. The host is removed from
        matchmaking. Returns the game row with langauge attached """

    language = get_player_language(player_id) # None if no player found
    if language is None:
        raise PlayerNotFound(player_id)

    if get_open_game(player_id) is not None:
        raise GameConflict("You are already in a game")
    leave_queue(player_id) # Removes hosts from queue. Safe to call even if host isn't in queue

    game = insert_game(player_id, language, GAME_TYPE_INVITE)
    game["language"] = language
    return game

def join_invite_game(game_id: str, player_id: str) -> dict:
    """ Join and invite game as P2. If the player who is accepting this invite was
        in the matchmaking queue they are removed from it. """

    game = get_game_row(game_id)
    if game is None:
        raise GameNotFound(game_id) # Match was cancelled
    if game["status"] != "waiting":
        raise GameConflict("This game is already in progress")  # The game has already been set to 'started'
                                                                # another player has already joined the game
    release_player(player_id, join=game_id)         # Once checks pass release the to-be-p2 so they can join the invite game
    return join_second_player(game_id, player_id)   # Seat the second player

def cancel_game(game_id: str, player_id: str) -> None:
    """ Deletes a game that has status 'waiting' only the owner can cancel """
    db = admin()

    game = get_game_row(game_id)
    if game is None:
        raise GameNotFound(game_id)

    # Find the host of the game (player with turn = 1 for invite games)
    host = rows(db.table("plays")       # SELECT player_id
                .select("player_id")    # FROM plays
                .eq("game_id", game_id) # WHERE game_id = game_id
                .eq("turn_order", 1)    #   AND turn_order = 1
                .execute())

    if not host or host[0]["player_id"] != player_id:           # If the player_id does not match the host
        raise GameForbidden(game_id)                            # then they do not have permission to cancel
    if game["status"] != "waiting":                             # the game. Similarly, if the game has status
        raise GameConflict("Unable to cancel an active game")   # 'started' nobody has permission to cancel

    deleted = rows(db.table("game")         # DELETE
                   .delete()                # FROM game
                   .eq("game_id", game_id)  # WHERE game_id = game_id
                   .eq("status", "waiting") #   AND status = 'waiting'
                   .execute())

    if not deleted:                                             # If the game status is updated to 'started' between when we
        raise GameConflict("Unable to cancel an active game")   # checked permissions and took action then deletion will fail

""" PLAYER TWO HELPERS """

def join_second_player(game_id: str, player_id: str) -> dict:
    """ Writes the second player into the game. Once a game has two player then
        the game status is upgraded to 'started'. """

    db = admin()
    try:
        (db.table("plays")                                                      # INSERT INTO plays
         .insert({"game_id": game_id, "player_id": player_id, "turn_order": 2}) # (game_id, player_id, turn_order)
         .execute())
    except APIError as e: # Insertions failed 
        if e.code == "23505": # unique_violation
            raise GameConflict("This game is full") # Race case: Since game has not yet been set to 'started'. When two players
        raise                                       # join an invite at the same time, one of the insertions will fail.

    updated = rows(db.table("game")                 # UPDATE game
                   .update({"status": "started"})   # SET status 'started'
                   .eq("game_id", game_id)          # WHERE game_id = game_id
                   .eq("status", "waiting")         #   AND status = 'waiting'
                   .execute())
    if not updated: # This happens when the match is cancelled while P2 is joinging
        if get_game_row(game_id) is None:
            raise GameNotFound(game_id) # Match was cancelled
    return updated[0]

""" GAME HELPERS """ 

def start_match(first: str, second: str, language: str, game_type: str) -> dict:
    """ Starts a match betweeb two players that are paired. The turn order of the
        players is decided by the function who called this one. player_a -> 1, and
        player_b -> 2. The game is set to 'started once the second player has been
        seated """

    game = insert_game(first, language, game_type)

    try:
        return join_second_player(game["game_id"], second)
    except Exception: # If joining a second player fails 
        (admin().table("game")              # DELETE
         .delete()                          # FROM game
         .eq("game_id", game["game_id"])    # WHERE game_id = game_id
         .execute())
        raise

def get_game_row(game_id: str) -> dict | None:
    """ Returns the game row data (game_id, status, created_at, ended_at, game_type)
        , returns none if no game row is found """

    res = (admin().table("game")    # SELECT *
           .select("*")             # FROM game
           .eq("game_id", game_id)  # WHERE game_id = game_id
           .execute())
    data = rows(res)
    return data[0] if data else None

def insert_game(player_id: str, language: str, game_type: str) -> dict:
    """ Inserts a game into game table. Adds the player with turn order 1 to the
        plays table. Player two gets added with join_second_player(). game_type
        describes the type of game: match, invite, bot"""

    db = admin()

    game = rows(db.table("game")
                .insert({"status": "waiting", "game_type": game_type})
                .execute())[0]
    game_id = game["game_id"] # game_id is generated randomly by Postgres with gen_random_uuid()

    try:
        word = pick_answer_word(language)
        (db.table("answer")                                                         # INSERT INTO answer
         .insert({"game_id": game_id, "word": word, "language": language})          # (game_id, word, langauge)
         .execute())
        (db.table("plays")                                                          # INSERT INTO plays
         .insert({"game_id": game_id, "player_id": player_id, "turn_order": 1})     # (game_id, player_id, turn_order)
         .execute())
    except Exception:
        # Since these inserts happen sequentially and not in a
        # single transaction upon failure we must undo the game
        (db.table("game")           # DELETE
         .delete()                  # FROM game
         .eq("game_id", game_id)    # WHERE game_id = game_id
         .execute())
        raise
    return game

def whose_turn(players: list[dict], guesses: list[dict]) -> str | None:
    """ P1 will always go first, then turns will alternate. """
    next_order = len(guesses) % 2 + 1
    for p in players:
        if p["turn_order"] == next_order:
            return p["player_id"]
    return None # Player 2 hasn't joined yet

def get_game_state(game_id: str, player_id: str) -> dict:
    """ Returns the game state. The answer word is not returned until the game status 
        as been set the 'finished'. """
    db = admin()

    game = get_game_row(game_id)
    if game is None:
        raise GameNotFound(game_id)

    # players, with username pulled from the player table via FK
    plays = rows(db.table("plays")                                              # SELECT player_id, turn_order, results, player(username)
                 .select("player_id, turn_order, results, player(username)")    # FROM plays
                 .eq("game_id", game_id)                                        # WHERE game_id == game_id
                 .order("turn_order")                                           # ORDER BY turn_order
                 .execute())
    if player_id not in {p["player_id"] for p in plays}:
        raise GameForbidden(game_id)

    players = [{"player_id": p["player_id"],
                "username": (p.get("player") or {}).get("username"),
                "turn_order": p["turn_order"],
                "result": p["results"]}
                for p in plays]

    finished = game["status"] == "finished"

    answer = rows(db.table("answer")
                  .select("language, word" if finished else "language")
                  .eq("game_id", game_id)
                  .execute())

    guesses = rows(db.table("guess")
                   .select("attempt_num, player_id, word, feedback, made_at")
                   .eq("game_id", game_id)
                   .order("made_at")
                   .execute())

    state = {
        "game_id": game["game_id"],
        "status": game["status"],
        "game_type": game["game_type"],
        "created_at": game["created_at"],
        "ended_at": game["ended_at"],
        "language": answer[0]["language"],
        "players": players,
        "guesses": guesses,
        "current_turn": whose_turn(players, guesses) if game["status"] == "started" else None,
    }
    if finished:
        state["answer"] = answer[0]["word"]
    return state

""" USER ACCOUNT HELPERS """

def check_credentials(username: str, email: str, password: str) -> None:
    """ Checks that credential fields satisfy requirements. Raises
        InvalidAccountCreationInput for the first violation ranked by
         username -> email -> password """

    if not USERNAME_RE.match(username):
        raise InvalidAccountCreationInput("Invalid username (characters or formatting not allowed)")
    if not EMAIL_RE.match(email):
        raise InvalidAccountCreationInput("Invalid email (characters or formatting not allowed)")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise InvalidAccountCreationInput("Password is too weak")

def _escape_like(text: str) -> str:
    # In ilike, "_" and "%" are wildcards. Escape them so "a_b" doesn't match "axb"
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

def username_taken(username: str) -> bool:
    """ Returns whether a player has already claimed the username, ingnores
        the upper/lower """

    res = (admin().table("player")
           .select("player_id")
           .ilike("username", _escape_like(username))
           .limit(1)
           .execute())
    return bool(rows(res))

def user_account_creation(username: str, email: str, password: str, lang_code: str = DEFAULT_LANGUAGE) -> dict:
    """ Creats a Supabase Auth user and its player row (automatically) by
        the trigger. Returns the player_id and username. Checks credentials
        match REGEX, protects against duplicate: usernames, emails, and
        lang_code. """

    check_credentials(username, email, password)
    if username_taken(username):
        raise DuplicateUsername(username)

    db = admin()

    # on_auth_user_created trigger will automatically insert the player row
    # in the SAME transaction, intakes the username from user_metadata. If
    # insertion fails, Auth user is rolled back
    try:
        auth_result = db.auth.admin.create_user({
            "email": email,
            "password": password,
            "email_confirm": True,                      # skip the confirmation email
            "user_metadata": {"username": username},
        })
    except AuthApiError as e:           # AuthApiError NOT APIERROR
        if e.code == "email_exists":
            raise DuplicateEmail(email)
        if e.code == "weak_password":
            raise InvalidAccountCreationInput("Password is too weak")
        # Only when the trigger insertion fails. Only occures when the username is taken
        # happens if two signups happen at the same time (race case)
        if username_taken(username):
            raise DuplicateUsername(username)
        raise

    player_id = auth_result.user.id

    # Only update language when it doesn't match default (eng) handled by trigger
    if lang_code != DEFAULT_LANGUAGE:
        try:
            update_player_language(player_id, lang_code)
        except Exception:
            db.auth.admin.delete_user(player_id) # ROLLBACK
            raise

    return {"player_id": player_id, "username": username}

""" USER AND TOKEN ROUTES """

def refresh_user_session(refresh_token: str) -> dict | None:
    """ Uses a user refresh token to refresh their token. If the
        refresh_token is invalid None is returned."""

    try:
        auth_response = auth_client().auth.refresh_session(refresh_token)
    except Exception:
        return None

    if auth_response.session is None:
        return None

    return {
        "access_token": auth_response.session.access_token,
        "refresh_token": auth_response.session.refresh_token,
        "expires_at": auth_response.session.expires_at  
    }

def verify_user(username: str, password: str) -> dict | None:
    """ Verifies a user's username and password using Supabase Auth.
        Returns user information and session tokens if authentication succeeds.
        Returns None if verification fails.
    """

    db = admin()
    # Find the user's email using their username
    response = (
        db.table("player")
        .select("player_id, username")
        .eq("username", username)
        .maybe_single()
        .execute()
    )
    
    if response is None or not isinstance(response.data, dict):
        return None

    row = response.data
    player_id = str(row["player_id"])
    db_username = str(row["username"])

    # Retrieve the user's email from Supabase Auth
    auth_user = admin().auth.admin.get_user_by_id(player_id)
    email = auth_user.user.email
    if not email:
        return None

    # Authenticate with Supabase Auth
    try:
        auth_response = auth_client().auth.sign_in_with_password({
            "email": email,
            "password": password,
        })
    except Exception:
        return None

    if auth_response.user is None or auth_response.session is None:
        return None
    
    return {
        "user_id": auth_response.user.id,
        "username": db_username,
        "access_token": auth_response.session.access_token,
        "refresh_token": auth_response.session.refresh_token,
        "expires_at": auth_response.session.expires_at
    }

def all_game_ids(player_id: str) -> list[str]:
    """ Get the game IDs of all the games that play has
        participated in. """

    games = (admin().table("plays")             # SELECT game_id
             .select("game_id")                 # FROM plays
             .eq("player_id", player_id)        # WHERE player_id = player_id
             .execute())
    return [g["game_id"] for g in rows(games)]

def compile_history(player_id: str) -> dict | None:
    """ Compiles the players complete game history, newest game first. Every
        game has the same fields as get_game_state (the answer only appears
        once the game is finished) plus:
            winner: player_id of the winner, None for a draw or unfinished game
            result: this player's win/loss/draw, None until the game is finished
        Returns None if the player has not played any games """

    games = all_game_ids(player_id)
    if not games:
        return None

    history = []
    for game_id in games:
        try:
            state = get_game_state(game_id, player_id)
        except GameNotFound: # This happens if a game was cancelled between the time that game was
            continue         # read and getting the game state was processed. Not an error.

        # From the players list in state find who won + format
        state["winner"] = next((p["player_id"] for p in state["players"] if p["result"] == RESULT_WIN), None)

        # For the player determine their result, "win", "loss", "draw" or None
        state["result"] = next(p["result"] for p in state["players"] if p["player_id"] == player_id)

        history.append(state) # Add the game to history

    # History is sorted chronologically, newest games first.
    history.sort(key=lambda s: datetime.fromisoformat(s["created_at"]), reverse=True)

    return {"player_id": player_id, "games": history}

""" GUESS HELPERS """

def is_well_formed_guess(guess) -> bool:
    """ True only for a string of exactly WORD_LENGTH letters. Rejects numbers,
        symbols, empty and incomplete words before the database is queried """

    return isinstance(guess, str) and len(guess) == WORD_LENGTH and guess.isalpha()

def is_valid_word(word: str, language: str) -> bool:
    """ Returns true if the word exists in the word table for that language """

    res = (admin().table("word")
           .select("word")
           .eq("word", word)
           .eq("language", language)
           .limit(1)
           .execute())
    return len(rows(res)) > 0

def evaluate_guess(guess: str, target: str) -> dict:
    """ TODO: TEAM B - replace this stub with Team B's module. Expected return:
        {"valid": True, "feedback": "GBBBG"} or {"valid": False, "message": "..."} """

    if len(guess) != WORD_LENGTH or not guess.isalpha():
        return {"valid": False, "message": "Guess must be a 5-letter word"}
    feedback = "".join("G" if g == t else "B" for g, t in zip(guess, target))
    return {"valid": True, "feedback": feedback}

def insert_guess(game_id: str, player_id: str, word: str, feedback: str, attempt_num: int, language: str) -> dict:
    """ Records a single guess. The language of guess must match the game's
        answer row """

    try:
        inserted = rows(admin().table("guess")
                        .insert({"game_id": game_id,
                                 "attempt_num": attempt_num,
                                 "player_id": player_id,
                                 "word": word,
                                 "language": language,
                                 "feedback": feedback})
                        .execute())
    except APIError as e:
        if e.code == "23505":  # unique_violation: another guess already took this attempt_num (double-click)
            raise GameConflict("A guess was just submitted, try again")
        raise

    if not inserted:
        raise GameConflict("Your guess could not be recorded")
    return inserted[0]

def finish_game(game_id: str, player_ids: list[str], winner_id: str | None = None) -> None:
    """ Ends a game. Writes plays.results for every player (win for the winner,
        loss for the other player, draw for everyone if there is no winner), then
        marks the game finished and stamps ended_at """

    db = admin()
    for pid in player_ids:
        if winner_id is None:
            result = RESULT_DRAW
        else:
            result = RESULT_WIN if pid == winner_id else RESULT_LOSS
        (db.table("plays")                  # UPDATE plays
         .update({"results": result})       # SET results = result
         .eq("game_id", game_id)            # WHERE game_id = game_id
         .eq("player_id", pid)              #   AND player_id = pid
         .execute())

    (db.table("game")
     .update({"status": "finished", "ended_at": datetime.now(timezone.utc).isoformat()})
     .eq("game_id", game_id)
     .eq("status", "started")
     .execute())

def submit_guess(game_id: str, player_id: str, guess: str) -> dict:
    """ Validates and records a guess. Raises InvalidGuess (malformed or not a
        word), GameNotFound, GameForbidden (not a player) or GameConflict (game not
        started / already over / not your turn / double-click). Ends the game on a
        win or when the last guess is used """

    if not is_well_formed_guess(guess):
        raise InvalidGuess(f"Guess must be a {WORD_LENGTH}-letter word")

    db = admin()

    game = get_game_row(game_id)
    if game is None:
        raise GameNotFound(game_id)

    players = rows(db.table("plays")
                   .select("player_id, turn_order")
                   .eq("game_id", game_id)
                   .order("turn_order")
                   .execute())
    if player_id not in {p["player_id"] for p in players}:
        raise GameForbidden(game_id)
    if game["status"] == "finished":
        raise GameConflict("This game is already over")
    if game["status"] != "started":
        raise GameConflict("This game is not in progress")

    guesses = rows(db.table("guess")
                   .select("attempt_num, feedback")
                   .eq("game_id", game_id)
                   .execute())
    # The guesses decide whether the game is over, not game.status. The status is
    # only updated after the last guess is written, so it can lag behind briefly
    if len(guesses) >= MAX_GUESSES or any(g["feedback"] == WINNING_FEEDBACK for g in guesses):
        raise GameConflict("This game is already over")
    if whose_turn(players, guesses) != player_id:
        raise GameConflict("It is not your turn")

    answer = rows(db.table("answer")
                  .select("word, language")
                  .eq("game_id", game_id)
                  .execute())
    if not answer:
        raise GameNotFound(game_id)
    target, language = answer[0]["word"], answer[0]["language"]

    # English words are stored in lowercase, so accept any capitalisation there.
    # Spanish guesses are left exactly as typed: a capital A/E/I/O/U/N marks an accent.
    if language == "eng":
        guess = guess.lower()

    if not is_valid_word(guess, language):
        raise InvalidGuess("Not a valid word")

    result = evaluate_guess(guess, target)  # TODO: TEAM B - call Team B's module here
    if not result["valid"]:
        raise InvalidGuess(result["message"])

    # attempt_num comes from the same read as the turn check, so two simultaneous
    # requests collide on the database's unique key instead of both succeeding
    row = insert_guess(game_id, player_id, guess, result["feedback"], len(guesses) + 1, language)

    won = result["feedback"] == WINNING_FEEDBACK  # TODO: TEAM B - confirm the winning feedback format
    game_over = won or row["attempt_num"] >= MAX_GUESSES
    if game_over:
        finish_game(game_id, [p["player_id"] for p in players], player_id if won else None)

    return {"game_id": game_id,
            "guess": row["word"],
            "feedback": row["feedback"],
            "attempt_num": row["attempt_num"],
            "game_over": game_over}