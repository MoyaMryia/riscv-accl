def normalize_words(text):
    if not text:
        return ""
    words = text.split()
    return " ".join(word.lower() for word in words)