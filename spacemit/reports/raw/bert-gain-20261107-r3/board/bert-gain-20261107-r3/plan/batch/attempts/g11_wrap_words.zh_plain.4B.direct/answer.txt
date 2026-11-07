def wrap_words(text, width):
    if width <= 0:
        raise ValueError("width must be a positive integer")
    
    lines = []
    current_line = ""
    
    words = text.split()
    
    for word in words:
        if len(word) > width:
            lines.append(word)
            current_line = ""
        elif len(current_line) + 1 + len(word) <= width:
            if current_line:
                current_line += " " + word
            else:
                current_line = word
        else:
            lines.append(current_line)
            current_line = word
    
    if current_line:
        lines.append(current_line)
    
    return lines