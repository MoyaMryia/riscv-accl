def chunk(items, size):
    """
    按顺序把列表 items 切成连续的子列表。每个子列表最多有 size 个元素，最后一段可以更短。
    size 必须是正整数，否则抛出 ValueError。空列表返回空列表。函数不得修改 items。
    """
    if not items:
        return []
    if size <= 0:
        raise ValueError("size 必须是正整数")
    result = []
    for i in range(0, len(items), size):
        result.append(items[i:i + size])
    return result