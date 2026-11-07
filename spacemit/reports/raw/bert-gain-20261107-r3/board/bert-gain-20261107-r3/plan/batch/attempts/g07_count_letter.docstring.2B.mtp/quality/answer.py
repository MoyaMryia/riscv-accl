def count_letter(text, letter):
    """
    统计 letter 在 text 中出现的次数。
    比较区分大小写。
    letter 必须是长度为 1 的字符串，否则抛出 ValueError。
    空 text 返回 0。
    """
    if not isinstance(text, str):
        raise TypeError("text 必须是字符串")
    if not isinstance(letter, str) or len(letter) != 1:
        raise ValueError("letter 必须是长度为 1 的字符串")
    if text == "":
        return 0
    return text.count(letter)