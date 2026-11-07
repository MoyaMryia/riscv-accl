def normalize_words(text):
    """按空白字符切分文本，转为小写并用单个空格连接返回；空字符串或仅含空白的字符串返回空字符串。"""
    if not text or not text.strip():
        return ""
    words = text.split()
    return " ".join(word.lower() for word in words)