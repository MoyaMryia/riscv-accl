def extract_digits(text):
    """返回 text 中每个数字字符对应的整数，顺序与 text 相同；无数字时返回空列表。"""
    return [int(c) for c in text if c.isdigit()]