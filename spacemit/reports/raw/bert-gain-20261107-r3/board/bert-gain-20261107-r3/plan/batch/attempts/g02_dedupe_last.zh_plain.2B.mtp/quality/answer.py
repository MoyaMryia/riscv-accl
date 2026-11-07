def dedupe_last(items):
    if not items:
        return []
    
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result