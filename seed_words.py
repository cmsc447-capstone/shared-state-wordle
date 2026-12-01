import os
import sys
import unicodedata
from db import admin

# Words we never want in the game. Compared in lowercase with accents ignored,
# so write every entry in plain lowercase a-z.
BLOCKLIST_ENG = {
    # original list
    "cunts", "fucks", "shits", "bitch", "dicks", "pussy", "fagot", "faggy",
    "nigga", "nigra", "penis", "vagina", "whore", "sluts", "tits", "boobs",
    "rapey", "raped", "rapes", "prick", "cock", "cocks", "dildo", "dykes",
    # additional vulgar / sexual
    "arses", "boner", "cooch", "dyked", "dykey", "fanny", "farts", "horny",
    "jisms", "nooky", "porno", "porns", "porny", "pubes", "raper", "semen",
    "sexts", "shags", "slags", "titty", "turds", "twats", "vulva",
    # additional slurs
    "chink", "coons", "dagos", "darky", "gooks", "gooky", "gypsy", "homos",
    "honky", "jewed", "kafir", "kikes", "lezzy", "micks", "poofs", "poofy",
    "poove", "sambo", "spick", "spics", "squaw",
}
BLOCKLIST_ESP = {
    "putas", "putos", "puton", "culos", "pedos", "verga", "polla", "pijas",
    "tetas", "joder", "jodas", "cagar", "pinga",
}
BLOCKLISTS = {"eng": BLOCKLIST_ENG, "esp": BLOCKLIST_ESP}

# Team convention: an accented Spanish letter is stored as a CAPITAL letter.
# "acuNe" (acune with a tilde on the n) is valid, "acune" is not.
# Capitals are used for nothing else.
ACCENTED = {
    "\u00e1": "A", "\u00e9": "E", "\u00ed": "I", "\u00f3": "O",
    "\u00fa": "U", "\u00fc": "U", "\u00f1": "N",
}
ACCENT_CAPITALS = set("AEIOUN")


def normalize_english(raw: str) -> str | None:
    """Plain lowercase a-z, exactly 5 letters."""
    cleaned = "".join(c.lower() for c in raw if c.isascii() and c.isalpha())
    return cleaned if len(cleaned) == 5 else None


def normalize_spanish(raw: str) -> str | None:
    """
    Exactly 5 letters, following the team accent convention:
      - a real accented character (a with acute, n with tilde, ...) -> capital base letter
      - a capital A/E/I/O/U/N already marks an accent -> kept as is
      - every other letter -> lowercase (a stray capital like the C in "Corea"
        becomes "corea")
    """
    out = []
    for c in unicodedata.normalize("NFC", raw):
        if c.lower() in ACCENTED:
            out.append(ACCENTED[c.lower()])
        elif c in ACCENT_CAPITALS:
            out.append(c)
        elif c.isascii() and c.isalpha():
            out.append(c.lower())
    word = "".join(out)
    return word if len(word) == 5 else None


NORMALIZERS = {"eng": normalize_english, "esp": normalize_spanish}


def load_words(filepath: str, language: str) -> list[dict]:
    if not os.path.exists(filepath):
        print(f"Warning: {filepath} not found.")
        return []
    normalize = NORMALIZERS[language]
    blocklist = BLOCKLISTS[language]
    result = []
    seen = set()
    blocked = 0
    with open(filepath, "r", encoding="utf-8-sig") as f:
        for line in f:
            raw = line.strip()
            if not raw or raw.startswith("#"):
                continue
            word = normalize(raw)
            if not word or word in seen:
                continue
            if word.lower() in blocklist:
                blocked += 1
                continue
            seen.add(word)
            result.append({"word": word, "language": language})
    print(f"{filepath}: loaded {len(result)} valid words ({blocked} blocked).")
    return result


PAGE = 1000


def fetch_existing(db, language: str) -> set[str]:
    """Every word currently in the table for this language."""
    words = set()
    start = 0
    while True:
        rows = (
            db.table("word").select("word").eq("language", language)
            .order("word").range(start, start + PAGE - 1).execute().data
        )
        words.update(r["word"] for r in rows)
        if len(rows) < PAGE:
            break
        start += PAGE
    return words


def delete_words(db, language: str, words: set[str]) -> set[str]:
    """Delete words in batches, falling back to one at a time if a batch fails.
    Returns the words that were actually deleted. Words still referenced by a
    guess or answer row can't be deleted; those are simply left in place."""
    deleted = set()
    todo = sorted(words)
    for i in range(0, len(todo), 100):
        batch = todo[i : i + 100]
        try:
            db.table("word").delete().eq("language", language).in_("word", batch).execute()
            deleted.update(batch)
        except Exception:
            for w in batch:
                try:
                    db.table("word").delete().eq("language", language).eq("word", w).execute()
                    deleted.add(w)
                except Exception:
                    pass
    return deleted


def insert_words(db, rows: list[dict]) -> list[dict]:
    """Insert in chunks of 500. If a chunk is rejected, retry it row by row so
    one bad word can't block the rest. Returns the rows that failed."""
    failed = []
    for i in range(0, len(rows), 500):
        chunk = rows[i : i + 500]
        try:
            db.table("word").insert(chunk).execute()
        except Exception:
            for row in chunk:
                try:
                    db.table("word").insert(row).execute()
                except Exception as e:
                    failed.append({**row, "error": str(e)})
    return failed


def seed_language(db, language: str, words: list[dict]) -> int:
    """Makes the table match the word list for one language. Returns the number
    of words that could not be inserted."""
    keep = {w["word"] for w in words}
    existing = fetch_existing(db, language)

    # 1. Insert first, so nothing is ever deleted before its replacement is in.
    to_insert = [w for w in words if w["word"] not in existing]
    failed = insert_words(db, to_insert)
    inserted = len(to_insert) - len(failed)

    if failed:
        print(f"{language}: {len(failed)} words were rejected by the database. First few:")
        for row in failed[:5]:
            print(f"  {row['word']}: {row['error']}")
        print(f"{language}: skipping cleanup of old rows because of the failed inserts.")
        print(
            f"{language}: {inserted} inserted, {len(keep) - len(to_insert)} already present, "
            f"{len(failed)} failed."
        )
        return len(failed)

    # 2. Only now remove leftovers from older runs (blocked words, old
    #    lowercase forms like "acune").
    stale = existing - keep
    removed = delete_words(db, language, stale) if stale else set()
    kept_referenced = sorted(stale - removed)

    print(
        f"{language}: {inserted} inserted, {len(keep) - len(to_insert)} already present, "
        f"{len(removed)} stale removed."
    )
    if kept_referenced:
        print(
            f"{language}: warning, {len(kept_referenced)} old words are still used by "
            f"existing games and were left in place: {', '.join(kept_referenced)}"
        )
    return 0


def seed_database() -> int:
    word_lists = {
        "eng": load_words("words_eng.txt", "eng"),
        "esp": load_words("words_esp.txt", "esp"),
    }
    if not any(word_lists.values()):
        print("No words loaded. Check your .txt files.")
        return 1

    db = admin()
    failed = 0
    for language, words in word_lists.items():
        if words:  # never touch a language whose file failed to load
            failed += seed_language(db, language, words)

    for language in word_lists:
        print(f"{language}: {len(fetch_existing(db, language))} words in the database")

    if failed:
        print(f"Finished with {failed} failed inserts. See the errors above.")
        return 1
    print("Word table populated!")
    return 0


if __name__ == "__main__":
    sys.exit(seed_database())
