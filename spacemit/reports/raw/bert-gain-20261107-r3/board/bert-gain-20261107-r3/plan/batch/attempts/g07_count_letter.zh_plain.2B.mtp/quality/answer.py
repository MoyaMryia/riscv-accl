def count_letter(text, letter):
    if not isinstance(text, str):
        raise ValueError("text 必须是字符串")
    if not isinstance(letter, str) or len(letter) != 1:
        raise ValueError("letter 必须是长度为 1 的字符串")
    if text == "":
        return 0
    return text.count(letter)