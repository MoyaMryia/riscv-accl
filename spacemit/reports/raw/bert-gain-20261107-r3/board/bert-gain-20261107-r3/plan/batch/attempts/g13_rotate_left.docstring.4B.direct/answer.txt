def rotate_left(values, shift):
    """
    将列表向左循环移动 shift 个位置，返回新列表。
    负的 shift 表示向右移动。
    空列表返回空列表。
    函数不修改原列表。
    """
    if not values:
        return []
    n = len(values)
    shift = shift % n
    return values[shift:] + values[:shift]