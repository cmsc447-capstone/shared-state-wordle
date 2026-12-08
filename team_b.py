# CMSC 447 - Shared-State Wordle
# Authored by : Miguel Leon (TEAM A)

import os
import json
import sys
from pathlib import Path

# Add team B's directory to the import path. This allows it to
# work for flask, gunicorn, and pytest. 
EVALUATOR_DIR = str(Path(__file__).resolve().parent / "evaluator")
if EVALUATOR_DIR not in sys.path:
    sys.path.append(EVALUATOR_DIR) # Safety net to avoid shadowing another module

from engine.evaluation.evaluator import Evaluation, ResponseCode  # noqa: E402
from engine.validation.validation import is_valid, is_valid_spanish # noqa: E402

from engine.validation import create_trie, create_spanish_trie # noqa: E402
from seed_words import load_words # noqa: E402

# Use the word bank in ./words to build the tries ensures consistency
# across word banks by only relying on one
eng_trie = create_trie.Trie(Path(os.devnull))
for row in load_words("words_eng.txt", "eng"):
    eng_trie.insert(row["word"].upper())
create_trie.trie = eng_trie

esp_trie = create_spanish_trie.Trie(Path(os.devnull))
for row in load_words("words_esp.txt", "esp"):
    esp_trie.insert(row["word"]) # No upper to preserver accented
create_spanish_trie.trie = esp_trie

STATUS_MESSAGES = {
    ResponseCode.INVALID_JSON.value:   "Invalid JSON",
    ResponseCode.INVALID_GUESS.value:  "Invalid guess",
    ResponseCode.INVALID_ANSWER.value: "Invalid answer", 
}

# Map language codes to respective functions
VALIDATORS = {"eng": is_valid, "esp": is_valid_spanish}

def is_valid_word(word: str, language: str) -> bool:
    """ Using Team B's module validate that the attempted
        guess is in the dictionary. """
    validation = VALIDATORS.get(language)
    return validation is not None and validation(word)

def evaluate_guess(guess: str, target: str) -> dict:
    """ Using Team B's module return an evaluation of the users
        guess. """

    response = json.loads(Evaluation.evaluate_raw(json.dumps({"guess": guess, "answer": target}).encode()))
    status_code = response.get(Evaluation.RESPONSE_CODE_FIELD)

    if status_code != ResponseCode.SUCCESS.value: # 0
        return {"valid": False, "message": STATUS_MESSAGES.get(status_code, "Unknown Error")}
    return {"valid": True, "feedback": response[Evaluation.FEEDBACK_FIELD].upper()} # match cases

