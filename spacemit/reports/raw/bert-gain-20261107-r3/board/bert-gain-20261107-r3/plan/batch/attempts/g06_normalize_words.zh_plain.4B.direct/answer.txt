def normalize_words(text):
    if not text or text.isspace():
        return ""
    words = text.split()
    return " ".join(word.lower() for word in words)