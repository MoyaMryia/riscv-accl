def extract_digits(text):
    """
    返回 text 中每个数字字符对应的整数，返回顺序与 text 相同。
    没有数字字符时返回空列表。
    """
    result = []
    for char in text:
        if char.isdigit():
            result.append(int(char))
    return result