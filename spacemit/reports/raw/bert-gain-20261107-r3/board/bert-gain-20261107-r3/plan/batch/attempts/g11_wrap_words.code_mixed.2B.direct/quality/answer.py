def wrap_words(text, width):
    if not text:
        return []
    if width <= 0:
        raise ValueError("width must be a positive integer")
    words = text.split()
    if not words:
        return []
    result = []
    current_line = []
    for word in words:
        if len(current_line) + len(word) + 1 <= width:
            current_line.append(word)
        else:
            result.append(" ".join(current_line))
            current_line = [word]
    if current_line:
        result.append(" ".join(current_line))
    return result