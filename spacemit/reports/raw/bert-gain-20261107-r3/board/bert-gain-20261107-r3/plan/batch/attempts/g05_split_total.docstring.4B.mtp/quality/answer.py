def split_total(total, parts):
    """
    将非负整数 total 分成 parts 份，各份之和等于 total。
    任意两份最多相差 1，较大的份在前。
    parts 必须是正整数，total 必须是非负整数。
    参数不合规时抛出 ValueError。
    """
    if not isinstance(total, int) or not isinstance(parts, int):
        raise ValueError("total 和 parts 必须是整数")
    if parts <= 0:
        raise ValueError("parts 必须是正整数")
    if total < 0:
        raise ValueError("total 必须是非负整数")
    base = total // parts
    remainder = total % parts
    result = []
    for i in range(parts):
        if i < remainder:
            result.append(base + 1)
        else:
            result.append(base)
    return result