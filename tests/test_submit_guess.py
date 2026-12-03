import uuid
import pytest
import helpers
from concurrent.futures import ThreadPoolExecutor
from flask_server import app as flask_app

# ---------- ROUTE CALLERS (match test_matchmaking.py) ----------

def create_invite(client, player):
    return client.post("/games", headers=player["headers"])

def join_invite(client, player, game_id):
    return client.post(f"/games/{game_id}/join", headers=player["headers"])

def submit_guess(client, player, game_id, word):
    return client.post(f"/games/{game_id}/guess", json={"guess": word}, headers=player["headers"])

def _start_invite_game(client, host, guest):
    r = create_invite(client, host)
    assert r.status_code == 201, r.get_json()
    game_id = r.get_json()["game_id"]
    r2 = join_invite(client, guest, game_id)
    assert r2.status_code == 200, r2.get_json()
    return game_id

# ---------- DATABASE HELPERS ----------

def _get_guesses(db, db_rows, game_id):
    return db_rows(db.table("guess").select("*").eq("game_id", game_id).execute())

def _answer(db, db_rows, game_id):
    return db_rows(db.table("answer").select("word, language").eq("game_id", game_id).execute())[0]

def _results(db, db_rows, game_id):
    res = db_rows(db.table("plays").select("player_id, results").eq("game_id", game_id).execute())
    return {r["player_id"]: r["results"] for r in res}

def _reopen(db, game_id):
    """ Puts the status back to 'started' to mimic the gap before finish_game runs """
    db.table("game").update({"status": "started", "ended_at": None}).eq("game_id", game_id).execute()

def _other_word(db, db_rows, answer):
    """ A real dictionary word that is not the answer """
    res = db_rows(db.table("word")
                  .select("word")
                  .eq("language", answer["language"])
                  .neq("word", answer["word"])
                  .limit(50)
                  .execute())
    for r in res:
        if len(r["word"]) == 5 and r["word"].isalpha():
            return r["word"]
    pytest.skip("Dictionary needs a second 5-letter word in this language")

def _play_to_the_limit(client, sofia, grace, db, db_rows, game_id):
    word = _other_word(db, db_rows, _answer(db, db_rows, game_id))
    players = [sofia, grace]
    for i in range(helpers.MAX_GUESSES):
        r = submit_guess(client, players[i % 2], game_id, word)
        assert r.status_code == 201, r.get_json()
    return r, word

# ---------- BASIC REQUEST CHECKS ----------

def test_not_logged_in(client):
    r = client.post(f"/games/{uuid.uuid4()}/guess", json={"guess": "stone"})
    assert r.status_code == 401

def test_game_not_found(client, sofia):
    r = submit_guess(client, sofia, uuid.uuid4(), "stone")
    assert r.status_code == 404
    assert r.get_json() == {"error": "Game not found"}

def test_missing_guess(client, sofia, grace):
    game_id = _start_invite_game(client, sofia, grace)
    r = client.post(f"/games/{game_id}/guess", json={}, headers=sofia["headers"])
    assert r.status_code == 400
    assert r.get_json() == {"error": "Guess is required"}

@pytest.mark.parametrize("bad", [5, 55555, ["stone"], None, True])
def test_non_string_guess(client, sofia, grace, bad):
    game_id = _start_invite_game(client, sofia, grace)
    r = client.post(f"/games/{game_id}/guess", json={"guess": bad}, headers=sofia["headers"])
    assert r.status_code == 400

@pytest.mark.parametrize("body", [5, [], "stone", ["stone"]])
def test_body_that_is_not_an_object_is_rejected(client, sofia, grace, body):
    game_id = _start_invite_game(client, sofia, grace)
    r = client.post(f"/games/{game_id}/guess", json=body, headers=sofia["headers"])
    assert r.status_code == 400
    assert r.get_json() == {"error": "Guess is required"}

# ---------- WORD VALIDATION ----------

@pytest.mark.parametrize("word", ["a", "abc", "stonee", "55555", "ab!de", "ab de", "-----"])
def test_malformed_guess_is_rejected(client, sofia, grace, db, db_rows, word):
    game_id = _start_invite_game(client, sofia, grace)
    r = submit_guess(client, sofia, game_id, word)
    assert r.status_code == 400
    assert r.get_json() == {"error": "Guess must be a 5-letter word"}
    assert _get_guesses(db, db_rows, game_id) == []

@pytest.mark.parametrize("word", ["ABCDE", "acbde"])
def test_word_not_in_dictionary_is_rejected(client, sofia, grace, db, db_rows, word):
    game_id = _start_invite_game(client, sofia, grace)
    r = submit_guess(client, sofia, game_id, word)
    assert r.status_code == 400
    assert r.get_json() == {"error": "Not a valid word"}
    assert _get_guesses(db, db_rows, game_id) == []

# ---------- WHO MAY GUESS, AND WHEN ----------

def test_not_a_player(client, sofia, grace, julia):
    game_id = _start_invite_game(client, sofia, grace)
    r = submit_guess(client, julia, game_id, "stone")
    assert r.status_code == 403

def test_game_not_started(client, sofia):
    r = create_invite(client, sofia)
    game_id = r.get_json()["game_id"]
    r = submit_guess(client, sofia, game_id, "stone")
    assert r.status_code == 409
    assert r.get_json() == {"error": "This game is not in progress"}

