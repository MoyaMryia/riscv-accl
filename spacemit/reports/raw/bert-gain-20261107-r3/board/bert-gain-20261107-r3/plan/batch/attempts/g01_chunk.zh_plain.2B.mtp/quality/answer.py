def chunk(items, size):
    if not items:
        return []
    if size <= 0:
        raise ValueError("size must be a positive integer")
    result = []
    for i in range(0, len(items), size):
        result.append(items[i:i + size])
    return result