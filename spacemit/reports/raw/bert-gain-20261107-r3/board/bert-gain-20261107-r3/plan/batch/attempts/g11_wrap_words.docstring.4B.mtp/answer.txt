def wrap_words(text, width):
    """
    按单词贪心折行，返回行列表。每行最多 width 个字符。
    单词之间用一个空格。单词长度超过 width 时独占一行。
    width 必须是正整数，否则抛出 ValueError。空字符串返回空列表。
    """
    if not isinstance(width, int) or width <= 0:
        raise ValueError("width 必须是正整数")
    
    if not text:
        return []
    
    lines = []
    current_line = ""
    
    words = text.split()
    
    for word in words:
        if len(word) > width:
            lines.append(word)
            current_line = ""
        else:
            if current_line:
                if len(current_line) + 1 + len(word) > width:
                    lines.append(current_line)
                    current_line = word
                else:
                    current_line += " " + word
            else:
                current_line = word
    
    if current_line:
        lines.append(current_line)
    
    return lines