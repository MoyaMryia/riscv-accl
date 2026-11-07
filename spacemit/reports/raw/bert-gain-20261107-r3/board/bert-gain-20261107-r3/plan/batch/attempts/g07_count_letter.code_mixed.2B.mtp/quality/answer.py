def count_letter(text, letter):
    if not isinstance(letter, str) or len(letter) != 1:
        raise ValueError("letter 必须是长度为 1 的字符串")
    if not text:
        return 0
    return text.count(letter)