def counts_sorted(values):
    if not values:
        return []
    counts = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    sorted_items = sorted(counts.items(), key=lambda x: x[0])
    return sorted_items