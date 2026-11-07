def chunk(items, size):
    """
    将列表 items 按顺序切成连续的子列表，每个子列表最多有 size 个元素。
    如果 size 不是正整数，抛出 ValueError。
    空列表返回空列表。函数不修改 items。
    """
    if not isinstance(size, int) or size <= 0:
        raise ValueError("size 必须是正整数")
    result = []
    for i in range(0, len(items), size):
        result.append(items[i:i + size])
    return result