def test_turn_order(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    word = _other_word(db, db_rows, _answer(db, db_rows, game_id))
    r = submit_guess(client, grace, game_id, word)  # sofia is turn 1
    assert r.status_code == 409
    assert r.get_json() == {"error": "It is not your turn"}
    assert _get_guesses(db, db_rows, game_id) == []

# ---------- RECORDING GUESSES ----------

def test_valid_guess_is_recorded(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    word = _other_word(db, db_rows, _answer(db, db_rows, game_id))
    r = submit_guess(client, sofia, game_id, word)
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert body["game_id"] == game_id
    assert body["guess"] == word
    assert body["attempt_num"] == 1
    assert body["game_over"] is False

    rows = _get_guesses(db, db_rows, game_id)
    assert len(rows) == 1
    assert rows[0]["player_id"] == sofia["player_id"]
    assert rows[0]["word"] == word
    assert rows[0]["feedback"] == body["feedback"]

def test_turns_alternate_and_attempt_num_increments(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    word = _other_word(db, db_rows, _answer(db, db_rows, game_id))
    assert submit_guess(client, sofia, game_id, word).get_json()["attempt_num"] == 1
    assert submit_guess(client, grace, game_id, word).get_json()["attempt_num"] == 2
    assert submit_guess(client, sofia, game_id, word).get_json()["attempt_num"] == 3

# ---------- ENDING THE GAME ----------

def test_correct_guess_finishes_game_and_sets_results(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    answer = _answer(db, db_rows, game_id)
    r = submit_guess(client, sofia, game_id, answer["word"])
    assert r.status_code == 201, r.get_json()
    assert r.get_json()["game_over"] is True

    game = helpers.get_game_row(game_id)
    assert game["status"] == "finished"
    assert game["ended_at"] is not None

    results = _results(db, db_rows, game_id)
    assert results[sofia["player_id"]] == helpers.RESULT_WIN
    assert results[grace["player_id"]] == helpers.RESULT_LOSS

    r = submit_guess(client, grace, game_id, answer["word"])
    assert r.status_code == 409

def test_second_player_can_win(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    answer = _answer(db, db_rows, game_id)
    other = _other_word(db, db_rows, answer)
    assert submit_guess(client, sofia, game_id, other).status_code == 201
    r = submit_guess(client, grace, game_id, answer["word"])
    assert r.status_code == 201, r.get_json()
    assert r.get_json()["game_over"] is True

    results = _results(db, db_rows, game_id)
    assert results[grace["player_id"]] == helpers.RESULT_WIN
    assert results[sofia["player_id"]] == helpers.RESULT_LOSS

def test_game_ends_in_a_draw_after_max_guesses(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    r, _ = _play_to_the_limit(client, sofia, grace, db, db_rows, game_id)
    assert r.get_json()["game_over"] is True

    game = helpers.get_game_row(game_id)
    assert game["status"] == "finished"
    assert game["ended_at"] is not None
    assert len(_get_guesses(db, db_rows, game_id)) == helpers.MAX_GUESSES

    results = _results(db, db_rows, game_id)
    assert results[sofia["player_id"]] == helpers.RESULT_DRAW
    assert results[grace["player_id"]] == helpers.RESULT_DRAW

def test_guess_after_max_guesses_is_rejected(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    _, word = _play_to_the_limit(client, sofia, grace, db, db_rows, game_id)
    r = submit_guess(client, sofia, game_id, word)
    assert r.status_code == 409
    assert r.get_json() == {"error": "This game is already over"}
    assert len(_get_guesses(db, db_rows, game_id)) == helpers.MAX_GUESSES

def test_extra_guess_rejected_while_status_still_started(client, sofia, grace, db, db_rows):
    """ The gap: the last guess is written but game.status is not 'finished' yet """
    game_id = _start_invite_game(client, sofia, grace)
    _, word = _play_to_the_limit(client, sofia, grace, db, db_rows, game_id)
    _reopen(db, game_id)

    r = submit_guess(client, sofia, game_id, word)
    assert r.status_code == 409
    assert r.get_json() == {"error": "This game is already over"}
    assert len(_get_guesses(db, db_rows, game_id)) == helpers.MAX_GUESSES

def test_guess_rejected_after_win_while_status_still_started(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    answer = _answer(db, db_rows, game_id)
    assert submit_guess(client, sofia, game_id, answer["word"]).status_code == 201
    _reopen(db, game_id)

    r = submit_guess(client, grace, game_id, answer["word"])
    assert r.status_code == 409
    assert r.get_json() == {"error": "This game is already over"}
    assert len(_get_guesses(db, db_rows, game_id)) == 1

# ---------- DOUBLE-CLICK ----------

def test_double_click_sequential(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    word = _other_word(db, db_rows, _answer(db, db_rows, game_id))
    assert submit_guess(client, sofia, game_id, word).status_code == 201
    assert submit_guess(client, sofia, game_id, word).status_code == 409
    assert len(_get_guesses(db, db_rows, game_id)) == 1

def test_double_click_simultaneous(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    word = _other_word(db, db_rows, _answer(db, db_rows, game_id))

    def post(_):
        with flask_app.test_client() as c:
            return submit_guess(c, sofia, game_id, word).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(post, range(2)))

    assert codes.count(201) == 1, codes
    assert len(_get_guesses(db, db_rows, game_id)) == 1

def test_insert_guess_rejects_duplicate_attempt_num(client, sofia, grace, db, db_rows):
    game_id = _start_invite_game(client, sofia, grace)
    answer = _answer(db, db_rows, game_id)
    word = _other_word(db, db_rows, answer)
    helpers.insert_guess(game_id, sofia["player_id"], word, "BBBBB", 1, answer["language"])
    with pytest.raises(helpers.GameConflict):
        helpers.insert_guess(game_id, sofia["player_id"], word, "BBBBB", 1, answer["language"])
