import os
import unicodedata
from db import admin

def normalize_word(raw: str) -> str | None:
    """Strips accents, lowercases, keeps only a-z, requires exactly 5 letters."""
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
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            raw = line.strip()
            if not raw or raw.startswith("#"):
                continue
            word = normalize_word(raw)
            if word and word not in seen:
                seen.add(word)
                result.append({"word": word, "language": language})
    print(f"{filepath}: loaded {len(result)} valid words.")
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
