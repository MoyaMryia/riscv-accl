def wrap_words(text, width):
    """
    按单词贪心折行，返回行列表。
    每行最多 width 个字符。单词之间用一个空格。
    单词长度超过 width 时独占一行。
    width 必须是正整数，否则抛出 ValueError。
    空字符串返回空列表。
    """
    if not text:
        return []
    if width <= 0:
        raise ValueError("width 必须是正整数")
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