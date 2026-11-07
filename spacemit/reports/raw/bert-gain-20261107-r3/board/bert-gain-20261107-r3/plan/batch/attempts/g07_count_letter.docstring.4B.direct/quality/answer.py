def count_letter(text, letter):
    """统计 letter 在 text 中出现的次数，区分大小写。letter 必须是长度为 1 的字符串，否则抛出 ValueError。"""
    if len(letter) != 1:
        raise ValueError("letter 必须是长度为 1 的字符串")
    return text.count(letter)