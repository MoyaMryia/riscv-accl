def dedupe_last(items):
    """删除重复元素，只保留每个值最后一次出现的顺序。"""
    seen = set()
    result = []
    for item in reversed(items):
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result[::-1]