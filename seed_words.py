import os
import sys
import unicodedata
from db import admin


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WORDS_DIR = os.path.join(BASE_DIR, "words")


# Profanity and slurs only. Compared in lowercase with accents ignored,
# so write every entry in plain lowercase a-z, exactly 5 letters.

BLOCKLIST_ENG = {
    # profanity / vulgar
    "cunts", "fucks", "shits", "bitch", "dicks", "pussy", "whore", "sluts",
    "twats", "titty", "cooch", "cocks", "prick", "slags",

    # slurs
    "fagot", "faggy", "nigga", "nigra", "dykes", "dykey", "dyked", "chink",
    "coons", "dagos", "darky", "gooks", "gooky", "homos", "honky", "jewed",
    "kikes", "lezzy", "micks", "poofs", "poofy", "poove", "sambo", "spick",
    "spics", "squaw",
}

BLOCKLIST_ESP = {
    "putas", "putos", "puton", "verga", "polla", "pijas", "joder", "jodas",
    "pinga",
}

BLOCKLISTS = {"eng": BLOCKLIST_ENG, "esp": BLOCKLIST_ESP}


# Team convention: accented Spanish letters are stored as CAPITAL letters.
# Example: "acuNe" represents "acuñe".
# Capitals are used only to mark accents.

ACCENTED = {
    "\u00e1": "A", "\u00e9": "E", "\u00ed": "I", "\u00f3": "O",
    "\u00fa": "U", "\u00fc": "U", "\u00f1": "N",
}

ACCENT_CAPITALS = set("AEIOUN")


def normalize_english(raw: str) -> str | None:
    """Plain lowercase a-z, exactly 5 letters."""
    cleaned = "".join(
        c.lower() for c in raw if c.isascii() and c.isalpha()
    )
    return cleaned if len(cleaned) == 5 else None


def normalize_spanish(raw: str) -> str | None:
    """
    Exactly 5 letters, following the team accent convention:
      - A real accented character -> capital base letter.
      - A capital A/E/I/O/U/N already marks an accent -> kept as is.
      - Every other letter -> lowercase.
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


NORMALIZERS = {
    "eng": normalize_english,
    "esp": normalize_spanish,
}


def load_words(filename: str, language: str) -> list[dict]:
    filepath = os.path.join(WORDS_DIR, filename)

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

    print(
        f"words/{filename}: loaded {len(result)} valid words "
        f"({blocked} blocked)."
    )

    return result


PAGE = 1000


def fetch_existing(db, language: str) -> set[str]:
    """Fetch every word currently in the table for this language."""
    words = set()
    start = 0

    while True:
        rows = (
            db.table("word")
            .select("word")
            .eq("language", language)
            .order("word")
            .range(start, start + PAGE - 1)
            .execute()
            .data
        )

        words.update(row["word"] for row in rows)

        if len(rows) < PAGE:
            break

        start += PAGE

    return words


def delete_words(db, language: str, words: set[str]) -> set[str]:
    """
    Delete stale words in batches, falling back to individual deletes.
    Returns the words confirmed deleted by the database.
    """
    deleted = set()
    todo = sorted(words)

    for i in range(0, len(todo), 100):
        batch = todo[i:i + 100]

        try:
            response = (
                db.table("word")
                .delete()
                .eq("language", language)
                .in_("word", batch)
                .select("word")
                .execute()
            )

            deleted.update(
                row["word"] for row in (response.data or [])
            )

        except Exception:
            for word in batch:
                try:
                    response = (
                        db.table("word")
                        .delete()
                        .eq("language", language)
                        .eq("word", word)
                        .select("word")
                        .execute()
                    )

                    if response.data:
                        deleted.add(word)

                except Exception:
                    pass

    return deleted


def insert_words(db, rows: list[dict]) -> list[dict]:
    """
    Insert in chunks of 500. If a chunk fails, retry row by row.
    Returns the rows that failed.
    """
    failed = []

    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]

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
    """
    Make the word table match the supplied list for one language.
    Returns the number of words that could not be inserted.
    """
    keep = {word["word"] for word in words}
    existing = fetch_existing(db, language)

    # Insert new words before deleting anything.
    to_insert = [
        word for word in words if word["word"] not in existing
    ]

    failed = insert_words(db, to_insert)
    inserted = len(to_insert) - len(failed)

    if failed:
        print(
            f"{language}: {len(failed)} words were rejected by the database. "
            "First few:"
        )

        for row in failed[:5]:
            print(f"  {row['word']}: {row['error']}")

        print(
            f"{language}: skipping cleanup of old rows because of "
            "the failed inserts."
        )

        print(
            f"{language}: {inserted} inserted, "
            f"{len(keep) - len(to_insert)} already present, "
            f"{len(failed)} failed."
        )

        return len(failed)

    # Remove stale words only after successful insertion.
    stale = existing - keep
    removed = delete_words(db, language, stale) if stale else set()
    kept_referenced = sorted(stale - removed)

    print(
        f"{language}: {inserted} inserted, "
        f"{len(keep) - len(to_insert)} already present, "
        f"{len(removed)} stale removed."
    )

    if kept_referenced:
        print(
            f"{language}: warning, {len(kept_referenced)} old words "
            "could not be deleted. They may be referenced by existing "
            "games or answers: "
            f"{', '.join(kept_referenced)}"
        )

    return 0


def seed_database() -> int:
    word_lists = {
        "eng": load_words("words_eng.txt", "eng"),
        "esp": load_words("words_esp.txt", "esp"),
    }

    if not any(word_lists.values()):
        print("No words loaded. Check the files in the words/ directory.")
        return 1

    db = admin()
    failed = 0

    for language, words in word_lists.items():
        if words:
            failed += seed_language(db, language, words)

    for language in word_lists:
        print(
            f"{language}: {len(fetch_existing(db, language))} "
            "words in the database"
        )

    if failed:
        print(f"Finished with {failed} failed inserts. See errors above.")
        return 1

    print("Word table populated!")
    return 0


if __name__ == "__main__":
    sys.exit(seed_database())
