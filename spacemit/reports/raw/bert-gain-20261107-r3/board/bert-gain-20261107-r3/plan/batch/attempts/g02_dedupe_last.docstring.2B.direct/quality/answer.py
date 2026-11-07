def dedupe_last(items):
    """
    删除重复元素，只保留每个值最后一次出现。
    结果的顺序是各值最后一次出现的顺序。
    空列表返回空列表。元素是整数或字符串。
    函数不得修改 items。
    """
    if not items:
        return []
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result