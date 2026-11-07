def normalize_words(text):
    if not text:
        return ""
    words = text.split()
    return " ".join(w.lower() for w in words)