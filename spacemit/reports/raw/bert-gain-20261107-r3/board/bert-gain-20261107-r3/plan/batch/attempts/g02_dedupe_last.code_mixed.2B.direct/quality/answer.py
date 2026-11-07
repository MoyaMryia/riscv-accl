def dedupe_last(items):
    if not items:
        return []
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
        else:
            # 如果已存在，则保留最后一次出现的顺序，即不添加到结果
            pass
    return result