import os
import unicodedata
from db import admin

# Filter out inappropriate words.
# Checked AFTER normalization, so entries must be lowercase with no accents.
BLOCKLIST = {
    # original list
    "cunts", "fucks", "shits", "bitch", "dicks", "pussy", "fagot", "faggy",
    "nigga", "nigra", "penis", "vagina", "whore", "sluts", "tits", "boobs",
    "rapey", "raped", "rapes", "prick", "cock", "cocks", "dildo", "dykes",
    "arses", "boner", "cooch", "dyked", "dykey", "fanny", "farts", "horny",
    "jisms", "nooky", "porno", "porns", "porny", "pubes", "raper", "semen",
    "sexts", "shags", "slags", "titty", "turds", "twats", "vulva",
    # additional slurs
    "chink", "coons", "dagos", "darky", "gooks", "gooky", "gypsy", "homos",
    "honky", "jewed", "kafir", "kikes", "lezzy", "micks", "poofs", "poofy",
    "poove", "sambo", "spick", "spics", "squaw",
}

def normalize_word(raw: str) -> str | None:
    """
    Lowercases, strips accents (a with acute -> a, n with tilde -> n),
    keeps only a-z, and requires exactly 5 letters.

    Note: the Spanish file marks accented letters with capitals
    (actUa = actua with an accent, acuNe = acune with a tilde).
    Lowercasing + ASCII-stripping handles both that style and real
    accented characters.
    """
    decomposed = unicodedata.normalize("NFKD", raw)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    cleaned = "".join(c.lower() for c in stripped if c.isascii() and c.isalpha())
    return cleaned if len(cleaned) == 5 else None

def load_words(filepath: str, language: str) -> list[dict]:
    if not os.path.exists(filepath):
        print(f"Warning: {filepath} not found.")
        return []
    result = []
    seen = set()
    blocked = 0
    with open(filepath, "r", encoding="utf-8-sig") as f:
        for line in f:
            raw = line.strip()
            if not raw or raw.startswith("#"):
                continue
            word = normalize_word(raw)
            if not word or word in seen:
                continue
            if word in BLOCKLIST:
                blocked += 1
                continue
            seen.add(word)
            result.append({"word": word, "language": language})
    print(f"{filepath}: loaded {len(result)} valid words ({blocked} blocked).")
    return result

def seed_database():
    eng_words = load_words("words_eng.txt", "eng")
    esp_words = load_words("words_esp.txt", "esp")
    all_words = eng_words + esp_words
    if not all_words:
        print("No words loaded. Check your .txt files.")
        return
    print(f"Total words to insert: {len(all_words)}")
    db = admin()

    # Remove blocked words left over from earlier runs (upsert never deletes)
    try:
        db.table("word").delete().in_(
            "word", [w for w in BLOCKLIST if len(w) == 5]
        ).execute()
    except Exception as e:
        print(f"Could not remove blocked words from DB: {e}")

    for i in range(0, len(all_words), 500):
        chunk = all_words[i : i + 500]
        try:
            db.table("word").upsert(chunk).execute()
            print(f"Inserted {i + len(chunk)}/{len(all_words)}")
        except Exception as e:
            print(f"Error: {e}")
    print("Word table populated!")

if __name__ == "__main__":
    seed_database()
