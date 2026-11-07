def normalize_words(text):
    """
    按空白字符切分 text，切分结果转为小写，再用单个空格连接并返回。
    空字符串返回空字符串。只含空白的字符串也返回空字符串。
    """
    if not text:
        return ""
    words = text.split()
    if not words:
        return ""
    return " ".join(word.lower() for word in words)